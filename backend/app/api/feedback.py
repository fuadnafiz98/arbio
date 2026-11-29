"""Feedback on decisions (plan sections 23 and 24.12). Role ``admin``."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import decisions, feedback
from app.feedback import reply
from app.feedback.intake import FeedbackError, record_admin
from app.identity.claims import ADMIN, Claims
from app.services import Services

router = APIRouter(tags=["feedback"])

AdminClaims = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]
Reason = Literal[
    "wrong_playbook",
    "wrong_step",
    "wrong_rule",
    "wrong_rank",
    "wrong_team",
    "wrong_vendor",
    "wrong_message",
    "wrong_timing",
    "wrong_source",
    "other",
]


class FeedbackIn(BaseModel):
    decision_id: int
    reason: Reason
    note: str | None = Field(default=None, max_length=4000)


@router.post("/feedback", status_code=201)
async def give_feedback(body: FeedbackIn, claims: AdminClaims, services: Svc) -> dict:
    await require_permission(
        services, claims, "feedback:create", {"decision_id": body.decision_id}, {}
    )
    async with services.db.tx() as tx:
        try:
            row = await record_admin(
                tx,
                services,
                decision_id=body.decision_id,
                reason=body.reason,
                note=body.note,
                sub=claims.sub,
                team=claims.team,
            )
        except FeedbackError as exc:
            raise ApiError(exc.status, exc.code, str(exc)) from exc
    return jsonable(
        {
            "id": row["id"],
            "decision_id": row["decision_id"],
            "case_id": row["case_id"],
            "reason": row["reason"],
            "note": row["note"],
            "at": row["at"],
            "effects": row["effects"],
        }
    )


@router.get("/feedback")
async def list_feedback(
    claims: AdminClaims,
    services: Svc,
    decision_id: int | None = None,
    reason: str | None = None,
    from_type: str | None = None,
    since: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: str | None = None,
) -> dict:
    where = []
    if decision_id is not None:
        where.append(feedback.c.decision_id == decision_id)
    if reason:
        where.append(feedback.c.reason == reason)
    if from_type:
        where.append(feedback.c.from_type == from_type)
    if since:
        where.append(feedback.c.at >= since)
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(feedback, *where).order_by(feedback.c.at.desc(), feedback.c.id.desc())
        )
    return jsonable(page([dict(r) for r in rows], limit, cursor))


class ReplyCorrection(BaseModel):
    need_id: Annotated[int, Field(gt=0)] | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


@router.get("/messages/{message_id}/reply-feedback")
async def get_reply_feedback(message_id: int, claims: AdminClaims, services: Svc) -> dict:
    async with services.db.tx() as tx:
        try:
            message, _, topics = await reply.source(tx, message_id)
        except FeedbackError as exc:
            raise ApiError(exc.status, exc.code, str(exc)) from exc
        decision_ids = reply.matching_decisions(tx, message).with_only_columns(decisions.c.id)
        saved = await tx.first(
            tx.select(
                feedback,
                feedback.c.decision_id.in_(decision_ids),
                feedback.c.from_type == "admin",
                feedback.c.from_sub == claims.sub,
                feedback.c.reason == "wrong_message",
            )
            .order_by(feedback.c.id.desc())
            .limit(1)
        )
        return jsonable(
            {
                "topics": [{"id": topic["id"], "summary": topic["summary"]} for topic in topics],
                "saved": await reply.receipt(tx, saved) if saved else None,
            }
        )


@router.post("/messages/{message_id}/reply-feedback", status_code=201)
async def flag_reply(
    message_id: int, body: ReplyCorrection, claims: AdminClaims, services: Svc
) -> dict:
    async with services.db.tx() as tx:
        try:
            message, draft, topics = await reply.source(tx, message_id, lock=True)
            topic = next((topic for topic in topics if topic["id"] == body.need_id), None)
            if body.need_id is None and len(topics) == 1:
                topic = topics[0]
            if topic is None and (topics or body.need_id is not None):
                raise FeedbackError("invalid_reply_topic", "Choose an issue covered by this reply.")
            decision = await reply.decision_for(tx, message, draft, topic)
            await require_permission(
                services,
                claims,
                "feedback:create",
                {
                    "decision_id": decision["id"],
                    "case_id": message["case_id"],
                    "message_id": message_id,
                },
            )
            row = await record_admin(
                tx,
                services,
                decision_id=decision["id"],
                reason="wrong_message",
                note=body.note,
                sub=claims.sub,
                team=claims.team,
                notify_case=False,
            )
        except FeedbackError as exc:
            raise ApiError(exc.status, exc.code, str(exc)) from exc
        return jsonable(await reply.receipt(tx, row))
