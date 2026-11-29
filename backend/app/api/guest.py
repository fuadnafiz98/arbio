"""Guest dashboard (plan section 24.3).

Role ``guest``. The stay comes from the ``reservation_ids`` claim; another stay is a
404. Nothing here returns another guest's data, a property manager's information or
internal notes. ``GET /guest/access`` is the only endpoint that returns real codes.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    events,
    faults,
    messages,
    needs,
    reservations,
    ticket_links,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.events.envelope import Attachment, EventIn, internal
from app.events.queue import enqueue
from app.facts import store as fact_store
from app.feedback.intake import record_guest_not_solved
from app.identity.claims import GUEST, Claims
from app.identity.scope import guest_reservation, not_found
from app.ingest import credentials as vault_store
from app.ingest.redact import Scope, make_handle
from app.messages.acknowledgment import (
    ACKNOWLEDGMENT,
    ACKNOWLEDGMENT_TEMPLATES,
    prepare_acknowledgment,
)
from app.messages.store import add_inbound, conversation_for, guest_thread, send_outbound
from app.services import Services
from app.tickets.decisions import decide
from app.tickets.service import TicketError
from app.timeutil import DEFAULT_ZONE as BERLIN

router = APIRouter(prefix="/guest", tags=["guest"])

GuestClaims = Annotated[Claims, Depends(GUEST)]
Svc = Annotated[Services, Depends(get_services)]
RsvQuery = Annotated[str | None, Query(description="Needed when the guest has several stays")]


# --------------------------------------------------------------------------- helpers


async def _stay(tx: Tx, claims: Claims, reservation_id: str | None, *, lock: bool = False) -> Row:
    rid = guest_reservation(claims, reservation_id)
    stmt = tx.select(reservations, reservations.c.resource_id == rid)
    rsv = await tx.first(stmt.with_for_update() if lock else stmt)
    if rsv is None:
        raise not_found("reservation")
    return rsv


async def is_verified(tx: Tx, claims: Claims, reservation_id: str) -> bool:
    if claims.verified:
        return True
    fact = await fact_store.get_fact(tx, reservation_id, "guest_verified")
    return bool(fact and fact["value"] == "passed")


def _when(at: datetime) -> str:
    return at.astimezone(BERLIN).strftime("%a %d %b, %H:%M")


async def _need_tickets(tx: Tx, need_id: int) -> list[Row]:
    linked = await tx.scalars(
        tx.select_cols(ticket_links, ticket_links.c.ticket_id).where(
            ticket_links.c.subject_type == "need", ticket_links.c.subject_id == need_id
        )
    )
    return await tx.all(
        tx.select(
            tickets,
            sa.or_(tickets.c.need_id == need_id, tickets.c.id.in_(list(linked) or [0])),
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
        ).order_by(tickets.c.planned_at.nulls_last(), tickets.c.id)
    )


def status_text(need: Row, open_tickets: list[Row], fault: Row | None) -> tuple[str, Any]:
    """One plain sentence for the guest and the expected time. Never internal detail."""
    consent = [t for t in open_tickets if t["type"] == "decision" and t["owner_type"] == "guest"]
    if need["waiting_on"] == "guest" or consent:
        return "We are waiting for your answer before we go ahead.", None
    if fault and fault["eta_status"] == "confirmed" and fault["eta_at"]:
        return f"This should be fixed by {_when(fault['eta_at'])}.", fault["eta_at"]
    planned = [t for t in open_tickets if t["type"] == "job" and t["planned_at"]]
    if planned:
        at = planned[0]["planned_at"]
        return f"Someone is booked to come on {_when(at)}.", at
    if open_tickets:
        return "The right people are working on it, and we will update you.", None
    return "We are looking into this.", None


def _guest_options(options: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keep = ("id", "label", "text", "description", "unit_name")
    return [{k: o[k] for k in keep if k in o} for o in options]


# --------------------------------------------------------------------------- home


@router.get("")
async def home(claims: GuestClaims, services: Svc, reservation_id: RsvQuery = None) -> dict:
    async with services.db.tx() as tx:
        rsv = await _stay(tx, claims, reservation_id)
        rid = rsv["resource_id"]
        unit = await tx.get(units, rsv["unit_id"])
        open_cases = await tx.all(
            tx.select(cases, cases.c.reservation_id == rid, cases.c.status == "open").order_by(
                cases.c.id
            )
        )
        items = []
        for case in open_cases:
            rows = await tx.all(
                tx.select(needs, needs.c.case_id == case["id"], needs.c.status == "open").order_by(
                    needs.c.id
                )
            )
            for n in rows:
                fault = await tx.get(faults, n["fault_id"]) if n["fault_id"] else None
                text, expected = status_text(n, await _need_tickets(tx, n["id"]), fault)
                items.append(
                    {
                        "id": n["id"],
                        "title": n["summary"],
                        "status_text": text,
                        "expected_at": expected,
                        "next_update_at": case["next_update_due_at"],
                    }
                )
        consents = await tx.all(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.owner_type == "guest",
                tickets.c.reservation_id == rid,
                tickets.c.status == "open",
            ).order_by(tickets.c.id)
        )
        verified = await is_verified(tx, claims, rid)
    return jsonable(
        {
            "reservation_id": rid,
            "guest_first_name": rsv["guest_first_name"],
            "unit_name": unit["name"] if unit else None,
            "arrival": rsv["arrival_date"],
            "departure": rsv["departure_date"],
            "check_in_time": rsv["check_in_time"] or "15:00",
            "check_out_time": rsv["check_out_time"] or "11:00",
            "language": rsv["language"],
            "verified": verified,
            "items": items,
            "pending_consents": [
                {
                    "id": t["id"],
                    "question": (t["decision"] or {}).get("question") or t["title"],
                    "options": _guest_options((t["decision"] or {}).get("options") or []),
                    "decide_by": t["decide_by"],
                }
                for t in consents
            ],
        }
    )


# --------------------------------------------------------------------------- messages


def _visible(m: Row, now: datetime) -> bool:
    if m["held"] or m["delivery_status"] in ("scheduled", "held", "draft"):
        return False
    return m["scheduled_for"] is None or m["scheduled_for"] <= now


@router.get("/messages")
async def messages_list(
    claims: GuestClaims,
    services: Svc,
    reservation_id: RsvQuery = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: str | None = None,
) -> dict:
    now = services.now()
    async with services.db.tx() as tx:
        rsv = await _stay(tx, claims, reservation_id)
        rows = await guest_thread(tx, rsv["resource_id"])
    items = [
        {
            "id": m["id"],
            "at": m["at"],
            "direction": m["direction"],
            "sender_type": m["sender_type"],
            "sender_name": m["sender_name"],
            "text": m["text"],
            "language": m["language"],
            "attachments": m["attachments"],
        }
        for m in rows
        if _visible(m, now)
    ]
    return jsonable(page(items, limit, cursor))


class GuestMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    attachments: list[Attachment] = []
    idem_key: str | None = Field(default=None, max_length=200)


@router.post("/messages", status_code=202)
async def post_message(
    body: GuestMessageIn, claims: GuestClaims, services: Svc, reservation_id: RsvQuery = None
) -> dict:
    return await submit_message(body, claims, services, reservation_id=reservation_id)


async def submit_message(
    body: GuestMessageIn,
    claims: Claims,
    services: Services,
    *,
    reservation_id: str | None = None,
    modality: Literal["voice_note", "audio_call_transcript", "video_call_transcript"] | None = None,
) -> dict:
    now = services.now()
    async with services.db.tx() as tx:
        rsv = await _stay(tx, claims, reservation_id, lock=True)
        rid = rsv["resource_id"]
        idem = f"dashboard:{rid}:{body.idem_key or uuid.uuid4().hex}"
        existing = await tx.first(tx.select(messages, messages.c.idem_key == idem))
        if existing is not None:
            event = await tx.one(
                tx.select(events, events.c.dedupe_key == f"dashboard:{existing['id']}")
            )
            acknowledgment_id = await tx.scalar(
                tx.select_cols(messages, messages.c.id).where(
                    messages.c.event_id == event["id"], messages.c.category == ACKNOWLEDGMENT
                )
            )
            return {
                "message_id": existing["id"],
                "event_id": event["id"],
                "acknowledgment_id": acknowledgment_id,
                "status": "queued",
                "duplicate": True,
            }
        unit = await tx.get(units, rsv["unit_id"])
        # Codes a guest types are taken out before anything is stored (section 7).
        text, found = services.redactor.scrub(
            body.text, Scope(rid, rsv["unit_id"], unit["property_id"] if unit else None)
        )
        for f in found:
            if f.scope_type:
                await vault_store.register(
                    tx, services.vault, f, source_ref=f"msg:{idem}", source_at=now
                )
            services.redactor.remember(f.value, f.handle)
        conv = await conversation_for(tx, reservation_id=rid)
        acknowledgment = (
            await prepare_acknowledgment(tx, services, rsv, text or "")
            if modality is None
            else None
        )
        case, language = acknowledgment or (None, None)
        case_id = case["id"] if case else None
        msg = await add_inbound(
            tx,
            services,
            conversation=conv,
            at=now,
            text=text or "",
            sender_type="guest",
            sender_name=rsv["guest_first_name"],
            source="dashboard",
            attachments=[a.model_dump() for a in body.attachments],
            case_id=case_id,
            modality=modality,
            idem_key=idem,
        )
        event_id, duplicate = await enqueue(
            tx,
            services,
            EventIn(
                kind="voice_turn"
                if modality in ("audio_call_transcript", "video_call_transcript")
                else "guest_message",
                at=now,
                source="dashboard",
                sender_type="guest",
                refs={"reservationResourceId": rid, "message_id": msg["id"]},
                text=text,
                attachments=body.attachments,
                dedupe_key=f"dashboard:{msg['id']}",
            ),
        )
        acknowledgment_id = None
        if language:
            from app.replies.pipeline import AGENT_SENDER

            reply = await send_outbound(
                tx,
                services,
                conversation=conv,
                text=ACKNOWLEDGMENT_TEMPLATES[language],
                sender_type="agent",
                sender_name=AGENT_SENDER,
                source="engine",
                at=now,
                language=language,
                case_id=case_id,
                category=ACKNOWLEDGMENT,
                event_id=event_id,
                idem_key=f"intake-ack:{msg['id']}",
            )
            acknowledgment_id = reply["id"]
    return {
        "message_id": msg["id"],
        "event_id": event_id,
        "acknowledgment_id": acknowledgment_id,
        "status": "queued",
        "duplicate": duplicate,
    }


# --------------------------------------------------------------------------- consents


class ConsentAnswer(BaseModel):
    answer: Literal["yes", "no"]
    option_id: str | None = None
    note: str | None = Field(default=None, max_length=2000)


def refused(exc: TicketError) -> ApiError:
    return ApiError(exc.status, exc.code, str(exc), getattr(exc, "details", None))


@router.post("/consents/{ticket_id}")
async def answer_consent(
    ticket_id: int, body: ConsentAnswer, claims: GuestClaims, services: Svc
) -> dict:
    async with services.db.tx() as tx:
        t = await tx.get(tickets, ticket_id)
        rid = t["reservation_id"] if t else None
        if (
            t is None
            or t["type"] != "decision"
            or t["owner_type"] != "guest"
            or rid not in claims.reservation_ids
        ):
            raise not_found("consent request")
        await require_permission(
            services, claims, "ticket:decide", {"ticket_id": ticket_id}, {"kind": t["kind"]}
        )
        try:
            result = await decide(tx, services, ticket_id, claims, body.model_dump())
        except TicketError as exc:
            raise refused(exc) from exc
    return {"id": ticket_id, **result}


# --------------------------------------------------------------------------- did it work?


class Resolved(BaseModel):
    item_id: int
    solved: bool
    note: str | None = Field(default=None, max_length=2000)


@router.post("/resolved", status_code=202)
async def resolved(body: Resolved, claims: GuestClaims, services: Svc) -> dict:
    now = services.now()
    async with services.db.tx() as tx:
        need = await tx.get(needs, body.item_id)
        case = await tx.get(cases, need["case_id"]) if need else None
        if case is None or case["reservation_id"] not in claims.reservation_ids:
            raise not_found("item")
        event_id, _ = await enqueue(
            tx,
            services,
            internal(
                "feedback",
                now,
                {
                    "case_id": case["id"],
                    "need_id": body.item_id,
                    "solved": body.solved,
                    "source": "guest",
                    "note": body.note,
                },
                body.note,
                dedupe=f"guest_resolved:{body.item_id}:{body.solved}:{now.isoformat()}",
            ),
        )
        feedback_id = None
        if not body.solved:
            row = await record_guest_not_solved(
                tx,
                services,
                case_id=case["id"],
                need_id=body.item_id,
                sub=claims.sub,
                note=body.note,
            )
            feedback_id = row["id"]
    return {"event_id": event_id, "status": "queued", "feedback_id": feedback_id}


# --------------------------------------------------------------------------- verification


class VerifyIn(BaseModel):
    idem_key: str | None = Field(default=None, max_length=200)


@router.post("/verify")
async def verify(
    claims: GuestClaims,
    services: Svc,
    reservation_id: RsvQuery = None,
    body: VerifyIn | None = None,
) -> dict:
    rid = guest_reservation(claims, reservation_id)
    now = services.now()
    idem = (body.idem_key if body else None) or f"verify:{rid}:{claims.sub}:{now.isoformat()}"
    try:
        v = await services.auth.start_verification(rid, "release_credentials", idem)
    except Exception as exc:  # the auth service is out of scope; fail closed
        raise ApiError(503, "auth_unavailable", "Verification could not be started") from exc
    async with services.db.tx() as tx:
        if await tx.get(reservations, rid) is None:
            raise not_found("reservation")
        fact = await fact_store.add_source(
            tx,
            subject=rid,
            attribute="guest_verified",
            value=v.status,
            source_type="auth",
            source_ref=v.id,
            source_at=now,
            visibility="internal",
        )
        # The latest answer of the auth service is the one that counts.
        await fact_store.resolve(tx, fact["id"], v.status, by="auth", how="authoritative")
        await enqueue(
            tx,
            services,
            internal(
                "verification_result",
                now,
                {"reservationResourceId": rid, "verification_id": v.id, "status": v.status},
                f"Guest verification {v.status}",
                dedupe=f"verification:{v.id}:{v.status}",
            ),
        )
    return {
        "verification_id": v.id,
        "status": v.status,
        "masked_destination": v.masked_destination,
    }


# --------------------------------------------------------------------------- door codes

CODE_KINDS = (
    ("door_code", "Your door code", "reservation"),
    ("building_code", "Building door code", "property"),
    ("key_box", "Key box code", "unit"),
    ("backup_key", "Backup key box code", "unit"),
    ("wifi", "Wifi password", "unit"),
)


async def _code(tx: Tx, services: Any, handle: str, now: datetime) -> dict[str, Any] | None:
    state = await vault_store.state(tx, handle, now)
    if state == "conflicting":
        return {"status": "conflicting", "value": None}
    if state == "confirmed":
        value = await vault_store.reveal(tx, services.vault, handle, now)
        if value is None:
            return {"status": "conflicting", "value": None}
        return {"status": "confirmed", "value": value}
    from app.db.models import credentials

    later = await tx.first(
        tx.select(
            credentials,
            credentials.c.handle == handle,
            credentials.c.status != "superseded",
            credentials.c.valid_from > now,
        ).order_by(credentials.c.valid_from)
    )
    if later:
        return {"status": "not_yet_valid", "value": None, "valid_from": later["valid_from"]}
    return None


@router.get("/access")
async def access(claims: GuestClaims, services: Svc, reservation_id: RsvQuery = None) -> dict:
    now = services.now()
    async with services.db.tx() as tx:
        rsv = await _stay(tx, claims, reservation_id)
        rid = rsv["resource_id"]
        if not await is_verified(tx, claims, rid):
            raise ApiError(403, "not_verified", "Verify your identity first (POST /guest/verify)")
        from app.timeutil import local_date, tz_for_unit

        tz_name = await tz_for_unit(tx, rsv["unit_id"])
        today = local_date(now, tz_name)
        if not rsv["arrival_date"] <= today <= rsv["departure_date"]:
            raise ApiError(
                403,
                "outside_stay_window",
                "Codes are shown from the day of check-in to the day of check-out",
                {
                    "arrival": rsv["arrival_date"].isoformat(),
                    "departure": rsv["departure_date"].isoformat(),
                },
            )
        await require_permission(
            services,
            claims,
            "guest:access",
            {"reservation_id": rid},
            {"payment_state": rsv["payment_state"], "identity_verified": True},
        )
        unit = await tx.get(units, rsv["unit_id"])
        scopes = {
            "reservation": rid,
            "unit": rsv["unit_id"],
            "property": unit["property_id"] if unit else None,
        }
        codes = []
        for kind, label, scope in CODE_KINDS:
            if not scopes[scope]:
                continue
            got = await _code(tx, services, make_handle(scopes[scope], kind), now)
            if got is None:
                continue
            # Key box codes are given only when confirmed; anything else stays hidden.
            if kind in ("key_box", "backup_key") and got["status"] == "not_yet_valid":
                continue
            codes.append({"kind": kind, "label": label, **got})
        # Only a confirmed network name is stated to the guest (hard rule 7).
        ssid_fact = await fact_store.get_fact(tx, rsv["unit_id"], "wifi_ssid")
        ssid = ssid_fact["value"] if ssid_fact and ssid_fact["status"] == "confirmed" else None
    return jsonable(
        {
            "reservation_id": rid,
            "unit_name": unit["name"] if unit else None,
            "valid_from": rsv["arrival_date"],
            "valid_until": rsv["departure_date"],
            "wifi_ssid": ssid,
            "codes": codes,
        }
    )


@router.post("/checkout")
async def guest_checkout(
    claims: GuestClaims,
    services: Svc,
    reservation_id: RsvQuery = None,
) -> dict:
    """Guest taps 'I have checked out' -> records actual checkout and triggers post-departure sweep."""
    from app.inventory import service as inv_service
    from app.stays.lifecycle import record_stay_time_change

    now = services.now()
    async with services.db.tx() as tx:
        rsv = await _stay(tx, claims, reservation_id, lock=True)
        rid = rsv["resource_id"]
        await tx.set(reservations, rid, lifecycle_state="post_checkout")
        await inv_service.return_stay_reusables(tx, rid, now=now)
        out = await record_stay_time_change(
            tx,
            services,
            rid,
            actual_checkout_at=now,
            reason="Guest confirmed check-out",
        )
    return jsonable(out)
