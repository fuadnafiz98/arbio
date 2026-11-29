"""Reuse a Gemini Live transcription session for the guest side of a call."""

import asyncio
import logging
from contextlib import AsyncExitStack
from dataclasses import dataclass

from google.genai import types
from google.genai.live import AsyncSession

from app.services import Services
from app.voice.models import INPUT_SAMPLE_RATE, client

log = logging.getLogger(__name__)
LIVE_CONNECT_TIMEOUT = 3
LIVE_FINAL_TIMEOUT = 1.4
LIVE_FINISH_TIMEOUT = LIVE_FINAL_TIMEOUT + 0.3
RECONNECT_DELAY = 3


@dataclass
class Utterance:
    frames: asyncio.Queue[bytes | None]
    result: asyncio.Future[str]


async def send_audio(
    session: AsyncSession, frames: asyncio.Queue[bytes | None], input_ended: asyncio.Event
) -> None:
    await session.send_realtime_input(activity_start=types.ActivityStart())
    while (pcm := await frames.get()) is not None:
        await session.send_realtime_input(
            audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={INPUT_SAMPLE_RATE}")
        )
    input_ended.set()
    await session.send_realtime_input(activity_end=types.ActivityEnd())


async def receive_transcript(session: AsyncSession, input_ended: asyncio.Event) -> str:
    fragments: list[str] = []
    while True:
        received_any = False
        async for message in session.receive():
            received_any = True
            content = message.server_content
            transcript = content.input_transcription if content else None
            if transcript and transcript.text:
                fragments.append(transcript.text)
            if input_ended.is_set() and (
                (transcript and (transcript.finished or transcript.text))
                or (content and content.turn_complete and fragments)
            ):
                return "".join(fragments).strip()
        if not received_any:
            return "".join(fragments).strip()


class LiveTranscriber:
    def __init__(self, services: Services):
        self.services = services
        self.utterances: asyncio.Queue[Utterance] = asyncio.Queue()
        self.worker: asyncio.Task[None] | None = None
        self.retry_at = 0.0

    def warm(self) -> None:
        settings = self.services.settings
        if not settings.gemini_live_transcribe_model or not settings.gemini_api_key:
            return
        if self.worker is not None and not self.worker.done():
            return
        if asyncio.get_running_loop().time() >= self.retry_at:
            self.worker = asyncio.create_task(self.run())

    async def transcribe(self, frames: asyncio.Queue[bytes | None]) -> str:
        self.warm()
        if self.worker is None or self.worker.done():
            return ""
        result = asyncio.get_running_loop().create_future()
        self.utterances.put_nowait(Utterance(frames, result))
        return await result

    async def close(self) -> None:
        if self.worker is not None:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)

    async def run(self) -> None:
        utterance = None
        try:
            async with AsyncExitStack() as resources:
                async with asyncio.timeout(LIVE_CONNECT_TIMEOUT):
                    api = await resources.enter_async_context(client(self.services))
                    session = await resources.enter_async_context(
                        api.live.connect(
                            model=self.services.settings.gemini_live_transcribe_model,
                            config=types.LiveConnectConfig(
                                response_modalities=["TEXT"],
                                input_audio_transcription=types.AudioTranscriptionConfig(),
                                realtime_input_config=types.RealtimeInputConfig(
                                    automatic_activity_detection=types.AutomaticActivityDetection(
                                        disabled=True
                                    )
                                ),
                            ),
                        )
                    )
                log.info("Gemini Live transcription connected")
                while True:
                    utterance = await self.utterances.get()
                    if utterance.result.cancelled():
                        continue
                    text = await self.recognize(session, utterance.frames)
                    if not utterance.result.done():
                        utterance.result.set_result(text)
        except Exception as exc:
            self.retry_at = asyncio.get_running_loop().time() + RECONNECT_DELAY
            log.warning("Gemini Live transcription disconnected (%s)", type(exc).__name__)
        finally:
            if utterance and not utterance.result.done():
                utterance.result.set_result("")
            while not self.utterances.empty():
                pending = self.utterances.get_nowait().result
                if not pending.done():
                    pending.set_result("")

    @staticmethod
    async def recognize(session: AsyncSession, frames: asyncio.Queue[bytes | None]) -> str:
        input_ended = asyncio.Event()
        receiver = asyncio.create_task(receive_transcript(session, input_ended))
        try:
            await send_audio(session, frames, input_ended)
            async with asyncio.timeout(LIVE_FINAL_TIMEOUT):
                return await receiver
        finally:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)
