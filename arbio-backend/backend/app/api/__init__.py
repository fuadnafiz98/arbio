from __future__ import annotations

from backend.app.api.admin import router as admin_router
from backend.app.api.guest import router as guest_router
from backend.app.api.metrics import router as metrics_router
from backend.app.api.property import router as property_router
from backend.app.api.sim import router as sim_router
from backend.app.api.vendor import router as vendor_router

DASHBOARD_AND_SIM_ROUTERS = (
    guest_router,
    admin_router,
    vendor_router,
    property_router,
    sim_router,
    metrics_router,
)

__all__ = [
    "DASHBOARD_AND_SIM_ROUTERS",
    "admin_router",
    "guest_router",
    "metrics_router",
    "property_router",
    "sim_router",
    "vendor_router",
]
