"""The context pack built by code before each agent turn (plan section 13).

Inside a budget: the stay and guest, the resolved unit, open faults on the unit and
building, what was already said to the guest, the top knowledge chunks, the top three
precedents, and who is on shift now. Every item carries its source and date.
"""

from datetime import datetime
from typing import Any

from app.db.models import faults, needs, pending_calls, promises, reservations, units
from app.db.session import Row, Tx
from app.facts.store import agent_view, facts_for, get_fact, paid_extras, scope_chain
from app.retrieval.precedents import top as top_precedents
from app.retrieval.resolve import resolve_unit
from app.retrieval.search import search
from app.tickets.service import open_tickets_for
from app.timeutil import to_local


def _iso(v: Any) -> Any:
    # Instants in local time with offset, so they read the same as ``now``.
    if isinstance(v, datetime):
        return to_local(v).isoformat()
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
                "hypothesis": n["hypothesis"],
                "assignment_identity": (n["assignment_identity"] or {}).get("work_type"),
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


async def stay_view(tx: Tx, rsv: Row) -> dict[str, Any]:
    """The stay as the agent reads it: who, when, which flat, paid and verified or not.

    One shape for the context pack and the ``get_stay`` tool, so the facts a turn starts
    with are the ones a read would return.
    """
    unit = await tx.get(units, rsv["unit_id"]) if rsv["unit_id"] else None
    raw = rsv["raw"] or {}
    verified = await get_fact(tx, rsv["resource_id"], "guest_verified")
    return {
        "reservation_id": rsv["resource_id"],
        "guest_first_name": rsv["guest_first_name"],
        "unit_id": rsv["unit_id"],
        "unit_name": unit["name"] if unit else None,
        "arrival": _iso(rsv["arrival_date"]),
        "departure": _iso(rsv["departure_date"]),
        "check_in_time": rsv["check_in_time"],
        "check_out_time": rsv["check_out_time"],
        "lifecycle_state": rsv["lifecycle_state"],
        "payment_state": rsv["payment_state"],
        "identity_verified_at_booking": rsv["identity_verified"],
        "guests": rsv["num_guests"],
        "language": rsv["language"],
        "channel": rsv["channel"],
        "total_price": float(rsv["total_price"]) if rsv["total_price"] is not None else None,
        "nightly_rate": (raw.get("pricing") or {}).get("nightlyRate"),
        "nights": (rsv["departure_date"] - rsv["arrival_date"]).days,
        "estimated_arrival": ((raw.get("guest") or {}).get("trip") or {}).get(
            "estimatedArrivalTime"
        ),
        "guest_notes": (raw.get("operationalData") or {}).get("guestNotes"),
        "verified_now": bool(verified and verified["value"] == "passed"),
        "extras": [
            {"name": e.get("name"), "amount": e.get("amount"), "currency": e.get("currency")}
            for e in (raw.get("pricing") or {}).get("extras") or []
            if isinstance(e, dict)
        ],
        # A garage or parking extra on a paid booking: the space is already booked.
        "garage_paid": "garage" in paid_extras(rsv),
    }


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
    pack: dict[str, Any] = {
        "now": to_local(services.now()).strftime("%A %Y-%m-%d %H:%M"),
        "state": await case_state(tx, case, fault),
    }
    rsv = None
    if case and case["reservation_id"]:
        # What guests ask about most (dates, times, payment, verification) is in the pack,
        # so a turn can answer without first reading the stay through a tool.
        rsv = await tx.get(reservations, case["reservation_id"])
        if rsv is not None:
            pack["stay"] = await stay_view(tx, rsv)
    view = None
    if unit_id:
        pack["unit"] = await resolve_unit(tx, unit_id)
        subjects = [unit_id]
        if pack["unit"]:
            subjects += [s for s in (pack["unit"]["building_id"], pack["unit"]["property_id"]) if s]
        # Disputed facts read conflicting; paid-access facts are withheld until paid.
        unit_row = await tx.get(units, unit_id)
        rows = await facts_for(tx, subjects)
        scope = scope_chain(unit_row) or [unit_id]
        view = await agent_view(tx, rows, scope, paid=paid_extras(rsv))
        pack["facts"] = [
            {
                **{k: f[k] for k in ("id", "subject", "attribute", "value", "status")},
                **({"disputed": f["disputed"]} if "disputed" in f else {}),
            }
            for f in view.facts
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
        knowledge = await search(tx, query, unit_id=unit_id, limit=4)
        pack["knowledge"] = view.knowledge(knowledge) if view else knowledge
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
