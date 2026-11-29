"""Call state transitions, engine handoff and room broadcasting."""

import asyncio
import logging
from collections import defaultdict
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from secrets import compare_digest, token_urlsafe
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from app.agent.handover import GUEST_SUPPORT_TEAM
from app.api import cases as native_cases
from app.api.deps import ApiError
from app.api.ui import mappers, read, schema
from app.api.ui.identity import staff_claims
from app.cases.service import ensure_case
from app.db import models as db
from app.db.session import Row, Tx
from app.identity.claims import Claims
from app.messages.store import conversation_for, send_outbound
from app.ports.permission import OnShift, PermissionUnavailable
from app.services import Services
from app.tickets.service import add_update, by_goal_key
from app.voice import models, store

AI_KINDS = {"ai_voice", "ai_video"}
HANDOFF_SECONDS = 45
log = logging.getLogger(__name__)


class Calls:
    def __init__(self, services: Services):
        self.services = services
        self.peers: dict[str, dict[str, WebSocket]] = defaultdict(dict)
        self.room_sessions: dict[str, schema.CallSession] = {}
        self.prompt_audio: dict[str, bytes] = {}
        self.warming_prompts: dict[str, asyncio.Task[None]] = {}
        self.handoff_timers: dict[str, asyncio.TimerHandle] = {}
        self.operator_tokens: dict[str, str] = {}

    def operator_token(self, sid: str) -> str:
        return self.operator_tokens.setdefault(sid, token_urlsafe(32))

    def valid_operator_token(self, sid: str, token: str | None) -> bool:
        expected = self.operator_tokens.get(sid)
        return bool(expected and token and token.isascii() and compare_digest(expected, token))

    def close(self) -> None:
        for timer in self.handoff_timers.values():
            timer.cancel()
        self.handoff_timers.clear()
        for task in self.warming_prompts.values():
            task.cancel()

    def warm_prompt(self, text: str) -> None:
        if text not in self.prompt_audio and text not in self.warming_prompts:
            self.warming_prompts[text] = asyncio.create_task(self.cache_prompt(text))

    async def cache_prompt(self, text: str) -> None:
        try:
            pcm = bytearray()
            async with aclosing(models.stream_speech(self.services, text)) as speech:
                async for chunk in speech:
                    pcm.extend(chunk)
                    if len(pcm) > 512 * 1024:
                        return
            if pcm:
                self.prompt_audio[text] = bytes(pcm)
        finally:
            self.warming_prompts.pop(text, None)

    def publish(self, kind: str, session_id: str, payload: dict) -> None:
        self.services.bus.publish(kind, session_id, kind, self.services.now(), payload=payload)

    async def broadcast(self, sid: str, payload: dict | bytes, *, role: str | None = None) -> None:
        for target, socket in list(self.peers.get(sid, {}).items()):
            if role is None or target == role:
                try:
                    if isinstance(payload, bytes):
                        await socket.send_bytes(payload)
                    else:
                        await socket.send_json(payload)
                except (RuntimeError, WebSocketDisconnect, OSError):
                    continue

    async def get(self, sid: str) -> schema.CallSession:
        async with self.services.db.tx() as tx:
            session = await store.load(tx, sid)
        if self.handoff_expired(session):
            return await self.resolve_handoff(sid, "unanswered")
        return session

    async def create(
        self,
        stay: Row,
        claims: Claims,
        *,
        call_kind: schema.CallKind,
        initiated_by: str,
        camera_enabled: bool,
        case_id: str | None,
        language: str | None,
    ) -> schema.CallSession:
        services = self.services
        async with services.db.tx() as tx:
            case = None
            if case_id:
                if not case_id.isascii() or not case_id.isdecimal() or len(case_id) >= 19:
                    raise ApiError(404, "not_found", "Case unavailable")
                case = await tx.get(db.cases, int(case_id))
                if (
                    not case
                    or case["reservation_id"] != stay["resource_id"]
                    or case["status"] != "open"
                ):
                    raise ApiError(404, "not_found", "Case unavailable")
            if case is None:
                case, _ = await ensure_case(tx, services, reservation_id=stay["resource_id"])
            conv = await conversation_for(tx, reservation_id=stay["resource_id"])
            ai = call_kind in AI_KINDS
            session = schema.CallSession(
                id=f"call-{uuid4().hex}",
                conversation_id=mappers.external_id(conv),
                reservation_resource_id=stay["resource_id"],
                case_id=str(case["id"]),
                call_kind=call_kind,
                initiated_by=initiated_by,
                camera_enabled=camera_enabled,
                language=language or stay["language"] or "en",
                status="connecting" if ai else "ringing",
                operator_id=claims.name if claims.role == "admin" else None,
                provider="gemini_live"
                if ai and services.settings.gemini_live_transcribe_model
                else "ws_relay",
                model=services.settings.gemini_live_transcribe_model if ai else None,
            )
            await tx.insert(db.call_sessions, {"id": session.id, **store.values(session)})
            if not ai:
                await store.append(tx, session, "ringing")
        await self.notify(session, incoming=not ai and initiated_by == "guest")
        return session

    async def notify(
        self, session: schema.CallSession, *, incoming: bool = False, role: str | None = None
    ) -> None:
        if session.id in self.peers:
            self.room_sessions[session.id] = session
        payload = read.public_payload(self.services, session)
        if session.status in ("ringing", "handoff_ringing", "active_human"):
            async with self.services.db.tx() as tx:
                case = await tx.get(db.cases, int(session.case_id))
                conv = await read.conversation_row(tx, session.conversation_id)
                card = await read.card(tx, self.services, conv, case)
            payload["copilotCard"] = read.public_payload(self.services, card)
        self.publish("call.incoming" if incoming else "call.status", session.id, payload)
        await self.broadcast(
            session.id,
            {
                "type": "call_state",
                "status": session.status,
                "operatorName": session.operator_id,
                "handoffStatus": session.handoff_status,
            },
            role=role,
        )

    async def update(
        self,
        sid: str,
        *,
        allowed: set[str],
        kind: str | None = None,
        **changes,
    ) -> schema.CallSession:
        async with self.services.db.tx() as tx:
            session = await store.load(tx, sid, lock=True)
            if session.status not in allowed:
                return session
            session = session.model_copy(update=changes)
            await tx.set(db.call_sessions, sid, **store.values(session))
            if kind:
                await store.append(tx, session, kind, payload={"status": session.status})
        await self.notify(session)
        return session

    async def operator(self, name: str | None = None) -> Claims:
        async with self.services.db.tx() as tx:
            return await staff_claims(tx, self.services, name)

    async def take_over(self, session: schema.CallSession, operator: Claims) -> None:
        if session.case_id:
            async with self.services.db.tx() as tx:
                case = await tx.get(db.cases, int(session.case_id))
            if case and (case["mode"] != "person" or case["behind_person"] != operator.sub):
                await native_cases.takeover(
                    case["id"],
                    self.services,
                    operator,
                    native_cases.TakeoverBody(force=True),
                )

    async def duty_operator(self) -> OnShift | None:
        try:
            async with asyncio.timeout(3):
                people, _ = await self.services.permission.on_shift(GUEST_SUPPORT_TEAM)
        except (PermissionUnavailable, TimeoutError) as exc:
            log.warning("Call duty roster unavailable (%s)", type(exc).__name__)
            return None
        async with self.services.db.tx() as tx:
            for person in people:
                row = await tx.get(db.people, person.sub)
                if row and row["type"] == "Employee" and row["team"] == GUEST_SUPPORT_TEAM:
                    return person.model_copy(update={"name": row["name"]})
        return None

    @staticmethod
    def handoff_expired(session: schema.CallSession) -> bool:
        return bool(
            session.status == "handoff_ringing"
            and session.handoff_deadline_at
            and datetime.fromisoformat(session.handoff_deadline_at) <= datetime.now(UTC)
        )

    async def record_handoff(
        self, tx: Tx, session: schema.CallSession, state: str, *, actor: str = "system"
    ) -> None:
        if session.handoff_ticket_id is not None:
            await add_update(
                tx,
                session.handoff_ticket_id,
                by=actor,
                kind="call_handoff",
                body={"session_id": session.id, "state": state, "operator": session.operator_id},
                at=self.services.now(),
            )

    async def handoff(
        self, sid: str, name: str | None = None, *, emergency: bool = False
    ) -> schema.CallSession:
        services = self.services
        session = await self.get(sid)
        allowed = {"connecting", "active_ai", "ringing"}
        if session.status not in allowed or session.handoff_ticket_id is not None:
            return session
        async with services.db.tx() as tx:
            case = await tx.get(db.cases, int(session.case_id)) if session.case_id else None
            emergency = emergency or bool(case and "danger" in (case["flags"] or []))
        if name and not emergency:
            explicit = await self.operator(name)
            operator = OnShift(sub=explicit.sub, name=explicit.name or explicit.sub)
        else:
            operator = await self.duty_operator()
        async with services.db.tx() as tx:
            session = await store.load(tx, sid, lock=True)
            if session.status not in allowed or session.handoff_ticket_id is not None:
                return session
            ticket = (
                await by_goal_key(tx, f"handover:case:{session.case_id}") if emergency else None
            )
            session = session.model_copy(
                update={
                    "status": "handoff_ringing" if operator else "active_ai",
                    "operator_id": operator.name if operator else None,
                    "handoff_operator_sub": operator.sub if operator else None,
                    "handoff_status": "ringing" if operator else "unavailable",
                    "handoff_ticket_id": ticket["id"] if ticket else None,
                    "handoff_shift_ends_at": operator.until if operator else None,
                    "handoff_deadline_at": (
                        (datetime.now(UTC) + timedelta(seconds=HANDOFF_SECONDS)).isoformat()
                        if operator
                        else None
                    ),
                    "handoff_acknowledged_at": None,
                    "answered_at": None,
                }
            )
            await tx.set(db.call_sessions, sid, **store.values(session))
            await self.record_handoff(tx, session, "ringing" if operator else "unavailable")
            await store.append(tx, session, "handoff", payload={"status": session.handoff_status})
        if operator:
            self.handoff_timers[sid] = asyncio.get_running_loop().call_later(
                HANDOFF_SECONDS, self.handoff_timeout, sid
            )
        await self.notify(session, incoming=bool(operator))
        if not operator:
            await self.notify_handoff_unavailable(session)
        return session

    def clear_handoff_timer(self, sid: str) -> None:
        if timer := self.handoff_timers.pop(sid, None):
            timer.cancel()

    def handoff_timeout(self, sid: str) -> None:
        self.handoff_timers.pop(sid, None)
        asyncio.create_task(self.expire_handoff(sid))

    async def expire_handoff(self, sid: str) -> None:
        try:
            await self.resolve_handoff(sid, "unanswered")
        except Exception:
            log.exception("Could not resolve timed-out call handoff %s", sid)

    async def notify_handoff_unavailable(self, session: schema.CallSession) -> None:
        german = session.language.lower().startswith("de")
        text = (
            "Momentan ist niemand mit dem Anruf verbunden."
            if german
            else "No staff member is connected to the call."
        )
        if session.handoff_ticket_id is not None:
            text += (
                " Ihre dringende Meldung bleibt beim Support. Bei Gefahr rufen Sie sofort 112."
                if german
                else " Your urgent report remains with support. If anyone is in danger, call 112 now."
            )
        await self.broadcast(
            session.id,
            {
                "type": "handoff_unavailable",
                "message": text,
                "handoffStatus": session.handoff_status,
            },
            role="guest",
        )

    async def resolve_handoff(self, sid: str, state: str) -> schema.CallSession:
        async with self.services.db.tx() as tx:
            session = await store.load(tx, sid, lock=True)
            if session.status != "handoff_ringing":
                return session
            await self.record_handoff(tx, session, state)
            session = session.model_copy(update={"status": "active_ai", "handoff_status": state})
            await tx.set(db.call_sessions, sid, **store.values(session))
            await store.append(tx, session, "handoff", payload={"status": state})
        self.clear_handoff_timer(sid)
        self.operator_tokens.pop(sid, None)
        await self.notify(session)
        await self.notify_handoff_unavailable(session)
        return session

    async def accept(self, sid: str, name: str | None) -> schema.CallSession:
        await self.get(sid)
        async with self.services.db.tx() as tx:
            session = await store.load(tx, sid, lock=True)
            if session.status not in ("ringing", "handoff_ringing") or self.handoff_expired(
                session
            ):
                raise ApiError(409, "call_not_ringing", "The call is no longer ringing")
            if name and session.operator_id and session.operator_id != name:
                raise ApiError(
                    403, "wrong_operator", "This handoff is assigned to another colleague"
                )
            operator = await staff_claims(
                tx, self.services, name or session.operator_id, sub=session.handoff_operator_sub
            )
            if session.handoff_acknowledged_at:
                return session
            session = session.model_copy(
                update={
                    "operator_id": operator.name,
                    "handoff_operator_sub": operator.sub,
                    "handoff_status": "acknowledged",
                    "handoff_acknowledged_at": schema.utc_now_iso(),
                }
            )
            await tx.set(db.call_sessions, sid, **store.values(session))
            await self.record_handoff(tx, session, "acknowledged", actor=operator.sub)
            await store.append(tx, session, "handoff", payload={"status": "acknowledged"})
        await self.notify(session)
        return session

    async def operator_joined(self, sid: str) -> schema.CallSession:
        async with self.services.db.tx() as tx:
            session = await store.load(tx, sid, lock=True)
            if session.status == "active_human":
                return session
            if session.status not in ("ringing", "handoff_ringing") or self.handoff_expired(
                session
            ):
                raise ApiError(409, "call_not_ringing", "The call is no longer ringing")
            if not session.handoff_acknowledged_at and session.initiated_by != "operator":
                raise ApiError(403, "call_not_acknowledged", "Accept the call to connect")
            operator = await staff_claims(
                tx, self.services, session.operator_id, sub=session.handoff_operator_sub
            )
            await self.take_over(session, operator)
            session = session.model_copy(
                update={
                    "status": "active_human",
                    "handoff_status": "connected",
                    "answered_at": schema.utc_now_iso(),
                }
            )
            await tx.set(db.call_sessions, sid, **store.values(session))
            await self.record_handoff(tx, session, "connected", actor=operator.sub)
            await store.append(tx, session, "answered", payload={"operator": operator.name})
        self.clear_handoff_timer(sid)
        if session.handoff_ticket_id is None:
            await self.broadcast(sid, {"type": "interrupt"}, role="guest")
        await self.notify(session, role="guest")
        await self.broadcast(
            sid, {"type": "handoff_active", "operatorName": operator.name}, role="guest"
        )
        return session

    async def decline(self, sid: str, fallback: bool) -> schema.CallSession:
        session = await self.get(sid)
        if session.status == "handoff_ringing":
            return await self.resolve_handoff(sid, "declined")
        if session.status == "ringing":
            self.operator_tokens.pop(sid, None)
        return await self.update(
            sid,
            allowed={"ringing"},
            status="active_ai" if fallback else "declined",
            ended_at=None if fallback else schema.utc_now_iso(),
        )

    async def transcript(self, sid: str, speaker: str, text: str) -> None:
        safe, _ = self.services.redactor.scrub(text)
        session = await self.get(sid)
        translation = None
        if session.translate_target_language and speaker != "ai":
            translation = await models.translate(
                self.services, safe, session.translate_target_language
            )
        async with self.services.db.tx() as tx:
            session = await store.load(tx, sid, lock=True)
            if session.status in store.TERMINAL:
                return
            event = await store.append(
                tx,
                session,
                "turn_final",
                speaker=speaker,
                text=safe,
                payload={"translatedText": translation} if translation else {},
            )
        payload = read.public_payload(
            self.services,
            {
                "sessionId": sid,
                "speaker": speaker,
                "text": safe,
                "isFinal": True,
                "translatedText": translation,
                "at": event.created_at,
            },
        )
        self.publish("call.transcript", sid, payload)
        await self.broadcast(sid, {"type": "transcript", **payload})

    async def end(self, sid: str) -> None:
        services = self.services
        summary_id = None
        async with services.db.tx() as tx:
            session = await store.load(tx, sid, lock=True)
            if session.status in store.TERMINAL:
                return
            if session.status == "handoff_ringing":
                await self.record_handoff(tx, session, "unanswered")
                session = session.model_copy(update={"handoff_status": "unanswered"})
            events = await tx.all(
                tx.select(
                    db.call_events,
                    db.call_events.c.session_id == sid,
                    db.call_events.c.body["kind"].astext == "turn_final",
                )
                .order_by(db.call_events.c.seq.desc())
                .limit(6)
            )
            lines = [f"{e['body']['speaker']}: {e['body']['text']}" for e in reversed(events)]
            summary = "Call ended." + ("\n" + "\n".join(lines) if lines else "")
            duration = max(
                0,
                int(
                    (datetime.now(UTC) - datetime.fromisoformat(session.started_at)).total_seconds()
                ),
            )
            session = session.model_copy(
                update={
                    "status": "ended",
                    "ended_at": schema.utc_now_iso(),
                    "summary": summary,
                    "duration_sec": duration,
                }
            )
            conv = await read.conversation_row(tx, session.conversation_id)
            msg = await send_outbound(
                tx,
                services,
                conversation=conv,
                case_id=int(session.case_id),
                text=summary,
                sender_type="system",
                sender_name="Arbio Operations",
                source="voice",
                at=services.now(),
                category="call_summary",
                modality="call_summary",
                idem_key=f"summary:{sid}",
            )
            summary_id = mappers.external_id(msg)
            await tx.set(db.call_sessions, sid, **store.values(session))
        self.clear_handoff_timer(sid)
        self.operator_tokens.pop(sid, None)
        await self.notify(session)
        await self.broadcast(
            sid, {"type": "call_ended", "summaryMessageId": summary_id, "durationSec": duration}
        )
