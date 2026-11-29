"""Browser WebSocket protocol for live guest and staff calls."""

import asyncio
import base64
import binascii
import json
import logging
import sys
from array import array
from contextlib import suppress
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect

from app.api.deps import ApiError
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
from app.voice.live_bridge import LIVE_FINISH_TIMEOUT, transcribe_live
from app.voice.models import (
    INPUT_SAMPLE_RATE,
    OUTPUT_SAMPLE_RATE,
    is_spoken_text,
    speakable,
    synthesize,
    transcribe_call,
)

log = logging.getLogger(__name__)
MAX_VIDEO_BYTES = 512 * 1024
INPUT_BYTES_PER_SECOND = INPUT_SAMPLE_RATE * 2
VOICE_RMS_THRESHOLD = 0.006
MIN_VOICE_BYTES = int(INPUT_BYTES_PER_SECOND * 0.15)
PRE_ROLL_BYTES = INPUT_BYTES_PER_SECOND // 5
SPEECH_PAUSE = 1.15
MAX_TURN_BYTES = INPUT_BYTES_PER_SECOND * 30
MAX_PENDING_TURNS = 3
PLAYBACK_ECHO_TAIL = 0.25


def has_voice_energy(pcm: bytes) -> bool:
    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return sum(sample * sample for sample in samples) >= (
        len(samples) * (32768 * VOICE_RMS_THRESHOLD) ** 2
    )


@dataclass
class SpeechTurn:
    frames: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)
    pcm: bytearray = field(default_factory=bytearray)
    voiced_bytes: int = 0
    live: asyncio.Task[str] | None = None

    def append(self, pcm: bytes) -> None:
        self.pcm.extend(pcm)
        if self.live is None or not self.live.done():
            self.frames.put_nowait(pcm)


class Connection:
    def __init__(self, calls: Calls, socket: WebSocket, sid: str, role: str):
        self.calls = calls
        self.services = calls.services
        self.socket = socket
        self.sid = sid
        self.role = role
        self.speech: SpeechTurn | None = None
        self.speech_timeout: asyncio.TimerHandle | None = None
        self.pre_roll = b""
        self.speech_revision = 0
        self.pending_turns: set[asyncio.Task[None]] = set()
        self.speech_lock = asyncio.Lock()
        self.turn_lock = asyncio.Lock()
        self.playback_until = 0.0
        self.evidence: Attachment | None = None

    async def run(self) -> None:
        calls, sid, role = self.calls, self.sid, self.role
        session = await calls.get(sid)
        if session.status in store.TERMINAL or (role == "operator" and not session.operator_id):
            await self.socket.close(code=4403)
            return
        await self.socket.accept()
        try:
            if role == "guest":
                session = await calls.update(sid, allowed={"connecting"}, status="active_ai")
            previous = calls.peers[sid].get(role)
            calls.peers[sid][role] = self.socket
            if previous:
                with suppress(RuntimeError, WebSocketDisconnect, OSError):
                    await previous.close(code=1012)
            if role == "operator":
                try:
                    session = await calls.operator_joined(sid)
                except ApiError:
                    await self.socket.close(code=4403)
                    return
            await self.socket.send_json(
                {
                    "type": "session_ready",
                    **read.public_payload(self.services, session),
                }
            )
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
            await self.receive()
        except WebSocketDisconnect:
            pass
        finally:
            capture = self.finish_audio(discard=True)
            pending = [*self.pending_turns]
            if capture is not None:
                pending.append(capture)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            peers = calls.peers.get(sid)
            if peers and peers.get(role) is self.socket:
                del peers[role]
                if not peers:
                    calls.peers.pop(sid, None)

    async def receive(self) -> None:
        while True:
            frame = await self.socket.receive()
            if frame["type"] == "websocket.disconnect":
                return
            binary = frame.get("bytes")
            if binary:
                if binary[0] == 1 and 1 < len(binary) <= 65537 and len(binary) % 2 == 1:
                    await self.audio(binary[1:])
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

    async def audio(self, pcm: bytes) -> None:
        session = await self.calls.get(self.sid)
        if session.status in store.TERMINAL:
            return
        if session.status == "active_human":
            await self.calls.broadcast(
                self.sid,
                b"\x03" + pcm,
                role="operator" if self.role == "guest" else "guest",
            )
        loop = asyncio.get_running_loop()
        if loop.time() < self.playback_until or len(self.pending_turns) >= MAX_PENDING_TURNS:
            return
        voiced = has_voice_energy(pcm)
        if self.speech is None:
            if not voiced:
                self.pre_roll = (self.pre_roll + pcm)[-PRE_ROLL_BYTES:]
                return
            self.speech = SpeechTurn()
            if self.pre_roll:
                self.speech.append(self.pre_roll)
                self.pre_roll = b""
        speech = self.speech
        speech.append(pcm)
        if voiced:
            speech.voiced_bytes += len(pcm)
            if speech.live is None and speech.voiced_bytes >= MIN_VOICE_BYTES:
                speech.live = asyncio.create_task(transcribe_live(self.services, speech.frames))
            if self.speech_timeout is not None:
                self.speech_timeout.cancel()
            self.speech_timeout = loop.call_later(SPEECH_PAUSE, self.finish_audio)
        if len(speech.pcm) >= MAX_TURN_BYTES:
            self.finish_audio()

    def finish_audio(self, *, discard: bool = False) -> asyncio.Task[str] | None:
        if self.speech_timeout is not None:
            self.speech_timeout.cancel()
            self.speech_timeout = None
        speech, self.speech = self.speech, None
        self.pre_roll = b""
        if speech is None or speech.live is None:
            return None
        if discard:
            speech.live.cancel()
            return speech.live
        speech.frames.put_nowait(None)
        task = asyncio.create_task(self.process_audio(speech, speech.live, self.speech_revision))
        self.pending_turns.add(task)
        task.add_done_callback(self.audio_processed)
        return None

    def audio_processed(self, task: asyncio.Task[None]) -> None:
        self.pending_turns.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            log.error("Call audio turn failed (%s)", type(exc).__name__)

    async def process_audio(
        self, speech: SpeechTurn, live: asyncio.Task[str], revision: int
    ) -> None:
        try:
            async with self.speech_lock:
                if revision != self.speech_revision:
                    return
                done, _ = await asyncio.wait({live}, timeout=LIVE_FINISH_TIMEOUT)
                if done:
                    text = live.result()
                else:
                    log.info("Gemini Live did not finish the input transcript in time")
                    live.cancel()
                    text = ""
                if not is_spoken_text(text):
                    text = await transcribe_call(self.services, bytes(speech.pcm))
            async with self.turn_lock:
                if revision != self.speech_revision:
                    return
                if text:
                    await self.handle_turn(text)
                else:
                    await self.ask_to_repeat()
        finally:
            live.cancel()
            await asyncio.gather(live, return_exceptions=True)

    async def control(self, data: dict) -> bool:
        kind = data.get("type")
        if kind == "audio_stream_end":
            self.finish_audio()
        elif kind == "text_input" and isinstance(data.get("text"), str):
            if data["text"].strip():
                self.speech_revision += 1
                self.finish_audio(discard=True)
                async with self.turn_lock:
                    await self.handle_turn(data["text"])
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

    async def say(
        self, text: str, *, fallback_language: str | None = None, emergency: bool = False
    ) -> None:
        safe = speakable(self.services, text)
        await self.calls.transcript(self.sid, "ai", safe)
        pcm = await synthesize(self.services, safe)
        status = (await self.calls.get(self.sid)).status
        if status in store.TERMINAL or (status != "active_ai" and not emergency):
            return
        if pcm:
            self.playback_until = (
                asyncio.get_running_loop().time()
                + len(pcm) / (OUTPUT_SAMPLE_RATE * 2)
                + PLAYBACK_ECHO_TAIL
            )
            for start in range(0, len(pcm), 9600):
                await self.calls.broadcast(
                    self.sid, b"\x02" + pcm[start : start + 9600], role="guest"
                )
        elif fallback_language:
            await self.calls.broadcast(
                self.sid,
                {"type": "speech_fallback", "text": safe, "language": fallback_language},
                role="guest",
            )

    async def ask_to_repeat(self) -> None:
        session = await self.calls.get(self.sid)
        if self.role != "guest" or session.status != "active_ai":
            return
        message = (
            "Ich habe Sie nicht verstanden. Bitte wiederholen Sie Ihre Nachricht oder schreiben Sie im Chat."
            if session.language.lower().startswith("de")
            else "I didn't catch that. Please say it again or type your message in the chat."
        )
        await self.socket.send_json(
            {
                "type": "tool_activity",
                "tool": "transcription",
                "status": "error",
                "summary": message,
            }
        )
        await self.say(message, fallback_language=session.language)

    async def handle_turn(self, text: str) -> None:
        text = text.strip()[:4000]
        if not text:
            return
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
            if result.emergency_reply:
                if (await self.calls.get(self.sid)).status in store.TERMINAL:
                    return
                await self.say(
                    result.emergency_reply.body,
                    fallback_language=result.emergency_reply.language,
                    emergency=True,
                )
                await self.calls.handoff(self.sid, emergency=True)
                return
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
