"""Stay lifecycle watcher and generic declarative playbook trigger runner.

One place tracks each stay's effective check-in and check-out boundaries (accounting for
early check-in, late check-out, actual arrival, actual departure, and occupancy guards)
and dispatches any active playbook whose ``triggers`` subscribe to ``stay.before_arrival``,
``stay.after_departure``, or ``stay.times_changed``.

Adding a new before-arrival or after-departure flow requires only a playbook JSON with a
``triggers`` block (and an optional read ``check_tool`` for zero-LLM-cost pre-filtering).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from app.adapters import locks as lock_adapter
from app.adapters import sensors as sensor_adapter
from app.db.models import access_codes, findings, reservations, units
from app.db.session import Row, Tx
from app.devices.sweep import sweep_unit_devices
from app.events.envelope import internal
from app.events.queue import enqueue
from app.events.stream import Audience
from app.playbooks import store as playbook_store
from app.playbooks.schema import PlaybookBody, PlaybookTrigger
from app.scheduler.handlers.base import (
    DEFAULT_CHECK_IN,
    DEFAULT_CHECK_OUT,
    add_finding,
    iso,
)
from app.timeutil import DEFAULT_ZONE as BERLIN

DEFAULT_LEAD_HOURS = 4.0
OVERSTAY_GRACE_MINUTES = 30
POST_DEPARTURE_WINDOW_HOURS = 4
URGENT_ARRIVAL_HOURS = 3


def _clock(value: str | None, default: time) -> time:
    try:
        return time.fromisoformat(value) if value else default
    except ValueError:
        return default


def effective_checkin_at(rsv: Row | dict[str, Any]) -> datetime:
    """Effective check-in timestamp: approved override if set, else scheduled arrival."""
    approved = rsv["approved_checkin_at"] if "approved_checkin_at" in rsv else None
    if approved is not None:
        return approved.astimezone(BERLIN)
    return datetime.combine(
        rsv["arrival_date"], _clock(rsv["check_in_time"], DEFAULT_CHECK_IN), BERLIN
    )


def effective_checkout_at(rsv: Row | dict[str, Any]) -> datetime:
    """Effective check-out timestamp: actual > approved > scheduled departure."""
    actual = rsv["actual_checkout_at"] if "actual_checkout_at" in rsv else None
    if actual is not None:
        return actual.astimezone(BERLIN)
    approved = rsv["approved_checkout_at"] if "approved_checkout_at" in rsv else None
    if approved is not None:
        return approved.astimezone(BERLIN)
    return datetime.combine(
        rsv["departure_date"], _clock(rsv["check_out_time"], DEFAULT_CHECK_OUT), BERLIN
    )


async def _run_check_tool(
    tx: Tx,
    services: Any,
    tool_name: str,
    rsv: Row,
    phase: str,
    now: datetime,
) -> dict[str, Any]:
    """Run a playbook's declarative read check in pure code (0 LLM calls when healthy)."""
    if tool_name == "get_unit_devices":
        return await sweep_unit_devices(tx, rsv["unit_id"], phase=phase, reservation=rsv, now=now)
    from app.tools.registry import ToolCtx, registry

    tool = registry.get(tool_name)
    if tool.kind != "read":
        return {"ok": False, "issues": [{"code": "invalid_check_tool", "detail": tool_name}]}
    raw_args: dict[str, Any] = {}
    fields = tool.args.model_fields
    if "reservation_id" in fields:
        raw_args["reservation_id"] = rsv["resource_id"]
    if "unit_id" in fields:
        raw_args["unit_id"] = rsv["unit_id"]
    if "phase" in fields:
        raw_args["phase"] = phase
    args = registry.validate(tool_name, raw_args)
    ctx = ToolCtx(
        services=services,
        session={"id": 0},  # type: ignore[arg-type]
        actor={"type": "system", "source": "stay_lifecycle"},
    )
    return await tool.run(ctx, tx, args)


def _has_actionable_result(check_out: dict[str, Any]) -> bool:
    if "ok" in check_out:
        return not bool(check_out["ok"])
    if "issues" in check_out:
        return bool(check_out["issues"])
    if "signals" in check_out:
        return bool(check_out["signals"])
    return True


async def _emit_lifecycle_finding(
    tx: Tx,
    services: Any,
    *,
    task: Any,
    dedupe_key: str,
    summary: str,
    situation_type: str,
    rsv: Row,
    unit: Row,
    deadline_at: datetime,
    severity: int,
    refs: dict[str, Any],
    urgent_queue: bool,
) -> tuple[bool, bool]:
    finding = await add_finding(
        tx,
        services,
        task,
        check="stay_lifecycle",
        dedupe_key=dedupe_key,
        summary=summary,
        situation_type=situation_type,
        subject_ref=rsv["resource_id"],
        proof=[rsv["resource_id"], unit["resource_id"]],
        affected_stays=[rsv["resource_id"]],
        deadline_at=deadline_at,
        city=unit["city"],
        property_id=unit["property_id"],
        severity=severity,
    )
    if finding is None:
        return False, False
    body = {"check": "stay_lifecycle", "finding_id": finding["id"], **refs}
    event_id, duplicate = await enqueue(
        tx,
        services,
        internal(
            "finding",
            services.now(),
            body,
            summary,
            dedupe=f"finding:{finding['dedupe_key']}",
            queue="live" if urgent_queue else "background",
        ),
    )
    await tx.set(findings, finding["id"], event_id=event_id)
    return True, not duplicate


def _trigger_matches(
    rsv: Row,
    trig: PlaybookTrigger,
    *,
    checkin: datetime,
    checkout: datetime,
    now: datetime,
    force_events: set[str],
) -> tuple[bool, str, datetime]:
    """Return ``(matches, phase, anchor_time)`` for one declarative trigger."""
    if trig.event == "stay.before_arrival":
        if rsv["actual_checkin_at"] is not None and "stay.before_arrival" not in force_events:
            return False, "pre_arrival", checkin
        lead = timedelta(
            hours=trig.lead_hours if trig.lead_hours is not None else DEFAULT_LEAD_HOURS
        )
        in_window = (checkin - lead) <= now <= (checkin + timedelta(minutes=15))
        if in_window or "stay.before_arrival" in force_events:
            return True, "pre_arrival", checkin
        return False, "pre_arrival", checkin

    if trig.event == "stay.after_departure":
        if rsv["actual_checkout_at"] is not None:
            actual = rsv["actual_checkout_at"].astimezone(BERLIN)
            within = timedelta(0) <= (now - actual) <= timedelta(hours=POST_DEPARTURE_WINDOW_HOURS)
            return within or ("stay.after_departure" in force_events), "post_departure", actual
        due = checkout + timedelta(minutes=trig.delay_minutes)
        within = due <= now <= (checkout + timedelta(hours=POST_DEPARTURE_WINDOW_HOURS))
        if within or "stay.after_departure" in force_events:
            return True, "post_departure", checkout
        return False, "post_departure", checkout

    if trig.event == "stay.times_changed":
        return ("stay.times_changed" in force_events), "inspect", checkin

    return False, "inspect", checkin


async def evaluate_stay(
    tx: Tx,
    services: Any,
    rsv: Row,
    *,
    task: Any = None,
    playbooks_list: list[PlaybookBody] | None = None,
    units_by_id: dict[str, Row] | None = None,
    force_events: set[str] | None = None,
) -> dict[str, Any]:
    """Evaluate all declarative stay lifecycle triggers for a single reservation."""
    now = services.now()
    forced = set(force_events or ())
    unit = (
        units_by_id.get(rsv["unit_id"])
        if units_by_id is not None
        else await tx.get(units, rsv["unit_id"])
    )
    if unit is None:
        return {"events": 0, "findings": 0, "deferred": 0, "overstays": 0, "triggered": []}

    all_pbs = playbooks_list if playbooks_list is not None else await playbook_store.bodies(tx)
    subscribed = [pb for pb in all_pbs if pb.triggers]
    if not subscribed:
        return {"events": 0, "findings": 0, "deferred": 0, "overstays": 0, "triggered": []}

    checkin = effective_checkin_at(rsv)
    checkout = effective_checkout_at(rsv)
    events_emitted = found_count = deferred = overstays = 0
    triggered: list[dict[str, Any]] = []
    check_cache: dict[tuple[str, str], dict[str, Any]] = {}
    published: list[tuple[str, str, str]] = []

    occupied_checked = False
    unit_occupied = False

    for pb in subscribed:
        for trig in pb.triggers:
            matched, phase, anchor = _trigger_matches(
                rsv,
                trig,
                checkin=checkin,
                checkout=checkout,
                now=now,
                force_events=forced,
            )
            if not matched:
                continue

            # Never run a stale post-departure sweep if another guest is already staying in the flat.
            if trig.event == "stay.after_departure" and "stay.after_departure" not in forced:
                from app.gate.hard_rules import stay_live_at

                occupant = await stay_live_at(tx, unit["resource_id"], now)
                if occupant is not None and occupant["resource_id"] != rsv["resource_id"]:
                    continue

            # Occupancy guard for scheduled post-departure checks (guest may still be inside).
            if (
                trig.event == "stay.after_departure"
                and rsv["actual_checkout_at"] is None
                and "stay.after_departure" not in forced
            ):
                if not occupied_checked:
                    occ = await sensor_adapter.is_unit_occupied(tx, unit["resource_id"])
                    unit_occupied = bool(occ) if occ is not None else False
                    occupied_checked = True
                if unit_occupied:
                    overdue_by = now - checkout
                    if overdue_by >= timedelta(minutes=OVERSTAY_GRACE_MINUTES):
                        overstay_key = (
                            f"stay_lifecycle:overstay:{rsv['resource_id']}:{checkout.isoformat()}"
                        )
                        summary = (
                            f"Possible overstay in {unit['name']}: {rsv['guest_name'] or 'Guest'} "
                            f"still detected {int(overdue_by.total_seconds() // 60)} min past "
                            f"check-out ({checkout:%H:%M})"
                        )
                        created, emitted = await _emit_lifecycle_finding(
                            tx,
                            services,
                            task=task,
                            dedupe_key=overstay_key,
                            summary=summary,
                            situation_type="late_checkout_early_checkin",
                            rsv=rsv,
                            unit=unit,
                            deadline_at=now,
                            severity=85,
                            refs={
                                "kind": "overstay",
                                "lifecycle_event": "stay.overstay",
                                "reservation_id": rsv["resource_id"],
                                "unit_id": unit["resource_id"],
                                "checkout_at": iso(checkout),
                                "overdue_minutes": int(overdue_by.total_seconds() // 60),
                                "situation_type": "late_checkout_early_checkin",
                            },
                            urgent_queue=True,
                        )
                        if created:
                            found_count += 1
                            overstays += 1
                            triggered.append(
                                {
                                    "event": "stay.overstay",
                                    "playbook_id": "late_checkout_early_checkin",
                                    "reservation_id": rsv["resource_id"],
                                }
                            )
                        if emitted:
                            events_emitted += 1
                    else:
                        deferred += 1
                    continue

            check_out: dict[str, Any] = {"ok": False, "issues": []}
            if trig.check_tool:
                cache_key = (trig.check_tool, phase)
                if cache_key not in check_cache:
                    check_cache[cache_key] = await _run_check_tool(
                        tx, services, trig.check_tool, rsv, phase, now
                    )
                check_out = check_cache[cache_key]
                if not _has_actionable_result(check_out):
                    continue

            issues = list(check_out.get("issues") or [])
            fp = check_out.get("issue_fingerprint") or "triggered"
            anchor_tag = anchor.astimezone(BERLIN).strftime("%Y%m%dT%H%M")
            dedupe_key = (
                f"stay_lifecycle:{pb.id}:{trig.event}:{rsv['resource_id']}:{anchor_tag}:{fp}"
            )

            has_urgent = any(i.get("severity") == "urgent" for i in issues)
            has_high = any(i.get("severity") == "high" for i in issues)
            arrival_soon = trig.event == "stay.before_arrival" and (checkin - now) <= timedelta(
                hours=URGENT_ARRIVAL_HOURS
            )
            severity = 92 if has_urgent else (80 if (has_high or arrival_soon) else 60)
            phase_label = "Before arrival" if phase == "pre_arrival" else "After check-out"
            summary = f"{phase_label} ({rsv['guest_name'] or rsv['resource_id']}): " + (
                check_out.get("summary") or pb.title
            )
            refs = {
                "kind": "playbook_trigger",
                "playbook_id": pb.id,
                "situation_type": pb.id,
                "lifecycle_event": trig.event,
                "phase": phase,
                "reservation_id": rsv["resource_id"],
                "unit_id": unit["resource_id"],
                "anchor_at": iso(anchor),
                "checkin_at": iso(checkin),
                "checkout_at": iso(checkout),
                "issues": issues,
                "summary": summary,
            }
            created, emitted = await _emit_lifecycle_finding(
                tx,
                services,
                task=task,
                dedupe_key=dedupe_key,
                summary=summary,
                situation_type=pb.id,
                rsv=rsv,
                unit=unit,
                deadline_at=checkin if phase == "pre_arrival" else now + timedelta(hours=2),
                severity=severity,
                refs=refs,
                urgent_queue=has_urgent or arrival_soon,
            )
            if created:
                found_count += 1
                triggered.append(
                    {
                        "event": trig.event,
                        "playbook_id": pb.id,
                        "phase": phase,
                        "reservation_id": rsv["resource_id"],
                        "issue_count": len(issues),
                    }
                )
                published.append(("device.flagged", unit["property_id"], summary))
            if emitted:
                events_emitted += 1

    for kind, prop_id, msg in published:
        services.bus.publish(
            kind,
            rsv["resource_id"],
            msg,
            now,
            Audience(property_ids=(prop_id,)) if prop_id else Audience(),
        )
    return {
        "events": events_emitted,
        "findings": found_count,
        "deferred": deferred,
        "overstays": overstays,
        "triggered": triggered,
    }


async def record_stay_time_change(
    tx: Tx,
    services: Any,
    reservation_id: str,
    *,
    approved_checkin_at: datetime | None = None,
    approved_checkout_at: datetime | None = None,
    actual_checkin_at: datetime | None = None,
    actual_checkout_at: datetime | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Update a stay's effective check-in/out times and immediately evaluate lifecycle triggers."""
    rsv = await tx.first(
        tx.select(reservations, reservations.c.resource_id == reservation_id).with_for_update()
    )
    if rsv is None:
        raise ValueError(f"Unknown reservation {reservation_id}")

    values: dict[str, Any] = {}
    if approved_checkin_at is not None:
        local_in = approved_checkin_at.astimezone(BERLIN)
        values["approved_checkin_at"] = local_in
        if local_in.date() == rsv["arrival_date"]:
            values["check_in_time"] = local_in.strftime("%H:%M")
    if approved_checkout_at is not None:
        local_out = approved_checkout_at.astimezone(BERLIN)
        values["approved_checkout_at"] = local_out
        if local_out.date() == rsv["departure_date"]:
            values["check_out_time"] = local_out.strftime("%H:%M")
    if actual_checkin_at is not None:
        values["actual_checkin_at"] = actual_checkin_at.astimezone(BERLIN)
    if actual_checkout_at is not None:
        values["actual_checkout_at"] = actual_checkout_at.astimezone(BERLIN)

    updated = await tx.set(reservations, reservation_id, **values) if values else rsv
    assert updated is not None

    # Keep existing smart-lock access windows aligned when approved stay boundaries move.
    access_updated: list[dict[str, Any]] = []
    if approved_checkin_at is not None or approved_checkout_at is not None:
        existing_codes = await tx.count(
            access_codes,
            access_codes.c.reservation_id == reservation_id,
            access_codes.c.status.in_(("active", "scheduled")),
        )
        if existing_codes:
            access_updated = await lock_adapter.set_access_window(
                tx,
                services,
                reservation_id=reservation_id,
                unit_id=updated["unit_id"],
                valid_from=effective_checkin_at(updated),
                valid_until=effective_checkout_at(updated),
            )

    force_events: set[str] = set()
    if approved_checkin_at is not None or approved_checkout_at is not None:
        force_events.add("stay.times_changed")
    if actual_checkout_at is not None:
        force_events.add("stay.after_departure")

    eval_out = await evaluate_stay(
        tx,
        services,
        updated,
        force_events=force_events,
    )
    now = services.now()
    services.bus.publish(
        "stay.lifecycle_updated",
        reservation_id,
        reason or "Stay check-in/out timing updated",
        now,
        Audience(reservation_ids=(reservation_id,)),
    )
    return {
        "reservation_id": reservation_id,
        "unit_id": updated["unit_id"],
        "effective_checkin_at": iso(effective_checkin_at(updated)),
        "effective_checkout_at": iso(effective_checkout_at(updated)),
        "actual_checkin_at": iso(updated["actual_checkin_at"]),
        "actual_checkout_at": iso(updated["actual_checkout_at"]),
        "access_codes_updated": len(access_updated),
        "lifecycle": eval_out,
    }
