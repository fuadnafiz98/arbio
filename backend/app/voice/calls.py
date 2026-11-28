"""Call state transitions, engine handoff and room broadcasting."""

from collections import defaultdict
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from app.api import cases as native_cases
from app.api.deps import ApiError
from app.api.ui import mappers, read, schema
from app.api.ui.identity import staff_claims
from app.cases.service import ensure_case
from app.db import models as db
from app.db.session import Row
from app.identity.claims import Claims
from app.messages.store import conversation_for, send_outbound
from app.services import Services
from app.voice import models, store

AI_KINDS = {"ai_voice", "ai_video"}


class Calls:
    def __init__(self, services: Services):
        self.services = services
        self.peers: dict[str, dict[str, WebSocket]] = defaultdict(dict)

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
            return await store.load(tx, sid)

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
                if ai and services.settings.gemini_live_model
                else "ws_relay",
                model=services.settings.gemini_live_model if ai else None,
            )
            await tx.insert(db.call_sessions, {"id": session.id, **store.values(session)})
            if not ai:
                await store.append(tx, session, "ringing")
        await self.notify(session, incoming=not ai and initiated_by == "guest")
        return session

    async def notify(self, session: schema.CallSession, *, incoming: bool = False) -> None:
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
            },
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
        await self.notify(session, incoming=session.status == "handoff_ringing")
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

    async def handoff(self, sid: str, name: str | None = None) -> schema.CallSession:
        session = await self.get(sid)
        if session.status in ("connecting", "active_ai", "ringing"):
            operator = await self.operator(name)
            await self.take_over(session, operator)
            return await self.update(
                sid,
                allowed={"connecting", "active_ai", "ringing"},
                kind="handoff",
                status="handoff_ringing",
                operator_id=operator.name,
            )
        return session

    async def accept(self, sid: str, name: str) -> schema.CallSession:
        session = await self.get(sid)
        if session.status in ("ringing", "handoff_ringing", "connecting", "active_ai"):
            operator = await self.operator(name)
            await self.take_over(session, operator)
            session = await self.update(
                sid,
                allowed={"ringing", "handoff_ringing", "connecting", "active_ai"},
                kind="answered",
                status="active_human",
                operator_id=operator.name,
                answered_at=schema.utc_now_iso(),
            )
            await self.broadcast(sid, {"type": "interrupt"})
            await self.broadcast(sid, {"type": "handoff_active", "operatorName": operator.name})
        return session

    async def decline(self, sid: str, fallback: bool) -> schema.CallSession:
        session = await self.get(sid)
        operator = await self.operator()
        if session.status in ("ringing", "handoff_ringing") and fallback and session.case_id:
            async with self.services.db.tx() as tx:
                case = await tx.get(db.cases, int(session.case_id))
            if case and case["mode"] == "person" and case["behind_person"] == operator.sub:
                await native_cases.release(case["id"], self.services, operator)
        return await self.update(
            sid,
            allowed={"ringing", "handoff_ringing"},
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
        await self.notify(session)
        await self.broadcast(
            sid, {"type": "call_ended", "summaryMessageId": summary_id, "durationSec": duration}
        )
