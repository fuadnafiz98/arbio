"""Reply drafts (plan section 24.9).

For drafts the reply pipeline did not send by itself, and for updates to a property
manager. Edited text runs through the code checks again: failures come back as ``409``
with the list unless acknowledged; a credential in the text can never be acknowledged.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.cases.service import note_reply
from app.db.models import cases, faults, reply_drafts, style_examples
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.identity.claims import ADMIN, Claims
from app.ingest.credentials import known_values
from app.messages.store import conversation_for, send_outbound
from app.replies.brief import Brief
from app.replies.checks import code_checks, credential_in_text, failed
from app.replies.pipeline import log_reply, previous_texts
from app.services import Services

router = APIRouter(tags=["replies"])

AdminClaims = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]


class SendBody(BaseModel):
    final_text: str | None = None
    acknowledge_warnings: bool = False


def summary(row: Row) -> dict[str, Any]:
    checks = row["checks"] or []
    return {
        "id": row["id"],
        "case_id": row["case_id"],
        "fault_id": row["fault_id"],
        "audience": row["audience"],
        "recipient_ref": row["recipient_ref"],
        "language": row["language"],
        "status": row["status"],
        "at": jsonable(row["at"]),
        "preview": (row["final"] or row["draft"])[:160],
        "checks_failed": [c["name"] for c in checks if not c.get("passed")],
        "critic_score": (row["critic"] or {}).get("score"),
        "edited": row["edited"],
        "message_id": row["message_id"],
    }


def detail(row: Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "case_id": row["case_id"],
        "fault_id": row["fault_id"],
        "audience": row["audience"],
        "recipient_ref": row["recipient_ref"],
        "language": row["language"],
        "draft": row["draft"],
        "translation_en": row["translation_en"],
        "brief": row["brief"],
        "checks": [
            {
                "name": c["name"],
                "passed": c["passed"],
                "detail": c.get("detail"),
                "blocking": c.get("blocking", False),
            }
            for c in row["checks"] or []
        ],
        "critic": {
            "score": (row["critic"] or {}).get("score"),
            "notes": (row["critic"] or {}).get("notes", []),
        },
        "status": row["status"],
        "final": row["final"],
        "edited": row["edited"],
        "sent_by": row["sent_by"],
        "message_id": row["message_id"],
        "at": jsonable(row["at"]),
        "sent_at": jsonable(row["sent_at"]),
    }


@router.get("/replies")
async def list_replies(
    services: Svc,
    _: AdminClaims,
    status: str | None = None,
    audience: str | None = None,
    case_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        stmt = tx.select(reply_drafts)
        if status:
            stmt = stmt.where(reply_drafts.c.status == status)
        if audience:
            stmt = stmt.where(reply_drafts.c.audience == audience)
        if case_id is not None:
            stmt = stmt.where(reply_drafts.c.case_id == case_id)
        rows = await tx.all(stmt.order_by(reply_drafts.c.at.desc(), reply_drafts.c.id.desc()))
    return page([summary(r) for r in rows], limit, cursor)


async def _draft(tx: Tx, draft_id: int) -> Row:
    row = await tx.get(reply_drafts, draft_id)
    if row is None:
        raise ApiError(404, "not_found", "No such reply draft")
    return row


@router.get("/replies/{draft_id}")
async def get_reply(draft_id: int, services: Svc, _: AdminClaims) -> dict[str, Any]:
    async with services.db.tx() as tx:
        return detail(await _draft(tx, draft_id))


async def _conversation(tx: Tx, row: Row, brief: Brief, case: Row | None) -> Row:
    if row["audience"] == "guest":
        rid = (
            brief.reservation_id
            or row["recipient_ref"]
            or (case["reservation_id"] if case else None)
        )
        if not rid:
            raise ApiError(409, "no_recipient", "This draft has no guest to send to")
        return await conversation_for(tx, reservation_id=rid)
    ref = row["recipient_ref"]
    if not ref and row["fault_id"]:
        fault = await tx.get(faults, row["fault_id"])
        ref = fault["scope_id"] if fault else None
    if not ref:
        raise ApiError(409, "no_recipient", "This draft has no recipient")
    return await conversation_for(
        tx, reservation_id=None, counterpart_type=row["audience"], counterpart_ref=ref
    )


@router.post("/replies/{draft_id}/send")
async def send_reply(
    draft_id: int, body: SendBody, services: Svc, claims: AdminClaims
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        row = await _draft(tx, draft_id)
        if row["status"] == "sent":
            return {"status": "sent", "message_id": row["message_id"], "duplicate": True}
        # A draft for a property manager is released only by Property Management (24.9).
        await require_permission(
            services,
            claims,
            "reply:send",
            resource={"reply_draft_id": draft_id},
            context={"audience": row["audience"], "actor_team": claims.team},
        )
        text = (body.final_text if body.final_text is not None else row["draft"]).strip()
        if not text:
            raise ApiError(400, "empty_text", "Nothing to send")
        known = await known_values(tx, services.vault)
        if credential_in_text(text, known):
            raise ApiError(
                409,
                "credential_in_text",
                "A credential value is in the text. Use the handle; this cannot be acknowledged.",
            )
        brief = Brief.model_validate(row["brief"])
        case = await tx.get(cases, row["case_id"]) if row["case_id"] else None
        conv = await _conversation(tx, row, brief, case)
        checks = code_checks(
            text, brief, known_values=known, previous_texts=await previous_texts(tx, conv)
        )
        if failed(checks) and not body.acknowledge_warnings:
            raise ApiError(
                409,
                "checks_failed",
                "Some checks failed; resend with acknowledge_warnings to send anyway",
                {"checks": checks},
            )
        now = services.now()
        edited = text != row["draft"].strip()
        msg = await send_outbound(
            tx,
            services,
            conversation=conv,
            text=text,
            sender_type="staff",
            sender_name=claims.name or claims.sub,
            source="admin",
            at=now,
            language=row["language"],
            case_id=row["case_id"],
            category="reply",
            reply_draft_id=draft_id,
            idem_key=f"replysend:{draft_id}",
        )
        await tx.set(
            reply_drafts,
            draft_id,
            status="sent",
            final=text,
            edited=edited,
            sent_by=claims.sub,
            message_id=msg["id"],
            sent_at=now,
            checks=checks,
        )
        if edited:
            await tx.insert(
                style_examples,
                {"language": row["language"] or "en", "text": text, "source": "staff_edit"},
            )
        if case and row["audience"] == "guest":
            await note_reply(tx, services, case["id"], now, brief.next_update_at)
            await tx.execute(
                tx.update(cases, cases.c.id == case["id"]).values(
                    staff_actions=cases.c.staff_actions + 1
                )
            )
        log_reply(
            services,
            case_id=row["case_id"],
            draft_id=draft_id,
            audience=row["audience"],
            language=row["language"],
            critic_score=(row["critic"] or {}).get("score") or 0,
            checks=checks,
            staff_edited=edited,
            sent_by="staff",
        )
    services.bus.publish(
        "reply.sent",
        draft_id,
        f"reply draft sent by {claims.name or claims.sub}",
        now,
        Audience(),
        case_id=row["case_id"],
        message_id=msg["id"],
    )
    return {"status": "sent", "message_id": msg["id"]}
