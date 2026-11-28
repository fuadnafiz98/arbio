from __future__ import annotations

import base64
import inspect
import json
import time
import uuid
from typing import Any, Literal

from fastapi import WebSocket, WebSocketDisconnect

from packages.config import get_settings
from packages.domain.models import (
    CallEvent,
    CallKind,
    CallSession,
    CaseTimelineItem,
    ChatMessage,
    CopilotCard,
    MessageAttachment,
    OcelEvent,
    utc_now_iso,
)
from services.voice.copilot_listener import HumanCallCopilotListener
from services.voice.gemini_live_bridge import GeminiLiveBridge, redact_spoken_secrets
from services.voice.provider import get_voice_provider


async def _maybe_await(val: Any) -> Any:
    if inspect.isawaitable(val):
        return await val
    return val


class CallManager:
    """Unified Call State Machine & Realtime WebSocket Orchestrator.

    Manages:
    - AI Voice (`ai_voice`) and AI Video (`ai_video`) calls via GeminiLiveBridge
    - Direct Guest <-> Human Operator calls (`human_audio`, `human_video`)
    - Seamless Warm Handoffs (`active_ai -> handoff_ringing -> active_human`)
    - Live Layer-2 AI Copilot (`HumanCallCopilotListener`) on human calls
    - Bounded outbound partner calls (`outbound_partner`)
    """

    def __init__(self) -> None:
        self._sessions: dict[str, CallSession] = {}
        self._events: dict[str, list[CallEvent]] = {}
        self._sockets: dict[str, dict[str, WebSocket]] = {}
        self._bridges: dict[str, GeminiLiveBridge] = {}
        self._copilots: dict[str, HumanCallCopilotListener] = {}
        self._keyframes: dict[str, list[MessageAttachment]] = {}
        self._started_mono: dict[str, float] = {}
        self._finalized: set[str] = set()

    def reset(self) -> None:
        self._sessions.clear()
        self._events.clear()
        self._sockets.clear()
        self._bridges.clear()
        self._copilots.clear()
        self._keyframes.clear()
        self._started_mono.clear()
        self._finalized.clear()

    def get_session(self, session_id: str) -> CallSession | None:
        return self._sessions.get(session_id)

    def get_events(self, session_id: str) -> list[CallEvent]:
        return list(self._events.get(session_id, []))

    def list_sessions(self, *, active_only: bool = False) -> list[CallSession]:
        sessions = list(self._sessions.values())
        if active_only:
            active_states = {"ringing", "connecting", "active_ai", "handoff_ringing", "active_human"}
            sessions = [s for s in sessions if s.status in active_states]
        return sessions

    async def _persist_session(self, session: CallSession, *, is_new: bool = False) -> None:
        self._sessions[session.id] = session
        try:
            from packages.storage.repository import get_repository

            repo = get_repository()
            if is_new and hasattr(repo, "create_call_session"):
                await _maybe_await(repo.create_call_session(session))
            elif hasattr(repo, "update_call_session"):
                await _maybe_await(repo.update_call_session(session))
            elif hasattr(repo, "create_call_session"):
                await _maybe_await(repo.create_call_session(session))
        except Exception:
            pass

    async def _record_event(
        self,
        session_id: str,
        kind: str,
        speaker: str,
        text: str,
        payload: dict[str, Any] | None = None,
        media_url: str | None = None,
    ) -> CallEvent:
        seq = len(self._events.get(session_id, [])) + 1
        safe_text = redact_spoken_secrets(text)
        ev = CallEvent(
            id=seq,
            session_id=session_id,
            seq=seq,
            kind=kind,  # type: ignore[arg-type]
            speaker=speaker if speaker in ("guest", "ai", "human_staff", "partner", "system") else "system",  # type: ignore[arg-type]
            text=safe_text,
            media_url=media_url,
            payload=payload or {},
            created_at=utc_now_iso(),
        )
        self._events.setdefault(session_id, []).append(ev)

        try:
            from packages.storage.repository import get_repository

            repo = get_repository()
            add_ev = getattr(repo, "add_call_event", None) or getattr(repo, "append_call_event", None)
            if add_ev:
                await _maybe_await(add_ev(ev))
        except Exception:
            pass

        if kind == "turn_final":
            await self._publish_sse(
                "call.transcript",
                {
                    "sessionId": session_id,
                    "seq": seq,
                    "speaker": ev.speaker,
                    "text": safe_text,
                    "payload": ev.payload,
                    "createdAt": ev.created_at,
                },
            )
        return ev

    async def _publish_sse(self, event_type: str, data: dict[str, Any]) -> None:
        try:
            from packages.storage.event_bus import get_event_bus

            await get_event_bus().publish(event_type, data)
        except Exception:
            pass

    async def _log_ocel(self, event_type: str, session: CallSession, data: dict[str, Any]) -> None:
        try:
            from packages.storage.repository import get_repository

            repo = get_repository()
            # Sanitize string fields inside OCEL payload (Hard Rule 3)
            safe_data = {
                k: (redact_spoken_secrets(v) if isinstance(v, str) else v)
                for k, v in data.items()
            }
            ocel = OcelEvent(
                event_type=event_type,
                actor=session.operator_id or session.initiated_by,
                modality=session.call_kind,
                case_id=session.case_id or "",
                reservation_id=session.reservation_resource_id,
                object_types=["call_session", "reservation"],
                object_ids=[session.id, session.reservation_resource_id],
                data=safe_data,
            )
            log_ocel = getattr(repo, "log_ocel", None) or getattr(repo, "log_ocel_event", None)
            if log_ocel:
                await _maybe_await(log_ocel(ocel))
        except Exception:
            pass

    async def _send_ws_json(self, session_id: str, payload: dict[str, Any], *, target_role: str | None = None) -> None:
        peers = self._sockets.get(session_id, {})
        targets = (
            [(target_role, peers[target_role])]
            if target_role and target_role in peers
            else list(peers.items())
        )
        for role, ws in targets:
            try:
                await ws.send_text(json.dumps(payload))
            except Exception:
                peers.pop(role, None)

    async def _send_ws_bytes(self, session_id: str, data: bytes, *, target_role: str | None = None) -> None:
        peers = self._sockets.get(session_id, {})
        targets = (
            [(target_role, peers[target_role])]
            if target_role and target_role in peers
            else list(peers.items())
        )
        for role, ws in targets:
            try:
                await ws.send_bytes(data)
            except Exception:
                peers.pop(role, None)

    # ------------------------------------------------------------------
    # Session Lifecycle Operations
    # ------------------------------------------------------------------
    async def create_session(
        self,
        *,
        reservation_id: str,
        call_kind: CallKind = "ai_voice",
        initiated_by: Literal["guest", "operator", "agent"] = "guest",
        camera_enabled: bool = False,
        operator_id: str | None = None,
        case_id: str | None = None,
        language: str | None = None,
        external_call_uuid: str | None = None,
        transport: Literal["ws_relay", "webrtc", "vonage_pstn"] = "ws_relay",
    ) -> CallSession:
        provider = get_voice_provider()
        session_id = f"call-{uuid.uuid4().hex[:12]}"

        conversation_id = f"conv-{reservation_id}"
        resolved_lang = language or "en"
        resolved_case_id = case_id
        guest_name = "Guest"
        unit_name = ""

        try:
            from packages.storage.repository import get_repository

            repo = get_repository()
            rsv = await _maybe_await(repo.get_reservation(reservation_id))
            if rsv:
                guest_name = rsv.guest.full_name
                if not language:
                    resolved_lang = rsv.guest.preferred_language or "en"
                unit = await _maybe_await(repo.get_unit(rsv.unit_resource_id))
                if unit:
                    unit_name = unit.name

            get_conv_by_rsv = getattr(repo, "get_conversation_by_reservation", None)
            if get_conv_by_rsv:
                conv = await _maybe_await(get_conv_by_rsv(reservation_id))
                if conv:
                    conversation_id = conv.id

            if not resolved_case_id:
                list_cases = getattr(repo, "list_cases", None)
                if list_cases:
                    cases = await _maybe_await(list_cases())
                    for c in cases:
                        if reservation_id in c.reservation_resource_ids:
                            resolved_case_id = c.id
                            break
        except Exception:
            pass

        is_human_call = call_kind in ("human_audio", "human_video", "outbound_partner")
        is_video = camera_enabled or call_kind in ("ai_video", "human_video")
        initial_status = "ringing" if is_human_call else "connecting"

        session = CallSession(
            id=session_id,
            conversation_id=conversation_id,
            reservation_resource_id=reservation_id,
            case_id=resolved_case_id,
            call_kind=call_kind,
            initiated_by=initiated_by,
            transport=transport,
            provider="human_room" if is_human_call else provider.name,
            model=provider.default_model,
            status=initial_status,  # type: ignore[arg-type]
            camera_enabled=is_video,
            language=resolved_lang,
            operator_id=operator_id,
            external_call_uuid=external_call_uuid,
            recording_disclosed=True,
            started_at=utc_now_iso(),
        )

        self._started_mono[session_id] = time.monotonic()
        self._events[session_id] = []
        self._keyframes[session_id] = []
        await self._persist_session(session, is_new=True)

        await self._record_event(
            session_id,
            "ringing" if initial_status == "ringing" else "answered",
            "system",
            f"Call session created ({call_kind}, initiated_by={initiated_by})",
            {"callKind": call_kind, "cameraEnabled": is_video},
        )
        await self._log_ocel("CallStarted", session, {"callKind": call_kind, "status": initial_status})

        await self._publish_sse("call.status", session.model_dump(by_alias=True))
        if is_human_call:
            await self._publish_sse(
                "call.incoming",
                {
                    "sessionId": session.id,
                    "conversationId": session.conversation_id,
                    "reservationResourceId": session.reservation_resource_id,
                    "caseId": session.case_id,
                    "callKind": session.call_kind,
                    "initiatedBy": session.initiated_by,
                    "cameraEnabled": session.camera_enabled,
                    "guestName": guest_name,
                    "unitName": unit_name,
                    "language": session.language,
                    "isHandoff": False,
                    "status": session.status,
                    "startedAt": session.started_at,
                },
            )
        return session

    async def accept_session(
        self,
        session_id: str,
        *,
        operator_id: str = "Lena Hartmann",
    ) -> CallSession:
        session = self._sessions.get(session_id)
        if not session:
            raise KeyError(f"Call session not found: {session_id}")

        was_handoff = session.status == "handoff_ringing" or session_id in self._bridges

        # Detach Gemini Live bridge cleanly on warm handoff
        bridge = self._bridges.pop(session_id, None)
        if bridge is not None:
            await bridge.close()

        session.status = "active_human"
        session.operator_id = operator_id
        session.provider = "human_room"
        session.answered_at = session.answered_at or utc_now_iso()
        await self._persist_session(session)

        # Lock conversation speaker to human operator
        try:
            from packages.storage.repository import get_repository

            repo = get_repository()
            conv = await _maybe_await(repo.get_conversation(session.conversation_id))
            if conv:
                conv.speaker = operator_id
                conv.speaker_pinned = True
                await _maybe_await(repo.upsert_conversation(conv))
        except Exception:
            pass

        # Attach Layer-2 HumanCallCopilotListener
        if session_id not in self._copilots:
            copilot = HumanCallCopilotListener(
                session=session,
                on_broadcast_ws=lambda payload: self._send_ws_json(session_id, payload),
                on_call_event=lambda k, sp, tx, pl, mu: self._record_event(
                    session_id, k, sp, tx, pl, mu
                ),
            )
            self._copilots[session_id] = copilot
            await copilot.start()

        await self._record_event(
            session_id,
            "handoff" if was_handoff else "answered",
            "human_staff",
            f"{operator_id} accepted call" + (" (warm handoff from AI)" if was_handoff else ""),
            {"operatorId": operator_id, "wasHandoff": was_handoff},
        )
        await self._log_ocel(
            "CallAccepted",
            session,
            {"operatorId": operator_id, "wasHandoff": was_handoff},
        )

        await self._send_ws_json(
            session_id,
            {
                "type": "handoff_active",
                "operatorName": operator_id,
                "copilotLive": True,
            },
        )
        await self._send_ws_json(
            session_id,
            {
                "type": "call_state",
                "status": "active_human",
                "operatorName": operator_id,
            },
        )
        await self._publish_sse("call.status", session.model_dump(by_alias=True))
        return session

    async def decline_session(
        self,
        session_id: str,
        *,
        fallback_to_ai: bool = False,
    ) -> CallSession:
        session = self._sessions.get(session_id)
        if not session:
            raise KeyError(f"Call session not found: {session_id}")

        if fallback_to_ai:
            provider = get_voice_provider()
            session.status = "active_ai"
            session.call_kind = "ai_video" if session.camera_enabled else "ai_voice"
            session.provider = provider.name
            session.answered_at = session.answered_at or utc_now_iso()
            await self._persist_session(session)

            await self._ensure_ai_bridge(session)
            await self._send_ws_json(
                session_id,
                {
                    "type": "call_state",
                    "status": "active_ai",
                    "callKind": session.call_kind,
                },
            )
            await self._publish_sse("call.status", session.model_dump(by_alias=True))
            return session

        session.status = "declined"
        session.ended_at = utc_now_iso()
        await self._persist_session(session)
        await self._send_ws_json(session_id, {"type": "call_state", "status": "declined"})
        await self._publish_sse("call.status", session.model_dump(by_alias=True))
        return session

    async def initiate_handoff(
        self,
        session_id: str,
        *,
        reason: str = "guest_requested",
        operator_id: str = "Lena Hartmann",
    ) -> CallSession:
        session = self._sessions.get(session_id)
        if not session:
            raise KeyError(f"Call session not found: {session_id}")

        session.status = "handoff_ringing"
        session.operator_id = operator_id
        await self._persist_session(session)

        # Build pre-loaded AI call summary + snapped keyframes + 10-Second Copilot Card
        summary = self._build_call_summary(session_id)
        keyframes = [kf.model_dump(by_alias=True) for kf in self._keyframes.get(session_id, [])]
        card = CopilotCard(
            conversation_id=session.conversation_id,
            case_id=session.case_id,
            owed=["Warm handoff requested — guest currently on live call."],
            do_next=[
                f"Accept call ({reason}) — guest stays connected without redialing.",
                "Review snapped camera keyframes and AI call summary below before speaking.",
            ],
            dont=[
                "Never speak door/keybox digits aloud — use vaulted chat dispatch.",
                "Do not make guests repeat details already logged by AI.",
            ],
            draft_reply="Hi, I'm stepping in live now — I already have the full summary from our AI assistant.",
            warnings=[f"Handoff trigger: {reason}"],
            language=session.language or "en",
        )

        await self._record_event(
            session_id,
            "handoff",
            "system",
            f"Warm handoff initiated ({reason}) -> ringing {operator_id}",
            {"reason": reason, "operatorId": operator_id, "keyframeCount": len(keyframes)},
        )
        await self._log_ocel("CallHandoffRequested", session, {"reason": reason, "operatorId": operator_id})

        await self._send_ws_json(
            session_id,
            {
                "type": "call_state",
                "status": "handoff_ringing",
                "operatorName": operator_id,
                "reason": reason,
            },
        )
        await self._publish_sse("call.status", session.model_dump(by_alias=True))
        await self._publish_sse("copilot.updated", card.model_dump(by_alias=True))
        await self._publish_sse(
            "call.incoming",
            {
                "sessionId": session.id,
                "conversationId": session.conversation_id,
                "reservationResourceId": session.reservation_resource_id,
                "caseId": session.case_id,
                "callKind": session.call_kind,
                "cameraEnabled": session.camera_enabled,
                "operatorId": operator_id,
                "isHandoff": True,
                "reason": reason,
                "summary": summary,
                "keyframes": keyframes,
                "copilotCard": card.model_dump(by_alias=True),
                "status": session.status,
            },
        )
        return session

    async def _ensure_ai_bridge(self, session: CallSession) -> GeminiLiveBridge:
        existing = self._bridges.get(session.id)
        if existing is not None:
            return existing
        provider = get_voice_provider()
        bridge = provider.create_bridge(
            session=session,
            on_json_event=lambda payload: self._send_ws_json(session.id, payload),
            on_audio_chunk=lambda pcm24: self._send_ws_bytes(session.id, b"\x02" + pcm24, target_role="guest"),
            on_call_event=lambda k, sp, tx, pl, mu: self._record_event(
                session.id, k, sp, tx, pl, mu
            ),
            on_request_handoff=lambda reason: self.initiate_handoff(session.id, reason=reason),
        )
        self._bridges[session.id] = bridge
        await bridge.start()
        return bridge

    def _build_call_summary(self, session_id: str) -> str:
        session = self._sessions.get(session_id)
        events = self._events.get(session_id, [])
        raw_turns = [e for e in events if e.kind == "turn_final" and (e.text or "").strip()]
        tools = [e for e in events if e.kind == "tool_result"]
        kfs = self._keyframes.get(session_id, [])

        # Merge any consecutive fragments from the same speaker into clean full turns
        merged_turns: list[tuple[str, str]] = []
        for t in raw_turns:
            txt = " ".join(redact_spoken_secrets(t.text).split())
            if not txt:
                continue
            if merged_turns and merged_turns[-1][0] == t.speaker:
                prev_sp, prev_txt = merged_turns[-1]
                sep = "" if txt[0] in ",.;:!?" else " "
                merged_turns[-1] = (prev_sp, f"{prev_txt}{sep}{txt}")
            else:
                merged_turns.append((t.speaker, txt))

        call_label = {
            "ai_voice": "Arbio Voice call",
            "ai_video": "Arbio Video call",
            "human_audio": "Concierge call",
            "human_video": "Concierge video call",
        }.get(session.call_kind if session else "", "Call")

        meta_parts = [f"{len(merged_turns)} {'turn' if len(merged_turns) == 1 else 'turns'}"]
        if kfs:
            meta_parts.append(f"{len(kfs)} {'photo' if len(kfs) == 1 else 'photos'} saved")

        lines = [f"{call_label} summary ({' · '.join(meta_parts)}):"]
        for speaker, text in merged_turns[-8:]:
            label = "You" if speaker == "guest" else ("Concierge" if speaker == "human_staff" else "Arbio")
            lines.append(f"- {label}: {text}")

        # Only include meaningful, deduplicated guest-facing action outcomes (skip internal FrameGate boilerplate)
        guest_actions: list[str] = []
        for e in tools:
            clean = redact_spoken_secrets(e.text or "").strip()
            if (
                clean
                and "Baton FrameGate" not in clean
                and clean not in guest_actions
            ):
                guest_actions.append(clean)
        if guest_actions:
            lines.append("- Actions taken: " + "; ".join(guest_actions[-3:]))

        return redact_spoken_secrets("\n".join(lines))

    async def end_session(
        self,
        session_id: str,
        *,
        reason: str = "completed",
        dropped: bool = False,
    ) -> dict[str, Any]:
        session = self._sessions.get(session_id)
        if not session:
            return {"sessionId": session_id, "status": "ended", "durationSec": 0}
        if session_id in self._finalized:
            return {
                "sessionId": session_id,
                "status": session.status,
                "durationSec": session.duration_sec or 0,
            }
        self._finalized.add(session_id)

        bridge = self._bridges.pop(session_id, None)
        if bridge is not None:
            await bridge.close()
        copilot = self._copilots.pop(session_id, None)
        if copilot is not None:
            await copilot.close()

        started = self._started_mono.get(session_id, time.monotonic())
        duration_sec = max(1, int(time.monotonic() - started))
        summary = self._build_call_summary(session_id)

        session.status = "dropped" if dropped else "ended"
        session.ended_at = utc_now_iso()
        session.duration_sec = duration_sec
        session.summary = summary
        await self._persist_session(session)

        # Persist structured call summary + snapped keyframes as ChatMessage
        is_video = session.camera_enabled or session.call_kind in ("ai_video", "human_video")
        modality = "video_call_transcript" if is_video else "audio_call_transcript"
        keyframes = list(self._keyframes.get(session_id, []))
        summary_msg_id = f"msg-call-{uuid.uuid4().hex[:10]}"
        summary_msg = ChatMessage(
            id=summary_msg_id,
            conversation_id=session.conversation_id,
            reservation_resource_id=session.reservation_resource_id,
            body=summary,
            is_incoming=False,
            direction="outgoing",
            modality=modality,  # type: ignore[arg-type]
            author_kind="human_staff" if session.operator_id else "agent",
            sent_by=session.operator_id or "Arbio AI Concierge",
            language=session.language or "en",
            attachments=keyframes,
            delivery_status="delivered",
            sent_at=utc_now_iso(),
            delivered_at=utc_now_iso(),
        )

        try:
            from packages.storage.repository import get_repository

            repo = get_repository()
            if hasattr(repo, "add_message"):
                await _maybe_await(repo.add_message(summary_msg))

            # Append to linked CaseRecord.timeline
            if session.case_id:
                case = await _maybe_await(repo.get_case(session.case_id))
                if case:
                    tl = CaseTimelineItem(
                        id=f"tl-call-{uuid.uuid4().hex[:8]}",
                        at=utc_now_iso(),
                        actor=session.operator_id or "Arbio AI Concierge",
                        kind="team" if session.operator_id else "system",
                        text=f"{modality.replace('_', ' ').title()} ({duration_sec}s): {summary[:240]}",
                    )
                    case.timeline.append(tl)
                    case.updated_at = utc_now_iso()
                    if hasattr(repo, "upsert_case"):
                        await _maybe_await(repo.upsert_case(case))
                    await self._publish_sse("case.updated", case.model_dump(by_alias=True))
        except Exception:
            pass

        await self._log_ocel(
            "CallEnded",
            session,
            {
                "reason": reason,
                "dropped": dropped,
                "durationSec": duration_sec,
                "keyframeCount": len(keyframes),
                "summaryMessageId": summary_msg_id,
            },
        )

        await self._send_ws_json(
            session_id,
            {
                "type": "call_ended",
                "summaryMessageId": summary_msg_id,
                "durationSec": duration_sec,
                "status": session.status,
            },
        )
        await self._publish_sse("call.status", session.model_dump(by_alias=True))
        await self._publish_sse(
            "message.created",
            {
                "conversationId": session.conversation_id,
                "reservationResourceId": session.reservation_resource_id,
                "message": summary_msg.model_dump(by_alias=True),
            },
        )

        return {
            "sessionId": session_id,
            "status": session.status,
            "summaryMessageId": summary_msg_id,
            "durationSec": duration_sec,
            "summary": summary,
        }

    # ------------------------------------------------------------------
    # Unified WebSocket Handler (AI Voice/Video + Human Room + Handoff)
    # ------------------------------------------------------------------
    async def handle_websocket(
        self,
        websocket: WebSocket,
        session_id: str,
        role: Literal["guest", "operator"] = "guest",
    ) -> None:
        await websocket.accept()
        session = self._sessions.get(session_id)
        if session is None:
            await websocket.send_text(
                json.dumps({"type": "error", "error": f"Unknown call session: {session_id}"})
            )
            await websocket.close(code=4404)
            return

        self._sockets.setdefault(session_id, {})[role] = websocket

        # Transition connecting AI call to active_ai on first connect
        if session.status == "connecting" and session.call_kind in ("ai_voice", "ai_video"):
            session.status = "active_ai"
            session.answered_at = utc_now_iso()
            await self._persist_session(session)
            await self._publish_sse("call.status", session.model_dump(by_alias=True))

        await self._send_ws_json(
            session_id,
            {
                "type": "session_ready",
                "sessionId": session.id,
                "callKind": session.call_kind,
                "status": session.status,
                "model": session.model,
                "role": role,
                "cameraEnabled": session.camera_enabled,
            },
            target_role=role,
        )

        if session.status == "active_ai":
            await self._ensure_ai_bridge(session)

        other_role = "operator" if role == "guest" else "guest"
        ended_explicitly = False

        try:
            while True:
                ws_msg = await websocket.receive()
                msg_type = ws_msg.get("type")
                if msg_type == "websocket.disconnect":
                    break

                # Binary frames: 0x01 + PCM 16kHz 16-bit mono
                raw_bytes = ws_msg.get("bytes")
                if raw_bytes is not None:
                    if len(raw_bytes) > 1 and raw_bytes[0] == 0x01:
                        pcm_16k = raw_bytes[1:]
                        if session.status in ("active_ai", "handoff_ringing"):
                            bridge = self._bridges.get(session_id)
                            if bridge:
                                await bridge.send_audio(pcm_16k)
                        elif session.status == "active_human":
                            # Relay as 0x03 + PCM 16kHz to the other peer
                            await self._send_ws_bytes(
                                session_id,
                                b"\x03" + pcm_16k,
                                target_role=other_role,
                            )
                            # Fork to HumanCallCopilotListener
                            copilot = self._copilots.get(session_id)
                            if copilot:
                                await copilot.feed_audio(role, pcm_16k)
                    continue

                # JSON control frames
                raw_text = ws_msg.get("text")
                if raw_text is None:
                    continue

                try:
                    data = json.loads(raw_text)
                except json.JSONDecodeError:
                    await self._send_ws_json(
                        session_id,
                        {"type": "error", "error": "invalid_json"},
                        target_role=role,
                    )
                    continue

                frame_type = data.get("type")

                if frame_type == "video_frame":
                    await self._handle_video_frame(session, role, other_role, data)

                elif frame_type == "camera_toggle":
                    enabled = bool(data.get("enabled", False))
                    session.camera_enabled = enabled
                    if enabled and session.call_kind == "ai_voice":
                        session.call_kind = "ai_video"
                    await self._persist_session(session)
                    await self._send_ws_json(
                        session_id,
                        {"type": "camera_toggle", "role": role, "enabled": enabled},
                    )
                    await self._publish_sse("call.status", session.model_dump(by_alias=True))

                elif frame_type == "mute_toggle":
                    await self._send_ws_json(
                        session_id,
                        {"type": "mute_toggle", "role": role, "muted": bool(data.get("muted", False))},
                        target_role=other_role,
                    )

                elif frame_type == "rtc_signal":
                    await self._send_ws_json(
                        session_id,
                        {
                            "type": "rtc_signal",
                            "fromRole": role,
                            "signal": data.get("signal", {}),
                        },
                        target_role=other_role,
                    )

                elif frame_type == "text_input":
                    text = str(data.get("text") or "").strip()
                    if text:
                        if session.status in ("active_ai", "handoff_ringing"):
                            bridge = await self._ensure_ai_bridge(session)
                            await bridge.send_text(text)
                        elif session.status == "active_human":
                            copilot = self._copilots.get(session_id)
                            speaker = "human_staff" if role == "operator" else "guest"
                            if copilot:
                                await copilot.on_final_transcript(speaker, text)
                            else:
                                safe = redact_spoken_secrets(text)
                                await self._send_ws_json(
                                    session_id,
                                    {
                                        "type": "transcript",
                                        "speaker": speaker,
                                        "text": safe,
                                        "isFinal": True,
                                    },
                                )

                elif frame_type == "audio_stream_end":
                    if session.status in ("active_ai", "handoff_ringing"):
                        bridge = self._bridges.get(session_id)
                        if bridge:
                            await bridge.send_audio_stream_end()
                    elif session.status == "active_human":
                        copilot = self._copilots.get(session_id)
                        if copilot:
                            await copilot.send_audio_stream_end(role)

                elif frame_type == "request_handoff":
                    reason = str(data.get("reason") or "guest_requested")
                    operator_id = str(data.get("operatorId") or "Lena Hartmann")
                    await self.initiate_handoff(session_id, reason=reason, operator_id=operator_id)

                elif frame_type == "toggle_live_translate":
                    target_lang = data.get("targetLanguage")
                    copilot = self._copilots.get(session_id)
                    if copilot:
                        res = await copilot.toggle_translation(target_lang)
                        await self._send_ws_json(
                            session_id,
                            {"type": "live_translate_status", **res},
                        )

                elif frame_type == "end_call":
                    ended_explicitly = True
                    await self.end_session(session_id, reason=f"ended_by_{role}", dropped=False)
                    break

        except WebSocketDisconnect:
            pass
        finally:
            peers = self._sockets.get(session_id)
            if peers and peers.get(role) is websocket:
                peers.pop(role, None)
            if not ended_explicitly and session_id not in self._finalized:
                # Persist summary & keyframes even on unexpected WS disconnect!
                if role == "guest" or not self._sockets.get(session_id):
                    await self.end_session(session_id, reason=f"{role}_disconnected", dropped=True)

    async def _handle_video_frame(
        self,
        session: CallSession,
        role: str,
        other_role: str,
        data: dict[str, Any],
    ) -> None:
        mime_type = str(data.get("mimeType") or "image/jpeg")
        data_b64 = str(data.get("dataBase64") or "")
        is_snap = bool(data.get("isEvidenceSnap", False))

        if not data_b64:
            return

        # Strip optional data URL prefix
        if "," in data_b64 and data_b64.startswith("data:"):
            data_b64 = data_b64.split(",", 1)[1]

        try:
            jpeg_bytes = base64.b64decode(data_b64)
        except Exception:
            return

        media_url: str | None = None
        if is_snap:
            settings = get_settings()
            ext = "png" if "png" in mime_type else "jpg"
            fname = f"keyframe-{session.id}-{session.keyframe_count + 1}.{ext}"
            out_path = settings.resolved_upload_dir / fname
            out_path.write_bytes(jpeg_bytes)
            media_url = f"/api/v1/uploads/{fname}"

            session.keyframe_count += 1
            await self._persist_session(session)

            att = MessageAttachment(
                id=f"att-kf-{uuid.uuid4().hex[:8]}",
                kind="video_keyframe",
                url=media_url,
                mime_type=mime_type,
                filename=fname,
                metadata={"sessionId": session.id, "role": role, "bytes": len(jpeg_bytes)},
            )
            self._keyframes.setdefault(session.id, []).append(att)

            await self._record_event(
                session.id,
                "video_keyframe",
                "guest" if role == "guest" else "human_staff",
                f"Evidence keyframe #{session.keyframe_count} captured",
                {"attachment": att.model_dump(by_alias=True)},
                media_url=media_url,
            )
            await self._publish_sse(
                "call.keyframe",
                {
                    "sessionId": session.id,
                    "conversationId": session.conversation_id,
                    "caseId": session.case_id,
                    "keyframeCount": session.keyframe_count,
                    "attachment": att.model_dump(by_alias=True),
                },
            )

        if session.status == "active_human":
            await self._send_ws_json(
                session.id,
                {
                    "type": "peer_video_frame",
                    "mimeType": mime_type,
                    "dataBase64": data_b64,
                    "fromRole": role,
                    "isEvidenceSnap": is_snap,
                    "mediaUrl": media_url,
                },
                target_role=other_role,
            )
        elif session.status in ("active_ai", "handoff_ringing"):
            bridge = self._bridges.get(session.id)
            if bridge:
                await bridge.send_video(
                    jpeg_bytes,
                    is_evidence_snap=is_snap,
                    media_url=media_url,
                )


_call_manager_singleton: CallManager | None = None


def get_call_manager() -> CallManager:
    global _call_manager_singleton
    if _call_manager_singleton is None:
        _call_manager_singleton = CallManager()
    return _call_manager_singleton


def reset_call_manager() -> None:
    global _call_manager_singleton
    if _call_manager_singleton is not None:
        _call_manager_singleton.reset()
    _call_manager_singleton = None
