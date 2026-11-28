"""The voice socket (plan sections 22 and 24.14).

A finished sentence becomes a ``voice_turn`` event in the caller's case session; the
harness runs on tier 1 with a small budget, and the checked reply is sent as text and,
with Gradium, as speech. A credential is never spoken: the reply says it went to the
written channel. ``?mode=assist&case_id=`` transcribes a call a person handles and only
feeds the assist panel.
"""

import asyncio
import contextlib
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.db.models import cases, messages
from app.events.envelope import EventIn
from app.events.queue import enqueue
from app.events.worker import drain
from app.identity.claims import Claims
from app.ingest.redact import HANDLE_RE
from app.integrations.gradium import Gradium, GradiumUnavailable

router = APIRouter(tags=["voice"])
log = logging.getLogger(__name__)


def _speakable(text: str) -> str:
    """Handles are never read aloud."""
    if HANDLE_RE.search(text):
        text = HANDLE_RE.sub("(sent to your Arbio page)", text)
    return text


async def _claims(ws: WebSocket) -> Claims | None:
    raw = ws.headers.get("X-Dev-Actor") or ws.query_params.get("dev_actor")
    if not raw:
        return None
    try:
        return Claims.model_validate(json.loads(raw))
    except (ValueError, ValidationError):
        return None


@router.websocket("/voice/ws")
async def voice(ws: WebSocket) -> None:
    services = ws.app.state.services
    claims = await _claims(ws)
    await ws.accept()
    if claims is None:
        await ws.send_json({"type": "error", "code": "no_identity"})
        await ws.close(code=4401)
        return
    mode = ws.query_params.get("mode", "call")
    caller = ws.query_params.get("caller")
    reservation_id = (claims.reservation_ids or [None])[0] if claims.role == "guest" else None
    if claims.role not in ("guest", "service", "admin"):
        await ws.send_json(
            {
                "type": "handoff",
                "to": "property_management",
                "reason": "Calls from vendors and owners go to Property Management",
            }
        )
        await ws.close()
        return
    case_id: int | None = (
        int(ws.query_params["case_id"])
        if mode == "assist" and ws.query_params.get("case_id")
        else None
    )
    gradium = Gradium(services.settings)
    language = "en"
    transcriber = None
    reader: asyncio.Task | None = None
    turn = 0

    async def handle_sentence(text: str) -> None:
        nonlocal turn, case_id
        turn += 1
        await ws.send_json({"type": "transcript", "text": text, "final": True})
        refs: dict[str, Any] = {"channel": "voice"}
        if reservation_id:
            refs["reservationResourceId"] = reservation_id
        if case_id:
            refs["case_id"] = case_id
        if caller:
            refs["caller"] = caller
        async with services.db.tx() as tx:
            await enqueue(
                tx,
                services,
                EventIn(
                    kind="voice_turn",
                    source="voice",
                    by="guest",
                    refs=refs,
                    text=text,
                    dedupe_key=f"voice:{id(ws)}:{turn}",
                ),
            )
        if mode != "assist":
            await ws.send_json(
                {"type": "reply_text", "text": "One moment, I am checking.", "holding": True}
            )
        await drain(services)
        async with services.db.tx() as tx:
            if case_id is None and reservation_id:
                row = await tx.first(
                    tx.select(
                        cases, cases.c.reservation_id == reservation_id, cases.c.status == "open"
                    )
                )
                case_id = row["id"] if row else None
                if case_id:
                    await ws.send_json({"type": "case", "case_id": case_id, "sender_type": "guest"})
            reply = None
            if case_id and mode != "assist":
                reply = await tx.first(
                    tx.select(
                        messages, messages.c.case_id == case_id, messages.c.direction == "out"
                    ).order_by(messages.c.id.desc())
                )
            case = await tx.get(cases, case_id) if case_id else None
        if mode == "assist":
            await ws.send_json({"type": "tip", "case_id": case_id})
            return
        if case and case["mode"] == "person":
            await ws.send_json(
                {
                    "type": "handoff",
                    "to": "night_phone"
                    if services.now().hour >= 23 or services.now().hour < 7
                    else "guest_team",
                    "reason": "A colleague is taking over",
                }
            )
            return
        if reply is None:
            return
        spoken = _speakable(reply["text"])
        await ws.send_json({"type": "reply_text", "text": spoken})
        if gradium.enabled:
            try:
                async for frame in gradium.synthesize(spoken, language=language):
                    await ws.send_bytes(frame)
            except (GradiumUnavailable, OSError) as exc:
                log.warning("Gradium TTS failed: %s", type(exc).__name__)

    async def read_transcripts() -> None:
        assert transcriber is not None
        async for seg in transcriber.results():
            if seg.get("final") and seg.get("text", "").strip():
                await handle_sentence(seg["text"].strip())
            elif seg.get("text"):
                await ws.send_json({"type": "transcript", "text": seg["text"], "final": False})

    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                if transcriber is None:
                    continue
                await ws.send_json({"type": "interrupt"})  # the caller speaks: stop playback
                await transcriber.send(msg["bytes"])
                continue
            body = json.loads(msg.get("text") or "{}")
            kind = body.get("type")
            if kind == "start":
                language = body.get("language", "en")
                if gradium.enabled:
                    try:
                        transcriber = await gradium.transcriber(language)
                        reader = asyncio.create_task(read_transcripts())
                    except (GradiumUnavailable, OSError) as exc:
                        log.warning("Gradium STT unavailable: %s", type(exc).__name__)
                await ws.send_json(
                    {
                        "type": "ready",
                        "audio": transcriber is not None,
                        "text_mode": transcriber is None,
                    }
                )
            elif kind == "text":
                # Text mode: a finished sentence typed or recognised in the browser.
                await handle_sentence(str(body.get("text", "")).strip())
            elif kind == "stop":
                break
    except WebSocketDisconnect:
        pass
    finally:
        if reader:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader
        if transcriber:
            with contextlib.suppress(Exception):
                await transcriber.close()
