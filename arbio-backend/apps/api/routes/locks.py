from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import Field

from apps.api.deps import get_bus, get_repo, maybe_await
from packages.domain.models import ActionProposal, CamelModel, OcelEvent, utc_now_iso

router = APIRouter(tags=["locks"])


class RemoteUnlockBody(CamelModel):
    reservation_id: str | None = None
    case_id: str | None = None
    actor: str = Field(default="operator")
    reason: str = Field(default="Remote unlock requested from Arbio UI")


@router.post("/locks/{lock_id}/unlock")
async def trigger_remote_unlock(
    lock_id: str,
    payload: RemoteUnlockBody | None = None,
) -> dict[str, Any]:
    """Trigger remote smart lock unlock through Baton FrameGate.

    Enforces realistic live battery check (<= 10% or offline fails and suggests
    vaulted backup keybox dispatch without ever exposing raw digits in logs),
    appends OCEL ``LockOpened`` / ``LockUnreachable``, and broadcasts
    ``lock.updated`` over SSE.
    """
    body = payload or RemoteUnlockBody()
    repo = get_repo()
    bus = get_bus()

    lock = await maybe_await(repo.get_smart_lock(lock_id))
    if not lock:
        raise HTTPException(status_code=404, detail=f"Smart lock not found: {lock_id}")

    # Run live lock health check through Baton's 11-step FrameGate
    frame_decision_dict: dict[str, Any] | None = None
    try:
        from services.frame.gate import FrameGate

        gate = FrameGate(repo)
        proposal = ActionProposal(
            action_name="check_lock_health",
            params={
                "lock_id": lock_id,
                "unit_id": lock.unit_resource_id or "",
            },
            case_id=body.case_id,
            reservation_id=body.reservation_id,
            unit_id=lock.unit_resource_id,
            caller_role=body.actor,
            audience="staff",
        )
        decision = await maybe_await(gate.execute(proposal))
        frame_decision_dict = decision.model_dump(by_alias=True)
    except Exception:
        frame_decision_dict = None

    battery = lock.battery_level if lock.battery_level is not None else 100
    is_offline = lock.status.lower() in ("offline", "unreachable", "error")
    is_critical_battery = battery <= 10

    if is_offline or is_critical_battery or (
        frame_decision_dict is not None and not frame_decision_dict.get("allowed", True)
    ):
        updated_lock = lock.model_copy(
            update={
                "status": "offline" if is_offline else lock.status,
                "lock_state": "unreachable",
                "last_seen_at": utc_now_iso(),
            }
        )
        await maybe_await(repo.update_smart_lock(updated_lock))

        # Look up a vault handle suggestion (NEVER raw digits!)
        vault_handle_suggestion: str | None = None
        if lock.unit_resource_id:
            creds = await maybe_await(
                repo.find_vault_credentials_for_resource(
                    lock.unit_resource_id, rsv_id=body.reservation_id
                )
            )
            keybox = next((c for c in creds if c.kind == "keybox"), None)
            if keybox:
                vault_handle_suggestion = keybox.vault_handle

        reason = (
            f"Lock {lock.name} battery is critically low ({battery}%) and cannot execute remote unlock. "
            "Dispatch vaulted backup keybox to guest chat instead."
            if is_critical_battery
            else f"Lock {lock.name} is currently {lock.status}. Use vaulted backup keybox dispatch."
        )

        await maybe_await(
            repo.log_ocel(
                OcelEvent(
                    event_type="LockUnreachable",
                    actor=body.actor,
                    case_id=body.case_id or "",
                    reservation_id=body.reservation_id or "",
                    unit_id=lock.unit_resource_id or "",
                    object_types=["smart_lock"],
                    object_ids=[lock.resource_id],
                    data={
                        "batteryLevel": battery,
                        "status": updated_lock.status,
                        "suggestBackupKeybox": True,
                        "vaultHandle": vault_handle_suggestion or "vault:kb:backup",
                    },
                )
            )
        )
        await bus.publish(
            "lock.updated",
            {
                "lock": updated_lock.model_dump(by_alias=True),
                "unlocked": False,
                "reason": reason,
                "suggestBackupKeybox": True,
            },
        )
        return {
            "ok": False,
            "unlocked": False,
            "lock": updated_lock.model_dump(by_alias=True),
            "message": reason,
            "reason": reason,
            "suggestBackupKeybox": True,
            "vaultHandle": vault_handle_suggestion,
            "frameDecision": frame_decision_dict,
        }

    # Battery healthy & online -> remote unlock succeeds
    updated_lock = lock.model_copy(
        update={
            "lock_state": "unlocked",
            "last_seen_at": utc_now_iso(),
        }
    )
    await maybe_await(repo.update_smart_lock(updated_lock))

    await maybe_await(
        repo.log_ocel(
            OcelEvent(
                event_type="LockOpened",
                actor=body.actor,
                case_id=body.case_id or "",
                reservation_id=body.reservation_id or "",
                unit_id=lock.unit_resource_id or "",
                object_types=["smart_lock"],
                object_ids=[lock.resource_id],
                data={"batteryLevel": battery, "method": "remote_unlock"},
            )
        )
    )
    await bus.publish(
        "lock.updated",
        {
            "lock": updated_lock.model_dump(by_alias=True),
            "unlocked": True,
        },
    )
    return {
        "ok": True,
        "unlocked": True,
        "message": f"Unlocked {lock.name} remotely.",
        "lock": updated_lock.model_dump(by_alias=True),
        "frameDecision": frame_decision_dict,
    }
