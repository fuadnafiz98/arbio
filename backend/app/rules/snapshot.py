"""Fact snapshot built live from records plus routing's observations.

No second model call is made to build a snapshot. Every value is typed, UTC-consistent,
and serialized deterministically so ``snapshot_hash()`` is identical for identical state.

Design note: rules read values built from records and the hash is stable, so the same
state gives the same rule decision and stored snapshots can be backtested later.
Routing's observations come from its read of the message (the small model, or keyword
matching when none is configured), so that part of a snapshot is as reliable as that read.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Any

from app.db.models import (
    OPEN_TICKET_STATUSES,
    facts,
    faults,
    holds,
    impacts,
    locks,
    messages,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.ingest.redact import make_handle
from app.timeutil import combine_local, tz_for_unit


@dataclass
class FactSnapshot:
    facts: dict[str, Any] = field(default_factory=dict)
    db_facts: dict[str, dict[str, Any]] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    def get(self, name: str) -> Any:
        return self.facts.get(name, "unknown")

    def get_db_fact(self, attr: str) -> dict[str, Any] | None:
        return self.db_facts.get(attr)

    def to_dict(self) -> dict[str, Any]:
        return {
            "facts": dict(sorted(self.facts.items())),
            "db_facts": dict(sorted(self.db_facts.items())),
            "meta": dict(sorted(self.meta.items())),
        }

    def snapshot_hash(self) -> str:
        raw = json.dumps(
            {"facts": self.facts, "db_facts": self.db_facts},
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _decision_state(rows: list[Row], *, kind: str, consent_kind: str | None = None) -> str:
    matching = [r for r in rows if r["type"] == "decision" and r["kind"] == kind]
    if consent_kind is not None:
        matching = [
            r
            for r in matching
            if ((r["decision"] or {}).get("consent_kind") or "").lower() == consent_kind
            or consent_kind in (r["title"] or "").lower()
        ]
    if not matching:
        return "none"
    latest = max(matching, key=lambda r: r["id"])
    if latest["status"] in ("open", "offered", "on_hold"):
        return "pending"
    if latest["status"] == "decided":
        res = latest["result"] or {}
        if kind in ("guest_consent", "owner_consent"):
            return "granted" if res.get("answer") == "yes" else "refused"
        if kind == "conditional":
            return "granted" if res.get("approve") else "refused"
        if res.get("option_id") in ("reject", "no", "stop"):
            return "refused"
        return "granted"
    return "refused"


def _coerce_value(val: str | None) -> Any:
    if val is None:
        return None
    low = val.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        if "." in low:
            return float(low)
        return int(low)
    except ValueError:
        return val


async def build_snapshot(
    tx: Tx,
    services: Any,
    *,
    case: Row | None = None,
    need: Row | None = None,
    fault: Row | None = None,
    observations: dict[str, Any] | None = None,
    event: Row | None = None,
) -> FactSnapshot:
    now: datetime = services.now()
    f: dict[str, Any] = {}
    db_f: dict[str, dict[str, Any]] = {}
    meta: dict[str, Any] = {
        "case_id": case["id"] if case else None,
        "need_id": need["id"] if need else None,
        "fault_id": fault["id"] if fault else None,
    }

    rsv_id = case["reservation_id"] if case else None
    rsv = await tx.get(reservations, rsv_id) if rsv_id else None
    unit_id = (
        (case["unit_id"] if case else None)
        or (rsv["unit_id"] if rsv else None)
        or (fault["scope_id"] if fault and fault["scope"] == "unit" else None)
    )
    unit = await tx.get(units, unit_id) if unit_id else None
    tz_name = await tz_for_unit(tx, unit_id) if unit_id else "Europe/Berlin"
    meta["unit_id"] = unit_id
    meta["reservation_id"] = rsv_id
    meta["property_id"] = unit["property_id"] if unit else None
    meta["timezone"] = tz_name

    # Stay facts
    if rsv is not None:
        arr_dt = combine_local(
            rsv["arrival_date"], time.fromisoformat(rsv["check_in_time"] or "15:00"), tz_name
        )
        dep_dt = combine_local(
            rsv["departure_date"], time.fromisoformat(rsv["check_out_time"] or "11:00"), tz_name
        )
        f["stay.minutes_to_arrival"] = round((arr_dt - now).total_seconds() / 60.0, 1)
        in_flat = arr_dt <= now < dep_dt and rsv["lifecycle_state"] in (
            "booked",
            "confirmed",
            "pre_checkin",
            "during_stay",
        )
        f["stay.guest_in_flat"] = in_flat
        if now < arr_dt and rsv["lifecycle_state"] not in (
            "during_stay",
            "post_checkout",
            "completed",
        ):
            f["stay.phase"] = "before_arrival"
        elif now >= dep_dt or rsv["lifecycle_state"] in ("post_checkout", "completed"):
            f["stay.phase"] = "after_stay"
        else:
            f["stay.phase"] = "during_stay"
        f["stay.ended"] = f["stay.phase"] == "after_stay"
        f["stay.unpaid"] = rsv["payment_state"] not in ("paid", None)
        f["case.money_at_risk_eur"] = float(rsv["total_price"] or 0.0)

        # Double booking check for this reservation's unit & nights
        overlap_stays = await tx.all(
            tx.select(
                reservations,
                reservations.c.unit_id == rsv["unit_id"],
                reservations.c.resource_id != rsv["resource_id"],
                reservations.c.lifecycle_state.in_(
                    ("booked", "confirmed", "pre_checkin", "during_stay")
                ),
                reservations.c.arrival_date < rsv["departure_date"],
                reservations.c.departure_date > rsv["arrival_date"],
            )
        )
        f["stay.double_booked"] = bool(overlap_stays)

        # Verification status from facts table or reservation record
        ver_fact = await tx.first(
            tx.select(facts, facts.c.subject == rsv_id, facts.c.attribute == "guest_verified")
        )
        f["guest.verified"] = bool(
            rsv["identity_verified"] or (ver_fact is not None and ver_fact["value"] == "passed")
        )
    else:
        f["stay.minutes_to_arrival"] = "unknown"
        f["stay.guest_in_flat"] = "unknown"
        f["stay.phase"] = "during_stay"
        f["stay.ended"] = False
        f["stay.double_booked"] = False
        f["stay.unpaid"] = False
        f["guest.verified"] = False
        f["case.money_at_risk_eur"] = 0.0

    # Lock facts
    if unit_id:
        unit_locks = await tx.all(
            tx.select(locks, locks.c.unit_id == unit_id).order_by(locks.c.resource_id)
        )
        if unit_locks:
            primary = unit_locks[0]
            f["lock.reachable"] = (primary["status"] or "").lower() not in (
                "offline",
                "unreachable",
                "error",
            )
            f["lock.battery_pct"] = (
                primary["battery"] if primary["battery"] is not None else "unknown"
            )
            meta["lock_id"] = primary["resource_id"]
        else:
            f["lock.reachable"] = "unknown"
            f["lock.battery_pct"] = "unknown"

        # Flat empty check
        from app.gate.hard_rules import stay_live_at

        f["flat.empty"] = (await stay_live_at(tx, unit_id, now)) is None

        # Backup key status
        bk_fact = await tx.first(
            tx.select(facts, facts.c.subject == unit_id, facts.c.attribute == "backup_key_code")
        )
        f["backup_key.code_status"] = bk_fact["status"] if bk_fact else "unknown"
    else:
        f["lock.reachable"] = "unknown"
        f["lock.battery_pct"] = "unknown"
        f["flat.empty"] = "unknown"
        f["backup_key.code_status"] = "unknown"

    # Load DB facts in least-to-most specific order so unit/reservation values win over property/building.
    prop_id = unit["property_id"] if unit else None
    bld_id = unit["building_id"] if unit else None
    scopes = [s for s in (prop_id, bld_id, unit_id, rsv_id) if s]
    if scopes:
        rank_map = {s: idx for idx, s in enumerate(scopes)}
        fact_rows = await tx.all(tx.select(facts, facts.c.subject.in_(scopes)).order_by(facts.c.id))
        fact_rows.sort(key=lambda fr: (rank_map.get(fr["subject"], 99), fr["id"]))
        # A fact under a disputed predicate is not settled: it reads conflicting here too.
        from app.facts.store import PAID_ACCESS, agent_view, scope_chain

        chain = scope_chain(unit) or [s for s in (unit_id,) if s]
        disputed = (await agent_view(tx, fact_rows, chain, paid=set(PAID_ACCESS))).disputed
        fact_rows = [
            {**fr, "status": "conflicting", "value": None} if fr["id"] in disputed else fr
            for fr in fact_rows
        ]
        for fr in fact_rows:
            attr = fr["attribute"]
            val = _coerce_value(fr["value"])
            entry = {"value": val, "status": fr["status"], "subject": fr["subject"]}
            db_f[attr] = entry
            if fr["subject"] == unit_id or fr["subject"].startswith("unt-"):
                db_f[f"unit.{attr}"] = entry
            elif fr["subject"] == bld_id:
                db_f[f"building.{attr}"] = entry
            elif fr["subject"] == prop_id or fr["subject"].startswith("prp-"):
                db_f[f"property.{attr}"] = entry
            elif fr["subject"] == rsv_id or fr["subject"].startswith("rsv-"):
                db_f[f"reservation.{attr}"] = entry

    # Fault facts
    active_fault = fault
    if active_fault is None and need and need["fault_id"]:
        active_fault = await tx.get(faults, need["fault_id"])
    if active_fault is None and unit is not None:
        scope_ids = [s for s in (unit_id, unit["building_id"], unit["property_id"]) if s]
        active_fault = await tx.first(
            tx.select(faults, faults.c.status == "open", faults.c.scope_id.in_(scope_ids)).order_by(
                faults.c.id.desc()
            )
        )
    if active_fault is not None:
        f["fault.open_in_building"] = active_fault["status"] == "open" and active_fault[
            "scope"
        ] in ("building", "property")
        f["fault.eta_status"] = active_fault["eta_status"] or "unknown"
        f["fault.status"] = active_fault["status"]
        f["fault.kind"] = active_fault["kind"]
        f["fault.owner_is_building"] = active_fault["owner_party"] == "building_management"
        f["fault.impact_count"] = await tx.count(
            impacts, impacts.c.fault_id == active_fault["id"], impacts.c.state != "ruled_out"
        )
        meta["fault_id"] = active_fault["id"]
    else:
        f["fault.open_in_building"] = False
        f["fault.eta_status"] = "unknown"
        f["fault.status"] = "unknown"
        f["fault.kind"] = "unknown"
        f["fault.impact_count"] = 0
        f["fault.owner_is_building"] = False

    # Case, tickets, holds, and messages
    case_tickets: list[Row] = []
    if case is not None:
        flags = set(case["flags"] or [])
        if need is not None:
            flags |= set(need["flags"] or [])
        f["case.danger"] = "danger" in flags
        f["case.health"] = "health" in flags
        f["case.vulnerable"] = "vulnerable" in flags
        f["case.nowhere_to_sleep"] = "nowhere_to_sleep" in flags
        f["case.no_access"] = "no_access" in flags

        # Waiting & deadline durations
        last_in = case["last_guest_message_at"]
        last_out = case["last_reply_at"]
        unanswered = bool(last_in and (last_out is None or last_out < last_in))
        f["case.guest_waiting_minutes"] = (
            max(0.0, round((now - last_in).total_seconds() / 60.0, 1))
            if unanswered and last_in
            else 0.0
        )
        if unanswered and last_in:
            if last_out:
                f["case.unanswered_messages"] = await tx.count(
                    messages,
                    messages.c.case_id == case["id"],
                    messages.c.direction == "in",
                    messages.c.at > last_out,
                )
            else:
                f["case.unanswered_messages"] = await tx.count(
                    messages,
                    messages.c.case_id == case["id"],
                    messages.c.direction == "in",
                )
        else:
            f["case.unanswered_messages"] = 0

        deadlines = [d for d in (case["first_reply_due_at"], case["next_update_due_at"]) if d]
        if deadlines:
            nearest = min(deadlines)
            delta_m = round((nearest - now).total_seconds() / 60.0, 1)
            f["case.minutes_to_deadline"] = max(0.0, delta_m)
            f["case.minutes_overdue"] = max(0.0, -delta_m)
        else:
            f["case.minutes_to_deadline"] = "unknown"
            f["case.minutes_overdue"] = 0.0

        case_tickets = await tx.all(
            tx.select(
                tickets,
                (tickets.c.case_id == case["id"]) | tickets.c.case_ids.any(case["id"]),
            )
        )
        f["hold.placed"] = (
            await tx.count(holds, holds.c.for_case == case["id"], holds.c.status == "active") > 0
        )
        # Check whether door_code or backup_key was already sent to this guest
        out_msgs = await tx.all(
            tx.select(messages, messages.c.case_id == case["id"], messages.c.direction == "out")
        )
        bk_handle = make_handle(unit_id, "backup_key") if unit_id else ""
        dc_handle = make_handle(rsv_id, "door_code") if rsv_id else ""
        f["backup_key.sent"] = any(bk_handle and bk_handle in (m["text"] or "") for m in out_msgs)
        f["door_code.sent"] = any(dc_handle and dc_handle in (m["text"] or "") for m in out_msgs)
        f["need.guest_told"] = bool(out_msgs)
    else:
        f["case.danger"] = False
        f["case.health"] = False
        f["case.vulnerable"] = False
        f["case.nowhere_to_sleep"] = False
        f["case.no_access"] = False
        f["case.guest_waiting_minutes"] = 0.0
        f["case.unanswered_messages"] = 0
        f["case.minutes_to_deadline"] = "unknown"
        f["case.minutes_overdue"] = 0.0
        f["hold.placed"] = False
        f["backup_key.sent"] = False
        f["door_code.sent"] = False
        f["need.guest_told"] = False

    if active_fault is not None and not case_tickets:
        case_tickets = await tx.all(tx.select(tickets, tickets.c.fault_id == active_fault["id"]))

    move_tickets = [
        t
        for t in case_tickets
        if t["type"] == "decision"
        and t["kind"] == "choice"
        and (
            t["owner_ref"] == "central_ops"
            or "move" in (t["title"] or "").lower()
            or "relocat" in (t["title"] or "").lower()
        )
    ]
    vendor_cost_tickets = [
        t
        for t in case_tickets
        if t["type"] == "decision"
        and t["kind"] == "choice"
        and (
            "emergency" in (t["title"] or "").lower()
            or "call-out" in (t["title"] or "").lower()
            or "surcharge" in (t["title"] or "").lower()
            or str(t["owner_ref"] or "").startswith("property_management")
        )
    ]
    f["decision.move"] = _decision_state(move_tickets, kind="choice")
    f["decision.money"] = _decision_state(case_tickets, kind="amount")
    f["decision.vendor_cost"] = _decision_state(vendor_cost_tickets, kind="choice")
    f["decision.choice"] = _decision_state(case_tickets, kind="choice")
    f["guest_consent.entry"] = _decision_state(
        case_tickets, kind="guest_consent", consent_kind="entry"
    )
    f["guest_consent.move"] = _decision_state(
        case_tickets, kind="guest_consent", consent_kind="move"
    )
    f["guest_consent.cancel"] = _decision_state(
        case_tickets, kind="guest_consent", consent_kind="cancel"
    )
    f["owner_consent"] = _decision_state(case_tickets, kind="owner_consent")

    # Unit-scoped open jobs for battery / fact-check / key return / on-site
    unit_jobs = (
        await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id == unit_id,
                tickets.c.type == "job",
            )
        )
        if unit_id
        else []
    )
    open_unit_jobs = [j for j in unit_jobs if j["status"] in OPEN_TICKET_STATUSES]
    f["job.battery_open"] = any(
        "battery" in (j["goal_key"] or "") or "battery" in (j["title"] or "").lower()
        for j in open_unit_jobs
    )
    f["job.battery_proven"] = any(
        ("battery" in (j["goal_key"] or "") or "battery" in (j["title"] or "").lower())
        and j["status"] == "proven"
        for j in unit_jobs
    )
    f["job.fact_check_open"] = any(
        "fact_check" in (j["goal_key"] or "") or "key box" in (j["title"] or "").lower()
        for j in open_unit_jobs
    )
    f["job.return_key_open"] = any(
        "return_key" in (j["goal_key"] or "") or "backup key" in (j["title"] or "").lower()
        for j in open_unit_jobs
    )
    f["job.on_site_open"] = any(
        "on_site" in (j["goal_key"] or "") or "lockout" in (j["goal_key"] or "")
        for j in open_unit_jobs
    )

    # Need/session facts
    if need is not None:
        f["step.turns"] = int(need["step_turns"] or 0)
        f["need.minutes_open"] = max(
            0.0, round((now - need["created_at"]).total_seconds() / 60.0, 1)
        )
        f["need.reopened"] = int(need["reopened"] or 0)
        seen = set(need["proof_seen"] or [])
        f["lock.opened"] = "lock_opened" in seen
        f["guest.says_fixed"] = True if "guest_confirms" in seen else "unknown"
    else:
        f["step.turns"] = int(fault["step_turns"] or 0) if fault else 0
        f["need.minutes_open"] = 0.0
        f["need.reopened"] = 0
        f["lock.opened"] = False
        f["guest.says_fixed"] = "unknown"

    f.setdefault("guest.at_door", bool(f.get("case.no_access")))
    f.setdefault("guest.asks_for_person", False)
    f.setdefault("guest.reports_new_eta", False)
    f.setdefault("guest.review_threat", bool(case and "review_threat" in (case["flags"] or [])))

    # Overlay observations already extracted by routing's single read-the-message call
    if observations:
        for k, v in observations.items():
            if v is not None and v != "unknown":
                f[k] = v

    # Event-specific signals (e.g. device_event door opened)
    if event is not None and event["kind"] == "device_event":
        low = (event["text"] or "").lower()
        if "door opened" in low or "unlocked" in low:
            f["lock.opened"] = True
        if "not reachable" in low or "offline" in low or "did not respond" in low:
            f["lock.reachable"] = False
            f["guest.at_door"] = True

    # Append all CERTIFIED ontology predicates (Tier-0 in-memory cache, zero LLM cost)
    from app.ontology import ground as ontology_ground

    ont_values = await ontology_ground.resolve_predicates(
        tx, unit=unit, rsv_id=rsv_id, db_facts=db_f, observations=observations, snapshot_facts=f
    )
    for slug, val in ont_values.items():
        if slug not in f:
            f[slug] = val

    return FactSnapshot(facts=f, db_facts=db_f, meta=meta)
