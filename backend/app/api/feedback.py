"""Feedback on decisions (plan sections 23 and 24.12). Role ``admin``."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import feedback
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
