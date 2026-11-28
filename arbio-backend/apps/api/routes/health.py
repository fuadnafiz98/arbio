from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from apps.api.deps import get_app_settings, get_repo, maybe_await
from packages.domain.models import utc_now_iso

router = APIRouter(tags=["health"])


@router.get("/health")
async def get_health() -> dict[str, Any]:
    settings = get_app_settings()
    postgres_status: dict[str, Any] | str = "memory"
    clickhouse_status: dict[str, Any] | str = "memory"

    try:
        repo = get_repo()
        health_fn = getattr(repo, "health", None) or getattr(repo, "check_health", None)
        if health_fn:
            info = await maybe_await(health_fn())
            if isinstance(info, dict):
                postgres_status = info.get("postgres", "ok")
                clickhouse_status = info.get("clickhouse", "ok")
        else:
            postgres_status = "ok" if settings.has_postgres else "memory"
            clickhouse_status = "ok" if settings.has_clickhouse else "memory"
    except Exception as exc:
        postgres_status = f"degraded: {exc}"
        clickhouse_status = "memory"

    return {
        "status": "ok",
        "postgres": postgres_status,
        "clickhouse": clickhouse_status,
        "aikido": {
            "enabled": True,
            "blocking": settings.aikido_block,
            "engine": "aikido-zen-python",
        },
        "models": {
            "geminiConfigured": settings.has_gemini,
            "tavilyConfigured": settings.has_tavily,
            "agent": settings.gemini_agent_model,
            "reasoning": settings.gemini_reasoning_model,
            "decision": settings.gemini_decision_model,
            "extractor": settings.gemini_extractor_model,
            "live": settings.gemini_live_model,
            "transcribe": settings.gemini_transcribe_model,
            "liveTranscribe": settings.gemini_live_transcribe_model,
            "liveTranslate": settings.gemini_live_translate_model,
            "tts": settings.gemini_tts_model,
            "voiceProvider": settings.voice_provider,
            "phoneAdapter": settings.phone_adapter,
        },
        "timestamp": utc_now_iso(),
    }
