"""Everything a request handler, the worker or the scheduler needs, built once."""

import asyncio
import os
import socket
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from app.clock import Clock
from app.db.session import Database
from app.events.stream import Bus
from app.ingest.redact import Redactor, Vault
from app.ports.auth import AuthPort
from app.ports.http.auth_http import AuthHttp
from app.ports.http.base import ServiceClient
from app.ports.http.notification_http import NotificationHttp
from app.ports.http.permission_http import PermissionHttp
from app.ports.notification import NotificationPort
from app.ports.permission import PermissionPort
from app.ports.stubs.auth_stub import AuthStub
from app.ports.stubs.notification_stub import NotificationStub
from app.ports.stubs.permission_stub import PermissionStub
from app.settings import Settings


@dataclass
class Services:
    settings: Settings
    db: Database
    clock: Clock
    vault: Vault
    bus: Bus
    auth: AuthPort
    permission: PermissionPort
    notification: NotificationPort
    http: httpx.AsyncClient
    llm: Any = None
    analytics: Any = None
    redactor: Redactor = field(default_factory=Redactor)
    worker_id: str = field(default_factory=lambda: f"{socket.gethostname()}:{os.getpid()}")
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    langfuse: Any = None

    @property
    def org(self):
        return self.db.org

    def now(self):
        return self.clock.now()


def build_services(settings: Settings, engine: AsyncEngine, http: httpx.AsyncClient) -> Services:
    from app.integrations.clickhouse import Analytics
    from app.llm.router import Router

    clock = Clock(simulated=settings.sim_mode)

    def client(url: Any) -> ServiceClient:
        token_url = (
            f"{str(settings.auth_base_url).rstrip('/')}/oauth/token"
            if settings.auth_base_url
            else None
        )
        return ServiceClient(
            str(url),
            http,
            token_url=token_url,
            client_id=settings.service_client_id,
            client_secret=settings.service_client_secret.get_secret_value()
            if settings.service_client_secret
            else None,
        )

    auth: AuthPort = (
        AuthHttp(client(settings.auth_base_url))
        if settings.auth_base_url
        else AuthStub(settings.pack_path)
    )
    permission: PermissionPort = (
        PermissionHttp(client(settings.permission_base_url))
        if settings.permission_base_url
        else PermissionStub(settings.config_path, clock.now)
    )
    notification: NotificationPort = (
        NotificationHttp(client(settings.notification_base_url))
        if settings.notification_base_url
        else NotificationStub()
    )
    services = Services(
        settings=settings,
        db=Database(engine, settings.organisation_id),
        clock=clock,
        vault=Vault(
            settings.credential_key.get_secret_value() if settings.credential_key else None
        ),
        bus=Bus(),
        auth=auth,
        permission=permission,
        notification=notification,
        http=http,
    )
    services.llm = Router(services)
    services.analytics = Analytics(settings, http)
    return services
