from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from apps.api.deps import get_bus, get_repo, maybe_await
from packages.domain.models import (
    CamelModel,
    CasePriority,
    CaseRecord,
    CaseScope,
    CaseStatus,
    CaseTask,
    CaseTimelineItem,
    GuestConsent,
    OcelEvent,
    OwnerMessage,
    TeamName,
    utc_now_iso,
)

router = APIRouter(tags=["cases", "owners"])

_PM_TEAMS = frozenset(
    {
        "property_management_de",
        "property_management_at",
        "property management",
        "property_management",
        "pm",
    }
)


class CreateCaseBody(CamelModel):
    title: str
    summary: str = ""
    scope: CaseScope = "reservation"
    priority: CasePriority = "medium"
    status: CaseStatus = "open"
    city: str = "Berlin"
    unit_resource_ids: list[str] = Field(default_factory=list)
    reservation_resource_ids: list[str] = Field(default_factory=list)
    owner_team: TeamName = "Guest Communication"
    accountable_lead: str = "Lena Richter"
    behind_person: str = "Miriam Koch"
    sla_label: str = "High · Within 2h"
    guest_facing_status: str = ""
    situation_id: str | None = None


class PatchCaseBody(CamelModel):
    title: str | None = None
    summary: str | None = None
    priority: CasePriority | None = None
    status: CaseStatus | None = None
    owner_team: TeamName | None = None
    accountable_lead: str | None = None
    guest_facing_status: str | None = None
    ai_next_move: str | None = None
    ai_draft_reply: str | None = None
    contradiction: str | None = None


class CreateConsentBody(CamelModel):
    reservation_resource_id: str | None = None
    kind: Literal["entry", "move", "fallback_booking", "contact"] = "entry"
    window_from: str | None = None
    window_to: str | None = None
    attended_only: bool = False
    terms_summary: str = "Guest explicitly confirmed consent via structured button."
    source_message_id: str | None = None


class CreateTaskBody(CamelModel):
    title: str
    team: TeamName = "Guest Communication"
    assignee: str | None = None
    due_label: str = "Today"
    done: bool = False


class PatchTaskBody(CamelModel):
    title: str | None = None
    team: TeamName | None = None
    assignee: str | None = None
    due_label: str | None = None
    done: bool | None = None


class RespondOwnerApprovalBody(CamelModel):
    status: Literal["approved", "call_requested", "declined"]
    decision_note: str | None = None
    caller_team: str | None = None


class CreateOwnerMessageBody(CamelModel):
    owner_name: str
    sender: Literal["pm", "owner"] = "pm"
    sender_name: str = "Lukas Weber"
    body: str
    caller_team: str | None = None


def _is_pm_caller(caller_team: str | None) -> bool:
    if not caller_team:
        return True
    return caller_team.strip().lower() in _PM_TEAMS


@router.get("/cases")
async def list_cases() -> list[dict[str, Any]]:
    repo = get_repo()
    cases = await maybe_await(repo.list_cases())
    return [c.model_dump(by_alias=True) for c in cases]


@router.get("/cases/{case_id}")
async def get_case(case_id: str) -> dict[str, Any]:
    repo = get_repo()
    case = await maybe_await(repo.get_case(case_id))
    if not case:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")
    return case.model_dump(by_alias=True)


@router.post("/cases", status_code=201)
async def create_case(payload: CreateCaseBody) -> dict[str, Any]:
    repo = get_repo()
    bus = get_bus()
    now = utc_now_iso()
    case = CaseRecord(
        id=f"case-{uuid.uuid4().hex[:10]}",
        situation_id=payload.situation_id,
        title=payload.title,
        summary=payload.summary or payload.title,
        scope=payload.scope,
        priority=payload.priority,
        status=payload.status,
        city=payload.city,
        unit_resource_ids=payload.unit_resource_ids,
        reservation_resource_ids=payload.reservation_resource_ids,
        owner_team=payload.owner_team,
        accountable_lead=payload.accountable_lead,
        behind_person=payload.behind_person,
        sla_label=payload.sla_label,
        guest_facing_status=payload.guest_facing_status or "Case opened and under review.",
        timeline=[
            CaseTimelineItem(
                id=f"tl-{uuid.uuid4().hex[:8]}",
                at=now,
                actor=payload.accountable_lead,
                kind="system",
                text=f"Case created: {payload.title}",
            )
        ],
        opened_at=now,
        updated_at=now,
    )
    saved = await maybe_await(repo.upsert_case(case))
    await maybe_await(
        repo.log_ocel(
            OcelEvent(
                event_type="CaseOpened",
                actor=payload.accountable_lead,
                case_id=saved.id,
                reservation_id=saved.reservation_resource_ids[0]
                if saved.reservation_resource_ids
                else "",
                unit_id=saved.unit_resource_ids[0] if saved.unit_resource_ids else "",
                object_types=["case"],
                object_ids=[saved.id],
                data={"title": saved.title, "priority": saved.priority},
            )
        )
    )
    dumped = saved.model_dump(by_alias=True)
    await bus.publish("case.updated", dumped)
    return dumped


@router.patch("/cases/{case_id}")
async def patch_case(case_id: str, payload: PatchCaseBody) -> dict[str, Any]:
    repo = get_repo()
    bus = get_bus()
    case = await maybe_await(repo.get_case(case_id))
    if not case:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")

    updates = payload.model_dump(exclude_none=True)
    if not updates:
        return case.model_dump(by_alias=True)

    changed_keys = ", ".join(updates.keys())
    tl = CaseTimelineItem(
        id=f"tl-{uuid.uuid4().hex[:8]}",
        at=utc_now_iso(),
        actor="Operations",
        kind="team",
        text=f"Updated case fields ({changed_keys})",
    )
    case_updated = case.model_copy(
        update={
            **updates,
            "timeline": [*case.timeline, tl],
            "file_version": case.file_version + 1,
            "updated_at": utc_now_iso(),
        }
    )
    saved = await maybe_await(repo.upsert_case(case_updated))
    dumped = saved.model_dump(by_alias=True)
    await bus.publish("case.updated", dumped)
    return dumped


@router.post("/cases/{case_id}/consent", status_code=201)
async def record_guest_consent(case_id: str, payload: CreateConsentBody) -> dict[str, Any]:
    """Records structured GuestConsent(source_kind='button') to unblock waiting Frame actions."""
    repo = get_repo()
    bus = get_bus()
    case = await maybe_await(repo.get_case(case_id))
    if not case:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")

    rsv_id = payload.reservation_resource_id or (
        case.reservation_resource_ids[0] if case.reservation_resource_ids else ""
    )
    if not rsv_id:
        raise HTTPException(
            status_code=400,
            detail="reservationResourceId is required when case has no linked reservation",
        )

    consent = GuestConsent(
        id=f"cns-{uuid.uuid4().hex[:10]}",
        reservation_resource_id=rsv_id,
        case_id=case.id,
        kind=payload.kind,
        window_from=payload.window_from,
        window_to=payload.window_to,
        attended_only=payload.attended_only,
        terms_summary=payload.terms_summary,
        source_kind="button",
        source_message_id=payload.source_message_id,
        status="granted",
        created_at=utc_now_iso(),
    )
    saved_consent = await maybe_await(repo.add_guest_consent(consent))

    tl = CaseTimelineItem(
        id=f"tl-cns-{uuid.uuid4().hex[:8]}",
        at=utc_now_iso(),
        actor="Guest",
        kind="guest",
        text=(
            f"Structured consent button granted ({consent.kind}"
            f"{', attended only' if consent.attended_only else ''}): {consent.terms_summary}"
        ),
    )
    updated_case = case.model_copy(
        update={
            "timeline": [*case.timeline, tl],
            "file_version": case.file_version + 1,
            "updated_at": utc_now_iso(),
        }
    )
    saved_case = await maybe_await(repo.upsert_case(updated_case))

    await maybe_await(
        repo.log_ocel(
            OcelEvent(
                event_type="GuestConsentGranted",
                actor="guest",
                modality="system_button",
                case_id=case.id,
                reservation_id=rsv_id,
                object_types=["guest_consent", "case", "reservation"],
                object_ids=[saved_consent.id, case.id, rsv_id],
                data={
                    "kind": saved_consent.kind,
                    "sourceKind": "button",
                    "attendedOnly": saved_consent.attended_only,
                    "windowFrom": saved_consent.window_from,
                    "windowTo": saved_consent.window_to,
                },
            )
        )
    )

    await bus.publish("case.updated", saved_case.model_dump(by_alias=True))
    return {
        "consent": saved_consent.model_dump(by_alias=True),
        "case": saved_case.model_dump(by_alias=True),
    }


@router.post("/cases/{case_id}/tasks", status_code=201)
async def add_case_task(case_id: str, payload: CreateTaskBody) -> dict[str, Any]:
    repo = get_repo()
    bus = get_bus()
    case = await maybe_await(repo.get_case(case_id))
    if not case:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")

    task = CaseTask(
        id=f"task-{uuid.uuid4().hex[:8]}",
        title=payload.title,
        team=payload.team,
        assignee=payload.assignee,
        done=payload.done,
        due_label=payload.due_label,
    )
    tl = CaseTimelineItem(
        id=f"tl-task-{uuid.uuid4().hex[:8]}",
        at=utc_now_iso(),
        actor=payload.assignee or payload.team,
        kind="team",
        text=f"Task added: {task.title}",
    )
    updated_case = case.model_copy(
        update={
            "tasks": [*case.tasks, task],
            "timeline": [*case.timeline, tl],
            "file_version": case.file_version + 1,
            "updated_at": utc_now_iso(),
        }
    )
    saved_case = await maybe_await(repo.upsert_case(updated_case))
    await bus.publish("case.updated", saved_case.model_dump(by_alias=True))
    return {
        "task": task.model_dump(by_alias=True),
        "case": saved_case.model_dump(by_alias=True),
    }


@router.patch("/cases/{case_id}/tasks/{task_id}")
async def patch_case_task(
    case_id: str,
    task_id: str,
    payload: PatchTaskBody,
) -> dict[str, Any]:
    repo = get_repo()
    bus = get_bus()
    case = await maybe_await(repo.get_case(case_id))
    if not case:
        raise HTTPException(status_code=404, detail=f"Case not found: {case_id}")

    updates = payload.model_dump(exclude_none=True)
    updated_tasks: list[CaseTask] = []
    target_task: CaseTask | None = None
    for t in case.tasks:
        if t.id == task_id:
            target_task = t.model_copy(update=updates)
            updated_tasks.append(target_task)
        else:
            updated_tasks.append(t)

    if target_task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")

    updated_case = case.model_copy(
        update={
            "tasks": updated_tasks,
            "file_version": case.file_version + 1,
            "updated_at": utc_now_iso(),
        }
    )
    saved_case = await maybe_await(repo.upsert_case(updated_case))
    await bus.publish("case.updated", saved_case.model_dump(by_alias=True))
    return {
        "task": target_task.model_dump(by_alias=True),
        "case": saved_case.model_dump(by_alias=True),
    }


# ---------------------------------------------------------------------------
# Owner Portal Endpoints (Hard Rule 8 / T22: PM-only owner messaging channel!)
# ---------------------------------------------------------------------------
@router.post("/owners/approvals/{approval_id}/respond")
async def respond_owner_approval(
    approval_id: str,
    payload: RespondOwnerApprovalBody,
) -> dict[str, Any]:
    if payload.caller_team and not _is_pm_caller(payload.caller_team):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "hr8_owner_channel_violation",
                "hardRule": "HR8/T22",
                "message": "Only Property Management (property_management_de/at) or the owner may act on owner approvals.",
            },
        )

    repo = get_repo()
    bus = get_bus()
    approvals = await maybe_await(repo.list_owner_approvals())
    target = next((a for a in approvals if a.id == approval_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Owner approval not found: {approval_id}")

    updated = target.model_copy(
        update={
            "status": payload.status,
            "decision_note": payload.decision_note,
        }
    )
    saved = await maybe_await(repo.upsert_owner_approval(updated))

    await maybe_await(
        repo.log_ocel(
            OcelEvent(
                event_type="OwnerApprovalResponded",
                actor=target.owner_name,
                case_id=target.case_id,
                unit_id=target.unit_resource_id,
                object_types=["owner_approval", "case"],
                object_ids=[saved.id, target.case_id],
                data={"status": saved.status, "amountEur": saved.amount_eur},
            )
        )
    )
    dumped = saved.model_dump(by_alias=True)
    await bus.publish("owner.approval.updated", dumped)
    return dumped


@router.post("/owners/messages", status_code=201)
async def post_owner_message(payload: CreateOwnerMessageBody) -> dict[str, Any]:
    """Strict HR8/T22 enforcement: owner communication channel is PM-only."""
    if payload.sender == "pm":
        if payload.caller_team is not None and not _is_pm_caller(payload.caller_team):
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "hr8_pm_only_owner_channel",
                    "hardRule": "HR8/T22",
                    "message": (
                        f"Caller team '{payload.caller_team}' is not authorized to message property owners. "
                        "Only property_management_de / property_management_at may contact owners."
                    ),
                },
            )
    elif payload.caller_team is not None and not _is_pm_caller(payload.caller_team):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "hr8_pm_only_owner_channel",
                "hardRule": "HR8/T22",
                "message": "Non-PM teams cannot post to the owner communication channel.",
            },
        )

    repo = get_repo()
    bus = get_bus()
    msg = OwnerMessage(
        id=f"omsg-{uuid.uuid4().hex[:10]}",
        owner_name=payload.owner_name,
        sender=payload.sender,
        sender_name=payload.sender_name,
        body=payload.body,
        sent_at=utc_now_iso(),
    )
    saved = await maybe_await(repo.add_owner_message(msg))
    await maybe_await(
        repo.log_ocel(
            OcelEvent(
                event_type="OwnerMessageSent",
                actor=payload.sender_name,
                object_types=["owner_message"],
                object_ids=[saved.id],
                data={"ownerName": saved.owner_name, "sender": saved.sender},
            )
        )
    )
    dumped = saved.model_dump(by_alias=True)
    await bus.publish("owner.message.created", dumped)
    return dumped
