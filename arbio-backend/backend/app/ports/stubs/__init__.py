"""In-process stub implementations for Baton service ports."""

from __future__ import annotations

from backend.app.ports.stubs.auth_stub import AuthStub
from backend.app.ports.stubs.notification_stub import NotificationStub
from backend.app.ports.stubs.permission_stub import PermissionStub

__all__ = [
    "AuthStub",
    "NotificationStub",
    "PermissionStub",
]
