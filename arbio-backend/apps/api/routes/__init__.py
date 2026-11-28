from __future__ import annotations

from apps.api.routes.analytics import router as analytics_router
from apps.api.routes.bootstrap import router as bootstrap_router
from apps.api.routes.cases import router as cases_router
from apps.api.routes.conversations import router as conversations_router
from apps.api.routes.health import router as health_router
from apps.api.routes.locks import router as locks_router
from apps.api.routes.stream import router as stream_router
from apps.api.routes.stt import router as stt_router
from apps.api.routes.voice import router as voice_router

ALL_ROUTERS = (
    health_router,
    bootstrap_router,
    stream_router,
    conversations_router,
    cases_router,
    locks_router,
    voice_router,
    stt_router,
    analytics_router,
)

__all__ = [
    "ALL_ROUTERS",
    "analytics_router",
    "bootstrap_router",
    "cases_router",
    "conversations_router",
    "health_router",
    "locks_router",
    "stream_router",
    "stt_router",
    "voice_router",
]
