from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class CaseQueueLock:
    """Per-key serial execution lock for Baton reservations and cases.

    Ensures concurrent messages, voice notes, photo uploads, and live call turns
    for the same reservation or case execute strictly serially without race
    conditions on Case File state, speaker locks, or Gemini interaction chains.
    """

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._waiters: dict[str, int] = {}
        self._guard = asyncio.Lock()

    async def _get_or_create_lock(self, key: str) -> asyncio.Lock:
        async with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            self._waiters[key] = self._waiters.get(key, 0) + 1
            return lock

    async def _release_ref(self, key: str, lock: asyncio.Lock) -> None:
        async with self._guard:
            remaining = self._waiters.get(key, 1) - 1
            if remaining <= 0:
                self._waiters.pop(key, None)
                if self._locks.get(key) is lock and not lock.locked():
                    self._locks.pop(key, None)
            else:
                self._waiters[key] = remaining

    @asynccontextmanager
    async def acquire(self, key: str) -> AsyncIterator[None]:
        """Acquire exclusive serial execution for ``key`` (reservation or case ID)."""
        if not key:
            raise ValueError("CaseQueueLock key must be a non-empty string")
        lock = await self._get_or_create_lock(key)
        try:
            async with lock:
                yield
        finally:
            await self._release_ref(key, lock)

    def is_locked(self, key: str) -> bool:
        lock = self._locks.get(key)
        return bool(lock and lock.locked())

    def active_keys(self) -> list[str]:
        return [k for k, lock in self._locks.items() if lock.locked()]


_DEFAULT_QUEUE_LOCK: CaseQueueLock | None = None


def get_case_queue_lock() -> CaseQueueLock:
    global _DEFAULT_QUEUE_LOCK
    if _DEFAULT_QUEUE_LOCK is None:
        _DEFAULT_QUEUE_LOCK = CaseQueueLock()
    return _DEFAULT_QUEUE_LOCK
