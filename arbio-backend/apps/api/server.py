from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from apps.api.routes import ALL_ROUTERS
from apps.api.security import AikidoSecurityMiddleware
from packages.config import get_settings


class SseSafeGZipMiddleware:
    """Compress JSON/text responses >= 1KB (e.g. ~85% smaller /bootstrap) without buffering SSE streams."""

    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not str(scope.get("path", "")).endswith("/stream"):
            await self.gzip(scope, receive, send)
            return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from packages.storage.repository import get_repository

    repo = get_repository()
    await repo.initialize(seed=True)
    # Pre-warm Gemini HTTP/2 client singletons on startup so first STT/AI call has 0 cold-start penalty
    settings = get_settings()
    if settings.has_gemini:
        try:
            from packages.models.gemini_blind_extractor import _get_warm_extractor_client
            from packages.models.gemini_decisions import _get_warm_v1beta_client
            from packages.models.gemini_interactions import _get_warm_v1_client
            from services.stt.dictation import _get_v1_client, _get_v1beta_client

            _get_v1_client(settings.gemini_api_key)
            _get_v1beta_client(settings.gemini_api_key)
            _get_warm_v1_client(settings.gemini_api_key)
            _get_warm_extractor_client(settings.gemini_api_key)
            _get_warm_v1beta_client(settings.gemini_api_key)
        except Exception:
            pass
    try:
        yield
    finally:
        await repo.close()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Baton Arbio Operations API",
        version="0.1.0",
        description=(
            "Partner-integrated FastAPI backend for Arbio operations with "
            "Unified Voice/Video Call Engine, 11-Step Baton Frame, Outbound Interceptor, "
            "and Aikido-style Runtime Security Firewall."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(SseSafeGZipMiddleware, minimum_size=1024)
    app.add_middleware(AikidoSecurityMiddleware)

    for router in ALL_ROUTERS:
        app.include_router(router, prefix="/api/v1")

    return app


app = create_app()
