from __future__ import annotations

import pytest
import pytest_asyncio

from packages.config import reset_settings_cache
from packages.storage.event_bus import reset_event_bus
from packages.storage.repository import BatonRepository, reset_repository


@pytest_asyncio.fixture
async def repo(monkeypatch: pytest.MonkeyPatch):
    """Fresh, isolated, seeded BatonRepository using memory backend for deterministic tests."""
    monkeypatch.setenv("STORAGE_BACKEND", "memory")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    monkeypatch.setenv("AIKIDO_BLOCK", "true")
    reset_settings_cache()
    reset_repository()
    reset_event_bus()

    repository = BatonRepository()
    await repository.initialize(seed=True)
    yield repository
    await repository.close()
    reset_repository()
    reset_event_bus()
    reset_settings_cache()


@pytest.fixture
def env_clean(monkeypatch: pytest.MonkeyPatch):
    """Ensure clean test env settings for FastAPI TestClient / ASGI tests."""
    monkeypatch.setenv("STORAGE_BACKEND", "memory")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    monkeypatch.setenv("AIKIDO_BLOCK", "true")
    reset_settings_cache()
    reset_repository()
    reset_event_bus()
    yield
    reset_repository()
    reset_event_bus()
    reset_settings_cache()
