from __future__ import annotations

from fastapi import FastAPI

from apps.api.server import create_app as create_core_app
from backend.app.api import DASHBOARD_AND_SIM_ROUTERS


def create_merged_app() -> FastAPI:
    """Build the unified Baton FastAPI app combining core ``apps.api.server`` routes
    with all teammate dashboard, simulated clock, and metrics routers under ``/api/v1``.
    """
    merged = create_core_app()
    for router in DASHBOARD_AND_SIM_ROUTERS:
        merged.include_router(router, prefix="/api/v1")
    return merged


# Alias for teammate conventions
create_app = create_merged_app
app = create_merged_app()

__all__ = ["app", "create_app", "create_merged_app"]
