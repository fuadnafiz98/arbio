"""Project committed engine updates to the existing EventSource contract."""

import asyncio
import json
import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_services
from app.api.guest import _visible
from app.api.ui import mappers, read
from app.api.ui.identity import staff_claims
from app.db import models as db
from app.events.stream import Item, visible
from app.replies.checks import failed
from app.services import Services

router = APIRouter()
GUEST_ENTRY_EVENT = "guest.entry_consent.updated"


def _frame(kind: str, payload: dict, event_id: int | None = None) -> str:
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _activity(reservation_id, step_id, phase, label, status="done"):
    return {
        "reservationId": reservation_id,
        "stepId": str(step_id),
        "phase": phase,
        "label": label,
        "status": status,
    }


async def project(services: Services, item: Item) -> list[tuple[str, dict]]:
    body = item.body
    ref = body["id"]
    if item.type == "investigation.updated":
        return [(item.type, body)]
    if item.type == "planning.updated":
        return [(item.type, {"runId": ref, "unitIds": body.get("unit_ids", [])})]
    async with services.db.tx() as tx:
        if item.type in ("message.created", "message.updated"):
            row = await tx.get(db.messages, ref)
            if not row or not _visible(row, services.now()):
                return []
            conv = await tx.get(db.conversations, row["conversation_id"])
            if conv["counterpart_type"] != "guest":
                return []
            message_frame = (item.type, read.public_payload(services, mappers.message(row, conv)))
            if item.type == "message.updated":
                return [message_frame]
            return [
                message_frame,
                (
                    "conversation.updated",
                    read.public_payload(services, await read.thread(tx, services, conv)),
                ),
            ]
        if item.type == "conversation.updated":
            conv = await tx.get(db.conversations, ref)
            return (
                [
                    (
                        "conversation.updated",
                        read.public_payload(services, await read.thread(tx, services, conv)),
                    )
                ]
                if conv
                else []
            )
        if item.type == "session.step":
            session = await tx.get(db.agent_sessions, ref)
            if not session or session["subject_type"] != "case":
                return []
            case = await tx.get(db.cases, session["subject_id"])
            phase = {"event": "intake", "tool_call": "tool", "model": "reasoning"}.get(
                body.get("role")
            )
            if not phase or not case or not case["reservation_id"]:
                return []
            label = {
                "intake": "Reviewing the event",
                "tool": "Checking operational records",
                "reasoning": "Evaluating next steps",
            }[phase]
            return [("agent.activity", _activity(case["reservation_id"], item.id, phase, label))]
        if item.type == "turn.completed":
            rows = await tx.all(
                tx.select(db.messages, db.messages.c.event_id.in_(body["event_ids"])).order_by(
                    db.messages.c.id
                )
            )
            incoming = await tx.all(
                tx.select(db.messages, db.messages.c.id.in_(body["message_ids"]))
            )
            case_ids = set(body["case_ids"])
            case_ids.update(row["case_id"] for row in [*incoming, *rows] if row["case_id"])
            result = []
            for case_id in sorted(case_ids):
                case = await tx.get(db.cases, case_id)
                if not case:
                    continue
                rid = case["reservation_id"]
                for outgoing in rows:
                    if outgoing["case_id"] != case_id or not _visible(outgoing, services.now()):
                        continue
                    conv = await tx.get(db.conversations, outgoing["conversation_id"])
                    payload = read.public_payload(services, mappers.message(outgoing, conv))
                    if rid:
                        result.append(
                            (
                                "agent.activity",
                                _activity(rid, f"{item.id}:verify", "verify", "Checked the reply"),
                            )
                        )
                        # Preserve whitespace and punctuation exactly for the browser's buffer.
                        chunks = list(re.finditer(r"(?:\S+\s*|\s+){1,3}", payload["body"]))
                        for index, part in enumerate(chunks):
                            result.append(
                                (
                                    "agent.stream",
                                    {
                                        "reservationId": rid,
                                        "messageId": payload["id"],
                                        "delta": part.group(),
                                        "done": index == len(chunks) - 1,
                                    },
                                )
                            )
                    result.append(("message.created", payload))
                    result.append(
                        (
                            "conversation.updated",
                            read.public_payload(services, await read.thread(tx, services, conv)),
                        )
                    )
                if rid:
                    result.append(
                        (
                            "agent.activity",
                            _activity(
                                rid,
                                item.id,
                                "complete",
                                "Turn complete",
                                "error" if body["status"] == "failed" else "done",
                            ),
                        )
                    )
                result.append(
                    (
                        "case.updated",
                        read.public_payload(services, await read.case_record(tx, case)),
                    )
                )
            if not case_ids and body.get("reservation_id"):
                result.append(
                    (
                        "agent.activity",
                        _activity(
                            body["reservation_id"],
                            item.id,
                            "complete",
                            "Turn complete",
                            "error" if body["status"] == "failed" else "done",
                        ),
                    )
                )
            return result
        if item.type in ("device.flagged", "lock.updated"):
            lock = await tx.get(db.locks, ref)
            return (
                [("lock.updated", {"lock": read.public_payload(services, mappers.lock(lock))})]
                if lock
                else []
            )
        if item.type.startswith("call.") or item.type == "ui.claim.warning":
            kind = "claim.warning" if item.type == "ui.claim.warning" else item.type
            return (
                [(kind, read.public_payload(services, body["payload"]))]
                if "payload" in body
                else []
            )
        if item.type not in (
            "case.updated",
            "case.taken_over",
            "case.released",
            "assist.updated",
            "ticket.updated",
            "ticket.offered",
            "need.updated",
            "reply.blocked",
            "reply.needs_staff",
        ) and not item.type.startswith("decision."):
            return []

        result = []
        case_ids = [body.get("case_id")]
        if item.type in ("ticket.updated", "ticket.offered", "decision.requested", "decision.made"):
            ticket = await tx.get(db.tickets, ref)
            if ticket:
                case_ids.extend([ticket["case_id"], *ticket["case_ids"]])
                if ticket["type"] == "job":
                    updates = await read.vendor_job_updates(tx, [ref])
                    job = await read.field_job(tx, services, ticket, updates[ref])
                    result.append(("job.updated", read.public_payload(services, job)))
                    entry_id = (ticket["brief"] or {}).get("entry_consent_id")
                    entry = await tx.get(db.tickets, entry_id) if entry_id else None
                    if entry and entry["status"] == "open" and read.is_entry_consent_card(entry):
                        consent = await read.entry_consent_card(tx, services, entry)
                        if consent.status != "pending":
                            result.append(
                                (GUEST_ENTRY_EVENT, read.public_payload(services, consent))
                            )
                elif (
                    ticket["type"] == "decision"
                    and ticket["owner_type"] == "property_manager"
                    and ticket["status"] in ("open", "decided")
                ):
                    approval = await read.approval(tx, ticket)
                    result.append(("approval.updated", read.public_payload(services, approval)))
                elif read.is_entry_consent_card(ticket):
                    consent = await read.entry_consent_card(tx, services, ticket)
                    result.append((GUEST_ENTRY_EVENT, read.public_payload(services, consent)))
        elif item.type in ("case.updated", "case.taken_over", "case.released", "assist.updated"):
            if body["summary"] == "guest wrote":
                return []
            case_ids.append(ref)
        for case_id in set(filter(None, case_ids)):
            case = await tx.get(db.cases, case_id)
            if not case:
                continue
            if item.type == "assist.updated" or item.type.startswith("reply."):
                conv = await read.conversation_for_case(tx, case)
                if not conv:
                    continue
                if item.type == "assist.updated":
                    result.append(
                        (
                            "copilot.updated",
                            read.public_payload(
                                services, await read.card(tx, services, conv, case)
                            ),
                        )
                    )
                else:
                    draft = await tx.get(db.reply_drafts, ref)
                    reasons = [c["detail"] for c in failed(draft["checks"])] if draft else []
                    result.append(
                        (
                            "claim.warning",
                            read.public_payload(
                                services,
                                {
                                    "conversationId": mappers.external_id(conv),
                                    "blocked": item.type == "reply.blocked",
                                    "warnings": reasons
                                    or ["A staff member needs to review this reply."],
                                },
                            ),
                        )
                    )
            else:
                result.append(
                    (
                        "case.updated",
                        read.public_payload(services, await read.case_record(tx, case)),
                    )
                )
        return result


@router.get("/stream")
async def stream(
    request: Request,
    services: Annotated[Services, Depends(get_services)],
    heartbeat_sec: Annotated[int, Query(alias="heartbeatSec", ge=1, le=60)] = 15,
    once: bool = False,
):
    async with services.db.tx() as tx:
        claims = await staff_claims(tx, services)
    last = request.headers.get("Last-Event-ID", "0")

    async def generate():
        queue = services.bus.subscribe()
        try:
            backlog = (
                services.bus.since(int(last)) if last.isdecimal() and (once or last != "0") else []
            )
            yield _frame(
                "connected", {"status": "connected", "timestamp": services.now().isoformat()}
            )
            if not once:
                async with services.db.tx() as tx:
                    cards = await read.guest_entry_consents(tx, services)
                for card in cards:
                    yield _frame(GUEST_ENTRY_EVENT, read.public_payload(services, card))
            for item in backlog:
                if visible(item, claims):
                    frames = await project(services, item)
                    for index, (kind, payload) in enumerate(frames):
                        yield _frame(kind, payload, item.id if index == len(frames) - 1 else None)
            while not once:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=heartbeat_sec)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if visible(item, claims):
                    frames = await project(services, item)
                    for index, (kind, payload) in enumerate(frames):
                        yield _frame(kind, payload, item.id if index == len(frames) - 1 else None)
        finally:
            services.bus.unsubscribe(queue)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
