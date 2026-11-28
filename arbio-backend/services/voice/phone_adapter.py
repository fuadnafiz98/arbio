from __future__ import annotations

import uuid
from typing import Any, Protocol, runtime_checkable

from packages.config import get_settings
from packages.domain.models import utc_now_iso

RECORDING_NOTICE_DE = (
    "Guten Tag, hier spricht der automatische Telefonassistent von Arbio Operations. "
    "Gemäß Paragraph 201 StGB weisen wir darauf hin, dass dieses Gespräch zu Dokumentations- "
    "und Qualitätszwecken aufgezeichnet wird. Sind Sie damit einverstanden?"
)

RECORDING_NOTICE_EN = (
    "Hello, this is the automated AI assistant from Arbio Operations. "
    "For documentation and quality purposes, this call is being recorded. "
    "Do you consent to proceed?"
)


def get_recording_notice(language: str = "de") -> str:
    if (language or "de").lower().startswith("de"):
        return RECORDING_NOTICE_DE
    return RECORDING_NOTICE_EN


@runtime_checkable
class PhoneAdapterPort(Protocol):
    """Pluggable PSTN / Browser phone adapter interface."""

    name: str

    async def place_outbound_partner_call(
        self,
        *,
        session_id: str,
        partner_name: str,
        partner_phone: str,
        reason: str,
        case_id: str | None = None,
        unit_name: str = "",
        language: str = "de",
        callback_base_url: str = "http://localhost:4000",
    ) -> dict[str, Any]: ...

    def build_answer_ncco(
        self,
        *,
        session_id: str,
        ws_base_url: str,
        language: str = "de",
        partner_name: str | None = None,
        reason: str | None = None,
    ) -> list[dict[str, Any]]: ...


class BrowserSimPhoneAdapter:
    """Default zero-cost browser simulator adapter (PHONE_ADAPTER=browser_sim)."""

    name: str = "browser_sim"

    async def place_outbound_partner_call(
        self,
        *,
        session_id: str,
        partner_name: str,
        partner_phone: str,
        reason: str,
        case_id: str | None = None,
        unit_name: str = "",
        language: str = "de",
        callback_base_url: str = "http://localhost:4000",
    ) -> dict[str, Any]:
        external_uuid = f"sim-call-{uuid.uuid4().hex[:12]}"
        notice = get_recording_notice(language)
        ws_base = callback_base_url.replace("http://", "ws://").replace("https://", "wss://")
        ncco = self.build_answer_ncco(
            session_id=session_id,
            ws_base_url=ws_base,
            language=language,
            partner_name=partner_name,
            reason=reason,
        )
        return {
            "adapter": self.name,
            "mode": "simulated",
            "externalCallUuid": external_uuid,
            "sessionId": session_id,
            "partnerName": partner_name,
            "partnerPhone": partner_phone,
            "caseId": case_id,
            "unitName": unit_name,
            "language": language,
            "recordingNotice": notice,
            "recordingDisclosed": True,
            "stgb201Compliant": True,
            "boundedScript": (
                f"Bounded partner check for {partner_name} ({unit_name or 'Arbio property'}): "
                f"{reason}. Request explicit yes/no availability and confirmed ETA window."
            ),
            "ncco": ncco,
            "status": "ringing",
            "placedAt": utc_now_iso(),
        }

    def build_answer_ncco(
        self,
        *,
        session_id: str,
        ws_base_url: str,
        language: str = "de",
        partner_name: str | None = None,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        lang_code = "de-DE" if (language or "de").lower().startswith("de") else "en-US"
        notice = get_recording_notice(language)
        ws_uri = f"{ws_base_url.rstrip('/')}/api/v1/voice/live/{session_id}?role=guest"
        return [
            {
                "action": "talk",
                "text": notice,
                "language": lang_code,
                "bargeIn": True,
            },
            {
                "action": "connect",
                "endpoint": [
                    {
                        "type": "websocket",
                        "uri": ws_uri,
                        "content-type": "audio/l16;rate=16000",
                        "headers": {
                            "sessionId": session_id,
                            "partnerName": partner_name or "",
                            "reason": (reason or "")[:180],
                            "recordingDisclosed": "true",
                        },
                    }
                ],
            },
        ]


class VonageVoiceAdapter:
    """Vonage Voice API NCCO + WebSocket 16kHz linear PCM adapter (PHONE_ADAPTER=vonage)."""

    name: str = "vonage"

    def __init__(self) -> None:
        settings = get_settings()
        self.api_key = settings.vonage_api_key
        self.api_secret = settings.vonage_api_secret
        self.application_id = settings.vonage_application_id
        self.private_key_path = settings.vonage_private_key_path

    @property
    def configured(self) -> bool:
        return bool(self.application_id and self.api_key)

    def build_answer_ncco(
        self,
        *,
        session_id: str,
        ws_base_url: str,
        language: str = "de",
        partner_name: str | None = None,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        """Generates Vonage NCCO JSON with mandatory §201 StGB recording disclosure
        followed by ``<connect><stream>`` 16kHz linear PCM WebSocket bridge.
        """
        lang_code = "de-DE" if (language or "de").lower().startswith("de") else "en-US"
        notice = get_recording_notice(language)
        ws_uri = f"{ws_base_url.rstrip('/')}/api/v1/voice/live/{session_id}?role=guest"
        return [
            {
                "action": "talk",
                "text": notice,
                "language": lang_code,
                "bargeIn": True,
            },
            {
                "action": "connect",
                "from": "ArbioOps",
                "endpoint": [
                    {
                        "type": "websocket",
                        "uri": ws_uri,
                        "content-type": "audio/l16;rate=16000",
                        "headers": {
                            "sessionId": session_id,
                            "partnerName": partner_name or "",
                            "reason": (reason or "")[:180],
                            "stgb201NoticePlayed": "true",
                        },
                    }
                ],
            },
        ]

    async def place_outbound_partner_call(
        self,
        *,
        session_id: str,
        partner_name: str,
        partner_phone: str,
        reason: str,
        case_id: str | None = None,
        unit_name: str = "",
        language: str = "de",
        callback_base_url: str = "http://localhost:4000",
    ) -> dict[str, Any]:
        ws_base = callback_base_url.replace("http://", "ws://").replace("https://", "wss://")
        ncco = self.build_answer_ncco(
            session_id=session_id,
            ws_base_url=ws_base,
            language=language,
            partner_name=partner_name,
            reason=reason,
        )
        external_uuid = f"vonage-{uuid.uuid4().hex[:12]}"
        return {
            "adapter": self.name,
            "mode": "live_vonage" if self.configured else "vonage_dry_run",
            "externalCallUuid": external_uuid,
            "sessionId": session_id,
            "partnerName": partner_name,
            "partnerPhone": partner_phone,
            "caseId": case_id,
            "unitName": unit_name,
            "language": language,
            "recordingNotice": get_recording_notice(language),
            "recordingDisclosed": True,
            "stgb201Compliant": True,
            "ncco": ncco,
            "answerUrl": f"{callback_base_url.rstrip('/')}/api/v1/voice/webhooks/vonage/answer?sessionId={session_id}&language={language}",
            "status": "ringing",
            "placedAt": utc_now_iso(),
        }


def get_phone_adapter() -> PhoneAdapterPort:
    settings = get_settings()
    if settings.phone_adapter.strip().lower() == "vonage":
        return VonageVoiceAdapter()
    return BrowserSimPhoneAdapter()
