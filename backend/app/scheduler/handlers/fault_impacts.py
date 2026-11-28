"""``fault_impacts``: for every open fault or planned change, the stays that overlap it
and are not yet in ``impacts`` (plan sections 17 and 21). Adds them as ``possible`` and
sends a ``fault_update`` to just the new cases, so a stay that begins while the fault is
open is told before arrival."""

from typing import Any

from app.cases.service import ensure_case
from app.db.models import faults, impacts
from app.faults.service import add_impact, emit_update, overlapping_stays
from app.scheduler.handlers.base import add_finding, result, unit_rows


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    events = found = 0
    async with services.db.tx() as tx:
        open_faults = await tx.all(
            tx.select(faults, faults.c.status == "open").order_by(faults.c.id)
        )
        if not open_faults:
            return result()
        units = await unit_rows(tx)
        for fault in open_faults:
            known = set(
                await tx.scalars(
                    tx.select_cols(impacts, impacts.c.reservation_id).where(
                        impacts.c.fault_id == fault["id"]
                    )
                )
            )
            added: list[int] = []
            for stay in await overlapping_stays(tx, fault, now):
                rid = stay["resource_id"]
                if rid in known:
                    continue
                case, _ = await ensure_case(tx, services, reservation_id=rid)
                if not await add_impact(tx, fault["id"], rid, case["id"], "possible"):
                    continue
                known.add(rid)
                added.append(case["id"])
                unit = units.get(stay["unit_id"])
                unit_name = unit["name"] if unit else stay["unit_id"]
                arrives = stay["arrival_date"]
                finding = await add_finding(
                    tx,
                    services,
                    task,
                    check="fault_impacts",
                    dedupe_key=f"fault_impacts:{fault['id']}:{rid}",
                    summary=(
                        f"{stay['guest_name'] or rid} ({unit_name}, "
                        f"from {arrives:%a %d %b}) overlaps open fault {fault['id']}: "
                        f"{fault['title'] or fault['symptom']}"
                    ),
                    situation_type=None,
                    subject_ref=f"fault:{fault['id']}",
                    proof=[f"fault:{fault['id']}", rid],
                    affected_stays=[rid],
                    deadline_at=fault["effective_from"]
                    if fault["effective_from"] and fault["effective_from"] > now
                    else None,
                    city=unit["city"] if unit else None,
                    property_id=unit["property_id"] if unit else None,
                    severity=70,
                    case_id=case["id"],
                    fault_id=fault["id"],
                )
                found += finding is not None
            if added:
                events += await emit_update(tx, services, fault, "stay added", case_ids=added)
    return result(events, found)
