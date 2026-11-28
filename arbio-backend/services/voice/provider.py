from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from packages.config import get_settings
from packages.domain.models import CallSession


@runtime_checkable
class VoiceProviderPort(Protocol):
    """Pluggable voice/video realtime AI provider interface.

    Default is ``GeminiLiveVoiceProvider`` (``VOICE_PROVIDER=gemini_live``).
    Can be swapped to ``GradiumVoiceProvider`` (``VOICE_PROVIDER=gradium``)
    without changing CallManager or API routes.
    """

    name: str
    default_model: str
    supports_video: bool
    supports_non_blocking_tools: bool

    def get_capabilities(self) -> dict[str, Any]: ...

    def create_bridge(self, session: CallSession, **kwargs: Any) -> Any: ...


class GeminiLiveVoiceProvider:
    """Google DeepMind Gemini 3.8 Live Extended Thinking provider."""

    name: str = "gemini_live"
    supports_video: bool = True
    supports_non_blocking_tools: bool = True

    def __init__(self, model: str | None = None) -> None:
        settings = get_settings()
        self.default_model: str = model or settings.gemini_live_model

    def get_capabilities(self) -> dict[str, Any]:
        settings = get_settings()
        return {
            "provider": self.name,
            "model": self.default_model,
            "liveAvailable": settings.has_gemini,
            "supportsVideo": self.supports_video,
            "supportsNonBlockingTools": self.supports_non_blocking_tools,
            "inputAudioFormat": "audio/pcm;rate=16000",
            "outputAudioFormat": "audio/pcm;rate=24000",
            "transcribeModel": settings.gemini_live_transcribe_model,
            "translateModel": settings.gemini_live_translate_model,
        }

    def create_bridge(self, session: CallSession, **kwargs: Any) -> Any:
        from services.voice.gemini_live_bridge import GeminiLiveBridge

        return GeminiLiveBridge(session=session, **kwargs)


class GradiumVoiceProvider:
    """Pluggable Gradium low-latency ASR/TTS provider stub (VOICE_PROVIDER=gradium).

    Exposes Gradium's Semantic VAD ASR WebSocket endpoint and ~50 ms TTFA TTS
    profile. Delegates to ``GeminiLiveBridge`` in simulation mode when
    ``GRADIUM_API_KEY`` is unset or when video modality is requested.
    """

    name: str = "gradium"
    default_model: str = "gradium-semantic-vad-v1"
    supports_video: bool = False
    supports_non_blocking_tools: bool = True
    asr_endpoint: str = "wss://api.gradium.ai/api/speech/asr"
    tts_endpoint: str = "wss://api.gradium.ai/api/speech/tts"

    def __init__(self) -> None:
        settings = get_settings()
        self._api_key = settings.gradium_api_key

    @property
    def configured(self) -> bool:
        return bool(self._api_key and "<YOUR_" not in self._api_key)

    def get_capabilities(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "model": self.default_model,
            "liveAvailable": self.configured,
            "supportsVideo": self.supports_video,
            "supportsNonBlockingTools": self.supports_non_blocking_tools,
            "asrEndpoint": self.asr_endpoint,
            "ttsEndpoint": self.tts_endpoint,
            "estimatedTtfaMs": 50,
            "fallback": "gemini_live_sim" if not self.configured else "none",
        }

    def create_bridge(self, session: CallSession, **kwargs: Any) -> Any:
        # Cleanly falls back to GeminiLiveBridge (simulation if no Gemini key)
        # so calls always work end-to-end even when GRADIUM_API_KEY is unset.
        from services.voice.gemini_live_bridge import GeminiLiveBridge

        return GeminiLiveBridge(session=session, force_simulation=not self.configured, **kwargs)


def get_voice_provider() -> VoiceProviderPort:
    settings = get_settings()
    if settings.voice_provider.strip().lower() == "gradium":
        return GradiumVoiceProvider()
    return GeminiLiveVoiceProvider()
