"""Recognize a locally bounded microphone turn with Gemini Live."""

import asyncio
import logging
from contextlib import AsyncExitStack

from google.genai import types
from google.genai.live import AsyncSession

from app.services import Services
from app.tracing import trace_generation
from app.voice.models import INPUT_SAMPLE_RATE, client

log = logging.getLogger(__name__)
LIVE_CONNECT_TIMEOUT = 3
LIVE_FINISH_TIMEOUT = 4


async def _send(
    session: AsyncSession, frames: asyncio.Queue[bytes | None], input_ended: asyncio.Event
) -> None:
    await session.send_realtime_input(activity_start=types.ActivityStart())
    while (pcm := await frames.get()) is not None:
        await session.send_realtime_input(
            audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={INPUT_SAMPLE_RATE}")
        )
    input_ended.set()
    await session.send_realtime_input(activity_end=types.ActivityEnd())


async def _receive(session: AsyncSession, input_ended: asyncio.Event) -> str:
    fragments = []
    while True:
        saw_message = False
        async for message in session.receive():
            saw_message = True
            content = message.server_content
            transcript = content.input_transcription if content else None
            if transcript and transcript.text:
                fragments.append(transcript.text)
            activity = message.voice_activity
            activity_ended = (
                activity and activity.voice_activity_type == types.VoiceActivityType.ACTIVITY_END
            )
            if input_ended.is_set() and (activity_ended or (transcript and transcript.finished)):
                return "".join(fragments).strip()
        if not saw_message:
            return ""


async def transcribe_live(services: Services, frames: asyncio.Queue[bytes | None]) -> str:
    model = services.settings.gemini_live_model
    if not model or not services.settings.gemini_api_key:
        return ""
    instruction = "Transcribe the caller's audio in its original language."
    capture = services.settings.langfuse_capture_content
    with trace_generation(
        services.langfuse,
        "llm.voice_live",
        model,
        input=[
            {"role": "system", "content": instruction},
            {"role": "user", "content": f"[audio/pcm;rate={INPUT_SAMPLE_RATE} stream]"},
        ]
        if capture
        else None,
    ) as generation:
        try:
            async with AsyncExitStack() as resources:
                async with asyncio.timeout(LIVE_CONNECT_TIMEOUT):
                    api = await resources.enter_async_context(client(services))
                    session = await resources.enter_async_context(
                        api.live.connect(
                            model=model,
                            config=types.LiveConnectConfig(
                                response_modalities=["AUDIO"],
                                input_audio_transcription=types.AudioTranscriptionConfig(),
                                realtime_input_config=types.RealtimeInputConfig(
                                    automatic_activity_detection=types.AutomaticActivityDetection(
                                        disabled=True
                                    )
                                ),
                                system_instruction=instruction,
                            ),
                        )
                    )
                input_ended = asyncio.Event()
                sender = asyncio.create_task(_send(session, frames, input_ended))
                receiver = asyncio.create_task(_receive(session, input_ended))
                try:
                    await sender
                    text = await receiver
                finally:
                    for task in (sender, receiver):
                        task.cancel()
                    await asyncio.gather(sender, receiver, return_exceptions=True)
        except Exception as exc:
            log.warning("Gemini Live transcription failed (%s)", type(exc).__name__)
            return ""
        if generation is not None and capture:
            generation.update(output=text or None)
        return text
