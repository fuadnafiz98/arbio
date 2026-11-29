"""Findings from the scheduler become faults and cases (plan sections 17 and 21).

A finding about one stay attaches to one case; a second finding of the same situation
type joins the existing need. A finding about a shared cause (a double booking, a lock,
building work, a code change) opens a fault with its own session and impacts.
"""

from datetime import datetime
from typing import Any

from app.cases import service as case_service
from app.db.models import cases, messages, reservations, units
from app.db.session import Row, Tx
from app.faults import service as fault_service
from app.messages.acknowledgment import counts_as_guest_reply
from app.messages.store import guest_thread
from app.routing.safety import apply_guest_safety
from app.routing.split import NeedDraft, split

PM_TEAM = {"Berlin": "property_management_de", "Wien": "property_management_at"}


def _dt(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) and value else value


async def _pm_team(tx: Tx, unit_id: str | None) -> str:
    unit = await tx.get(units, unit_id) if unit_id else None
    return PM_TEAM.get(unit["city"] if unit else "", "property_management_de")


def _unanswered_as_of(thread: list[Row], last_message_id: Any) -> list[Row] | None:
    """The guest messages the finding is about, read as of its last message.

    None when a reply followed that message with no guest message in between: the
    finding is stale. Without a known message, the guest messages after the last reply.
    """
    at = next((i for i, m in enumerate(thread) if m["id"] == last_message_id), None)
    if at is None:
        last_out = max((m["at"] for m in thread if counts_as_guest_reply(m)), default=None)
        return [
            m for m in thread if m["direction"] == "in" and (last_out is None or m["at"] > last_out)
        ]
    for m in thread[at + 1 :]:
        if m["direction"] == "in":
            break
        if counts_as_guest_reply(m):
            return None
    pending: list[Row] = []
    for m in thread[: at + 1]:
        if counts_as_guest_reply(m):
            pending = []
        elif m["direction"] == "in":
            pending.append(m)
    return pending


async def route_finding(tx: Tx, services: Any, ev: Row, routed: Any) -> None:
    from app.routing.pipeline import _case_target, _fault_target, attach_needs

    refs = ev["refs"] or {}
    check = refs.get("check")
    now = services.now()

    if check == "booking_overlap":
        unit_id = refs["unit_id"]
        unit = await tx.get(units, unit_id)
        nights = refs.get("nights") or []
        fault, _ = await fault_service.open_fault(
            tx,
            services,
            kind="fault",
            scope="unit",
            scope_id=unit_id,
            symptom=f"Double booking in {unit['name'] if unit else unit_id}, nights {' to '.join(nights)}",
            title="Double booking",
            family="double_booking",
            owner_party="arbio",
            owner_team="central_ops",
            source_ref=f"finding:{refs.get('finding_id')}",
            goal_key=f"double_booking:{unit_id}:{nights[0] if nights else ''}",
        )
        for rid in refs.get("reservation_ids") or []:
            case, _ = await case_service.ensure_case(tx, services, reservation_id=rid)
            await fault_service.add_impact(tx, fault["id"], rid, case["id"], "confirmed")
        await _fault_target(tx, routed, fault["id"])
        return

    if check == "lock_health":
        unit_id = refs["unit_id"]
        unit = await tx.get(units, unit_id)
        fault, _ = await fault_service.open_fault(
            tx,
            services,
            kind="fault",
            scope="unit",
            scope_id=unit_id,
            symptom=f"Smart lock {unit['name'] if unit else ''}: battery {refs.get('battery')} %, {refs.get('status')}",
            title="Smart lock battery low",
            family="lock_battery",
            owner_party="arbio",
            owner_team=await _pm_team(tx, unit_id),
            source_ref=f"finding:{refs.get('finding_id')}",
            goal_key=f"lock_battery:{refs.get('lock_id')}",
        )
        nxt = refs.get("next_reservation_id")
        if nxt:
            case, _ = await case_service.ensure_case(tx, services, reservation_id=nxt)
            await fault_service.add_impact(tx, fault["id"], nxt, case["id"], "possible")
        await _fault_target(tx, routed, fault["id"])
        return

    if check == "mailbox":
        kind = refs.get("kind")
        if kind in ("planned_work", "access_change"):
            scope_type = refs.get("scope_type") or "property"
            scope_id = refs.get("scope_id") or refs.get("property_id")
            unit_id = None
            if scope_type == "unit":
                unit_id = scope_id
            family = "heating" if kind == "planned_work" else "access"
            fault, created = await fault_service.open_fault(
                tx,
                services,
                kind=kind,
                scope=scope_type,
                scope_id=scope_id,
                symptom=refs.get("summary")
                or ("Planned building work" if kind == "planned_work" else "Access code change"),
                title="Planned work on the building"
                if kind == "planned_work"
                else "Building door code changes",
                family=family,
                owner_party="building_management",
                owner_team=await _pm_team(tx, unit_id) if unit_id else _team_for_scope(refs),
                eta_at=_dt(refs.get("effective_to")),
                eta_status="confirmed" if refs.get("effective_to") else "unknown",
                effective_from=_dt(refs.get("effective_from")),
                effective_to=_dt(refs.get("effective_to")),
                source_ref=f"eml:{refs.get('email_id')}",
                goal_key=f"{kind}:{scope_id}:{refs.get('effective_from')}",
            )
            for stay in await fault_service.overlapping_stays(tx, fault, now):
                case, _ = await case_service.ensure_case(
                    tx, services, reservation_id=stay["resource_id"]
                )
                await fault_service.add_impact(
                    tx, fault["id"], stay["resource_id"], case["id"], "possible"
                )
            await _fault_target(tx, routed, fault["id"])
            return
        if kind == "complaint" and refs.get("scope_id"):
            from app.routing.pipeline import _stay_in_unit

            stay = (
                await _stay_in_unit(tx, refs["scope_id"], now)
                if refs.get("scope_type") == "unit"
                else None
            )
            if stay:
                case, _ = await case_service.ensure_case(
                    tx, services, reservation_id=stay["resource_id"]
                )
                await attach_needs(
                    tx,
                    services,
                    case,
                    [
                        NeedDraft(
                            summary=refs.get("summary") or "Complaint from the building",
                            situation_type="default_unknown",
                            flags=["legal"],
                        )
                    ],
                    ev,
                )
                await _case_target(tx, routed, case)
        return

    if check in ("unanswered", "commitments"):
        rid = refs.get("reservation_id")
        if not rid:
            routed.unlinked = True
            return
        # The guest's unanswered messages are read as if they had just arrived.
        thread = await guest_thread(tx, rid)
        pending = _unanswered_as_of(thread, refs.get("last_message_id"))
        if pending is None:
            return  # answered since the finding was raised: nothing to do
        pending = pending[-4:]
        case, _ = await case_service.ensure_case(tx, services, reservation_id=rid)
        drafts: list[NeedDraft] = []
        if check == "commitments":
            drafts.append(
                NeedDraft(
                    summary=f"Old promise not kept: {refs.get('promise_text', '')[:140]}",
                    situation_type=refs.get("situation_type") or "default_unknown",
                    flags=["arbio_mistake"],
                )
            )
            if refs.get("promise_id"):
                from app.db.models import promises

                await tx.set(promises, refs["promise_id"], case_id=case["id"])
        text = "\n".join(m["text"] for m in pending)
        flags: list[str] = []
        if check == "commitments" and not refs.get("situation_type"):
            # A staff promise about the guest's problem: the problem is in their earlier messages.
            drafts = []
            earlier = [m for m in thread if m["direction"] == "in"][-3:]
            text = text or "\n".join(m["text"] for m in earlier)
        if text:
            from app.playbooks import store as playbook_store

            more, language, flags = await split(services, text, await playbook_store.bodies(tx))
            drafts += [d for d in more if d.situation_type != "default_unknown" or not drafts]
            for m in pending:
                await tx.execute(
                    tx.update(messages, messages.c.id == m["id"]).values(case_id=case["id"])
                )
            rsv = await tx.get(reservations, rid)
            phase = case_service.stay_phase(rsv, now)
            from app.routing.pipeline import priority_for

            prio = priority_for(flags, drafts, phase)
            case = await case_service.set_priority(tx, case, prio)
            values = {"flags": sorted(set(case["flags"] or []) | set(flags))}
            from app.routing.split import language_of

            if written := language_of(text, default=""):
                values["language"] = written
            if pending and (
                case["last_reply_at"] is None or pending[-1]["at"] > case["last_reply_at"]
            ):
                # Only messages nobody answered make a reply owed.
                last_in = pending[-1]["at"]
                values["last_guest_message_at"] = last_in
                values["first_reply_due_at"] = _dt(
                    refs.get("deadline_at")
                ) or case_service.first_reply_due(services, prio, last_in)
            case = await tx.set(cases, case["id"], **values)
        attached = await attach_needs(tx, services, case, drafts, ev)
        case = await apply_guest_safety(tx, services, case, ev, text, flags)
        await _case_target(tx, routed, case, need_ids=[n["id"] for n in attached])
        return

    if check == "weather_watch":
        rid = refs.get("reservation_id")
        if not rid:
            routed.unlinked = True
            return
        case, _ = await case_service.ensure_case(tx, services, reservation_id=rid)
        signals = ", ".join(refs.get("signals") or [])
        forecast = (refs.get("forecast") or {}).get("summary") or ""
        attached = await attach_needs(
            tx,
            services,
            case,
            [
                NeedDraft(
                    summary=f"Get the flat ready for the weather: {forecast} ({signals})"[:200],
                    situation_type="weather_prep",
                )
            ],
            ev,
        )
        await _case_target(tx, routed, case, need_ids=[n["id"] for n in attached])
        return

    if check == "stay_lifecycle":
        rid = refs.get("reservation_id")
        if not rid:
            routed.unlinked = True
            return
        case, _ = await case_service.ensure_case(tx, services, reservation_id=rid)
        kind = refs.get("kind") or "playbook_trigger"
        if kind == "overstay":
            summary = (
                ev["text"]
                or f"Possible overstay past check-out ({refs.get('overdue_minutes', 0)} min overdue)"
            )
            await attach_needs(
                tx,
                services,
                case,
                [
                    NeedDraft(
                        summary=summary[:200],
                        situation_type="late_checkout_early_checkin",
                        flags=["overstay"],
                    )
                ],
                ev,
            )
            await _case_target(tx, routed, case, note=summary)
            return
        pb_id = refs.get("playbook_id") or refs.get("situation_type") or "device_readiness"
        phase = refs.get("phase") or "inspect"
        summary = refs.get("summary") or ev["text"] or f"Stay lifecycle check ({phase})"
        flags = (
            ["safety_device"]
            if any(i.get("severity") == "urgent" for i in (refs.get("issues") or []))
            else []
        )
        await attach_needs(
            tx,
            services,
            case,
            [
                NeedDraft(
                    summary=f"[{phase}] {summary}"[:200],
                    situation_type=pb_id,
                    flags=flags,
                )
            ],
            ev,
        )
        await _case_target(tx, routed, case, note=summary)
        return

    if check == "promises_due":
        cid = refs.get("case_id")
        case = await tx.get(cases, cid) if cid else None
        if case:
            await _case_target(tx, routed, case)
        return

    routed.unlinked = not routed.targets


def _team_for_scope(refs: dict[str, Any]) -> str:
    return (
        "property_management_at"
        if str(refs.get("property_id", "")).startswith("prp-2a58")
        or str(refs.get("property_id", "")).startswith("prp-6ba7")
        else "property_management_de"
    )
