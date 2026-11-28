from __future__ import annotations

import inspect
from typing import Any

from packages.config import Settings, get_settings
from packages.storage.event_bus import SSEEventBus, get_event_bus
from services.voice.call_manager import CallManager, get_call_manager


async def maybe_await(val: Any) -> Any:
    if inspect.isawaitable(val):
        return await val
    return val


def get_app_settings() -> Settings:
    return get_settings()


def get_repo() -> Any:
    from packages.storage.repository import get_repository

    return get_repository()


def get_bus() -> SSEEventBus:
    return get_event_bus()


def get_calls() -> CallManager:
    return get_call_manager()


def get_pipeline() -> Any:
    from services.intake.pipeline import get_intake_pipeline

    return get_intake_pipeline()


def get_frame_gate() -> Any:
    from services.frame.gate import FrameGate

    return FrameGate(get_repo())


def get_outbound_interceptor() -> Any:
    from services.interceptor.outbound import OutboundInterceptor

    return OutboundInterceptor(get_repo())
