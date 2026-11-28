"""The context pack built by code before each agent turn (plan section 13).

Inside a budget: the stay and guest, the resolved unit, open faults on the unit and
building, what was already said to the guest, the top knowledge chunks, the top three
precedents, and who is on shift now. Every item carries its source and date.
"""

from typing import Any

from app.db.models import faults, needs, pending_calls, promises, units
from app.db.session import Row, Tx
from app.facts.store import facts_for
from app.retrieval.precedents import top as top_precedents
from app.retrieval.resolve import resolve_unit
from app.retrieval.search import search
from app.tickets.service import open_tickets_for


def _iso(v: Any) -> Any:
    return v.isoformat() if hasattr(v, "isoformat") else v


async def case_state(tx: Tx, case: Row | None, fault: Row | None = None) -> dict[str, Any]:
    """Case state written by code: needs, tickets, promises, pending decisions, facts."""
    out: dict[str, Any] = {}
    if case:
        open_needs = await tx.all(
            tx.select(needs, needs.c.case_id == case["id"]).order_by(needs.c.id)
        )
        out["case"] = {
            "id": case["id"],
            "status": case["status"],
            "priority": case["priority"],
            "mode": case["mode"],
            "first_reply_due_at": _iso(case["first_reply_due_at"]),
            "next_update_due_at": _iso(case["next_update_due_at"]),
            "flags": case["flags"],
        }
        out["needs"] = [
            {
                "id": n["id"],
                "summary": n["summary"],
                "situation_type": n["situation_type"],
                "status": n["status"],
                "step": n["step"],
                "waiting_on": n["waiting_on"],
                "fault_id": n["fault_id"],
                "proof": n["proof"],
                "proof_seen": n["proof_seen"],
            }
            for n in open_needs
        ]
        out["promises"] = [
            {"id": p["id"], "text": p["text"], "due_at": _iso(p["due_at"]), "status": p["status"]}
            for p in await tx.all(tx.select(promises, promises.c.case_id == case["id"]))
        ]
    tix = await open_tickets_for(
        tx,
        case_id=case["id"] if case else None,
        fault_id=fault["id"] if fault and not case else None,
    )
    out["tickets"] = [
        {
            "id": t["id"],
            "type": t["type"],
            "kind": t["kind"],
            "title": t["title"],
            "owner_type": t["owner_type"],
            "owner_ref": t["owner_ref"],
            "status": t["status"],
            "planned_at": _iso(t["planned_at"]),
            "answer_by": _iso(t["answer_by"]),
            "goal_key": t["goal_key"],
        }
        for t in tix
    ]
    return out


async def fault_lines(tx: Tx, unit_id: str | None) -> list[dict[str, Any]]:
    if not unit_id:
        return []
    unit = await tx.get(units, unit_id)
    scope = (
        [s for s in (unit_id, unit["building_id"], unit["property_id"]) if s] if unit else [unit_id]
    )
    rows = await tx.all(tx.select(faults, faults.c.status == "open", faults.c.scope_id.in_(scope)))
    return [
        {
            "fault_id": f["id"],
            "kind": f["kind"],
            "symptom": f["symptom"],
            "owner_party": f["owner_party"],
            "owner_team": f["owner_team"],
            "eta_at": _iso(f["eta_at"]),
            "eta_status": f["eta_status"],
            "claimed_eta_at": _iso(f["claimed_eta_at"]),
            "effective_from": _iso(f["effective_from"]),
            "source": f["source_ref"],
        }
        for f in rows
    ]


async def build(
    services: Any,
    tx: Tx,
    *,
    case: Row | None,
    fault: Row | None,
    query: str,
    session_id: int,
    situation_type: str | None,
) -> dict[str, Any]:
    unit_id = (
        case["unit_id"]
        if case
        else (fault["scope_id"] if fault and fault["scope"] == "unit" else None)
    )
    pack: dict[str, Any] = {"state": await case_state(tx, case, fault)}
    if unit_id:
        pack["unit"] = await resolve_unit(tx, unit_id)
        subjects = [unit_id]
        if pack["unit"]:
            subjects += [s for s in (pack["unit"]["building_id"], pack["unit"]["property_id"]) if s]
        pack["facts"] = [
            {k: f[k] for k in ("id", "subject", "attribute", "value", "status")}
            for f in await facts_for(tx, subjects)
        ]
        from app.inventory import service as inv_service

        inv_rows = await inv_service.list_inventory(tx, unit_id=unit_id)
        pack["inventory"] = [
            {
                "id": it["id"],
                "name": it["name"],
                "inventory_type": it["inventory_type"],
                "status": it["status"],
                "quantity_available": it["quantity_available"],
                "location": it["location"],
                "delivery_mode": it["delivery_mode"],
                "requires_approval": it["requires_approval"],
            }
            for it in inv_rows
        ]
    pack["faults"] = await fault_lines(tx, unit_id)
    if query:
        pack["knowledge"] = await search(tx, query, unit_id=unit_id, limit=4)
    pack["precedents"] = await top_precedents(tx, situation_type, unit_id=unit_id)
    pending = await tx.all(
        tx.select(
            pending_calls,
            pending_calls.c.session_id == session_id,
            pending_calls.c.resolved_at.is_(None),
        )
    )
    pack["waiting_for"] = [
        {"tool": p["tool"], "ticket_id": p["ref_id"], "since": _iso(p["created_at"])}
        for p in pending
    ]
    team = "guest_comm_de_at"
    shift, nxt = await services.permission.on_shift(team)
    pack["on_shift"] = {"team": team, "people": [s.name for s in shift], "next_available_at": nxt}
    return pack


def context_items(pack: dict[str, Any]) -> list[dict[str, Any]]:
    items = [
        {"source_ref": k["source_ref"], "kind": k["source_type"], "status": "lead"}
        for k in pack.get("knowledge", [])
    ]
    items += [
        {"source_ref": p["source_ref"], "kind": "precedent"} for p in pack.get("precedents", [])
    ]
    items += [
        {"source_ref": f"fault:{f['fault_id']}", "kind": "fault", "status": f["eta_status"]}
        for f in pack.get("faults", [])
    ]
    items += [
        {"source_ref": f"fact:{f['id']}", "kind": "fact", "status": f["status"]}
        for f in pack.get("facts", [])
        if f["status"] != "confirmed"
    ]
    return items
