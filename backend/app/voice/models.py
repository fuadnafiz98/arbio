"""Gemini audio operations shared by voice notes and live calls."""

import asyncio
import io
import logging
import wave
from contextlib import asynccontextmanager

from google import genai
from google.genai import types

from app.ingest.redact import HANDLE_RE
from app.services import Services
from app.tracing import genai_contents_view, genai_response_view, trace_generation

log = logging.getLogger(__name__)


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


async def transcribe(services: Services, audio: bytes, mime: str, hint: str | None) -> str:
    settings = services.settings
    if settings.gemini_transcribe_model and settings.gemini_api_key:
        try:
            result = await _generate(
                services,
                settings.gemini_transcribe_model,
                "voice_transcribe",
                [
                    "Transcribe the recording verbatim in its original language. Output only the transcript.",
                    types.Part.from_bytes(data=audio, mime_type=mime),
                ],
                deadline_seconds=20,
                config=types.GenerateContentConfig(temperature=0),
            )
            if result.text and result.text.strip():
                return result.text.strip()
        except Exception as exc:
            log.warning("Gemini voice-note transcription failed (%s)", type(exc).__name__)
    return (hint or "").strip()


async def synthesize(services: Services, text: str) -> bytes | None:
    settings = services.settings
    if not settings.gemini_tts_model or not settings.gemini_api_key:
        return None
    try:
        result = await _generate(
            services,
            settings.gemini_tts_model,
            "voice_synthesize",
            f"Read the following text verbatim.\n\n{speakable(services, text)}",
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
                        ) == (1, 2, 24000):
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


def as_wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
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
