"""All API routers, mounted under /api/v1 (plan section 24)."""

from fastapi import APIRouter

from app.api import (
    admin,
    cases,
    devices,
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
from app.operating_lessons.api import router as operating_lessons_router
from app.operator_copilot.router import router as operator_copilot_router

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
    devices,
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
api_router.include_router(operating_lessons_router)
api_router.include_router(operator_copilot_router)
