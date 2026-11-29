import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy.ext.asyncio import create_async_engine

from app.api.deps import error_response
from app.api.router import api_router
from app.health import (
    ClickHouseStatus,
    Health,
    PortModes,
    WorkerCounts,
    clickhouse_ready,
    oldest_event_wait,
    queue_depth,
)
from app.ontology.mcp import mcp_router
from app.settings import Settings
from app.tracing import langfuse_client, trace_operation


async def _restore_clock(services) -> None:
    """A restart in simulated mode resumes at the persisted simulated time."""
    from app.db.models import sim_state
    from app.replay.pack_loader import rebuild_redactor

    try:
        async with services.db.tx() as tx:
            row = await tx.get(sim_state, tx.org)
        if row and services.clock.simulated:
            services.clock.reset(row["now"])
        if row:
            await rebuild_redactor(services)
    except Exception:  # the database may not be migrated yet; /health reports it
        return


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    from app.services import build_services
    from app.tools.registry import load_all
    from app.voice.calls import Calls

    settings = Settings()
    engine = create_async_engine(
        settings.async_database_url,
        pool_pre_ping=True,
        connect_args={"server_settings": {"timezone": "UTC"}},
    )
    load_all()
    background: asyncio.Task | None = None
    try:
        async with httpx.AsyncClient() as client:
            services = build_services(settings, engine, client)
            app.state.settings = settings
            app.state.database = engine
            app.state.http = client
            app.state.services = services
            app.state.calls = Calls(services)
            try:
                with langfuse_client(settings) as tracer:
                    app.state.langfuse = tracer
                    services.langfuse = tracer
                    await _restore_clock(services)
                    if settings.run_background:
                        from app.events.worker import run_forever

                        await services.analytics.ensure_tables()
                        background = asyncio.create_task(run_forever(services))
                    try:
                        yield
                    finally:
                        app.state.calls.close()
                        if background:
                            background.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await background
                        from app.replies.pipeline import settle_scoring

                        await settle_scoring()  # after-send critic marks still being written
                        await services.analytics.flush()
            finally:
                await services.db.close_activity()
    finally:
        await engine.dispose()


app = FastAPI(title="Arbio Decision Engine", version="0.2.0", lifespan=lifespan)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    detail = (
        exc.detail
        if isinstance(exc.detail, dict)
        else {"code": "error", "message": str(exc.detail)}
    )
    return error_response(
        exc.status_code,
        detail.get("code", "error"),
        detail.get("message", ""),
        detail.get("details"),
    )


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    problems = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return error_response(422, "invalid_body", "Body failed validation", {"errors": problems})


async def _clickhouse_status(client: httpx.AsyncClient, settings: Settings) -> ClickHouseStatus:
    if not settings.clickhouse_enabled or settings.clickhouse_url is None:
        return "disabled"
    return "ok" if await clickhouse_ready(client, str(settings.clickhouse_url)) else "unavailable"


@app.get("/health", response_model=Health, include_in_schema=False)
@app.get("/api/v1/health", responses={503: {"model": Health}})
async def health(request: Request, response: Response) -> Health:
    state = request.app.state
    settings: Settings = state.settings
    tracer = state.langfuse if request.scope["path"] != "/health" else None
    with trace_operation(tracer, "service.health") as trace:
        depth, analytics = await asyncio.gather(
            queue_depth(state.database, settings.organisation_id),
            _clickhouse_status(state.http, settings),
        )
        wait_s = (
            await oldest_event_wait(state.database, settings.organisation_id, state.services.now())
            if depth is not None and depth > 0
            else (0.0 if depth == 0 else None)
        )
        ready = depth is not None and analytics != "unavailable"
        if not ready:
            response.status_code = 503
        result = Health(
            status="ok" if ready else "degraded",
            db="ok" if depth is not None else "unavailable",
            clickhouse=analytics,
            queue_depth=depth,
            oldest_event_wait_seconds=wait_s,
            workers=WorkerCounts(
                live=settings.workers_live, background=settings.workers_background
            ),
            clock_mode="simulated" if settings.sim_mode else "real",
            llm_cache_mode=settings.llm_cache_mode,
            ports=PortModes(
                auth=settings.port_mode("auth"),
                permission=settings.port_mode("permission"),
                notification=settings.port_mode("notification"),
            ),
        )
        trace.update(
            status=result.status, db=result.db, clickhouse=result.clickhouse, queue_depth=depth
        )
        return result


app.include_router(api_router, prefix="/api/v1")
app.include_router(mcp_router)
