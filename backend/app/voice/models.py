"""Gemini audio operations shared by voice notes and live calls."""

import asyncio
import base64
import io
import logging
import wave
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from google import genai
from google.genai import types

from app.ingest.redact import HANDLE_RE
from app.services import Services
from app.tracing import genai_contents_view, genai_response_view, trace_generation

log = logging.getLogger(__name__)
INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000
CALL_TRANSCRIPTION_TIMEOUT = 6


def speakable(services: Services, text: str) -> str:
    safe, _ = services.redactor.scrub(text)
    return HANDLE_RE.sub("the secure written chat", safe or "")


@asynccontextmanager
async def client(services: Services):
    key = services.settings.gemini_api_key
    if not key:
        raise RuntimeError("Gemini is not configured")
    async with genai.Client(
        api_key=key.get_secret_value(), http_options={"api_version": "v1beta"}
    ).aio as api:
        yield api


async def _generate(
    services: Services,
    model: str,
    purpose: str,
    contents: types.ContentListUnion,
    *,
    deadline_seconds: float,
    config: types.GenerateContentConfig | None = None,
) -> types.GenerateContentResponse:
    capture = services.settings.langfuse_capture_content
    with trace_generation(
        services.langfuse,
        f"llm.{purpose}",
        model,
        input=genai_contents_view(contents) if capture else None,
    ) as generation:
        async with asyncio.timeout(deadline_seconds), client(services) as api:
            result = await api.models.generate_content(
                model=model, contents=contents, config=config
            )
        if generation is not None:
            usage = result.usage_metadata
            generation.update(
                output=genai_response_view(result) if capture else None,
                usage_details={
                    "input": (usage.prompt_token_count or 0) if usage else 0,
                    "output": (usage.candidates_token_count or 0) if usage else 0,
                },
            )
        return result


async def transcribe(
    services: Services,
    audio: bytes,
    mime: str,
    hint: str | None,
    *,
    deadline_seconds: float = 20,
    live_call: bool = False,
) -> str:
    settings = services.settings
    if settings.gemini_transcribe_model and settings.gemini_api_key:
        try:
            instruction = (
                "Transcribe the recording verbatim in its original language. "
                "Output only the transcript."
            )
            if live_call:
                instruction += (
                    " Include only words you can hear clearly. Do not infer or describe sounds. "
                    "If there is no clear speech, output exactly [NO_SPEECH]."
                )
            result = await _generate(
                services,
                settings.gemini_transcribe_model,
                "voice_transcribe",
                [
                    instruction,
                    types.Part.from_bytes(data=audio, mime_type=mime),
                ],
                deadline_seconds=deadline_seconds,
                config=types.GenerateContentConfig(temperature=0),
            )
            text = transcription_text(result)
            if text and (not live_call or is_spoken_text(text)):
                return text
        except Exception as exc:
            log.warning("Gemini audio transcription failed (%s)", type(exc).__name__)
    return (hint or "").strip()


def transcription_text(result: types.GenerateContentResponse) -> str:
    parts = result.parts or []
    spoken = [
        part.audio_transcription.text.strip()
        for part in parts
        if part.audio_transcription and part.audio_transcription.text
    ]
    if any(spoken):
        return " ".join(spoken).strip()
    return "".join(part.text for part in parts if part.text and not part.thought).strip()


def is_spoken_text(text: str) -> bool:
    return any(character.isalnum() for character in text) and not (
        text.startswith(("[", "(", "<")) and text.endswith(("]", ")", ">"))
    )


async def transcribe_call(services: Services, pcm: bytes) -> str:
    return await transcribe(
        services,
        as_wav(pcm, sample_rate=INPUT_SAMPLE_RATE),
        "audio/wav",
        None,
        deadline_seconds=CALL_TRANSCRIPTION_TIMEOUT,
        live_call=True,
    )


async def synthesize(services: Services, text: str) -> bytes | None:
    settings = services.settings
    if not settings.gemini_tts_model or not settings.gemini_api_key:
        return None
    try:
        result = await _generate(
            services,
            settings.gemini_tts_model,
            "voice_synthesize",
            speakable(services, text),
            deadline_seconds=15,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                            voice_name=settings.gemini_tts_voice
                        ),
                    )
                ),
            ),
        )
        for part in result.parts or []:
            if part.inline_data and part.inline_data.data:
                data = part.inline_data.data
                if data.startswith(b"RIFF"):
                    with wave.open(io.BytesIO(data)) as audio:
                        if (
                            audio.getnchannels(),
                            audio.getsampwidth(),
                            audio.getframerate(),
                        ) == (1, 2, OUTPUT_SAMPLE_RATE):
                            return audio.readframes(audio.getnframes())
                elif (
                    (part.inline_data.mime_type or "")
                    .lower()
                    .startswith(("audio/l16", "audio/pcm"))
                ):
                    return data
    except Exception as exc:
        log.warning("Gemini speech synthesis failed (%s)", type(exc).__name__)
    return None


async def stream_speech(services: Services, text: str) -> AsyncIterator[bytes]:
    settings = services.settings
    model = settings.gemini_live_tts_model
    if not model or not settings.gemini_api_key or not text:
        return
    try:
        async with client(services) as api:
            async with asyncio.timeout(15):
                feed = await api.interactions.create(
                    model=model,
                    input=[
                        {
                            "type": "user_input",
                            "content": [
                                {
                                    "type": "text",
                                    "text": text,
                                    "annotations": [
                                        {
                                            "type": "speech_metadata",
                                            "style": "Warm and conversational, with a steady natural pace.",
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                    response_format={"type": "audio"},
                    generation_config={"speech_config": [{"voice": settings.gemini_tts_voice}]},
                    store=False,
                    stream=True,
                )
            async with feed:
                events = aiter(feed)
                while True:
                    async with asyncio.timeout(15):
                        event = await anext(events, None)
                    if event is None:
                        return
                    if event.event_type == "step.delta" and event.delta.type == "audio":
                        if event.delta.data:
                            yield base64.b64decode(event.delta.data)
    except Exception as exc:
        log.warning("Gemini call speech failed (%s)", type(exc).__name__)


def as_wav(pcm: bytes, *, sample_rate: int = OUTPUT_SAMPLE_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(sample_rate)
        audio.writeframes(pcm)
    return buffer.getvalue()


async def translate(services: Services, text: str, language: str) -> str | None:
    model = services.settings.llm_tier1_model
    if not model or not services.settings.gemini_api_key:
        return None
    target = {"en": "English", "de": "German"}[language]
    try:
        result = await _generate(
            services,
            model,
            "voice_translate",
            [
                f"Translate the following transcript into {target}. Return only the translation.",
                speakable(services, text),
            ],
            deadline_seconds=5,
        )
        return speakable(services, result.text) if result.text else None
    except Exception as exc:
        log.warning("Live transcript translation failed (%s)", type(exc).__name__)
        return None
