from __future__ import annotations

import os
from pathlib import Path

from packages.config import WORKSPACE_ROOT, Settings, get_settings, reset_settings_cache

BACKEND_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = BACKEND_ROOT / "config"

POLICY_STUB_PATH: Path = Path(
    os.getenv("POLICY_STUB_PATH", str(CONFIG_DIR / "policy.stub.json"))
)
VENDORS_SEED_PATH: Path = Path(
    os.getenv("VENDORS_SEED_PATH", str(CONFIG_DIR / "vendors.seed.json"))
)

AUTH_SERVICE_URL: str = os.getenv("AUTH_SERVICE_URL", "").strip()
PERMISSION_SERVICE_URL: str = os.getenv("PERMISSION_SERVICE_URL", "").strip()
NOTIFICATION_SERVICE_URL: str = os.getenv("NOTIFICATION_SERVICE_URL", "").strip()


def get_policy_stub_path() -> Path:
    override = os.getenv("POLICY_STUB_PATH", "").strip()
    return Path(override) if override else POLICY_STUB_PATH


def get_vendors_seed_path() -> Path:
    override = os.getenv("VENDORS_SEED_PATH", "").strip()
    return Path(override) if override else VENDORS_SEED_PATH


def get_auth_service_url() -> str:
    return os.getenv("AUTH_SERVICE_URL", AUTH_SERVICE_URL).strip()


def get_permission_service_url() -> str:
    return os.getenv("PERMISSION_SERVICE_URL", PERMISSION_SERVICE_URL).strip()


def get_notification_service_url() -> str:
    return os.getenv("NOTIFICATION_SERVICE_URL", NOTIFICATION_SERVICE_URL).strip()


def get_jwt_secret() -> str:
    return os.getenv("JWT_SECRET", "").strip()


__all__ = [
    "AUTH_SERVICE_URL",
    "BACKEND_ROOT",
    "CONFIG_DIR",
    "NOTIFICATION_SERVICE_URL",
    "PERMISSION_SERVICE_URL",
    "POLICY_STUB_PATH",
    "Settings",
    "VENDORS_SEED_PATH",
    "WORKSPACE_ROOT",
    "get_auth_service_url",
    "get_jwt_secret",
    "get_notification_service_url",
    "get_permission_service_url",
    "get_policy_stub_path",
    "get_settings",
    "get_vendors_seed_path",
    "reset_settings_cache",
]
