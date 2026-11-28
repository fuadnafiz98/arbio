from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class VoiceProviderPort(Protocol):
    """Pluggable voice provider interface (Gemini Live default; optional Gradium)."""

    provider_name: str

    async def start_session(self, session_id: str, config: dict[str, Any]) -> dict[str, Any]: ...

    async def send_audio_chunk(self, session_id: str, pcm16k_bytes: bytes) -> None: ...

    async def end_session(self, session_id: str) -> None: ...


@runtime_checkable
class PhoneAdapterPort(Protocol):
    """Pluggable telephony adapter (browser_sim default; optional Vonage Voice PSTN)."""

    adapter_name: str

    async def dial_outbound(
        self, to_number: str, session_id: str, metadata: dict[str, Any]
    ) -> dict[str, Any]: ...

    async def hangup(self, external_call_uuid: str) -> bool: ...


@runtime_checkable
class StepUpAuthPort(Protocol):
    """Pluggable step-up 2FA adapter (none default; optional Vonage Verify)."""

    provider_name: str

    async def start_verification(self, target: str, reason: str) -> dict[str, Any]: ...

    async def check_verification(self, request_id: str, code: str) -> bool: ...


@runtime_checkable
class ChannelMessagingPort(Protocol):
    """Outbound guest delivery gateway (final egress where vault handles are swapped)."""

    async def deliver_message(
        self,
        reservation_id: str,
        channel: str,
        body: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


@runtime_checkable
class SmartLockPort(Protocol):
    """Smart lock provider adapter for health checks and remote unlock."""

    async def get_device_status(self, lock_id: str) -> dict[str, Any]: ...

    async def remote_unlock(self, lock_id: str, actor: str, reason: str) -> dict[str, Any]: ...
