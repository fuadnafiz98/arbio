"""Hard rules: safety limits, not policy.

No permission answer, playbook or feedback overrides them. Each check returns ``None``
when the call may continue, a refusal reason, or a forced ``ask`` (owner consent).

Design note: the limits are plain code in one file, so the learning loop can change
playbooks and rules without moving them. Several checks match keywords in free text
(see the patterns below), so they are only as good as those word lists.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from app.db.models import events, facts, faults, holds, reservations, tickets, units, vendors
from app.db.session import Row, Tx
from app.ingest.redact import HANDLE_RE
from app.tickets.decisions import entry_waits_for_repair_quote
from app.timeutil import DEFAULT_ZONE as BERLIN
from app.tools.registry import ToolCtx
from app.tools.work import repair_cost_ceiling

LIVE = ("booked", "confirmed", "pre_checkin", "during_stay")
BUILDING_SYSTEMS = re.compile(
    r"boiler room|central heating|zentralheizung|umwälzpumpe|building heating|hot water of the building"
    r"|central hot water|lift|elevator|aufzug|building wiring|hausverteilung|heizungskeller",
    re.I,
)
HEATING_WORK = re.compile(
    r"\b(boiler|gastherme|heating|heizung|radiator|no hot water|lack of hot water|hot water outage|warmwasser)\b",
    re.I,
)


@dataclass
class RuleResult:
    refuse: str | None = None
    rule: int | None = None
    force_ask: dict[str, Any] | None = None
    approved_owners: set[str] = field(default_factory=set)


async def decided(tx: Tx, ticket_id: int | None, *, kind: str | None = None) -> Any:
    if not ticket_id:
        return None
    row = await tx.get(tickets, ticket_id)
    if not row or row["type"] != "decision" or row["status"] != "decided":
        return None
    if kind and row["kind"] != kind:
        return None
    return row


def _said_yes(ticket: Any) -> bool:
    return bool(ticket) and (ticket["result"] or {}).get("answer") == "yes"


async def stay_live_at(tx: Tx, unit_id: str, at: datetime) -> Any:
    """The stay whose guest is in the flat at ``at`` (check-in time to check-out time)."""
    day = at.astimezone(BERLIN).date()
    rows = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.arrival_date <= day,
            reservations.c.departure_date >= day,
        )
    )
    for r in rows:
        actual_out = r["actual_checkout_at"] if "actual_checkout_at" in r else None
        if actual_out is not None and actual_out <= at:
            continue
        approved_in = r["approved_checkin_at"] if "approved_checkin_at" in r else None
        approved_out = r["approved_checkout_at"] if "approved_checkout_at" in r else None
        start = approved_in or datetime.combine(
            r["arrival_date"], time.fromisoformat(r["check_in_time"] or "15:00"), BERLIN
        )
        end = approved_out or datetime.combine(
            r["departure_date"], time.fromisoformat(r["check_out_time"] or "11:00"), BERLIN
        )
        if start <= at < end:
            return r
    return None


async def hold_covers(tx: Tx, hold_id: int | None, unit_id: str, start: date, end: date) -> bool:
    if not hold_id:
        return False
    h = await tx.get(holds, hold_id)
    if not h or h["status"] != "active" or h["unit_id"] != unit_id:
        return False
    rng = h["nights"]
    return (
        rng is not None
        and rng.lower is not None
        and rng.lower <= start
        and (rng.upper is None or rng.upper >= end)
    )


async def check(ctx: ToolCtx, tx: Tx, name: str, args: Any) -> RuleResult:
    a = args.model_dump() if hasattr(args, "model_dump") else dict(args)

    # Rule 8: a case session holds only its own guest's data.
    if ctx.case and ctx.case["reservation_id"]:
        target = a.get("reservation_id")
        if target and target != ctx.case["reservation_id"] and name not in ("find_availability",):
            return RuleResult(f"Reservation {target} is not this case's stay", 8)

    # Rule 3: no credential to an unverified contact; never on a call.
    if name == "send_credential":
        if a.get("channel") == "voice":
            return RuleResult("A credential is never spoken; send it to the written channel", 3)
        rsv = a.get("reservation_id") or (ctx.case["reservation_id"] if ctx.case else None)
        if not rsv:
            return RuleResult("No verified guest to send a credential to", 3)
        verified = await tx.first(
            tx.select(facts, facts.c.subject == rsv, facts.c.attribute == "guest_verified")
        )
        if not verified or verified["value"] != "passed":
            return RuleResult("Guest is not verified; start a verification first", 3)

    # Rule 10: a flat's climate belongs to the guest staying in it.
    if name == "set_climate":
        unit_id = a.get("unit_id") or (ctx.case["unit_id"] if ctx.case else None)
        if unit_id:
            start = a.get("start_at") or ctx.now()
            occupant = await stay_live_at(tx, unit_id, _parse(start) or ctx.now())
            own = ctx.case["reservation_id"] if ctx.case else None
            if occupant and occupant["resource_id"] != own:
                return RuleResult(
                    "Another guest is in the flat then; leave their thermostat to them", 10
                )

    result = RuleResult()
    job = None
    if name == "assign_vendor":
        job = await tx.get(tickets, a["ticket_id"]) if a.get("ticket_id") else None
        if job and (job["brief"] or {}).get("quote_required"):
            quote = job["brief"].get("quote") or {}
            if quote.get("status") != "approved":
                return RuleResult("A written estimate request cannot be scheduled as a repair", 5)

    if name == "ask_guest_consent" and a.get("kind") == "entry":
        then = a.get("then") or {}
        target = (
            (then.get("args") or {}).get("ticket_id")
            if then.get("tool") == "assign_vendor"
            else None
        )
        try:
            ticket_id = int(target)
        except (OverflowError, TypeError, ValueError):
            ticket_id = None
        if ticket_id is not None and not 0 < ticket_id < 2**63:
            ticket_id = None
        if await entry_waits_for_repair_quote(tx, ctx.need, ticket_id=ticket_id):
            return RuleResult("Approve the repair estimate before asking for guest entry", 5)

    # Rule 9: nobody from Arbio and no vendor touches building heating, hot water, lift, wiring.
    if name in ("open_tickets", "assign_vendor"):
        if name == "assign_vendor":
            t_row = job
            merged = dict(a)
            if t_row:
                brief = t_row["brief"] if isinstance(t_row["brief"], dict) else {}
                merged.setdefault("unit_id", t_row["unit_id"])
                merged.setdefault("trade", t_row["trade"])
                merged.setdefault("title", t_row["title"])
                merged.setdefault("body", brief.get("body"))
                merged.setdefault("type", t_row["type"])
                merged.setdefault("owner_type", "vendor")
                merged.setdefault("budget_ceiling_eur", t_row["budget_ceiling_eur"])
                if not merged.get("planned_at"):
                    merged["planned_at"] = t_row["planned_at"]
            specs = [merged]
        else:
            specs = a.get("tickets") or [a]
        guest_repair = name == "open_tickets" and await _guest_reported_repair(ctx, tx)
        resumed = ctx.resumed_ticket
        regular_callout_approved = bool(
            resumed
            and resumed["kind"] == "choice"
            and resumed["status"] == "decided"
            and resumed["id"] == a.get("decision_ticket_id")
            and (resumed["result"] or {}).get("option_id") == "regular"
        )
        for index, spec in enumerate(specs):
            text = " ".join(str(spec.get(k) or "") for k in ("title", "body", "goal", "trade"))
            unit_id = spec.get("unit_id") or (ctx.case["unit_id"] if ctx.case else None)
            if not unit_id and ctx.fault and ctx.fault["scope"] == "unit":
                unit_id = ctx.fault["scope_id"]
            quote_only = spec.get("quote_required") is True
            vendor_job = spec.get("type") == "job" and spec.get("owner_type") == "vendor"
            if quote_only and (
                not vendor_job
                or not ctx.need
                or not ctx.case
                or not unit_id
                or unit_id != ctx.case["unit_id"]
                or spec.get("need_id") not in (None, ctx.need["id"])
                or spec.get("reservation_id") not in (None, ctx.reservation_id)
                or not spec.get("trade")
                or any(
                    spec.get(key)
                    for key in (
                        "amount_eur",
                        "budget_ceiling_eur",
                        "surcharge_eur",
                        "planned_at",
                        "alternative_planned_at",
                        "hold_until_consent",
                        "consent_ticket_id",
                        "owner_consent_ticket_id",
                        "depends_on",
                        "depends_on_index",
                    )
                )
            ):
                return RuleResult(
                    "An estimate request needs a vendor, trade and the current repair need, with no spend or visit",
                    5,
                )
            if spec.get("type", "job") in ("job", "handover") and spec.get(
                "owner_type", "vendor"
            ) in (
                "vendor",
                "team",
            ):
                if unit_id and (spec.get("trade") == "heating" or HEATING_WORK.search(text)):
                    kind = (
                        "hot_water"
                        if re.search(r"\b(hot water|warmwasser)\b", text, re.I)
                        and not re.search(r"\b(heating|heizung|boiler|gastherme)\b", text, re.I)
                        else "boiler"
                        if re.search(r"\b(boiler|gastherme)\b", text, re.I)
                        else "heating"
                    )
                    blocked, owner_detail = await _building_runs_heating_detail(
                        tx, unit_id, system_kind=kind
                    )
                    if blocked:
                        detail = f" ({owner_detail})" if owner_detail else ""
                        return RuleResult(
                            f"This flat's heating and hot water are run by the building management{detail}; use contact_outside",
                            9,
                        )
                if BUILDING_SYSTEMS.search(text):
                    return RuleResult(
                        "Building heating, hot water, lift and wiring belong to building management; use contact_outside",
                        9,
                    )
            # Rule 2: no entry to an occupied flat without the guest's recorded consent.
            if (
                guest_repair
                and vendor_job
                and not quote_only
                and not regular_callout_approved
                and not await _recorded_callout(tx, spec)
            ):
                return RuleResult(
                    "No vendor estimate is recorded for this guest report. Request a written estimate with quote_required=true and omit prices and planned_at",
                    5,
                )
            entering = (
                spec.get("type", "job") == "job" and not spec.get("outside_flat") and not quote_only
            )
            if entering and unit_id and not spec.get("hold_until_consent"):
                when = _parse(spec.get("planned_at")) or ctx.now()
                stay = await stay_live_at(tx, unit_id, when)
                if stay:
                    consent = await decided(tx, spec.get("consent_ticket_id"), kind="guest_consent")
                    ckind = (consent["decision"] or {}).get("consent_kind") if consent else None
                    if (
                        not _said_yes(consent)
                        or consent["reservation_id"] != stay["resource_id"]
                        or (ckind and ckind != "entry")
                    ):
                        return RuleResult(
                            f"The flat is occupied at {when.astimezone(BERLIN):%a %H:%M}; ask_guest_consent(kind='entry') first",
                            2,
                        )
            # Rule 5: above the property's consent threshold needs the owner's consent in writing.
            amount = repair_cost_ceiling(
                spec.get("budget_ceiling_eur"),
                spec.get("amount_eur"),
                spec.get("surcharge_eur"),
            )
            cap = spec.get("budget_ceiling_eur")
            if cap is not None and amount > cap:
                return RuleResult(
                    "The quoted repair and call-out exceed the specified budget ceiling", 5
                )
            if amount:
                if not unit_id:
                    return RuleResult("A quoted repair needs a unit to check owner consent", 5)
                threshold, owner, property_id = await _threshold(ctx, tx, unit_id)
                if amount > threshold:
                    if not property_id:
                        return RuleResult("Cannot resolve the property for owner consent", 5)
                    consent = await decided(
                        tx, spec.get("owner_consent_ticket_id"), kind="owner_consent"
                    )
                    repair = {
                        "index": index,
                        "title": spec.get("title"),
                        "goal_key": spec.get("goal_key"),
                        "vendor_id": spec.get("vendor_id"),
                        "owner_ref": spec.get("owner_ref"),
                    }
                    if _covers_repair(consent, repair, ctx, owner, unit_id, property_id, amount):
                        result.approved_owners.add(owner)
                    elif result.force_ask is None:
                        vendor_id = repair["vendor_id"]
                        vendor = await tx.get(vendors, vendor_id) if vendor_id is not None else None
                        title = spec.get("title") or "repair"
                        result.rule = 5
                        result.force_ask = {
                            "approver_type": "property_manager",
                            "approver_ref": owner,
                            "kind": "owner_consent",
                            "title": f"Approve {title}",
                            "question": f"Approve up to {amount:g} EUR for {title}?",
                            "why": f"Above the property's consent threshold of {threshold:g} EUR",
                            "options": [],
                            "amount_eur": amount,
                            "unit_id": unit_id,
                            "property_ids": [property_id],
                            "limits": {"consent_threshold_eur": threshold},
                            "extra": {
                                "repair": repair,
                                "vendor": vendor["name"] if vendor else None,
                            },
                        }

    # Rule 4: no spend without a decision from someone allowed to grant it.
    if name == "pay_out":
        t = await decided(tx, a.get("decision_ticket_id"))
        if not t:
            return RuleResult("pay_out needs a decided decision ticket", 4)

    # Extra inventory validation: must exist, be scoped to the guest's flat/property, extra, available, and in stock.
    if name == "request_extra_inventory":
        from app.db.models import inventory_allocations, inventory_items
        from app.inventory import service as inv_service

        item_id = a.get("item_id")
        item = await tx.get(inventory_items, int(item_id)) if item_id else None
        if item is None:
            return RuleResult(f"Unknown inventory item {item_id}", 10)
        uid = a.get("unit_id") or (ctx.case["unit_id"] if ctx.case else None)
        if uid and not await inv_service.item_in_unit_scope(tx, item, uid):
            return RuleResult(f"{item['name']} is not available for this flat", 10)
        if item["inventory_type"] != "extra":
            return RuleResult(
                f"{item['name']} is already in the room; no extra approval needed", 10
            )
        if item["status"] != "available":
            return RuleResult(f"{item['name']} is currently {item['status'].replace('_', ' ')}", 10)
        qty = int(a.get("quantity") or 1)
        alloc_id = a.get("allocation_id")
        if not alloc_id and a.get("owner_consent_ticket_id"):
            existing_hold = await tx.first(
                tx.select(
                    inventory_allocations,
                    inventory_allocations.c.decision_ticket_id == int(a["owner_consent_ticket_id"]),
                    inventory_allocations.c.status == "held",
                )
            )
            alloc_id = existing_hold["id"] if existing_hold else None
        nights_from = nights_to = None
        rid = a.get("reservation_id") or (ctx.case["reservation_id"] if ctx.case else None)
        if rid and item["category"] == "reusable":
            rsv = await tx.get(reservations, rid)
            if rsv:
                nights_from, nights_to = rsv["arrival_date"], rsv["departure_date"]
        avail = await inv_service.effective_available(
            tx,
            item,
            nights_from=nights_from,
            nights_to=nights_to,
            ignore_allocation_id=int(alloc_id) if alloc_id else None,
        )
        if avail < qty:
            return RuleResult(
                f"Not enough stock for {item['name']} (requested {qty}, available {avail})", 10
            )

    # Rule 6: no move or cancellation without a decision, the guest's yes and a hold first.
    if name in ("move_reservation", "cancel_reservation"):
        rsv = await tx.get(reservations, a.get("reservation_id"))
        if not rsv:
            return RuleResult("Unknown reservation", 6)
        consent = await decided(tx, a.get("consent_ticket_id"), kind="guest_consent")
        if name == "move_reservation":
            ckind = (consent["decision"] or {}).get("consent_kind") if consent else None
            if (
                not _said_yes(consent)
                or consent["reservation_id"] != rsv["resource_id"]
                or (ckind and ckind != "move")
            ):
                return RuleResult("The guest's own yes is missing (silence is never a yes)", 6)
            from app.stays.availability import remaining_nights

            start, end = remaining_nights(rsv, ctx.now().astimezone(BERLIN).date())
            if not await hold_covers(tx, a.get("hold_id"), a.get("to_unit_id"), start, end):
                return RuleResult(
                    "A hold on the new flat covering every night must be placed first", 6
                )
        elif a.get("consent_ticket_id"):
            if not consent or consent["reservation_id"] != rsv["resource_id"]:
                return RuleResult("The guest consent ticket for cancellation is not decided", 6)
            ans = (consent["result"] or {}).get("answer")
            ckind = (consent["decision"] or {}).get("consent_kind")
            if ans != "yes" and not (ckind == "move" and ans == "no"):
                return RuleResult("The guest did not agree to cancellation", 6)
        if a.get("decision_ticket_id") and not await decided(tx, a.get("decision_ticket_id")):
            return RuleResult("The decision ticket is not decided", 6)

    # Rule 3 (context): no real credential value in any argument.
    for value in _strings(a):
        if ctx.services.redactor and any(
            len(k) >= 4 and re.search(r"(?<![\w])" + re.escape(k) + r"(?![\w])", value)
            for k in ctx.services.redactor.known
            if not k.startswith("{{")
        ):
            return RuleResult(
                "A real credential value may not appear in a tool call; use the handle", 3
            )
    return result


async def _guest_reported_repair(ctx: ToolCtx, tx: Tx) -> bool:
    if not ctx.need or ctx.need["situation_type"] != "something_broken":
        return False
    source = await tx.get(events, ctx.need["source_event_id"])
    return bool(source and source["kind"] in ("guest_message", "voice_turn"))


async def _recorded_callout(tx: Tx, spec: dict[str, Any]) -> bool:
    from app.vendors.availability import slots

    if spec.get("amount_eur") or spec.get("budget_ceiling_eur") or not spec.get("surcharge_eur"):
        return False
    when = _parse(spec.get("planned_at"))
    vendor_id = spec.get("vendor_id")
    if when is None or not vendor_id:
        return False
    return any(
        slot.mode == "emergency" and slot.callout_eur == spec["surcharge_eur"]
        for slot in await slots(tx, vendor_id, when, when + timedelta(minutes=1))
    )


def _strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [HANDLE_RE.sub("", obj)]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _strings(v)]
    return []


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


async def _building_runs_heating_detail(
    tx: Tx, unit_id: str, *, system_kind: str = "heating"
) -> tuple[bool, str | None]:
    """Check certified ontology system ownership first; fall back to unit text & faults."""
    from app.ontology import ground as ontology_ground

    sys_row = await ontology_ground.system_owner(tx, unit_id, system_kind)
    if sys_row is not None:
        if sys_row.get("hard_no_touch"):
            ref = sys_row.get("owner_ref") or sys_row.get("owner_party")
            phone = (sys_row.get("attributes") or {}).get("emergency_phone")
            detail = f"{ref}, emergency {phone}" if phone else str(ref)
            return True, detail
        return False, None

    unit = await tx.get(units, unit_id)
    if not unit:
        return False, None
    tech = (unit["raw"].get("profile") or {}).get("technical") or {}
    text = f"{tech.get('heating') or ''} {tech.get('boiler') or ''}"
    if re.search(r"of the building|central heating|central hot water|\(HV", text, re.I):
        return True, None
    open_building = await tx.first(
        tx.select(
            faults,
            faults.c.status == "open",
            faults.c.owner_party == "building_management",
            faults.c.scope_id.in_([unit["building_id"] or "", unit["property_id"] or ""]),
        )
    )
    return (open_building is not None), None


async def _building_runs_heating(tx: Tx, unit_id: str) -> bool:
    blocked, _ = await _building_runs_heating_detail(tx, unit_id)
    return blocked


def _covers_repair(
    consent: Row | None,
    repair: dict[str, Any],
    ctx: ToolCtx,
    owner: str,
    unit_id: str,
    property_id: str,
    amount: float,
) -> bool:
    if not _said_yes(consent):
        return False
    terms = consent["decision"] or {}
    return (
        consent["owner_ref"] == owner
        and consent["unit_id"] == unit_id
        and consent["case_id"] == ctx.case_id
        and consent["fault_id"] == ctx.fault_id
        and property_id in terms.get("property_ids", [])
        and amount <= (terms.get("amount_eur") or 0)
        and terms.get("repair") == repair
    )


async def _threshold(ctx: ToolCtx, tx: Tx, unit_id: str) -> tuple[float, str, str | None]:
    unit = await tx.get(units, unit_id)
    prop = unit["property_id"] if unit else None
    rules = await ctx.services.permission.property_rules(prop or "")
    owner = (rules.managers or [{"sub": "unknown"}])[0]["sub"]
    return float(rules.consent_threshold_eur), owner, prop


def emergency_number(city: str | None) -> str:
    return "112"


async def nights_of(tx: Tx, reservation_id: str) -> tuple[date, date] | None:
    r = await tx.get(reservations, reservation_id)
    return (r["arrival_date"], r["departure_date"]) if r else None


__all__ = ["RuleResult", "check", "decided", "hold_covers", "stay_live_at", "nights_of"]
