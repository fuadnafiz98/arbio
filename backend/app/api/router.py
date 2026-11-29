"""All API routers, mounted under /api/v1 (plan section 24)."""

from fastapi import APIRouter

from app.api import (
    admin,
    cases,
    events,
    facts,
    feedback,
    findings,
    guest,
    inventory,
    metrics,
    ontology,
    planning,
    playbooks,
    property,
    replies,
    sim,
    stream,
    tasks,
    tickets,
    uploads,
    vendor,
    vendors,
)
from app.api.ui.router import router as ui_router
from app.api.ui.voice import socket_router

api_router = APIRouter()
for module in (
    events,
    uploads,
    guest,
    vendor,
    vendors,
    property,
    admin,
    cases,
    tickets,
    replies,
    playbooks,
    tasks,
    planning,
    findings,
    facts,
    inventory,
    ontology,
    feedback,
    metrics,
    stream,
    sim,
):
    api_router.include_router(module.router)

api_router.include_router(ui_router)
api_router.include_router(socket_router)
