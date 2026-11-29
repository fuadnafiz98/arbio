"""Browser WebSocket protocol for live guest and staff calls."""

import asyncio
import base64
import binascii
import json
import logging
import sys
from array import array
from collections.abc import Coroutine
from contextlib import aclosing, suppress
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app.api.deps import ApiError
from app.api.guest import GuestMessageIn
from app.api.ui import read
from app.api.ui.conversations import stay_for, submit
from app.api.ui.identity import guest_claims
from app.api.ui.schema import CallSession, GuestMessageResponse
from app.api.uploads import store_upload
from app.db import models as db
from app.events.envelope import Attachment
from app.events.stream import Item
from app.ingest.redact import HANDLE_RE
from app.routing.leak import LEAK_ASSESSMENT
from app.routing.split import flags_of
from app.tickets.decisions import repair_authorized
from app.voice import store
from app.voice.calls import Calls
from app.voice.live_bridge import LIVE_FINISH_TIMEOUT, LiveTranscriber
from app.voice.models import (
    INPUT_SAMPLE_RATE,
    OUTPUT_SAMPLE_RATE,
    is_spoken_text,
    speakable,
    stream_speech,
    transcribe_call,
)

log = logging.getLogger(__name__)
MAX_VIDEO_BYTES = 512 * 1024
INPUT_BYTES_PER_SECOND = INPUT_SAMPLE_RATE * 2
VOICE_RMS_THRESHOLD = 0.006
BARGE_IN_RMS_THRESHOLD = 0.012
BARGE_IN_BYTES = int(INPUT_BYTES_PER_SECOND * 0.12)
MIN_VOICE_BYTES = int(INPUT_BYTES_PER_SECOND * 0.15)
PRE_ROLL_BYTES = INPUT_BYTES_PER_SECOND // 5
SPEECH_PAUSE = 0.42
MAX_TURN_BYTES = INPUT_BYTES_PER_SECOND * 30
MAX_PENDING_TURNS = 3
PLAYBACK_ECHO_TAIL = 0.25
ACKNOWLEDGMENT_DELAY = 0.3
PROGRESS_INTERVAL = 15

ACKNOWLEDGMENT = {
    "en": (
        "Let me pull that up.",
        "One moment, I’ll take a look.",
        "Sure, let me find that for you.",
    ),
    "de": (
        "Ich schaue kurz nach.",
        "Einen Moment, ich sehe nach.",
        "Ich suche das für Sie heraus.",
    ),
    "fr": ("Je regarde ça.", "Un instant, je vérifie.", "Je vais chercher ça pour vous."),
    "es": ("Déjeme consultarlo.", "Un momento, voy a verlo.", "Voy a buscar esa información."),
}
WAIT_UPDATE = {
    "en": (
        "This is taking a little longer. I’m still here if you have another question.",
        "I’m still looking into that for you. Thanks for waiting.",
        "I don’t have an answer yet. I’ll keep looking.",
    ),
    "de": (
        "Das dauert etwas länger. Wenn Sie noch eine Frage haben, bin ich da.",
        "Ich bin noch dabei. Danke für Ihre Geduld.",
        "Ich habe noch keine Antwort. Ich suche weiter.",
    ),
    "fr": (
        "Ça prend un peu plus de temps. Je suis là si vous avez une autre question.",
        "Je suis toujours en train de vérifier. Merci de patienter.",
        "Je n’ai pas encore de réponse. Je continue à chercher.",
    ),
    "es": (
        "Está tardando un poco más. Sigo aquí si tiene otra pregunta.",
        "Todavía lo estoy consultando. Gracias por esperar.",
        "Aún no tengo una respuesta. Seguiré buscando.",
    ),
}
FOLLOW_UP = {
    "en": ("Got it. I’ll come to that next.", "I can look into that too, right after this."),
    "de": (
        "Verstanden. Darum kümmere ich mich als Nächstes.",
        "Das schaue ich mir gleich danach an.",
    ),
    "fr": ("D’accord. Je regarde ça ensuite.", "Je peux aussi vérifier ça, juste après."),
    "es": ("Entendido. Lo miro enseguida.", "También puedo comprobarlo después de esto."),
}
NO_ANSWER = {
    "en": "I couldn’t confirm that yet. You can check the written chat for an update.",
    "de": "Ich konnte das noch nicht bestätigen. Im Chat können Sie nach einem Update sehen.",
    "fr": "Je n’ai pas encore pu le confirmer. Vous pouvez consulter le chat pour la suite.",
    "es": "Aún no he podido confirmarlo. Puede consultar el chat para ver si hay novedades.",
}
WORK_ACCEPTED = {
    "en": "A technician has accepted the job. Thank you for your patience.",
    "de": "Ein Techniker hat den Auftrag angenommen. Danke für Ihre Geduld.",
    "fr": "Un technicien a accepté l’intervention. Merci pour votre patience.",
    "es": "Un técnico ha aceptado el trabajo. Gracias por su paciencia.",
}
ASSESSMENT_ACCEPTED = {
    "en": "A technician has accepted the leak assessment. Please meet them at the door.",
    "de": "Ein Techniker hat die Prüfung des Wasserlecks angenommen. Bitte empfangen Sie ihn an der Tür.",
    "fr": "Un technicien a accepté d’examiner la fuite. Merci de l’accueillir à la porte.",
    "es": "Un técnico ha aceptado revisar la fuga. Por favor, recíbalo en la puerta.",
}


def localized[T](phrases: dict[str, T], language: str) -> T:
    return phrases.get(language.lower().split("-", 1)[0], phrases["en"])


def has_voice_energy(pcm: bytes, threshold: float = VOICE_RMS_THRESHOLD) -> bool:
    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return sum(sample * sample for sample in samples) >= (len(samples) * (32768 * threshold) ** 2)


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
        self.speech_finished = asyncio.Event()
        self.speech_finished.set()
        self.speech_timeout: asyncio.TimerHandle | None = None
        self.pre_roll = b""
        self.barge_in_bytes = 0
        self.transcriber = LiveTranscriber(self.services) if role == "guest" else None
        self.speech_revision = 0
        self.pending_turns: set[asyncio.Task[None]] = set()
        self.speech_lock = asyncio.Lock()
        self.turn_lock = asyncio.Lock()
        self.output_lock = asyncio.Lock()
        self.output_task: asyncio.Task[None] | None = None
        self.playback_revision = 0
        self.playback_until = 0.0
        settings = self.services.settings
        self.gemini_speech = bool(settings.gemini_api_key and settings.gemini_live_tts_model)
        self.announcement_counts: dict[tuple[str, ...], int] = {}
        self.handoff_task: asyncio.Task | None = None
        self.urgent_turn = False
        self.evidence: Attachment | None = None

    async def run(self) -> None:
        calls, sid, role = self.calls, self.sid, self.role
        session = await calls.get(sid)
        if session.status in store.TERMINAL or (role == "operator" and not session.operator_id):
            await self.socket.close(code=4403)
            return
        await self.socket.accept()
        greeting_task = None
        work_updates = None
        work_update_task = None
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
            calls.room_sessions[sid] = session
            if (
                role == "guest"
                and session.status in ("active_ai", "handoff_ringing")
                and session.case_id
            ):
                work_updates = self.services.bus.subscribe()
                work_update_task = asyncio.create_task(
                    self.report_work_acceptance(work_updates, int(session.case_id))
                )
            await self.socket.send_json(
                {
                    "type": "session_ready",
                    **read.public_payload(self.services, session),
                }
            )
            if role == "guest" and session.status == "active_ai":
                if self.transcriber is not None:
                    self.transcriber.warm()
                if self.gemini_speech:
                    for text in localized(ACKNOWLEDGMENT, session.language):
                        calls.warm_prompt(text)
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
                greeting_task = asyncio.create_task(self.greet(greeting, session.language))
            else:
                await self.socket.send_json({"type": "interaction_status", "status": "IDLE"})
            await self.receive()
        except WebSocketDisconnect:
            pass
        finally:
            capture = self.finish_audio(discard=True)
            pending = [*self.pending_turns]
            if greeting_task is not None:
                pending.append(greeting_task)
            if capture is not None:
                pending.append(capture)
            if self.handoff_task is not None:
                pending.append(self.handoff_task)
            if work_updates is not None:
                self.services.bus.unsubscribe(work_updates)
            if work_update_task is not None:
                pending.append(work_update_task)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if self.transcriber is not None:
                await self.transcriber.close()
            peers = calls.peers.get(sid)
            if peers and peers.get(role) is self.socket:
                del peers[role]
                if not peers:
                    calls.peers.pop(sid, None)
                    calls.room_sessions.pop(sid, None)

    async def report_work_acceptance(self, updates: asyncio.Queue[Item], case_id: int) -> None:
        while True:
            update = await updates.get()
            if update.type != "ticket.vendor_accepted" or case_id not in update.body["case_ids"]:
                continue
            async with self.turn_lock:
                session = await self.calls.get(self.sid)
                if session.status not in ("active_ai", "handoff_ringing") or self.urgent_turn:
                    continue
                async with self.services.db.tx() as tx:
                    ticket = await tx.get(db.tickets, update.body["id"])
                    case = await tx.get(db.cases, case_id)
                if (
                    ticket
                    and case
                    and not {"danger", "health"}.intersection(case["flags"] or [])
                    and ticket["type"] == "job"
                    and ticket["owner_type"] == "vendor"
                    and ticket["status"] == "accepted"
                    and ticket["trade"] != "cleaning"
                    and (ticket["kind"] == LEAK_ASSESSMENT or repair_authorized(ticket))
                ):
                    phrases = (
                        ASSESSMENT_ACCEPTED if ticket["kind"] == LEAK_ASSESSMENT else WORK_ACCEPTED
                    )
                    await self.say(
                        localized(phrases, session.language),
                        fallback_language=session.language,
                        during_handoff=True,
                    )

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
        session = self.calls.room_sessions.get(self.sid)
        if session is None:
            session = await self.calls.get(self.sid)
            self.calls.room_sessions[self.sid] = session
        if session.status in store.TERMINAL:
            return
        if session.status == "active_human":
            await self.calls.broadcast(
                self.sid,
                b"\x03" + pcm,
                role="operator" if self.role == "guest" else "guest",
            )
        loop = asyncio.get_running_loop()
        if self.speech is None and loop.time() < self.playback_until:
            self.pre_roll = (self.pre_roll + pcm)[-PRE_ROLL_BYTES:]
            self.barge_in_bytes = (
                self.barge_in_bytes + len(pcm)
                if has_voice_energy(pcm, BARGE_IN_RMS_THRESHOLD)
                else 0
            )
            if self.barge_in_bytes >= BARGE_IN_BYTES:
                await self.interrupt()
                self.barge_in_bytes = 0
                # The pre-roll already includes this frame and the caller's first words.
                pcm, self.pre_roll = self.pre_roll, b""
            else:
                return
        if self.speech is None and len(self.pending_turns) > MAX_PENDING_TURNS:
            return
        voiced = has_voice_energy(pcm)
        if self.speech is None:
            if not voiced:
                self.pre_roll = (self.pre_roll + pcm)[-PRE_ROLL_BYTES:]
                return
            self.speech = SpeechTurn()
            self.barge_in_bytes = 0
            self.speech_finished.clear()
            if self.pre_roll:
                self.speech.append(self.pre_roll)
                self.pre_roll = b""
        speech = self.speech
        speech.append(pcm)
        if voiced:
            speech.voiced_bytes += len(pcm)
            if speech.live is None and speech.voiced_bytes >= MIN_VOICE_BYTES and self.transcriber:
                speech.live = asyncio.create_task(self.transcriber.transcribe(speech.frames))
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
        self.speech_finished.set()
        self.pre_roll = b""
        if speech is None or speech.voiced_bytes < MIN_VOICE_BYTES:
            return None
        speech.frames.put_nowait(None)
        if discard:
            if speech.live:
                speech.live.cancel()
            return speech.live
        self.start_input(self.process_audio(speech, speech.live, self.speech_revision))
        return None

    def start_input(self, turn: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(turn)
        self.pending_turns.add(task)
        task.add_done_callback(self.input_processed)

    def input_processed(self, task: asyncio.Task[None]) -> None:
        self.pending_turns.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            log.error("Call input turn failed (%s)", type(exc).__name__)

    async def process_audio(
        self, speech: SpeechTurn, live: asyncio.Task[str] | None, revision: int
    ) -> None:
        try:
            async with self.speech_lock:
                if revision != self.speech_revision:
                    return
                text = ""
                if live is not None:
                    done, _ = await asyncio.wait({live}, timeout=LIVE_FINISH_TIMEOUT)
                    if done:
                        try:
                            text = live.result()
                        except (asyncio.CancelledError, Exception) as exc:
                            log.warning(
                                "Gemini Live input transcript failed (%s); falling back",
                                type(exc).__name__,
                            )
                            text = ""
                    else:
                        log.info("Gemini Live did not finish the input transcript in time")
                        live.cancel()
                if not is_spoken_text(text):
                    text = await transcribe_call(self.services, bytes(speech.pcm))
            if revision != self.speech_revision:
                return
            if text:
                await self.handle_turn(text)
            else:
                await self.ask_to_repeat()
        finally:
            if live is not None:
                live.cancel()
                await asyncio.gather(live, return_exceptions=True)

    async def control(self, data: dict) -> bool:
        kind = data.get("type")
        if kind == "audio_stream_end":
            self.finish_audio()
        elif kind == "text_input" and isinstance(data.get("text"), str):
            text = data["text"].strip()[:4000]
            if (
                text
                and len(self.pending_turns) >= MAX_PENDING_TURNS
                and (self.urgent_turn or "danger" not in flags_of(text))
            ):
                await self.report_overload()
            elif text:
                self.speech_revision += 1
                self.finish_audio(discard=True)
                self.start_input(self.handle_turn(text))
        elif kind == "request_handoff":
            if self.handoff_task is None or self.handoff_task.done():
                self.handoff_task = asyncio.create_task(self.calls.handoff(self.sid))
                self.handoff_task.add_done_callback(self.input_processed)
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

    async def greet(self, text: str, language: str) -> None:
        await self.say(text, fallback_language=language)
        if not self.turn_lock.locked() and await self.can_speak(False):
            await self.status("IDLE")

    async def say(
        self,
        text: str,
        *,
        fallback_language: str | None = None,
        emergency: bool = False,
        progress: bool = False,
        during_handoff: bool = False,
    ) -> None:
        safe = speakable(self.services, text)
        revision = self.playback_revision
        async with self.output_lock:
            if revision != self.playback_revision or not await self.can_speak(
                emergency, during_handoff=during_handoff
            ):
                return
            if progress:
                await self.calls.broadcast(
                    self.sid,
                    {"type": "transcript", "speaker": "ai", "text": safe, "isFinal": True},
                    role="guest",
                )
            else:
                await self.calls.transcript(self.sid, "ai", safe)
            if revision != self.playback_revision:
                return
            self.output_task = asyncio.create_task(
                self.speak_audio(
                    safe,
                    fallback_language,
                    progress=progress,
                    emergency=emergency,
                    during_handoff=during_handoff,
                )
            )
            try:
                await self.output_task
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
            finally:
                self.output_task = None

    async def can_speak(self, emergency: bool, *, during_handoff: bool = False) -> bool:
        status = (await self.calls.get(self.sid)).status
        return (
            status == "active_ai"
            or (emergency and status not in store.TERMINAL)
            or (during_handoff and status == "handoff_ringing")
        )

    async def interrupt(self) -> None:
        self.playback_revision += 1
        self.playback_until = 0.0
        if self.output_task is not None:
            self.output_task.cancel()
        await self.calls.broadcast(self.sid, {"type": "interrupt"}, role="guest")

    async def speak_audio(
        self,
        text: str,
        fallback_language: str | None,
        *,
        progress: bool,
        emergency: bool,
        during_handoff: bool,
    ) -> None:
        if not emergency:
            await self.speech_finished.wait()
        cached = self.calls.prompt_audio.get(text) if progress else None
        if cached:
            if await self.can_speak(emergency, during_handoff=during_handoff):
                await self.play_pcm(cached)
            return
        played = False
        async with aclosing(stream_speech(self.services, text)) as chunks:
            async for pcm in chunks:
                if not played:
                    if not emergency:
                        await self.speech_finished.wait()
                    if not await self.can_speak(emergency, during_handoff=during_handoff):
                        return
                room = self.calls.room_sessions.get(self.sid)
                if during_handoff and room and room.status == "active_human":
                    return
                await self.play_pcm(pcm)
                played = True
        if (
            played
            or not fallback_language
            or not await self.can_speak(emergency, during_handoff=during_handoff)
        ):
            return
        if not self.gemini_speech:
            self.playback_until = asyncio.get_running_loop().time() + min(
                12, len(text.split()) / 2 + 1
            )
            await self.calls.broadcast(
                self.sid,
                {"type": "speech_fallback", "text": text, "language": fallback_language},
                role="guest",
            )
        elif not progress:
            await self.socket.send_json(
                {
                    "type": "tool_activity",
                    "tool": "speech",
                    "status": "error",
                    "summary": "Audio is temporarily unavailable. The reply is on screen.",
                }
            )

    async def play_pcm(self, pcm: bytes) -> None:
        loop = asyncio.get_running_loop()
        for start in range(0, len(pcm), 9600):
            chunk = pcm[start : start + 9600]
            # Keep browser buffering bounded so a caller can stop queued audio promptly.
            await asyncio.sleep(max(0, self.playback_until - loop.time() - 0.9))
            self.playback_until = (
                max(loop.time(), self.playback_until - PLAYBACK_ECHO_TAIL)
                + len(chunk) / (OUTPUT_SAMPLE_RATE * 2)
                + PLAYBACK_ECHO_TAIL
            )
            await self.calls.broadcast(self.sid, b"\x02" + chunk, role="guest")

    async def announce(self, phrases: dict[str, tuple[str, ...]], language: str) -> None:
        options = localized(phrases, language)
        index = self.announcement_counts.get(options, 0)
        self.announcement_counts[options] = (index + 1) % len(options)
        await self.say(options[index], fallback_language=language, progress=True)

    async def acknowledge(self, language: str) -> None:
        await asyncio.sleep(ACKNOWLEDGMENT_DELAY)
        await self.announce(ACKNOWLEDGMENT, language)

    async def report_progress(self, language: str) -> None:
        while True:
            await asyncio.sleep(PROGRESS_INTERVAL)
            if not await self.can_speak(False):
                return
            await self.announce(WAIT_UPDATE, language)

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

    async def report_overload(self) -> None:
        await self.socket.send_json(
            {
                "type": "tool_activity",
                "tool": "call",
                "status": "busy",
                "summary": "Please let me finish a request before sending another.",
            }
        )

    async def handle_turn(self, text: str) -> None:
        text = text.strip()[:4000]
        if not text:
            return
        session = await self.calls.get(self.sid)
        if session.status in store.TERMINAL:
            return
        speaker = "guest" if self.role == "guest" else "human_staff"
        urgent = speaker == "guest" and "danger" in flags_of(text)
        if len(self.pending_turns) > MAX_PENDING_TURNS and (not urgent or self.urgent_turn):
            await self.report_overload()
            return
        await self.calls.transcript(self.sid, speaker, text)
        if speaker != "guest":
            return
        evidence, self.evidence = self.evidence, None
        if urgent and not self.urgent_turn:
            self.urgent_turn = True
            try:
                await self.interrupt()
                result = await self.check_request(text, evidence, session, announce=False)
                if result is not None:
                    await self.deliver_result(result, session)
            finally:
                self.urgent_turn = False
            return
        follow_up = None
        if session.status == "active_ai" and self.turn_lock.locked():
            follow_up = asyncio.create_task(self.announce(FOLLOW_UP, session.language))
        try:
            async with self.turn_lock:
                session = await self.calls.get(self.sid)
                if session.status in store.TERMINAL:
                    return
                result = await self.resolve_turn(text, evidence, session)
            if result is not None:
                await self.deliver_result(result, session)
        finally:
            if follow_up is not None:
                follow_up.cancel()
                await asyncio.gather(follow_up, return_exceptions=True)

    async def resolve_turn(
        self, text: str, evidence: Attachment | None, session: CallSession
    ) -> GuestMessageResponse | None:
        await self.status("IN_PROGRESS")
        try:
            return await self.check_request(text, evidence, session)
        finally:
            await self.status("IDLE")

    async def deliver_result(self, result: GuestMessageResponse, session: CallSession) -> None:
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
        if self.urgent_turn or (await self.calls.get(self.sid)).status != "active_ai":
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
            await self.say(result.ai_reply.body, fallback_language=session.language)
        elif not result.escalated_to_human:
            await self.say(
                localized(NO_ANSWER, session.language), fallback_language=session.language
            )
        if result.escalated_to_human:
            await self.calls.handoff(self.sid)

    async def check_request(
        self, text: str, evidence: Attachment | None, session: CallSession, *, announce: bool = True
    ) -> GuestMessageResponse | None:
        notices = []
        if announce and session.status == "active_ai":
            notices = [
                asyncio.create_task(self.acknowledge(session.language)),
                asyncio.create_task(self.report_progress(session.language)),
            ]
        try:
            stay = await stay_for(self.services, session.reservation_resource_id)
            result = await submit(
                self.services,
                stay,
                GuestMessageIn(text=text, attachments=[evidence] if evidence else []),
                modality="video_call_transcript"
                if session.camera_enabled
                else "audio_call_transcript",
            )
            return result
        except Exception as exc:
            log.error("Call request could not complete (%s)", type(exc).__name__)
        finally:
            for notice in notices:
                notice.cancel()
            await asyncio.gather(*notices, return_exceptions=True)
        await self.say(localized(NO_ANSWER, session.language), fallback_language=session.language)
        return None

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
