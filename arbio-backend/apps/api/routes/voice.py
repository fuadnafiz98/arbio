from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket

from apps.api.deps import get_app_settings, get_calls, get_repo, maybe_await
from packages.domain.models import CallKind, CamelModel
from services.voice.phone_adapter import get_phone_adapter
from services.voice.provider import get_voice_provider

router = APIRouter(tags=["voice"])


class CreateVoiceSessionBody(CamelModel):
    reservation_id: str
    call_kind: CallKind = "ai_voice"
    initiated_by: Literal["guest", "operator", "agent"] = "guest"
    camera_enabled: bool = False
    operator_id: str | None = None
    case_id: str | None = None
    language: str | None = None


class AcceptVoiceSessionBody(CamelModel):
    operator_id: str = "Lena Hartmann"


class DeclineVoiceSessionBody(CamelModel):
    fallback_to_ai: bool = False


class HandoffVoiceSessionBody(CamelModel):
    reason: str = "guest_requested"
    operator_id: str = "Lena Hartmann"


class OutboundPartnerCallBody(CamelModel):
    partner_name: str
    partner_phone: str = "+49 30 000000"
    reason: str
    reservation_id: str = ""
    case_id: str | None = None
    unit_name: str = ""
    language: str = "de"


class EphemeralTokenBody(CamelModel):
    model: str = "gemini-3.8-live"


@router.post("/voice/sessions", status_code=201)
async def create_voice_session(
    payload: CreateVoiceSessionBody,
    request: Request,
) -> dict[str, Any]:
    calls = get_calls()
    session = await calls.create_session(
        reservation_id=payload.reservation_id,
        call_kind=payload.call_kind,
        initiated_by=payload.initiated_by,
        camera_enabled=payload.camera_enabled,
        operator_id=payload.operator_id,
        case_id=payload.case_id,
        language=payload.language,
    )
    scheme = "wss" if request.url.scheme == "https" else "ws"
    host = request.headers.get("host", "localhost:4000")
    role = "operator" if payload.initiated_by == "operator" else "guest"
    ws_url = f"{scheme}://{host}/api/v1/voice/live/{session.id}?role={role}"

    return {
        "sessionId": session.id,
        "wsUrl": ws_url,
        "status": session.status,
        "session": session.model_dump(by_alias=True),
        "provider": get_voice_provider().get_capabilities(),
    }


@router.get("/voice/sessions")
async def list_voice_sessions(
    active_only: bool = Query(default=False, alias="activeOnly"),
) -> list[dict[str, Any]]:
    calls = get_calls()
    sessions = calls.list_sessions(active_only=active_only)
    return [s.model_dump(by_alias=True) for s in sessions]


@router.get("/voice/sessions/{session_id}")
async def get_voice_session(session_id: str) -> dict[str, Any]:
    calls = get_calls()
    session = calls.get_session(session_id)
    if not session:
        repo = get_repo()
        session = await maybe_await(repo.get_call_session(session_id))
    if not session:
        raise HTTPException(status_code=404, detail=f"Call session not found: {session_id}")
    events = calls.get_events(session_id)
    return {
        "session": session.model_dump(by_alias=True),
        "events": [e.model_dump(by_alias=True) for e in events],
    }


@router.post("/voice/sessions/{session_id}/accept")
async def accept_voice_session(
    session_id: str,
    request: Request,
    payload: AcceptVoiceSessionBody | None = None,
) -> dict[str, Any]:
    body = payload or AcceptVoiceSessionBody()
    calls = get_calls()
    try:
        session = await calls.accept_session(session_id, operator_id=body.operator_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Call session not found: {session_id}")

    scheme = "wss" if request.url.scheme == "https" else "ws"
    host = request.headers.get("host", "localhost:4000")
    ws_url = f"{scheme}://{host}/api/v1/voice/live/{session.id}?role=operator"

    return {
        "sessionId": session.id,
        "wsUrl": ws_url,
        "status": session.status,
        "operatorId": session.operator_id,
        "copilotLive": True,
        "session": session.model_dump(by_alias=True),
    }


@router.post("/voice/sessions/{session_id}/decline")
async def decline_voice_session(
    session_id: str,
    payload: DeclineVoiceSessionBody | None = None,
) -> dict[str, Any]:
    body = payload or DeclineVoiceSessionBody()
    calls = get_calls()
    try:
        session = await calls.decline_session(session_id, fallback_to_ai=body.fallback_to_ai)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Call session not found: {session_id}")

    return {
        "sessionId": session.id,
        "status": session.status,
        "fallbackToAi": body.fallback_to_ai,
        "session": session.model_dump(by_alias=True),
    }


@router.post("/voice/sessions/{session_id}/handoff")
async def handoff_voice_session(
    session_id: str,
    payload: HandoffVoiceSessionBody | None = None,
) -> dict[str, Any]:
    body = payload or HandoffVoiceSessionBody()
    calls = get_calls()
    try:
        session = await calls.initiate_handoff(
            session_id,
            reason=body.reason,
            operator_id=body.operator_id,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Call session not found: {session_id}")

    return {
        "sessionId": session.id,
        "status": session.status,
        "operatorId": session.operator_id,
        "reason": body.reason,
        "session": session.model_dump(by_alias=True),
    }


@router.post("/voice/outbound-partner-call", status_code=201)
async def place_outbound_partner_call(
    payload: OutboundPartnerCallBody,
    request: Request,
) -> dict[str, Any]:
    """Place a bounded outbound partner call (e.g. S01 Haustechnik Kowalczyk / S04 HV Brandl)
    with mandatory §201 StGB recording disclosure.
    """
    calls = get_calls()
    adapter = get_phone_adapter()
    repo = get_repo()

    rsv_id = payload.reservation_id
    if not rsv_id:
        rsvs = await maybe_await(repo.list_reservations())
        if rsvs:
            rsv_id = rsvs[0].resource_id
        else:
            rsv_id = "rsv-partner-outbound"

    transport = "vonage_pstn" if adapter.name == "vonage" else "ws_relay"
    session = await calls.create_session(
        reservation_id=rsv_id,
        call_kind="outbound_partner",
        initiated_by="agent",
        camera_enabled=False,
        case_id=payload.case_id,
        language=payload.language,
        transport=transport,  # type: ignore[arg-type]
    )

    callback_base = str(request.base_url).rstrip("/")
    call_result = await adapter.place_outbound_partner_call(
        session_id=session.id,
        partner_name=payload.partner_name,
        partner_phone=payload.partner_phone,
        reason=payload.reason,
        case_id=payload.case_id,
        unit_name=payload.unit_name,
        language=payload.language,
        callback_base_url=callback_base,
    )
    session.external_call_uuid = call_result.get("externalCallUuid")
    return {
        **call_result,
        "session": session.model_dump(by_alias=True),
    }


@router.post("/voice/ephemeral-token")
async def issue_ephemeral_token(
    payload: EphemeralTokenBody | None = None,
) -> dict[str, Any]:
    body = payload or EphemeralTokenBody()
    from packages.models.gemini_live import create_ephemeral_token

    token_info = await create_ephemeral_token(model=body.model)
    return {
        "token": token_info["token"],
        "model": token_info["model"],
        "expiresAt": token_info["expires_at"],
        "newSessionExpiresAt": token_info["new_session_expires_at"],
        "mode": token_info["mode"],
        "apiVersion": token_info["api_version"],
    }


@router.api_route("/voice/webhooks/vonage/answer", methods=["GET", "POST"])
async def vonage_answer_webhook(
    request: Request,
    session_id: str = Query(default="call-inbound", alias="sessionId"),
    language: str = Query(default="de"),
    partner_name: str | None = Query(default=None, alias="partnerName"),
) -> list[dict[str, Any]]:
    """Returns Vonage NCCO JSON with mandatory §201 StGB recording notice +
    16kHz linear PCM WebSocket stream into ``services/voice``.
    """
    from services.voice.phone_adapter import VonageVoiceAdapter

    adapter = VonageVoiceAdapter()
    scheme = "wss" if request.url.scheme == "https" else "ws"
    host = request.headers.get("host", f"localhost:{get_app_settings().port}")
    ws_base = f"{scheme}://{host}"
    return adapter.build_answer_ncco(
        session_id=session_id,
        ws_base_url=ws_base,
        language=language,
        partner_name=partner_name,
    )


@router.websocket("/voice/live/{session_id}")
async def voice_live_websocket(
    websocket: WebSocket,
    session_id: str,
    role: Literal["guest", "operator"] = Query(default="guest"),
) -> None:
    calls = get_calls()
    await calls.handle_websocket(websocket, session_id=session_id, role=role)
