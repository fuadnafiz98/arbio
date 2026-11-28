"""Service port protocols for auth, permission/policy, and notifications."""

from __future__ import annotations

from backend.app.ports.auth import AuthPort
from backend.app.ports.notification import NotificationPort, NotificationRecord
from backend.app.ports.permission import PermissionDecision, PermissionPort

__all__ = [
    "AuthPort",
    "NotificationPort",
    "NotificationRecord",
    "PermissionDecision",
    "PermissionPort",
]
