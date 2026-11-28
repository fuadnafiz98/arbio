from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Request

from app.agent.session import ensure
from app.api.deps import ApiError, get_services
from app.api.ui import mappers, read, schema
from app.api.ui.conversations import stay_for
from app.api.ui.identity import guest_claims, staff_claims
from app.cases.service import ensure_case
from app.db import models as db
from app.gate.gate import submit
from app.services import Services
from app.tools.locks import REMOTE_UNLOCK, UnlockArgs
from app.tools.registry import ToolCtx

router = APIRouter()


class RemoteUnlockBody(schema.CamelModel):
    reservation_id: str | None = None
    case_id: str | None = None
    actor: Literal["guest", "operator", "staff"] = "operator"


@router.post("/locks/{lock_id}/unlock", response_model=schema.UnlockResponse)
async def unlock(
    lock_id: str,
    request: Request,
    services: Annotated[Services, Depends(get_services)],
    body: RemoteUnlockBody | None = None,
) -> dict:
    body = body or RemoteUnlockBody()
    stay = await stay_for(services, body.reservation_id) if body.reservation_id else None
    if body.actor == "guest" and stay is None:
        return schema.UnlockResponse(
            message="Select your reservation to unlock remotely."
        ).model_dump(by_alias=True)
    async with services.db.tx() as tx:
        lock = await tx.get(db.locks, lock_id)
        if lock is None:
            raise ApiError(404, "not_found", "Lock unavailable")
        claims = guest_claims(stay) if body.actor == "guest" else await staff_claims(tx, services)
        case = None
        if body.case_id:
            if (
                not body.case_id.isascii()
                or not body.case_id.isdecimal()
                or len(body.case_id) >= 19
            ):
                raise ApiError(404, "not_found", "Case unavailable")
            case = await tx.get(db.cases, int(body.case_id))
            if not case or (stay and case["reservation_id"] != stay["resource_id"]):
                raise ApiError(404, "not_found", "Case unavailable")
        if case is None:
            case, _ = await ensure_case(
                tx,
                services,
                reservation_id=stay["resource_id"] if stay else None,
                sender_type="device",
                sender_ref=lock_id,
                title=f"Remote unlock for {lock['name']}",
            )
        session = await ensure(tx, "case", case["id"])
    ctx = ToolCtx(services=services, case=case, session=session, actor=claims.actor())
    args = UnlockArgs(
        lock_id=lock_id,
        reservation_id=stay["resource_id"] if stay else None,
        unit_id=stay["unit_id"] if stay else lock["unit_id"],
    )
    key = request.headers.get("Idempotency-Key", "")[:120] or uuid4().hex
    verdict = await submit(ctx, REMOTE_UNLOCK, args, idem=f"unlock:{claims.sub}:{lock_id}:{key}")
    async with services.db.tx() as tx:
        lock = await tx.get(db.locks, lock_id)
    result = verdict.result
    unlocked = bool(result.get("unlocked"))
    if verdict.status == "done":
        services.bus.publish("lock.updated", lock_id, "Remote unlock attempt", services.now())
    return read.public_payload(
        services,
        schema.UnlockResponse(
            ok=unlocked,
            unlocked=unlocked,
            lock=mappers.lock(lock),
            message=result.get("message")
            or verdict.reason
            or "Remote unlock requires staff approval.",
            reason=verdict.reason or (result.get("message") if not unlocked else None),
            suggest_backup_keybox=bool(result.get("suggestBackupKeybox")),
            vault_handle=result.get("vaultHandle"),
        ),
    )
