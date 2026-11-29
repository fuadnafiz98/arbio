import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.db.models import events, tickets, uploads
from app.db.session import Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.identity.claims import Claims
from app.investigations.evidence import safe_text
from app.investigations.service import (
    TARGETS,
    TEAMS,
    Target,
    _open_target,
    publish_disposition,
    record_link,
    retire_handover,
)
from app.ports.permission import PermissionUnavailable
from app.tickets.proof import any_satisfies


class ReviewBody(BaseModel):
    action: Literal["retry", "resolve", "link", "resume"]
    note: str = Field(min_length=1, max_length=1200)
    target: Target | None = None
    proof_ticket_id: int | None = Field(default=None, gt=0, lt=2**63)

    @field_validator("note")
    @classmethod
    def nonempty_note(cls, note: str) -> str:
        if not note.strip():
            raise ValueError("Give a review note")
        return note.strip()


class ReviewError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


async def _allow(
    services: Any,
    claims: Claims,
    action: str,
    event_id: int,
    current: dict,
    target: Target | None,
) -> None:
    if claims.team not in {current.get("owner_ref"), "central_ops"} or claims.team is None:
        raise ReviewError(
            403, "wrong_team", "The owning team or Central Ops can review this report"
        )
    if current.get("sensitive") and action == "resolve" and not claims.step_up:
        raise ReviewError(
            403, "step_up_required", "Confirm your authority to resolve a sensitive report"
        )
    try:
        answer = await services.permission.check(
            claims.actor(),
            f"event:investigation_{action}",
            {"event_id": event_id, "target": target.model_dump() if target else None},
            {
                "owner_ref": current.get("owner_ref"),
                "sensitive": bool(current.get("sensitive")),
                "step_up": claims.step_up,
            },
        )
    except PermissionUnavailable as exc:
        raise ReviewError(
            503, "permission_unavailable", "The permission service is unreachable"
        ) from exc
    if answer.decision != "allow":
        raise ReviewError(
            403, "not_permitted", answer.reason or "Review action requires permission"
        )


async def _has_photo(tx: Tx, items: list[dict]) -> bool:
    for item in items:
        if item.get("kind") != "photo":
            continue
        urls = [item["url"]] if item.get("url") else item.get("urls") or []
        tokens = [
            match[1]
            for url in urls
            if isinstance(url, str)
            and (match := re.fullmatch(r"/api/v1/(?:uploads|ui/media)/([A-Za-z0-9_-]+)", url))
        ]
        filters = [uploads.c.token.in_(tokens), uploads.c.mime.like("image/%")]
        if item.get("by"):
            filters.append(uploads.c.created_by == item["by"])
        if tokens and await tx.first(tx.select(uploads, *filters).limit(1)):
            return True
    return False


async def _validate_proof(
    tx: Tx, target: Target | None, proof_ticket_id: int, current: dict
) -> None:
    job = await tx.first(tx.select(tickets, tickets.c.id == proof_ticket_id).with_for_update())
    recorded_refs = {row["ref"] for row in current.get("evidence", [])}
    matches = (
        target is not None
        and job is not None
        and (
            (target.type == "ticket" and target.id == job["id"])
            or (
                f"ticket:{proof_ticket_id}" in recorded_refs
                and (
                    (target.type == "case" and target.id == job["case_id"])
                    or (target.type == "fault" and target.id == job["fault_id"])
                )
            )
        )
    )
    if (
        not matches
        or job["type"] != "job"
        or job["status"] != "proven"
        or not job["proof_type"]
        or not any_satisfies(job["proof_type"], job["proof"] or [])
        or (job["proof_type"] == "photo" and not await _has_photo(tx, job["proof"] or []))
    ):
        raise ReviewError(
            409,
            "matching_proof_required",
            "Give a proven job with matching evidence for the linked target",
        )


async def review(
    tx: Tx,
    services: Any,
    event_id: int,
    body: ReviewBody,
    claims: Claims,
) -> dict:
    event = await tx.first(tx.select(events, events.c.id == event_id).with_for_update())
    if event is None or not event["investigation"]:
        raise ReviewError(404, "investigation_not_found", "No investigation exists for this event")
    current = event["investigation"]
    prior_target = Target.model_validate(current["target"]) if current.get("target") else None
    target = body.target or prior_target
    await _allow(services, claims, body.action, event_id, current, target)
    note = safe_text(services, body.note, 1200)
    signature = {
        "action": body.action,
        "note": note,
        "actor": claims.sub,
        "target": target.model_dump() if target else None,
        "proof_ticket_id": body.proof_ticket_id,
    }
    history = current.get("history", [])
    if history and all(history[-1].get(key) == value for key, value in signature.items()):
        return current
    if event["status"] in ("queued", "processing"):
        raise ReviewError(409, "investigation_in_progress", "Wait for the investigation to finish")
    if body.proof_ticket_id and body.action != "resolve":
        raise ReviewError(422, "unexpected_proof", "Proof applies to the resolve action")
    if body.target and body.action not in ("link", "resume"):
        raise ReviewError(422, "unexpected_target", "A target applies to link or resume")

    now = services.now()
    by = claims.name or claims.sub
    update = {
        "history": [
            *history,
            {
                **signature,
                "at": now.isoformat(),
                "previous": {
                    key: current.get(key)
                    for key in (
                        "status",
                        "summary",
                        "why",
                        "next_step",
                        "target",
                        "evidence",
                        "owner_ref",
                    )
                },
            },
        ]
    }
    if body.action == "retry":
        if (
            prior_target
            and current["status"] in ("linked", "acted")
            and await tx.get(TARGETS[prior_target.type], prior_target.id)
        ):
            await record_link(
                tx,
                services,
                event,
                prior_target,
                by,
                "The operator reopened this report for verification.",
                superseded=True,
            )
        update.update(status="pending", source_ref=f"event:{event_id}")
        await tx.set(
            events,
            event_id,
            investigation={**current, **update},
            status="queued",
            error=None,
            processed_at=None,
            case_ids=[],
            fault_id=None,
        )
        publish_disposition(tx, services, event_id, {**current, **update})
        tx.after_commit(services.wake.set)
        return {**current, **update}

    if body.action == "resolve":
        if body.proof_ticket_id:
            await _validate_proof(tx, target, body.proof_ticket_id, current)
            update.update(status="resolved", proof_ref=f"ticket:{body.proof_ticket_id}")
        else:
            update.update(status="no_action", why=note, proof_ref=None)
    else:
        if target is None:
            raise ReviewError(422, "missing_target", "Choose a case, fault or ticket")
        row = await tx.first(
            tx.select(
                TARGETS[target.type], TARGETS[target.type].c.id == target.id
            ).with_for_update()
        )
        if not _open_target(target, row):
            raise ReviewError(409, "target_unavailable", "Choose an open case, fault or ticket")
        if target.type == "ticket" and target.id == current.get("ticket_id"):
            raise ReviewError(422, "self_link", "Choose the operational work this report concerns")
        if body.action == "resume":
            if current.get("sensitive") or target.type == "ticket":
                raise ReviewError(
                    409, "person_required", "Use the existing human work path for this report"
                )
            if prior_target != target or current["status"] != "linked":
                raise ReviewError(
                    409, "confirm_link", "Link the verified target before resuming its session"
                )
            if target.type == "case" and row["mode"] == "person":
                raise ReviewError(
                    409,
                    "person_required",
                    "Return the case to the assistant through the case controls",
                )
            resume_id, _ = await enqueue(
                tx,
                services,
                internal(
                    "staff_message",
                    now,
                    {f"{target.type}_id": target.id, "investigation_event_id": event_id},
                    f"An operator verified a report and requested follow-up. {note}",
                    dedupe=f"investigation:{event_id}:resume:{len(history)}",
                ),
            )
            update.update(status="acted", resume_event_id=resume_id)
        else:
            if prior_target == target and current["status"] == "acted":
                return current
            if (
                prior_target
                and prior_target != target
                and current["status"] in ("linked", "acted")
                and await tx.get(TARGETS[prior_target.type], prior_target.id)
            ):
                await record_link(
                    tx,
                    services,
                    event,
                    prior_target,
                    by,
                    f"The operator corrected the target to {target.ref}.",
                    superseded=True,
                )
            if prior_target != target or current["status"] not in ("linked", "acted"):
                await record_link(tx, services, event, target, by, note)
            update.update(
                status="linked", target=target.model_dump(), subject_ref=target.ref, proof_ref=None
            )
            if not current.get("sensitive"):
                owner = {
                    "case": row.get("behind_team") or "guest_comm_de_at",
                    "fault": row.get("owner_team"),
                    "ticket": row.get("owner_ref") if row.get("owner_type") == "team" else None,
                }[target.type]
                if owner in TEAMS:
                    update.update(owner_ref=owner, owner_label=TEAMS[owner])
                update.update(question=None, next_step="Follow up through the linked work record.")
            if target.type != "case":
                await tx.set(events, event_id, case_ids=[])
            if target.type != "fault":
                await tx.set(events, event_id, fault_id=None)

    retire = update["status"] in ("resolved", "no_action") or (
        update["status"] == "linked" and not current.get("sensitive")
    )
    if retire and current.get("ticket_id"):
        await retire_handover(tx, services, current["ticket_id"], by, note)
    if update["status"] in ("resolved", "no_action"):
        update.update(next_step=None, question=None)
    result = {**current, **update, "reviewed_at": now.isoformat()}
    await tx.set(events, event_id, investigation=result)
    publish_disposition(tx, services, event_id, result)
    return result
