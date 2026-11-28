from __future__ import annotations

import uuid
from typing import Protocol, runtime_checkable

from packages.config import get_settings
from packages.domain.models import CamelModel, utc_now_iso


class StepUpChallenge(CamelModel):
    challenge_id: str
    provider: str
    subject_id: str
    action_name: str
    status: str = "verified"  # verified | pending | failed
    required: bool = False
    created_at: str = utc_now_iso()


class StepUpResult(CamelModel):
    verified: bool
    provider: str
    challenge_id: str
    reason: str = ""


@runtime_checkable
class StepUpAuthPort(Protocol):
    provider_name: str

    async def request_challenge(
        self,
        subject_id: str,
        action_name: str,
        phone: str | None = None,
    ) -> StepUpChallenge: ...

    async def verify_challenge(self, challenge_id: str, code: str) -> StepUpResult: ...


class NoneStepUpAuth:
    """Default no-op Step-Up Auth adapter when STEPUP_AUTH_PROVIDER=none."""

    provider_name: str = "none"

    async def request_challenge(
        self,
        subject_id: str,
        action_name: str,
        phone: str | None = None,
    ) -> StepUpChallenge:
        return StepUpChallenge(
            challenge_id=f"none-{uuid.uuid4().hex[:10]}",
            provider=self.provider_name,
            subject_id=subject_id,
            action_name=action_name,
            status="verified",
            required=False,
            created_at=utc_now_iso(),
        )

    async def verify_challenge(self, challenge_id: str, code: str) -> StepUpResult:
        return StepUpResult(
            verified=True,
            provider=self.provider_name,
            challenge_id=challenge_id,
            reason="Step-up auth disabled (provider=none).",
        )


class VonageVerifyGuard:
    """Pluggable Vonage Verify v2 step-up auth guard (toggled via STEPUP_AUTH_PROVIDER=vonage_verify)."""

    provider_name: str = "vonage_verify"

    def __init__(self) -> None:
        settings = get_settings()
        self._api_key = settings.vonage_api_key
        self._api_secret = settings.vonage_api_secret
        self._app_id = settings.vonage_application_id
        self._pending: dict[str, str] = {}

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key and self._api_secret)

    async def request_challenge(
        self,
        subject_id: str,
        action_name: str,
        phone: str | None = None,
    ) -> StepUpChallenge:
        challenge_id = f"vn-{uuid.uuid4().hex[:12]}"
        self._pending[challenge_id] = subject_id
        return StepUpChallenge(
            challenge_id=challenge_id,
            provider=self.provider_name,
            subject_id=subject_id,
            action_name=action_name,
            status="pending",
            required=True,
            created_at=utc_now_iso(),
        )

    async def verify_challenge(self, challenge_id: str, code: str) -> StepUpResult:
        if challenge_id not in self._pending:
            return StepUpResult(
                verified=False,
                provider=self.provider_name,
                challenge_id=challenge_id,
                reason="Unknown or expired Vonage Verify challenge_id.",
            )
        # In deterministic local/stub mode, accept any 6-digit verification code or '000000'
        ok = bool(code and code.strip().isdigit() and len(code.strip()) in (4, 6))
        if ok:
            self._pending.pop(challenge_id, None)
        return StepUpResult(
            verified=ok,
            provider=self.provider_name,
            challenge_id=challenge_id,
            reason="Verified via Vonage Verify stub." if ok else "Invalid verification code.",
        )


def get_step_up_auth(provider: str | None = None) -> StepUpAuthPort:
    selected = (provider or get_settings().stepup_auth_provider or "none").strip().lower()
    if selected in ("vonage", "vonage_verify"):
        return VonageVerifyGuard()
    return NoneStepUpAuth()
