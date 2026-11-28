from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, WebSocket

from apps.api.deps import get_repo
from packages.domain.models import CamelModel
from services.stt.dictation import (
    RealtimeDictationBridge,
    build_domain_vocabulary,
    polish_transcript_with_context,
    transcribe_dictation,
)

router = APIRouter(tags=["stt"])


class PolishTranscriptBody(CamelModel):
    raw_text: str
    source_text: str = ""
    field_type: str = "freeform"
    role: str = "guest"
    reservation_id: str | None = None
    unit_id: str | None = None
    case_id: str | None = None
    conversation_id: str | None = None
    location_hint: str | None = None
    lat: float | None = None
    lng: float | None = None
    language: str = "auto"
    extra_vocabulary: list[str] | None = None


@router.post("/stt/transcribe")
async def stt_transcribe(
    audio: UploadFile = File(...),
    source_text: str = Form(default="", alias="sourceText"),
    mode: Literal["smart", "verbatim"] = Form(default="smart"),
    context_polish: bool = Form(default=True, alias="contextPolish"),
    save_audio: bool = Form(default=False, alias="saveAudio"),
    language_hints: str | None = Form(default=None, alias="languageHints"),
    role: str = Form(default="guest"),
    reservation_id: str | None = Form(default=None, alias="reservationId"),
    unit_id: str | None = Form(default=None, alias="unitId"),
    case_id: str | None = Form(default=None, alias="caseId"),
    conversation_id: str | None = Form(default=None, alias="conversationId"),
    location_hint: str | None = Form(default=None, alias="locationHint"),
    lat: float | None = Form(default=None),
    lng: float | None = Form(default=None),
    field_type: str = Form(default="freeform", alias="fieldType"),
    extra_vocabulary: str | None = Form(default=None, alias="extraVocabulary"),
    transcript_hint: str | None = Form(default=None, alias="transcriptHint"),
) -> dict[str, Any]:
    """Universal Speech-to-Text & Smart Voice Editing endpoint for any input box across the app.

    Powered by ``gemini-3.5-transcribe`` (``smart`` mode + ``custom_vocabulary`` + ``source_text``)
    and optional ``gemini-4-neon`` context-aware entity/self-correction polish.
    Set ``saveAudio=true`` to persist the recording and return ``audioUrl``; leave ``false`` to discard audio.
    """
    raw_audio = await audio.read()
    if not raw_audio:
        raise HTTPException(status_code=400, detail="Empty audio upload")

    parsed_langs: list[str] | None = None
    if language_hints:
        try:
            cand = json.loads(language_hints)
            parsed_langs = [str(x) for x in cand] if isinstance(cand, list) else [str(cand)]
        except json.JSONDecodeError:
            parsed_langs = [x.strip() for x in language_hints.split(",") if x.strip()]

    parsed_extra_vocab: list[str] | None = None
    if extra_vocabulary:
        try:
            cand = json.loads(extra_vocabulary)
            parsed_extra_vocab = [str(x) for x in cand] if isinstance(cand, list) else [str(cand)]
        except json.JSONDecodeError:
            parsed_extra_vocab = [x.strip() for x in extra_vocabulary.split(",") if x.strip()]

    repo = get_repo()
    return await transcribe_dictation(
        raw_audio,
        filename=audio.filename or "dictation.webm",
        mime_type=audio.content_type or "audio/webm",
        source_text=source_text,
        mode=mode,
        context_polish=context_polish,
        save_audio=save_audio,
        language_hints=parsed_langs,
        role=role,
        reservation_id=reservation_id,
        unit_id=unit_id,
        case_id=case_id,
        conversation_id=conversation_id,
        location_hint=location_hint,
        lat=lat,
        lng=lng,
        field_type=field_type,
        extra_vocabulary=parsed_extra_vocab,
        transcript_hint=transcript_hint,
        repo=repo,
    )


@router.post("/stt/polish")
async def stt_polish(payload: PolishTranscriptBody) -> dict[str, Any]:
    """Context-aware polish & voice-edit resolver for rambling/self-correcting transcripts."""
    repo = get_repo()
    vocab = await build_domain_vocabulary(
        repo,
        role=payload.role,
        reservation_id=payload.reservation_id,
        unit_id=payload.unit_id,
        case_id=payload.case_id,
        location_hint=payload.location_hint,
        extra_terms=payload.extra_vocabulary,
    )
    return await polish_transcript_with_context(
        payload.raw_text,
        source_text=payload.source_text,
        field_type=payload.field_type,
        role=payload.role,
        reservation_id=payload.reservation_id,
        unit_id=payload.unit_id,
        case_id=payload.case_id,
        conversation_id=payload.conversation_id,
        location_hint=payload.location_hint,
        lat=payload.lat,
        lng=payload.lng,
        vocabulary=vocab,
        language=payload.language,
        repo=repo,
    )


@router.get("/stt/vocabulary")
async def stt_vocabulary(
    role: str = Query(default="guest"),
    reservation_id: str | None = Query(default=None, alias="reservationId"),
    unit_id: str | None = Query(default=None, alias="unitId"),
    case_id: str | None = Query(default=None, alias="caseId"),
) -> dict[str, Any]:
    """Inspect the active HR3/HR8-scoped custom vocabulary biased into Gemini 3.5 Transcribe."""
    repo = get_repo()
    vocab = await build_domain_vocabulary(
        repo,
        role=role,
        reservation_id=reservation_id,
        unit_id=unit_id,
        case_id=case_id,
    )
    return {
        "role": role,
        "count": len(vocab),
        "vocabulary": vocab,
    }


@router.websocket("/stt/live")
async def stt_live_websocket(
    websocket: WebSocket,
    role: str = Query(default="guest"),
    reservation_id: str | None = Query(default=None, alias="reservationId"),
    unit_id: str | None = Query(default=None, alias="unitId"),
    case_id: str | None = Query(default=None, alias="caseId"),
    conversation_id: str | None = Query(default=None, alias="conversationId"),
    location_hint: str | None = Query(default=None, alias="locationHint"),
    lat: float | None = Query(default=None),
    lng: float | None = Query(default=None),
    field_type: str = Query(default="freeform", alias="fieldType"),
    mode: Literal["SMART", "VERBATIM"] = Query(default="SMART"),
    save_audio: bool = Query(default=False, alias="saveAudio"),
    context_polish: bool = Query(default=True, alias="contextPolish"),
) -> None:
    """Universal Realtime Streaming Smart Dictation & Voice Editing WebSocket.

    Streams 16kHz mono PCM binary chunks (raw or `0x01`-prefixed) to
    ``gemini-3.5-transcribe-live`` (`mode="SMART"`, custom Arbio vocabulary, Hybrid VAD)
    and emits live ``interim``, cumulative replacement ``final``, and polished ``committed`` text!
    """
    bridge = RealtimeDictationBridge(
        repo=get_repo(),
        role=role,
        reservation_id=reservation_id,
        unit_id=unit_id,
        case_id=case_id,
        conversation_id=conversation_id,
        location_hint=location_hint,
        lat=lat,
        lng=lng,
        field_type=field_type,
        mode=mode,
        save_audio=save_audio,
        context_polish=context_polish,
    )
    await bridge.handle_websocket(websocket)
