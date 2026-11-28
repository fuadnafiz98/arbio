"""Browser WebSocket protocol for live guest and staff calls."""

import asyncio
import base64
import binascii
import json
import logging
from contextlib import AsyncExitStack, suppress

from fastapi import WebSocket, WebSocketDisconnect

from app.api.guest import GuestMessageIn
from app.api.ui import read
from app.api.ui.conversations import stay_for, submit
from app.api.ui.identity import guest_claims
from app.api.uploads import store_upload
from app.db import models as db
from app.events.envelope import Attachment
from app.ingest.redact import HANDLE_RE
from app.voice import store
from app.voice.calls import Calls
from app.voice.live_bridge import LiveBridge
from app.voice.models import speakable, synthesize

log = logging.getLogger(__name__)
MAX_VIDEO_BYTES = 512 * 1024


class Connection:
    def __init__(self, calls: Calls, socket: WebSocket, sid: str, role: str):
        self.calls = calls
        self.services = calls.services
        self.socket = socket
        self.sid = sid
        self.role = role
        self.bridge: LiveBridge | None = None
        self.reader: asyncio.Task | None = None
        self.bridge_attempted = False
        self.turn_lock = asyncio.Lock()
        self.evidence: Attachment | None = None

    async def run(self) -> None:
        calls, sid, role = self.calls, self.sid, self.role
        session = await calls.get(sid)
        if session.status in store.TERMINAL or (role == "operator" and not session.operator_id):
            await self.socket.close(code=4403)
            return
        await self.socket.accept()
        try:
            async with AsyncExitStack() as resources:
                session = await calls.update(
                    sid,
                    allowed={"connecting"},
                    kind="answered",
                    status="active_ai",
                )
                await self.socket.send_json(
                    {
                        "type": "session_ready",
                        **read.public_payload(self.services, session),
                    }
                )
                previous = calls.peers[sid].get(role)
                calls.peers[sid][role] = self.socket
                if previous:
                    with suppress(RuntimeError, WebSocketDisconnect, OSError):
                        await previous.close(code=1012)
                if session.status == "active_ai":
                    stay = await stay_for(self.services, session.reservation_resource_id)
                    first_name = (stay["guest_first_name"] or "").strip()
                    if session.language.lower().startswith("de"):
                        salutation = f"Hallo {first_name}" if first_name else "Hallo"
                        greeting = (
                            f"{salutation}, hier spricht der Arbio AI Concierge. "
                            "Wir speichern ein Transkript zur Dokumentation. Wie kann ich Ihnen helfen?"
                        )
                    else:
                        salutation = f"Hello {first_name}" if first_name else "Hello"
                        greeting = (
                            f"{salutation}, I'm the Arbio AI Concierge. "
                            "We save a transcript for documentation. How can I help?"
                        )
                    await self.say(greeting)
                await self.socket.send_json({"type": "interaction_status", "status": "IDLE"})
                try:
                    await self.receive(resources)
                finally:
                    if self.reader:
                        self.reader.cancel()
                        with suppress(asyncio.CancelledError):
                            await self.reader
        except WebSocketDisconnect:
            pass
        finally:
            peers = calls.peers.get(sid)
            if peers and peers.get(role) is self.socket:
                del peers[role]
                if not peers:
                    calls.peers.pop(sid, None)

    async def receive(self, resources: AsyncExitStack) -> None:
        while True:
            frame = await self.socket.receive()
            if frame["type"] == "websocket.disconnect":
                return
            binary = frame.get("bytes")
            if binary:
                if binary[0] == 1 and 1 < len(binary) <= 65537 and len(binary) % 2 == 1:
                    await self.audio(binary[1:], resources)
                continue
            raw = frame.get("text") or ""
            if len(raw) > MAX_VIDEO_BYTES * 2:
                continue
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            if isinstance(data, dict) and await self.control(data):
                return

    async def audio(self, pcm: bytes, resources: AsyncExitStack) -> None:
        session = await self.calls.get(self.sid)
        if session.status == "active_human":
            await self.calls.broadcast(
                self.sid,
                b"\x03" + pcm,
                role="operator" if self.role == "guest" else "guest",
            )
        if not self.bridge_attempted:
            self.bridge_attempted = True
            if self.services.settings.gemini_live_model and self.services.settings.gemini_api_key:
                try:
                    self.bridge = await resources.enter_async_context(LiveBridge(self.services))
                    self.reader = asyncio.create_task(self.read_transcripts())
                except Exception as exc:
                    log.warning("Gemini Live connection failed (%s)", type(exc).__name__)
                    await self.socket.send_json(
                        {
                            "type": "tool_activity",
                            "tool": "transcription",
                            "status": "error",
                            "summary": "Live transcription is unavailable. You can type in the call.",
                        }
                    )
        if self.bridge:
            try:
                await self.bridge.send(pcm)
            except Exception as exc:
                log.warning("Gemini Live audio input failed (%s)", type(exc).__name__)
                self.bridge = None

    async def read_transcripts(self) -> None:
        try:
            await self.bridge.receive(self.turn)
        except Exception as exc:
            log.warning("Gemini Live transcription ended (%s)", type(exc).__name__)
            self.bridge = None

    async def control(self, data: dict) -> bool:
        kind = data.get("type")
        if kind == "audio_stream_end" and self.bridge:
            try:
                await self.bridge.end_audio()
            except Exception as exc:
                log.warning("Gemini Live end-of-audio failed (%s)", type(exc).__name__)
                self.bridge = None
        elif kind == "text_input" and isinstance(data.get("text"), str):
            await self.turn(data["text"])
        elif kind == "request_handoff":
            await self.calls.handoff(self.sid)
        elif kind == "camera_toggle" and isinstance(data.get("enabled"), bool):
            await self.calls.update(
                self.sid,
                allowed={"active_ai", "active_human", "ringing", "handoff_ringing"},
                camera_enabled=data["enabled"],
            )
        elif kind == "video_frame":
            await self.video(data)
        elif kind == "toggle_live_translate":
            target = data.get("targetLanguage")
            if target in ("en", "de", None):
                await self.calls.update(
                    self.sid,
                    allowed={"active_ai", "active_human"},
                    translate_target_language=target,
                )
        elif kind == "end_call":
            await self.calls.end(self.sid)
            return True
        return False

    async def status(self, value: str) -> None:
        await self.calls.broadcast(self.sid, {"type": "interaction_status", "status": value})

    async def say(self, text: str) -> None:
        safe = speakable(self.services, text)
        await self.calls.transcript(self.sid, "ai", safe)
        pcm = await synthesize(self.services, safe)
        if pcm and (await self.calls.get(self.sid)).status == "active_ai":
            for start in range(0, len(pcm), 9600):
                await self.calls.broadcast(
                    self.sid, b"\x02" + pcm[start : start + 9600], role="guest"
                )

    async def turn(self, text: str) -> None:
        text = text.strip()[:4000]
        if not text:
            return
        async with self.turn_lock:
            session = await self.calls.get(self.sid)
            if session.status in store.TERMINAL:
                return
            speaker = "guest" if self.role == "guest" else "human_staff"
            await self.calls.transcript(self.sid, speaker, text)
            if speaker != "guest":
                return
            await self.status("IN_PROGRESS")
            try:
                stay = await stay_for(self.services, session.reservation_resource_id)
                evidence, self.evidence = self.evidence, None
                result = await submit(
                    self.services,
                    stay,
                    GuestMessageIn(text=text, attachments=[evidence] if evidence else []),
                    modality="video_call_transcript"
                    if session.camera_enabled
                    else "audio_call_transcript",
                )
                if (await self.calls.get(self.sid)).status != "active_ai":
                    return
                if result.ai_reply:
                    if HANDLE_RE.search(result.ai_reply.body):
                        await self.calls.broadcast(
                            self.sid,
                            {
                                "type": "chat_dispatched",
                                "messageId": result.ai_reply.id,
                                "note": "Check your written conversation for secure access instructions.",
                            },
                            role="guest",
                        )
                    await self.say(result.ai_reply.body)
                if result.escalated_to_human:
                    await self.calls.handoff(self.sid)
            finally:
                await self.status("IDLE")

    async def video(self, data: dict) -> None:
        session = await self.calls.get(self.sid)
        encoded = data.get("dataBase64")
        if not session.camera_enabled or not isinstance(encoded, str) or len(encoded) > 710000:
            return
        try:
            jpeg = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return
        if not jpeg.startswith(b"\xff\xd8\xff") or len(jpeg) > MAX_VIDEO_BYTES:
            return
        await self.calls.broadcast(
            self.sid,
            {
                "type": "peer_video_frame",
                "dataBase64": encoded,
                "mimeType": "image/jpeg",
            },
            role="operator" if self.role == "guest" else "guest",
        )
        if not data.get("isEvidenceSnap") or self.role != "guest":
            return
        stay = await stay_for(self.services, session.reservation_resource_id)
        upload = await store_upload(self.services, guest_claims(stay), jpeg, "image/jpeg", ".jpg")
        self.evidence = Attachment(**upload, description="Call video evidence")
        url = upload["url"].replace("/api/v1/uploads/", "/api/v1/ui/media/", 1)
        async with self.services.db.tx() as tx:
            session = await store.load(tx, self.sid, lock=True)
            if session.status in store.TERMINAL:
                return
            event = await store.append(
                tx, session, "video_keyframe", speaker="guest", media_url=url
            )
            session = session.model_copy(update={"keyframe_count": session.keyframe_count + 1})
            await tx.set(db.call_sessions, self.sid, **store.values(session))
        self.calls.publish(
            "call.keyframe", self.sid, {"sessionId": self.sid, "url": url, "at": event.created_at}
        )
        await self.status("IDLE")
