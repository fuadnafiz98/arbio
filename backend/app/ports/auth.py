"""Auth port: users, tokens and second factor (plan section 25.2)."""

from typing import Literal, Protocol

from pydantic import BaseModel


class Verification(BaseModel):
    id: str
    status: Literal["pending", "passed", "failed", "expired"]
    channel: str | None = None
    masked_destination: str | None = None
    reservation_id: str | None = None


class User(BaseModel):
    sub: str
    name: str
    role: str
    team: str | None = None
    vendor_id: int | None = None
    worker_id: int | None = None
    property_ids: list[str] = []
    languages: list[str] = []


class AuthPort(Protocol):
    mode: str

    async def claims_from_token(self, token: str) -> dict: ...

    async def start_verification(
        self, reservation_id: str, reason: str, idem_key: str
    ) -> Verification: ...

    async def get_verification(self, verification_id: str) -> Verification: ...

    async def get_user(self, sub: str) -> User | None: ...
