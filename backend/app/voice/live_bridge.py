"""Forward captured PCM to Gemini Live for incremental input transcription.

Only input transcripts cross this boundary. The call manager sends completed
guest turns through the decision engine and synthesizes its checked reply.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack

from google.genai import types

from app.services import Services
from app.tracing import trace_generation
from app.voice.models import client


class LiveBridge:
    def __init__(self, services: Services):
        self.services = services

    async def __aenter__(self):
        self.stack = AsyncExitStack()
        model = self.services.settings.gemini_live_model
        instruction = "Transcribe the caller's audio in its original language."
        self.capture = self.services.settings.langfuse_capture_content
        self.transcripts: list[str] = []
        self.generation = self.stack.enter_context(
            trace_generation(
                self.services.langfuse,
                "llm.voice_live",
                model,
                input=[
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": "[audio/pcm;rate=16000 stream]"},
                ]
                if self.capture
                else None,
            )
        )
        try:
            async with asyncio.timeout(10):
                api = await self.stack.enter_async_context(client(self.services))
                self.session = await self.stack.enter_async_context(
                    api.live.connect(
                        model=model,
                        config=types.LiveConnectConfig(
                            response_modalities=["AUDIO"],
                            input_audio_transcription=types.AudioTranscriptionConfig(),
                            system_instruction=instruction,
                        ),
                    )
                )
        except BaseException as exc:
            await self.stack.__aexit__(type(exc), exc, exc.__traceback__)
            raise
        return self

    async def __aexit__(self, *exc):
        if self.generation is not None and self.capture:
            self.generation.update(output="\n".join(self.transcripts) or None)
        await self.stack.__aexit__(*exc)

    async def send(self, pcm: bytes) -> None:
        await self.session.send_realtime_input(
            audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
        )

    async def end_audio(self) -> None:
        await self.session.send_realtime_input(audio_stream_end=True)

    async def receive(self, on_turn: Callable[[str], Awaitable[None]]) -> None:
        while True:
            chunks = []
            saw_message = False
            async for message in self.session.receive():
                saw_message = True
                content = message.server_content
                transcript = content.input_transcription if content else None
                if transcript and transcript.text:
                    chunks.append(transcript.text)
                if content and content.turn_complete:
                    break
            text = "".join(chunks).strip()
            if text:
                self.transcripts.append(text)
                await on_turn(text)
            if not saw_message:
                return
