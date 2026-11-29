"""Store operator-owned chat history and serialize turns and proposal confirmations."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

from app.api.deps import ApiError, jsonable
from app.db.models import copilot_chats, copilot_proposals, copilot_turns, tickets
from app.db.session import Row, Tx
from app.identity.claims import Claims
from app.ingest.redact import Scope
from app.llm.types import Turn
from app.operator_copilot import assignments
from app.operator_copilot.scope import case_scope, private_text, work_in_scope
from app.operator_copilot.turn import TurnResult
from app.planning.service import lock_calendar
from app.services import Services

TURN_TIMEOUT = 90
TURN_LEASE = timedelta(seconds=TURN_TIMEOUT + 30)


async def owned(tx: Tx, chat_id: int, claims: Claims, *, lock: bool = False) -> Row:
    stmt = tx.select(
        copilot_chats,
        copilot_chats.c.id == chat_id,
        copilot_chats.c.operator_sub == claims.sub,
    )
    chat = await tx.first(stmt.with_for_update() if lock else stmt)
    if chat is None:
        raise ApiError(404, "not_found", "No such operator chat")
    return chat


def summary(chat: Row) -> dict:
    return jsonable(
        {
            key: chat[key]
            for key in ("id", "title", "case_id", "reservation_id", "created_at", "updated_at")
        }
    )


def _proposal_status(proposal: Row) -> str:
    if proposal["status"] == "pending" and not any(
        ticket["status"] == "proposed" for ticket in proposal["tickets"]
    ):
        return "blocked"
    return proposal["status"]


async def detail(tx: Tx, services: Services, chat: Row) -> dict:
    turns = await tx.all(
        tx.select(copilot_turns, copilot_turns.c.chat_id == chat["id"])
        .order_by(copilot_turns.c.id.desc())
        .limit(100)
    )
    proposals = await tx.all(
        tx.select(
            copilot_proposals, copilot_proposals.c.turn_id.in_([row["id"] for row in turns])
        ).order_by(copilot_proposals.c.id)
    )
    latest_proposals = {proposal["turn_id"]: proposal["id"] for proposal in proposals}
    messages = []
    for row in reversed(turns):
        messages.append(
            {
                "id": f"{row['id']}:user",
                "role": "user",
                "text": row["question"],
                "created_at": row["created_at"],
                "progress": [],
                "sources": [],
            }
        )
        if row["answered_at"] is None:
            continue
        messages.append(
            {
                "id": f"{row['id']}:assistant",
                "role": "assistant",
                "text": row["answer"],
                "created_at": row["answered_at"],
                "progress": row["progress"],
                "sources": row["sources"],
                "proposal_id": latest_proposals.get(row["id"]),
            }
        )
    case, stay, unit_id = await case_scope(tx, chat["case_id"], chat["reservation_id"])
    available = await work_in_scope(tx, case=case, stay=stay, unit_id=unit_id)
    return jsonable(
        {
            **summary(chat),
            "messages": messages,
            "proposals": [
                {
                    **{key: row[key] for key in ("id", "tickets", "created_at", "applied_at")},
                    "status": _proposal_status(row),
                }
                for row in proposals
            ],
            "available_tickets": [
                {
                    **{key: row[key] for key in ("id", "status", "owner_ref", "unit_id")},
                    "title": private_text(
                        services,
                        row["title"],
                        Scope(unit_id=row["unit_id"], fallback_id="operator"),
                    ),
                }
                for row in available
            ],
        }
    )


async def begin(
    tx: Tx,
    services: Services,
    claims: Claims,
    chat_id: int,
    *,
    question: str,
    request_id: str,
    ticket_ids: list[int],
    apply_requested: bool,
) -> tuple[Row, Row]:
    chat = await owned(tx, chat_id, claims, lock=True)
    ticket_ids = sorted(set(ticket_ids))
    case, stay, unit_id = await case_scope(tx, chat["case_id"], chat["reservation_id"])
    scope = Scope(reservation_id=chat["reservation_id"], unit_id=unit_id, fallback_id="operator")
    safe_question = private_text(services, question, scope)
    request_hash = hashlib.sha256(
        json.dumps([safe_question, ticket_ids, apply_requested]).encode()
    ).hexdigest()
    existing = await tx.first(
        tx.select(
            copilot_turns,
            copilot_turns.c.chat_id == chat_id,
            copilot_turns.c.request_id == request_id,
        )
    )
    if existing and existing["request_hash"] != request_hash:
        raise ApiError(
            409, "request_id_used", "This request ID already belongs to a different turn"
        )
    if existing and existing["answered_at"] is not None:
        return chat, existing

    now = datetime.now(UTC)
    cutoff = now - TURN_LEASE
    active = await tx.first(
        tx.select(
            copilot_turns,
            copilot_turns.c.chat_id == chat_id,
            copilot_turns.c.answered_at.is_(None),
            copilot_turns.c.started_at > cutoff,
        )
    )
    if active:
        raise ApiError(409, "turn_in_progress", "This chat already has a turn in progress")
    if ticket_ids:
        scoped = await work_in_scope(
            tx, case=case, stay=stay, unit_id=unit_id, ticket_ids=ticket_ids
        )
        if {row["id"] for row in scoped} != set(ticket_ids):
            raise ApiError(404, "not_found", "One or more tickets are outside this chat's scope")
    if existing:
        turn = await tx.set(copilot_turns, existing["id"], started_at=now)
        return chat, turn

    timestamp = services.now()
    changes = {"updated_at": timestamp}
    if chat["title"] == "New chat":
        changes["title"] = " ".join(safe_question.split())[:100]
    chat = await tx.set(copilot_chats, chat_id, **changes)
    turn = await tx.insert(
        copilot_turns,
        {
            "chat_id": chat_id,
            "request_id": request_id,
            "request_hash": request_hash,
            "question": safe_question,
            "ticket_ids": ticket_ids,
            "apply_requested": apply_requested,
            "started_at": now,
            "created_at": timestamp,
        },
    )
    return chat, turn


async def history(tx: Tx, chat_id: int, before_id: int) -> list[Turn]:
    rows = await tx.all(
        tx.select(
            copilot_turns,
            copilot_turns.c.chat_id == chat_id,
            copilot_turns.c.id < before_id,
            copilot_turns.c.answered_at.is_not(None),
        )
        .order_by(copilot_turns.c.id.desc())
        .limit(8)
    )
    return [
        turn
        for row in reversed(rows)
        for turn in (Turn("user", row["question"]), Turn("model", row["answer"]))
    ]


async def finish(
    tx: Tx,
    services: Services,
    claims: Claims,
    chat_id: int,
    turn: Row,
    result: TurnResult,
    progress: list[dict],
    checked: list[assignments.PermissionCheck] | ApiError | None,
) -> dict:
    chat = await owned(tx, chat_id, claims, lock=True)
    current = await tx.get(copilot_turns, turn["id"])
    if current is None or current["started_at"] != turn["started_at"] or current["answered_at"]:
        return await detail(tx, services, chat)
    now = services.now()
    proposal = (
        await save_proposal(tx, turn["id"], result.proposal, now) if result.proposal else None
    )
    current = await tx.set(
        copilot_turns,
        turn["id"],
        answer=result.answer,
        progress=progress,
        sources=result.sources,
        answered_at=now,
    )
    if proposal and result.proposal.changes and turn["apply_requested"]:
        if isinstance(checked, ApiError):
            await tx.set(
                copilot_turns,
                turn["id"],
                answer=f"Assignment offers were not saved. {checked.detail['message']}",
            )
        else:
            await _apply_pending(tx, services, claims, chat, proposal, current, checked)
    chat = await tx.set(copilot_chats, chat["id"], updated_at=now)
    return await detail(tx, services, chat)


async def release(tx: Tx, turn: Row) -> None:
    await tx.execute(
        tx.update(
            copilot_turns,
            copilot_turns.c.id == turn["id"],
            copilot_turns.c.answered_at.is_(None),
            copilot_turns.c.started_at == turn["started_at"],
        ).values(started_at=datetime.now(UTC) - TURN_LEASE)
    )


async def save_proposal(tx: Tx, turn_id: int, proposal: assignments.Preview, now: datetime) -> Row:
    return await tx.insert(
        copilot_proposals,
        {
            "turn_id": turn_id,
            "status": "pending" if proposal.changes else "blocked",
            "tickets": proposal.tickets,
            "evidence": proposal.evidence,
            "created_at": now,
        },
    )


async def apply(
    tx: Tx,
    services: Services,
    claims: Claims,
    chat_id: int,
    proposal_id: int,
    checked: list[assignments.PermissionCheck] | None,
) -> tuple[dict, bool]:
    chat = await owned(tx, chat_id, claims, lock=True)
    proposal, parent = await _proposal_to_confirm(tx, chat_id, proposal_id)
    if proposal["status"] != "pending":
        return await detail(tx, services, chat), proposal["status"] == "stale"

    stale = await _apply_pending(tx, services, claims, chat, proposal, parent, checked)
    chat = await tx.set(copilot_chats, chat["id"], updated_at=services.now())
    return await detail(tx, services, chat), stale


async def _proposal_to_confirm(tx: Tx, chat_id: int, proposal_id: int) -> tuple[Row, Row]:
    proposal = await tx.get(copilot_proposals, proposal_id)
    parent = await tx.get(copilot_turns, proposal["turn_id"]) if proposal else None
    if parent is None or parent["chat_id"] != chat_id:
        raise ApiError(404, "not_found", "No such assignment proposal")
    if _proposal_status(proposal) == "blocked":
        raise ApiError(
            409, "no_feasible_assignments", "None of these tickets has a new feasible slot"
        )
    return proposal, parent


async def prepare_confirmation(
    tx: Tx, services: Services, claims: Claims, chat_id: int, proposal_id: int
) -> list[assignments.PermissionCheck] | None:
    chat = await owned(tx, chat_id, claims)
    proposal, parent = await _proposal_to_confirm(tx, chat_id, proposal_id)
    if proposal["status"] != "pending":
        return None
    current, _, _ = await _proposal_preview(tx, services, chat, proposal, parent)
    if _matches_preview(proposal, current):
        return await assignments.permission_checks(tx, services, claims, current)
    return None


async def _proposal_preview(
    tx: Tx, services: Services, chat: Row, proposal: Row, parent: Row
) -> tuple[assignments.Preview, list[Row], str | None]:
    case, stay, unit_id = await case_scope(tx, chat["case_id"], chat["reservation_id"])
    rows = await work_in_scope(
        tx, case=case, stay=stay, unit_id=unit_id, ticket_ids=parent["ticket_ids"]
    )
    reservation_id = stay["resource_id"] if stay else None
    current = await assignments.preview(
        tx,
        services,
        rows,
        reservation_id=reservation_id,
        planned_at=datetime.fromisoformat(proposal["evidence"]["planned_at"]),
    )
    return current, rows, reservation_id


def _matches_preview(proposal: Row, preview: assignments.Preview) -> bool:
    return proposal["evidence"] == preview.evidence and proposal["tickets"] == preview.tickets


async def _apply_pending(
    tx: Tx,
    services: Services,
    claims: Claims,
    chat: Row,
    proposal: Row,
    parent: Row,
    checked: list[assignments.PermissionCheck] | None,
) -> bool:
    await lock_calendar(tx)
    await tx.all(
        tx.select(tickets, tickets.c.id.in_(parent["ticket_ids"]))
        .order_by(tickets.c.id)
        .with_for_update()
    )
    current, rows, reservation_id = await _proposal_preview(tx, services, chat, proposal, parent)
    complete_scope = {row["id"] for row in rows} == set(parent["ticket_ids"])
    now = services.now()
    stale = (
        not complete_scope
        or not _matches_preview(proposal, current)
        or checked != await assignments.permission_checks(tx, services, claims, current)
    )
    if stale:
        await tx.set(copilot_proposals, proposal["id"], status="stale")
        message = "The calendar or a ticket changed. Review the updated proposal before confirming."
        sources = list(parent["sources"])
        if complete_scope:
            refreshed = await assignments.preview(tx, services, rows, reservation_id=reservation_id)
            await save_proposal(tx, parent["id"], refreshed, now)
            message += "\n\n" + assignments.result_text(refreshed.tickets, applied=False)
            for arrival in refreshed.evidence["arrivals"]:
                source = {
                    "kind": "reservation",
                    "id": arrival["id"],
                    "label": "Updated arrival booking",
                }
                if not any(
                    item["kind"] == source["kind"] and item["id"] == source["id"]
                    for item in sources
                ):
                    sources.append(source)
        else:
            message = "A selected ticket is no longer in this chat's scope. Select the current tickets and try again."
        await tx.set(copilot_turns, parent["id"], answer=message, sources=sources)
    else:
        applied = await assignments.commit(tx, services, claims, current)
        await tx.set(
            copilot_proposals, proposal["id"], status="applied", tickets=applied, applied_at=now
        )
        await tx.set(
            copilot_turns, parent["id"], answer=assignments.result_text(applied, applied=True)
        )
    return stale
