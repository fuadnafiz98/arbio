"""The frontend's existing voice note and live call endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, WebSocket

from app.api.deps import ApiError, get_services
from app.api.guest import GuestMessageIn
from app.api.ui import read, schema
from app.api.ui.conversations import stay_for, submit
from app.api.ui.identity import guest_claims
from app.api.uploads import MAX_BYTES, store_upload
from app.services import Services
from app.voice import models
from app.voice.calls import Calls
from app.voice.socket import Connection

router = APIRouter()
Svc = Annotated[Services, Depends(get_services)]
AUDIO_TYPES = {"audio/wav", "audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/x-wav"}


class CreateCall(schema.CamelModel):
    reservation_id: str
    call_kind: Literal["ai_voice", "ai_video", "human_audio", "human_video"] = "ai_voice"
    initiated_by: Literal["guest", "operator"] = "guest"
    camera_enabled: bool = False
    operator_id: str | None = None
    case_id: str | None = None
    language: str | None = None


class AcceptCall(schema.CamelModel):
    operator_id: str | None = None


class DeclineCall(schema.CamelModel):
    fallback_to_ai: bool = False


class HandoffCall(schema.CamelModel):
    reason: Literal["guest_requested", "operator_takeover"] = "guest_requested"
    operator_id: str | None = None


class VoiceNoteResponse(schema.GuestMessageResponse):
    transcript: str
    ai_audio_url: str | None = None


def calls_for(request: Request) -> Calls:
    return request.app.state.calls


CallsDep = Annotated[Calls, Depends(calls_for)]


def call_response(
    session: schema.CallSession,
    services: Services,
    *,
    role: str | None = None,
    operator_token: str | None = None,
) -> dict:
    result = {
        "sessionId": session.id,
        "status": session.status,
        "operatorId": session.operator_id,
        "session": read.public_payload(services, session),
    }
    if role:
        result["wsUrl"] = f"/api/v1/voice/live/{session.id}?role={role}"
        if operator_token:
            result["wsUrl"] += f"&access={operator_token}"
    return result


@router.post("/voice/sessions", status_code=201)
async def create_session(body: CreateCall, calls: CallsDep, services: Svc) -> dict:
    stay = await stay_for(services, body.reservation_id)
    claims = (
        guest_claims(stay)
        if body.initiated_by == "guest"
        else await calls.operator(body.operator_id)
    )
    session = await calls.create(
        stay,
        claims,
        call_kind=body.call_kind,
        initiated_by=body.initiated_by,
        camera_enabled=body.camera_enabled,
        case_id=body.case_id,
        language=body.language,
    )
    return call_response(
        session,
        services,
        role=body.initiated_by,
        operator_token=calls.operator_token(session.id)
        if body.initiated_by == "operator"
        else None,
    )


@router.post("/voice/sessions/{session_id}/accept")
async def accept_session(
    session_id: str, calls: CallsDep, services: Svc, body: AcceptCall | None = None
) -> dict:
    session = await calls.accept(session_id, (body or AcceptCall()).operator_id)
    return {
        **call_response(
            session, services, role="operator", operator_token=calls.operator_token(session.id)
        ),
        "copilotLive": session.status == "active_human",
    }


@router.post("/voice/sessions/{session_id}/decline")
async def decline_session(
    session_id: str, calls: CallsDep, services: Svc, body: DeclineCall | None = None
) -> dict:
    fallback = (body or DeclineCall()).fallback_to_ai
    session = await calls.decline(session_id, fallback)
    return {**call_response(session, services), "fallbackToAi": session.status == "active_ai"}


@router.post("/voice/sessions/{session_id}/handoff")
async def handoff_session(
    session_id: str, calls: CallsDep, services: Svc, body: HandoffCall | None = None
) -> dict:
    body = body or HandoffCall()
    session = await calls.handoff(
        session_id, body.operator_id if body.reason == "operator_takeover" else None
    )
    return {**call_response(session, services), "reason": body.reason}


# WebSockets enforce the same demo mode at the socket entry point. The shared
# HTTP-only dependency on the UI router takes a Request and cannot run here.
socket_router = APIRouter()


@socket_router.websocket("/voice/live/{session_id}")
async def live(
    websocket: WebSocket,
    session_id: str,
    role: Literal["guest", "operator"] = "guest",
    access: str | None = None,
) -> None:
    calls: Calls = websocket.app.state.calls
    if calls.services.settings.auth_mode != "dev" or (
        role == "operator" and not calls.valid_operator_token(session_id, access)
    ):
        await websocket.close(code=4403)
        return
    try:
        await Connection(calls, websocket, session_id, role).run()
    except ApiError as exc:
        if exc.status_code not in (403, 404, 409):
            raise
        await websocket.close(code=4404)


@router.post("/conversations/{reservation_id}/voice-notes", response_model=VoiceNoteResponse)
async def voice_note(
    reservation_id: str,
    services: Svc,
    audio: Annotated[UploadFile, File()],
    want_audio_reply: Annotated[bool, Form(alias="wantAudioReply")] = False,
    transcript_hint: Annotated[str | None, Form(alias="transcriptHint", max_length=4000)] = None,
) -> dict:
    stay = await stay_for(services, reservation_id)
    mime = (audio.content_type or "").split(";", 1)[0]
    if mime not in AUDIO_TYPES:
        raise ApiError(415, "bad_type", "Expected an audio recording")
    data = await audio.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ApiError(413, "too_large", "At most 8 MB")
    if not data:
        raise ApiError(400, "empty_audio", "The recording is empty")
    transcript = await models.transcribe(services, data, mime, transcript_hint)
    if not transcript:
        raise ApiError(503, "transcription_unavailable", "The recording could not be transcribed")
    result = await submit(
        services, stay, GuestMessageIn(text=transcript[:4000]), modality="voice_note"
    )
    url = None
    if want_audio_reply and result.ai_reply:
        pcm = await models.synthesize(services, result.ai_reply.body)
        if pcm:
            stored = await store_upload(
                services, guest_claims(stay), models.as_wav(pcm), "audio/wav", ".wav"
            )
            url = stored["url"].replace("/api/v1/uploads/", "/api/v1/ui/media/", 1)
    return read.public_payload(
        services,
        VoiceNoteResponse(
            **result.model_dump(),
            transcript=result.guest_message.body,
            ai_audio_url=url,
        ),
    )
