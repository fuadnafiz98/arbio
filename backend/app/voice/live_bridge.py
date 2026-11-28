"""Forward captured PCM to Gemini Live for incremental input transcription.

Only input transcripts cross this boundary. The call manager sends completed
guest turns through the decision engine and synthesizes its checked reply.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack

from google.genai import types

from app.services import Services
from app.voice.models import client


class LiveBridge:
    def __init__(self, services: Services):
        self.services = services

    async def __aenter__(self):
        self.stack = AsyncExitStack()
        try:
            async with asyncio.timeout(10):
                api = await self.stack.enter_async_context(client(self.services))
                self.session = await self.stack.enter_async_context(
                    api.live.connect(
                        model=self.services.settings.gemini_live_model,
                        config=types.LiveConnectConfig(
                            response_modalities=["AUDIO"],
                            input_audio_transcription=types.AudioTranscriptionConfig(),
                            system_instruction="Transcribe the caller's audio in its original language.",
                        ),
                    )
                )
        except BaseException:
            await self.stack.aclose()
            raise
        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()

    async def send(self, pcm: bytes) -> None:
        await self.session.send_realtime_input(
            audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
        )

    async def end_audio(self) -> None:
        await self.session.send_realtime_input(audio_stream_end=True)

    async def receive(self, on_turn: Callable[[str], Awaitable[None]]) -> None:
        while True:
            chunks = []
            async for message in self.session.receive():
                content = message.server_content
                transcript = content.input_transcription if content else None
                if transcript and transcript.text:
                    chunks.append(transcript.text)
                if content and content.turn_complete:
                    break
            text = "".join(chunks).strip()
            if text:
                await on_turn(text)
