from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from apps.api.deps import get_bus, get_repo, maybe_await
from packages.domain.models import CamelModel

router = APIRouter(tags=["conversations"])


class AgentReplyBody(CamelModel):
    body: str
    sender_name: str = "Lena Hartmann"


def _serialize_camel(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return obj.model_dump(by_alias=True)
    if isinstance(obj, dict):
        return {k: _serialize_camel(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_serialize_camel(item) for item in obj]
    return obj


async def _parse_message_request(
    request: Request,
) -> tuple[str, list[dict[str, Any]]]:
    content_type = (request.headers.get("content-type") or "").lower()
    attachments_raw: list[dict[str, Any]] = []
    body_text = ""

    if "multipart/form-data" in content_type:
        form = await request.form()
        body_text = str(form.get("body") or form.get("text") or "").strip()
        files = (
            list(form.getlist("files"))
            + list(form.getlist("file"))
            + list(form.getlist("attachments"))
        )
        for item in files:
            if hasattr(item, "read"):
                raw = await item.read()
                if not raw:
                    continue
                mime = getattr(item, "content_type", None) or "image/jpeg"
                orig_name = getattr(item, "filename", None) or "upload.jpg"
                attachments_raw.append(
                    {
                        "mimeType": mime,
                        "filename": orig_name,
                        "bytes": raw,
                    }
                )
    else:
        try:
            data = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON payload")
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Expected JSON object")
        body_text = str(data.get("body") or data.get("text") or "").strip()
        raw_atts = data.get("attachments") or []
        if isinstance(raw_atts, list):
            for att in raw_atts:
                if isinstance(att, dict):
                    attachments_raw.append(att)

    if not body_text and not attachments_raw:
        raise HTTPException(status_code=400, detail="Message body or attachment is required")
    return body_text, attachments_raw


@router.post("/conversations/{reservation_id}/messages")
async def post_guest_message(
    reservation_id: str,
    request: Request,
) -> dict[str, Any]:
    """Accept JSON `{body, attachments?}` OR `multipart/form-data` (`body`, `files`)
    and run Baton's full `intake -> decisions -> runtime -> frame -> interceptor` pipeline.
    """
    body_text, attachments_raw = await _parse_message_request(request)
    from services.intake.pipeline import get_intake_pipeline

    pipeline = get_intake_pipeline()
    try:
        result = await pipeline.handle_guest_message(
            reservation_id=reservation_id,
            body=body_text,
            attachments_raw=attachments_raw or None,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return _serialize_camel(result)


@router.post("/conversations/{reservation_id}/voice-notes")
async def post_voice_note(
    reservation_id: str,
    audio: UploadFile = File(...),
    want_audio_reply: bool = Form(default=False, alias="wantAudioReply"),
    transcript_hint: str | None = Form(default=None, alias="transcriptHint"),
) -> dict[str, Any]:
    """Accept `multipart/form-data` (`audio`, `wantAudioReply`, optional `transcriptHint`),
    transcribe via `gemini-3.5-transcribe`, run Baton pipeline, and optionally return TTS audio.
    """
    raw_audio = await audio.read()
    if not raw_audio:
        raise HTTPException(status_code=400, detail="Empty audio upload")

    mime = audio.content_type or "audio/webm"
    filename = audio.filename or "voice-note.webm"

    from services.intake.pipeline import get_intake_pipeline

    pipeline = get_intake_pipeline()
    try:
        result = await pipeline.handle_voice_note(
            reservation_id=reservation_id,
            audio_bytes=raw_audio,
            filename=filename,
            mime_type=mime,
            want_audio_reply=want_audio_reply,
            transcript_hint=transcript_hint,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return _serialize_camel(result)


@router.post("/conversations/{conversation_id}/agent-reply")
async def post_agent_reply(
    conversation_id: str,
    payload: AgentReplyBody,
) -> Any:
    """Human staff reply from `/inbox` — runs OutboundInterceptor in human mode
    (warns on unbacked claims, HARD-BLOCKS raw credential or cross-guest leaks,
    extracts human promises into `owed_items`, persists & broadcasts via SSE).
    """
    repo = get_repo()
    conv = await maybe_await(repo.get_conversation(conversation_id))
    if not conv:
        conv = await maybe_await(repo.get_conversation_by_reservation(conversation_id))
    if not conv:
        raise HTTPException(status_code=404, detail=f"Conversation not found: {conversation_id}")

    from services.intake.pipeline import get_intake_pipeline

    pipeline = get_intake_pipeline()
    try:
        result = await pipeline.handle_human_reply(
            conversation_id=conv.id,
            body=payload.body,
            sender_name=payload.sender_name,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    serialized = _serialize_camel(result)
    if serialized.get("blocked"):
        return JSONResponse(status_code=400, content=serialized)
    return serialized


@router.post("/conversations/{conversation_id}/copilot-draft")
async def generate_copilot_draft(conversation_id: str) -> dict[str, Any]:
    """Generate a fresh live 10-Second CopilotCard (`Owed / Do next / Don't / draftReply`)."""
    repo = get_repo()
    conv = await maybe_await(repo.get_conversation(conversation_id))
    if not conv:
        conv = await maybe_await(repo.get_conversation_by_reservation(conversation_id))
    if not conv:
        raise HTTPException(status_code=404, detail=f"Conversation not found: {conversation_id}")

    from services.intake.pipeline import get_intake_pipeline

    pipeline = get_intake_pipeline()
    try:
        card = await pipeline.generate_copilot_draft(conv.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return _serialize_camel(card)


@router.post("/conversations/{conversation_id}/read")
async def mark_conversation_read(conversation_id: str) -> dict[str, Any]:
    repo = get_repo()
    bus = get_bus()

    conv = await maybe_await(repo.mark_conversation_read(conversation_id))
    if not conv:
        alt = await maybe_await(repo.get_conversation_by_reservation(conversation_id))
        if alt:
            conv = await maybe_await(repo.mark_conversation_read(alt.id))
    if not conv:
        raise HTTPException(status_code=404, detail=f"Conversation not found: {conversation_id}")

    dumped = conv.model_dump(by_alias=True)
    await bus.publish("conversation.updated", dumped)
    return dumped
