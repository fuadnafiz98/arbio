from __future__ import annotations

from typing import Any

from services.voice.provider import (
    GeminiLiveVoiceProvider,
    GradiumVoiceProvider,
    VoiceProviderPort,
    get_voice_provider,
)

# Teammate compatibility alias
GradiumClient = GradiumVoiceProvider


def get_gradium_provider() -> GradiumVoiceProvider:
    """Return a configured ``GradiumVoiceProvider`` instance (falls back cleanly when unset)."""
    return GradiumVoiceProvider()


def get_voice_capabilities() -> dict[str, Any]:
    """Return active voice provider capability metadata."""
    return get_voice_provider().get_capabilities()


__all__ = [
    "GeminiLiveVoiceProvider",
    "GradiumClient",
    "GradiumVoiceProvider",
    "VoiceProviderPort",
    "get_gradium_provider",
    "get_voice_capabilities",
    "get_voice_provider",
]
