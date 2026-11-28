"""Hard rules: safety limits, not policy (plan section 11).

No permission answer, playbook or feedback overrides them. Each check returns ``None``
when the call may continue, a refusal reason, or a forced ``ask`` (owner consent).
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from app.db.models import facts, faults, holds, reservations, tickets, units
from app.db.session import Tx
from app.ingest.redact import HANDLE_RE
from app.timeutil import DEFAULT_ZONE as BERLIN
from app.tools.registry import ToolCtx

LIVE = ("booked", "confirmed", "pre_checkin", "during_stay")
BUILDING_SYSTEMS = re.compile(
    r"boiler room|central heating|zentralheizung|umwälzpumpe|building heating|hot water of the building"
    r"|central hot water|lift|elevator|aufzug|building wiring|hausverteilung|heizungskeller",
    re.I,
)


@dataclass
class RuleResult:
    refuse: str | None = None
    rule: int | None = None
    force_ask: dict[str, Any] | None = None  # {"approver_type", "approver_ref", "kind", "why"}


OK = RuleResult()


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
        start = datetime.combine(
            r["arrival_date"], time.fromisoformat(r["check_in_time"] or "15:00"), BERLIN
        )
        end = datetime.combine(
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

    # Rule 9: nobody from Arbio and no vendor touches building heating, hot water, lift, wiring.
    if name in ("open_tickets", "assign_vendor"):
        if name == "assign_vendor":
            t_row = await tx.get(tickets, a.get("ticket_id")) if a.get("ticket_id") else None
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
        for spec in specs:
            text = " ".join(str(spec.get(k) or "") for k in ("title", "body", "goal", "trade"))
            unit_id = spec.get("unit_id") or (ctx.case["unit_id"] if ctx.case else None)
            if spec.get("type", "job") in ("job", "handover") and spec.get(
                "owner_type", "vendor"
            ) in (
                "vendor",
                "team",
            ):
                if BUILDING_SYSTEMS.search(text):
                    return RuleResult(
                        "Building heating, hot water, lift and wiring belong to building management; use contact_outside",
                        9,
                    )
                if unit_id and (
                    spec.get("trade") in ("heating", "plumbing")
                    or re.search(r"\b(heating|heizung|hot water|warmwasser|boiler)\b", text, re.I)
                ):
                    if await _building_runs_heating(tx, unit_id):
                        return RuleResult(
                            "This flat's heating and hot water are run by the building management; use contact_outside",
                            9,
                        )
            # Rule 2: no entry to an occupied flat without the guest's recorded consent.
            entering = spec.get("type", "job") == "job" and not spec.get("outside_flat")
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
            amount = (
                spec.get("budget_ceiling_eur")
                or spec.get("amount_eur")
                or spec.get("surcharge_eur")
            )
            if amount and unit_id:
                threshold, owner = await _threshold(ctx, tx, unit_id)
                if float(amount) > threshold:
                    consent = await decided(
                        tx, spec.get("owner_consent_ticket_id"), kind="owner_consent"
                    )
                    if not _said_yes(consent):
                        return RuleResult(
                            force_ask={
                                "approver_type": "property_manager",
                                "approver_ref": owner,
                                "kind": "owner_consent",
                                "why": f"Above the property's consent threshold of {threshold:.0f} EUR",
                            },
                            rule=5,
                        )

    # Rule 4: no spend without a decision from someone allowed to grant it.
    if name == "pay_out":
        t = await decided(tx, a.get("decision_ticket_id"))
        if not t:
            return RuleResult("pay_out needs a decided decision ticket", 4)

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
    return OK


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


async def _building_runs_heating(tx: Tx, unit_id: str) -> bool:
    unit = await tx.get(units, unit_id)
    if not unit:
        return False
    tech = (unit["raw"].get("profile") or {}).get("technical") or {}
    text = f"{tech.get('heating') or ''} {tech.get('boiler') or ''}"
    if re.search(r"of the building|central heating|central hot water|\(HV", text, re.I):
        return True
    open_building = await tx.first(
        tx.select(
            faults,
            faults.c.status == "open",
            faults.c.owner_party == "building_management",
            faults.c.scope_id.in_([unit["building_id"] or "", unit["property_id"] or ""]),
        )
    )
    return open_building is not None


async def _threshold(ctx: ToolCtx, tx: Tx, unit_id: str) -> tuple[float, str]:
    unit = await tx.get(units, unit_id)
    prop = unit["property_id"] if unit else None
    rules = await ctx.services.permission.property_rules(prop or "")
    owner = (rules.managers or [{"sub": "unknown"}])[0]["sub"]
    return float(rules.consent_threshold_eur), owner


def emergency_number(city: str | None) -> str:
    return "112"


async def nights_of(tx: Tx, reservation_id: str) -> tuple[date, date] | None:
    r = await tx.get(reservations, reservation_id)
    return (r["arrival_date"], r["departure_date"]) if r else None


__all__ = ["RuleResult", "check", "decided", "hold_covers", "stay_live_at", "nights_of"]
