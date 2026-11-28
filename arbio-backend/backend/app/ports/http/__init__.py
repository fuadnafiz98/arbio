"""HTTP client adapters for external teammate/partner auth, permission, and notification services."""

from __future__ import annotations

from backend.app.ports.http.auth_http import AuthHttpClient
from backend.app.ports.http.notification_http import NotificationHttpClient
from backend.app.ports.http.permission_http import PermissionHttpClient

__all__ = [
    "AuthHttpClient",
    "NotificationHttpClient",
    "PermissionHttpClient",
]
