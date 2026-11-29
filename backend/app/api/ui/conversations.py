"""Headerless browser actions backed by the native inbox and guest intake."""

import asyncio
import base64
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.datastructures import UploadFile

from app.api import cases as native_cases
from app.api import guest, uploads
from app.api.deps import ApiError, get_services
from app.api.ui import mappers, read, schema
from app.api.ui.identity import guest_claims, staff_claims
from app.assist.panel import assist_turn, current_items
from app.cases.service import ensure_case
from app.db import models as db
from app.db.session import Row
from app.events.envelope import Attachment
from app.services import Services

router = APIRouter()
Svc = Annotated[Services, Depends(get_services)]
TURN_TIMEOUT = 25
VOICE_TURN_TIMEOUT = 60
TURN_RESULT_EVENTS = ("case.emergency_alert", "turn.completed")


class InlinePhoto(schema.CamelModel):
    filename: str | None = None
    mime_type: str
    data_base64: str = Field(max_length=(uploads.MAX_BYTES + 2) // 3 * 4)


class GuestMessageBody(schema.CamelModel):
    attachments: list[InlinePhoto] = Field(default_factory=list, max_length=8)
    body: str = Field(default="", max_length=4000)


class StaffReplyBody(schema.CamelModel):
    body: str = Field(min_length=1, max_length=4000)
    sender_name: str = "Lena Hartmann"


class ConsentBody(schema.CamelModel):
    reservation_resource_id: str
    kind: Literal["entry", "move", "fallback_booking", "contact"]
    terms_summary: str
    attended_only: bool = False


async def stay_for(services: Services, reservation_id: str) -> Row:
    async with services.db.tx() as tx:
        stay = await tx.get(db.reservations, reservation_id)
    if stay is None:
        raise ApiError(404, "not_found", "Reservation unavailable")
    return stay


async def _wait_for_turn(services: Services, event_id: int, *, wait_seconds: float) -> list[int]:
    queue = services.bus.subscribe()
    try:
        async with services.db.tx() as tx:
            event = await tx.get(db.events, event_id)
        for item in reversed(services.bus.recent("case.emergency_alert", limit=2000)):
            if event_id in item.body["event_ids"]:
                return list(item.body["event_ids"])
        if event and event["status"] in ("done", "failed", "unlinked"):
            for item in services.bus.recent("turn.completed", limit=2000):
                if event_id in item.body["event_ids"]:
                    return item.body["event_ids"]
            return [event_id]
        async with asyncio.timeout(wait_seconds):
            while True:
                item = await queue.get()
                if item.type in TURN_RESULT_EVENTS and event_id in item.body["event_ids"]:
                    return list(item.body["event_ids"])
    except TimeoutError:
        return [event_id]
    finally:
        services.bus.unsubscribe(queue)


async def submit(
    services: Services,
    stay: Row,
    body: guest.GuestMessageIn,
    *,
    modality: Literal["voice_note", "audio_call_transcript", "video_call_transcript"] | None = None,
) -> schema.GuestMessageResponse:
    accepted = await guest.submit_message(
        body,
        guest_claims(stay),
        services,
        reservation_id=stay["resource_id"],
        modality=modality,
    )
    acknowledgment_id = accepted["acknowledgment_id"]
    live_call = modality in {"audio_call_transcript", "video_call_transcript"}
    event_ids = (
        await _wait_for_turn(
            services,
            accepted["event_id"],
            wait_seconds=VOICE_TURN_TIMEOUT if live_call else TURN_TIMEOUT,
        )
        if live_call or not acknowledgment_id
        else []
    )
    async with services.db.tx() as tx:
        incoming = await tx.get(db.messages, accepted["message_id"])
        conv = await tx.get(db.conversations, incoming["conversation_id"])
        case = await tx.get(db.cases, incoming["case_id"]) if incoming["case_id"] else None
        emergency = await tx.first(
            tx.select(
                db.messages,
                db.messages.c.conversation_id == conv["id"],
                db.messages.c.event_id.in_(event_ids),
                db.messages.c.category == "alert",
                db.messages.c.idem_key.startswith("emergency:"),
            ).order_by(db.messages.c.id)
        )
        outgoing = emergency
        if outgoing is None and event_ids:
            outgoing = await tx.first(
                tx.select(
                    db.messages,
                    db.messages.c.conversation_id == conv["id"],
                    db.messages.c.sender_type == "agent",
                    db.messages.c.event_id.in_(event_ids),
                    db.messages.c.reply_draft_id.isnot(None),
                ).order_by(db.messages.c.id)
            )
        if outgoing is None and acknowledgment_id:
            outgoing = await tx.get(db.messages, acknowledgment_id)
        return schema.GuestMessageResponse(
            guest_message=mappers.message(incoming, conv),
            ai_reply=mappers.message(outgoing, conv)
            if outgoing and guest._visible(outgoing, services.now())
            else None,
            emergency_reply=mappers.message(emergency, conv) if emergency else None,
            case=await read.case_record(tx, case) if case else None,
            copilot_card=await read.card(tx, services, conv, case) if case else None,
            escalated_to_human=bool(case and case["mode"] == "person"),
        )


@router.post("/conversations/{reservation_id}/messages", response_model=schema.GuestMessageResponse)
async def post_guest_message(reservation_id: str, request: Request, services: Svc) -> dict:
    stay = await stay_for(services, reservation_id)
    attachments = []
    try:
        if request.headers.get("content-type", "").startswith("multipart/form-data"):
            async with request.form(max_files=8, max_fields=4) as form:
                payload = GuestMessageBody(body=form.get("body") or "")
                for file in form.getlist("files"):
                    if not isinstance(file, UploadFile):
                        raise ApiError(400, "bad_file", "Expected an uploaded file")
                    stored = await uploads.upload(file, services, guest_claims(stay))
                    attachments.append(Attachment(**stored, description=file.filename))
        else:
            payload = GuestMessageBody.model_validate(await request.json())
            for photo in payload.attachments:
                try:
                    data = base64.b64decode(photo.data_base64, validate=True)
                except ValueError as exc:
                    raise ApiError(400, "bad_file", "Invalid base64 photo") from exc
                stored = await uploads.store_photo(
                    services, guest_claims(stay), data, photo.mime_type
                )
                attachments.append(Attachment(**stored, description=photo.filename))
    except ValueError as exc:
        raise ApiError(
            400, "invalid_body", "Expected a message body up to 4000 characters"
        ) from exc
    body = payload.body.strip()
    if not body and not attachments:
        raise ApiError(400, "invalid_body", "Message body or photo is required")
    result = await submit(
        services,
        stay,
        guest.GuestMessageIn(
            text=body or "[Photo attachment]",
            attachments=attachments,
            idem_key=request.headers.get("Idempotency-Key", "")[:200] or None,
        ),
    )
    return read.public_payload(services, result)


@router.post(
    "/conversations/{conversation_id}/agent-reply", response_model=schema.AgentReplyResponse
)
async def post_agent_reply(
    conversation_id: str, body: StaffReplyBody, request: Request, services: Svc
):
    async with services.db.tx() as tx:
        conv = await read.conversation_row(tx, conversation_id)
        claims = await staff_claims(tx, services, body.sender_name)
        case = await read.current_case(tx, conv)
        if not case or case["status"] != "open":
            case, _ = await ensure_case(
                tx,
                services,
                reservation_id=conv["reservation_id"],
                sender_type=conv["counterpart_type"],
                sender_ref=conv["counterpart_ref"],
            )
    text = body.body.strip()
    if not text:
        raise ApiError(422, "invalid_body", "Reply text is required")
    if case["mode"] != "person":
        await native_cases.takeover(case["id"], services, claims)
    try:
        result = await native_cases.staff_message(
            case["id"],
            native_cases.StaffMessageBody(text=text),
            services,
            claims,
            idempotency_key=request.headers.get("Idempotency-Key"),
        )
    except ApiError as exc:
        if exc.detail["code"] not in ("checks_failed", "credential_in_text"):
            raise
        checks = exc.detail["details"].get("checks") or []
        reasons = [
            check.get("detail") or check["name"]
            for check in checks
            if not check.get("passed", True)
        ]
        check = schema.ClaimCheckResult(
            passed=False,
            blocked=True,
            refused_reasons=reasons or [exc.detail["message"]],
        )
        payload = read.public_payload(
            services, schema.AgentReplyResponse(blocked=True, claim_check=check)
        )
        services.bus.publish(
            "ui.claim.warning",
            conv["id"],
            "Staff reply held",
            services.now(),
            payload={"conversationId": mappers.external_id(conv), **payload["claimCheck"]},
        )
        return JSONResponse(payload, status_code=400)
    async with services.db.tx() as tx:
        message = await tx.get(db.messages, result["message_id"])
    return read.public_payload(
        services,
        schema.AgentReplyResponse(
            message=mappers.message(message, conv),
            claim_check=schema.ClaimCheckResult(),
        ),
    )


@router.post("/conversations/{conversation_id}/copilot-draft", response_model=schema.CopilotCard)
async def post_copilot(conversation_id: str, services: Svc) -> dict:
    async with services.db.tx() as tx:
        await staff_claims(tx, services)
        conv = await read.conversation_row(tx, conversation_id)
        case = await read.current_case(tx, conv)
        if case is None and conv["reservation_id"]:
            case, _ = await ensure_case(tx, services, reservation_id=conv["reservation_id"])
        items = await current_items(tx, case["id"]) if case else {}
    if case and items.get("next_action") is None:
        await assist_turn(services, case["id"], [])
    async with services.db.tx() as tx:
        return read.public_payload(services, await read.card(tx, services, conv, case))


@router.post("/conversations/{conversation_id}/read", response_model=schema.Conversation)
async def post_read(conversation_id: str, services: Svc) -> dict:
    async with services.db.tx() as tx:
        await staff_claims(tx, services)
        conv = await read.conversation_row(tx, conversation_id)
        last_id = await tx.scalar(
            tx.select_cols(db.messages, sa.func.max(db.messages.c.id)).where(
                db.messages.c.conversation_id == conv["id"],
                db.messages.c.direction == "in",
            )
        )
        conv = await tx.one(
            tx.update(db.conversations, db.conversations.c.id == conv["id"])
            .values(
                staff_read_at=services.now(),
                staff_read_message_id=sa.func.greatest(
                    db.conversations.c.staff_read_message_id, last_id
                ),
            )
            .returning(db.conversations)
        )
        payload = await read.thread(tx, services, conv)
    services.bus.publish("conversation.updated", conv["id"], "Conversation read", services.now())
    return read.public_payload(services, payload)


class EntryConsentAnswer(schema.CamelModel):
    reservation_resource_id: str
    answer: Literal["yes", "no"]


@router.post(
    "/cases/{case_id}/entry-consents/{decision_ticket_id}",
    response_model=schema.GuestEntryConsent,
)
async def post_entry_consent(
    case_id: int, decision_ticket_id: int, body: EntryConsentAnswer, services: Svc
) -> dict:
    stay = await stay_for(services, body.reservation_resource_id)
    async with services.db.tx() as tx:
        case = await tx.get(db.cases, case_id)
        decision = await tx.get(db.tickets, decision_ticket_id)
        if (
            case is None
            or case["reservation_id"] != stay["resource_id"]
            or decision is None
            or decision["case_id"] != case_id
            or decision["reservation_id"] != stay["resource_id"]
            or not read.is_entry_consent_card(decision)
        ):
            raise ApiError(404, "not_found", "Entry consent unavailable")
    await guest.answer_consent(
        decision_ticket_id,
        guest.ConsentAnswer(answer=body.answer, option_id=body.answer),
        guest_claims(stay),
        services,
    )
    async with services.db.tx() as tx:
        answered = await tx.get(db.tickets, decision_ticket_id)
        if answered is None:
            raise ApiError(404, "not_found", "Entry consent unavailable")
        return read.public_payload(services, await read.entry_consent_card(tx, services, answered))


@router.post("/cases/{case_id}/consent", response_model=schema.ConsentResponse)
async def post_consent(case_id: int, body: ConsentBody, services: Svc) -> dict:
    stay = await stay_for(services, body.reservation_resource_id)
    async with services.db.tx() as tx:
        case = await tx.get(db.cases, case_id)
        if case is None or case["reservation_id"] != stay["resource_id"]:
            raise ApiError(404, "not_found", "Case unavailable")
        decision = await tx.first(
            tx.select(
                db.tickets,
                db.tickets.c.type == "decision",
                db.tickets.c.kind == "guest_consent",
                db.tickets.c.owner_type == "guest",
                db.tickets.c.status == "open",
                db.tickets.c.reservation_id == stay["resource_id"],
                sa.or_(db.tickets.c.case_id == case_id, db.tickets.c.case_ids.any(case_id)),
                db.tickets.c.decision["consent_kind"].astext == body.kind,
                db.tickets.c.decision["repair_quote_update_id"].astext.is_(None),
            ).order_by(db.tickets.c.id.desc())
        )
    if decision is None:
        raise ApiError(409, "no_open_consent", "No matching consent request is open")
    await guest.answer_consent(
        decision["id"],
        guest.ConsentAnswer(answer="yes", option_id="yes"),
        guest_claims(stay),
        services,
    )
    async with services.db.tx() as tx:
        updated = await tx.get(db.cases, case_id)
        return read.public_payload(
            services,
            schema.ConsentResponse(
                consent=schema.GuestConsent(
                    id=str(decision["id"]),
                    reservation_resource_id=stay["resource_id"],
                    case_id=str(case_id),
                    kind=body.kind,
                    terms_summary=(decision["decision"] or {}).get("question") or decision["title"],
                    attended_only=bool((decision["decision"] or {}).get("attended_only")),
                    created_at=mappers.iso(services.now()),
                ),
                case=await read.case_record(tx, updated),
            ),
        )
