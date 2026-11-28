"""The browser's mock lock action runs through the engine gate."""

from pydantic import BaseModel

from app.adapters import locks as adapter
from app.db.models import locks, reservations
from app.db.session import Tx
from app.facts.store import get_fact
from app.gate.hard_rules import LIVE
from app.ingest.credentials import state
from app.ingest.redact import make_handle
from app.tools.registry import Tool, ToolCtx, ToolError


class UnlockArgs(BaseModel):
    lock_id: str
    reservation_id: str | None = None
    unit_id: str | None = None


async def _unlock(ctx: ToolCtx, tx: Tx, args: UnlockArgs) -> dict:
    role = ctx.actor.get("role")
    if role not in ("guest", "admin") or not ctx.services.settings.sim_mode:
        raise ToolError("Remote unlock is available for demo stays.")
    now = ctx.now()
    lock = await tx.first(tx.select(locks, locks.c.resource_id == args.lock_id).with_for_update())
    if not lock:
        raise ToolError("Lock unavailable.")
    if role == "guest":
        stay = await tx.get(reservations, args.reservation_id)
        if not stay or ctx.actor.get("sub") != f"guest:{stay['resource_id']}":
            raise ToolError("This lock requires a verified stay.")
        fact = await get_fact(tx, stay["resource_id"], "guest_verified")
        verified = fact["value"] == "passed" if fact else stay["identity_verified"]
        if not verified:
            raise ToolError("Verify your identity before unlocking remotely.")
        start, end = adapter.stay_window(
            stay["arrival_date"],
            stay["departure_date"],
            stay["check_in_time"],
            stay["check_out_time"],
        )
        allowed = await adapter.locks_for_unit(tx, stay["unit_id"])
        if stay["lifecycle_state"] not in LIVE or not start <= now < end:
            raise ToolError("Remote unlock is only available during your stay.")
        if args.lock_id not in {row["resource_id"] for row in allowed}:
            raise ToolError("This lock does not belong to your stay.")
    if await adapter.remote_unlock(tx, lock, now):
        return {"unlocked": True, "message": f"Unlocked {lock['name']} remotely."}
    unit_id = args.unit_id or lock["unit_id"]
    handle = None
    if unit_id:
        for kind in ("backup_key", "key_box"):
            candidate = make_handle(unit_id, kind)
            if await state(tx, candidate, now) == "confirmed":
                handle = candidate
                break
    return {
        "unlocked": False,
        "message": "The lock is unreachable. Contact Arbio Operations for access.",
        "suggestBackupKeybox": bool(handle),
        "vaultHandle": handle,
    }


REMOTE_UNLOCK = Tool(
    name="remote_unlock",
    kind="change",
    args=UnlockArgs,
    run=_unlock,
    description="Unlock a mock lock for a verified demo stay or staff operator.",
    group="operator",
)
