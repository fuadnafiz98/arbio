"""Private operator copilot, live turn progress, and explicit assignment confirmation."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from app.api.deps import ApiError, get_services
from app.db.models import copilot_chats
from app.db.session import Row, retry_deadlock
from app.identity.claims import ADMIN, Claims
from app.ingest.redact import Scope
from app.operator_copilot import assignments, store, turn
from app.operator_copilot.scope import case_scope, private_text
from app.services import Services

router = APIRouter(prefix="/operator-copilot", tags=["operator copilot"])
Svc = Annotated[Services, Depends(get_services)]
Admin = Annotated[Claims, Depends(ADMIN)]
RecordID = Annotated[int, Field(gt=0, le=2**63 - 1)]
PathID = Annotated[int, Path(gt=0, le=2**63 - 1)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Token = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
log = logging.getLogger(__name__)
_active_turns: set[asyncio.Task] = set()


class ChatIn(BaseModel):
    title: Token | None = None
    case_id: RecordID | None = None
    reservation_id: Token | None = None


class TurnIn(BaseModel):
    text: Question
    request_id: Token
    ticket_ids: list[RecordID] = Field(default_factory=list, max_length=20)
    assignment_mode: Literal["propose", "apply"] = "propose"


@router.get("/chats")
async def chats(
    response: Response,
    services: Svc,
    claims: Admin,
    case_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    reservation_id: Token | None = None,
) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    async with services.db.tx() as tx:
        stmt = tx.select(copilot_chats, copilot_chats.c.operator_sub == claims.sub)
        if case_id is not None:
            stmt = stmt.where(copilot_chats.c.case_id == case_id)
        if reservation_id is not None:
            stmt = stmt.where(copilot_chats.c.reservation_id == reservation_id)
        rows = await tx.all(
            stmt.order_by(copilot_chats.c.updated_at.desc(), copilot_chats.c.id.desc()).limit(100)
        )
        return {"items": [store.summary(row) for row in rows]}


@router.post("/chats", status_code=201)
async def create_chat(body: ChatIn, services: Svc, claims: Admin) -> dict:
    async with services.db.tx() as tx:
        _, stay, unit_id = await case_scope(tx, body.case_id, body.reservation_id)
        reservation_id = stay["resource_id"] if stay else None
        scope = Scope(reservation_id=reservation_id, unit_id=unit_id, fallback_id="operator")
        now = services.now()
        chat = await tx.insert(
            copilot_chats,
            {
                "operator_sub": claims.sub,
                "case_id": body.case_id,
                "reservation_id": reservation_id,
                "title": private_text(services, body.title or "New chat", scope),
                "created_at": now,
                "updated_at": now,
            },
        )
        return await store.detail(tx, services, chat)


@router.get("/chats/{chat_id}")
async def get_chat(chat_id: PathID, response: Response, services: Svc, claims: Admin) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    async with services.db.tx() as tx:
        return await store.detail(tx, services, await store.owned(tx, chat_id, claims))


def _frame(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


async def _work(
    services: Services, claims: Claims, chat: Row, pending: Row, queue: asyncio.Queue
) -> None:
    progress: list[dict] = []

    def report(kind: str, label: str) -> None:
        step = {"kind": kind, "label": label}
        progress.append(step)
        queue.put_nowait({"type": "progress", **step})

    try:
        async with asyncio.timeout(store.TURN_TIMEOUT), services.db.activity():
            async with services.db.tx() as tx:
                history = await store.history(tx, chat["id"], pending["id"])
            result = await turn.run(
                services,
                chat,
                history,
                pending["question"],
                pending["ticket_ids"],
                report,
                apply_requested=pending["apply_requested"],
            )
            checked = None
            if pending["apply_requested"] and result.proposal and result.proposal.changes:
                report("apply_selected_work", "Rechecking slots and assignment permissions")
                async with services.db.tx() as tx:
                    checks = await assignments.permission_checks(
                        tx, services, claims, result.proposal
                    )
                try:
                    await assignments.authorize(services, claims, checks)
                    checked = checks
                except ApiError as exc:
                    checked = exc

            async def finish() -> dict:
                async with services.db.tx() as tx:
                    return await store.finish(
                        tx, services, claims, chat["id"], pending, result, progress, checked
                    )

            updated = await retry_deadlock(finish)
        queue.put_nowait({"type": "complete", "chat": updated})
        return
    except ApiError as exc:
        error = exc.detail
    except TimeoutError:
        error = {
            "code": "turn_timeout",
            "message": "The copilot timed out. Try your question again.",
        }
    except Exception:
        log.exception("Operator copilot turn failed")
        error = {"code": "turn_failed", "message": "The copilot could not finish this turn."}

    try:
        async with services.db.tx() as tx:
            await store.release(tx, pending)
    except Exception:
        log.exception("Could not release the operator copilot turn")
    queue.put_nowait({"type": "error", "code": error["code"], "message": error["message"]})


@router.post("/chats/{chat_id}/turns")
async def send_turn(
    chat_id: PathID, body: TurnIn, services: Svc, claims: Admin
) -> StreamingResponse:
    apply_requested = body.assignment_mode == "apply"
    if apply_requested and not body.ticket_ids:
        raise ApiError(422, "missing_tickets", "Select the tickets to assign")
    async with services.db.tx() as tx:
        chat, pending = await store.begin(
            tx,
            services,
            claims,
            chat_id,
            question=body.text,
            request_id=body.request_id,
            ticket_ids=body.ticket_ids,
            apply_requested=apply_requested,
        )
        saved = await store.detail(tx, services, chat) if pending["answered_at"] else None

    queue: asyncio.Queue = asyncio.Queue()
    if saved is None:
        task = asyncio.create_task(_work(services, claims, chat, pending, queue))
        _active_turns.add(task)
        task.add_done_callback(_active_turns.discard)

    async def stream() -> AsyncIterator[str]:
        if saved is not None:
            yield _frame({"type": "complete", "chat": saved})
            return
        while True:
            event = await queue.get()
            yield _frame(event)
            if event["type"] != "progress":
                return

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/chats/{chat_id}/proposals/{proposal_id}/apply")
async def apply_proposal(
    chat_id: PathID, proposal_id: PathID, services: Svc, claims: Admin
) -> dict:
    async with services.db.activity():
        async with services.db.tx() as tx:
            checked = await store.prepare_confirmation(tx, services, claims, chat_id, proposal_id)
        if checked:
            await assignments.authorize(services, claims, checked)

        async def commit() -> tuple[dict, bool]:
            async with services.db.tx() as tx:
                return await store.apply(tx, services, claims, chat_id, proposal_id, checked)

        chat, stale = await retry_deadlock(commit)
    if stale:
        raise ApiError(
            409,
            "proposal_stale",
            "The calendar or a ticket changed. Review the updated proposal before confirming.",
            {"chat": chat},
        )
    return chat
