"""Moving and cancelling a stay (plan sections 10 and 11, hard rule 6).

``move_reservation`` turns a hold into the guest's new flat through the booking adapter
and, in the same transaction, re-plans the cleans of both flats, sets the access window
on the new flat, holds the old check-in message and queues the right one.
``cancel_reservation`` records the cancellation. Both check their preconditions again
here, whatever the gate already checked: a decided decision, the guest's own yes (for a
move) and an active hold on the new flat covering every night.
"""

from datetime import date, datetime, time, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.adapters import booking
from app.adapters import locks as lock_adapter
from app.adapters.calendar import checkin_guide, guide_send_at
from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    conversations,
    credentials,
    holds,
    messages,
    outbound_calls,
    properties,
    reservation_changes,
    reservations,
    tickets,
    units,
    vendor_areas,
    vendor_services,
    vendors,
)
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.ingest.redact import make_handle
from app.messages.store import conversation_for, send_outbound
from app.stays.availability import LIVE, fits, is_free, night_range, remaining_nights, today
from app.tickets import service as ticket_service
from app.timeutil import DEFAULT_ZONE as BERLIN

CLEAN_TIME = time(11, 30)
DEAD_TICKET = ("cancelled", "declined", "expired")


class StayChangeRefused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- preconditions


def _chosen_option(ticket: Row) -> dict[str, Any] | None:
    result = ticket["result"] or {}
    if not result.get("option_id"):
        return None
    for opt in (ticket["decision"] or {}).get("options", []):
        if opt.get("id") == result["option_id"]:
            return opt
    return None


async def require_decision(
    tx: Tx,
    ticket_id: int | None,
    *,
    reservation_id: str,
    case_id: int | None,
    action: str,
    to_unit_id: str | None = None,
) -> Row:
    """A decision ticket decided by Arbio staff that allows this action for this stay."""
    t = await tx.get(tickets, ticket_id) if ticket_id else None
    if t is None or t["type"] != "decision":
        raise StayChangeRefused("no_decision", "A decided decision ticket is required")
    if t["kind"] in ("guest_consent", "owner_consent"):
        raise StayChangeRefused("wrong_decision", "A consent is not a decision by Arbio")
    if t["status"] != "decided":
        raise StayChangeRefused("decision_not_decided", f"Decision {t['id']} is {t['status']}")
    result = t["result"] or {}
    if result.get("approve") is False:
        raise StayChangeRefused("decision_declined", f"Decision {t['id']} was declined")
    about = t["reservation_id"] or (t["decision"] or {}).get("reservation_id")
    if about and about != reservation_id and not (case_id and case_id in (t["case_ids"] or [])):
        raise StayChangeRefused("decision_other_stay", "The decision is about another stay")
    chosen = _chosen_option(t)
    if chosen:
        if chosen.get("action") and chosen["action"] != action:
            raise StayChangeRefused("decision_chose_other", f"The decision chose {chosen['id']}")
        if chosen.get("reservation_id") and chosen["reservation_id"] != reservation_id:
            raise StayChangeRefused("decision_chose_other", "The decision chose another stay")
        if to_unit_id and chosen.get("unit_id") and chosen["unit_id"] != to_unit_id:
            raise StayChangeRefused("decision_chose_other", "The decision chose another flat")
    return t


async def require_consent(
    tx: Tx, ticket_id: int | None, *, reservation_id: str, to_unit_id: str
) -> Row:
    """The guest's own yes, on a guest-consent ticket for this stay. Silence is never a yes."""
    t = await tx.get(tickets, ticket_id) if ticket_id else None
    if t is None or t["type"] != "decision" or t["kind"] != "guest_consent":
        raise StayChangeRefused("no_consent", "The guest's consent ticket is required")
    about = t["reservation_id"] or (t["decision"] or {}).get("reservation_id")
    if about != reservation_id:
        raise StayChangeRefused("consent_other_stay", "The consent is from another stay")
    if t["status"] != "decided":
        raise StayChangeRefused("consent_missing", "The guest has not answered")
    if (t["result"] or {}).get("answer") != "yes":
        raise StayChangeRefused("consent_not_yes", "The guest did not say yes")
    chosen = _chosen_option(t)
    if chosen and chosen.get("unit_id") and chosen["unit_id"] != to_unit_id:
        raise StayChangeRefused("consent_other_unit", "The guest agreed to another flat")
    return t


async def require_hold(
    tx: Tx, hold_id: int | None, *, unit_id: str, reservation_id: str, start: date, end: date
) -> Row:
    """An active hold on the new flat covering every night still to come."""
    h = (
        await tx.first(tx.select(holds, holds.c.id == hold_id).with_for_update())
        if hold_id
        else None
    )
    if h is None:
        raise StayChangeRefused("no_hold", "A hold on the new flat must be placed first")
    if h["status"] != "active":
        raise StayChangeRefused("hold_not_active", f"Hold {h['id']} is {h['status']}")
    if h["unit_id"] != unit_id:
        raise StayChangeRefused("hold_other_unit", "The hold is on another flat")
    if h["for_reservation"] and h["for_reservation"] != reservation_id:
        raise StayChangeRefused("hold_other_stay", "The hold is for another stay")
    rng = h["nights"]
    covers = (rng.lower is None or rng.lower <= start) and (rng.upper is None or rng.upper >= end)
    if not covers:
        raise StayChangeRefused(
            "hold_does_not_cover",
            f"The hold must cover every night from {start.isoformat()} to {end.isoformat()}",
        )
    return h


# --------------------------------------------------------------------------- cleans


async def _cleaning_owner(tx: Tx, unit: Row, hint: Row | None) -> tuple[str, str]:
    if hint and hint["owner_type"] == "vendor":
        return "vendor", hint["owner_ref"]
    stmt = (
        sa.select(vendors.c.id)
        .join(vendor_services, vendor_services.c.vendor_id == vendors.c.id)
        .join(vendor_areas, vendor_areas.c.vendor_id == vendors.c.id)
        .where(
            vendors.c.organisation_id == tx.org,
            vendors.c.status == "active",
            vendor_services.c.trade == "cleaning",
            vendor_areas.c.city == unit["city"],
        )
        .order_by(vendors.c.internal.desc(), vendors.c.id)
        .limit(1)
    )
    vid = await tx.scalar(stmt)
    return ("vendor", str(vid)) if vid else ("team", "central_ops")


def _at(day: date, t: time = CLEAN_TIME) -> datetime:
    return datetime.combine(day, t, BERLIN)


async def _cleans_on(tx: Tx, unit_id: str, start: datetime, end: datetime) -> list[Row]:
    return await tx.all(
        tx.select(
            tickets,
            tickets.c.type == "job",
            tickets.c.unit_id == unit_id,
            tickets.c.trade == "cleaning",
            tickets.c.status.notin_(DEAD_TICKET),
            tickets.c.planned_at >= start,
            tickets.c.planned_at <= end,
        ).order_by(tickets.c.planned_at)
    )


async def ensure_clean_before(
    tx: Tx,
    services: Any,
    unit: Row,
    arrival: Row,
    *,
    ignore_reservation_ids: list[str],
    case_id: int | None = None,
    hint: Row | None = None,
) -> dict[str, Any]:
    """A clean on the flat between the last departure and this arrival; created if missing."""
    arrival_at = _at(
        arrival["arrival_date"], time.fromisoformat(arrival["check_in_time"] or "15:00")
    )
    where = [
        reservations.c.unit_id == unit["resource_id"],
        reservations.c.lifecycle_state.in_((*LIVE, "completed")),
        reservations.c.departure_date <= arrival["arrival_date"],
        reservations.c.resource_id.notin_([*ignore_reservation_ids, arrival["resource_id"]]),
    ]
    prev = await tx.scalar(
        tx.select_cols(reservations, sa.func.max(reservations.c.departure_date)).where(*where)
    )
    window_from = _at(prev, time(0)) if prev else arrival_at - timedelta(days=30)
    found = await _cleans_on(tx, unit["resource_id"], window_from, arrival_at)
    if found:
        return {
            "unit_id": unit["resource_id"],
            "before_arrival_of": arrival["resource_id"],
            "action": "exists",
            "ticket_id": found[-1]["id"],
            "planned_at": found[-1]["planned_at"].isoformat(),
        }
    now = services.now()
    planned = _at(max(prev or arrival["arrival_date"], today(services)))
    if planned <= now:
        planned = now + timedelta(minutes=30)
    owner_type, owner_ref = await _cleaning_owner(tx, unit, hint)
    title = f"Clean {unit['name']} before arrival"
    row, _ = await ticket_service.create(
        tx,
        services,
        type="job",
        title=title,
        owner_type=owner_type,
        owner_ref=owner_ref,
        case_id=case_id,
        unit_id=unit["resource_id"],
        reservation_id=arrival["resource_id"],
        brief={
            "body": f"{title} on {arrival['arrival_date'].isoformat()}",
            "checklist": [f"Ready for {arrival['num_guests'] or 1} guests"],
        },
        trade="cleaning",
        planned_at=planned,
        due_at=arrival_at,
        goal_key=f"unit:{unit['slug']}:arrival_clean:{arrival['arrival_date'].isoformat()}",
        proof_type="photo",
    )
    return {
        "unit_id": unit["resource_id"],
        "before_arrival_of": arrival["resource_id"],
        "action": "created",
        "ticket_id": row["id"],
        "planned_at": row["planned_at"].isoformat() if row["planned_at"] else None,
    }


async def _next_arrival_row(tx: Tx, unit_id: str, on_or_after: date, skip: str) -> Row | None:
    return await tx.first(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.arrival_date >= on_or_after,
            reservations.c.resource_id != skip,
        ).order_by(reservations.c.arrival_date)
    )


async def _move_departure_clean(
    tx: Tx, services: Any, rsv: Row, from_unit: Row, to_unit: Row, case_id: int | None
) -> tuple[dict[str, Any], Row | None]:
    key = f"reservation:{rsv['resource_id']}:departure_clean"
    now = services.now()
    dep = await ticket_service.by_goal_key(tx, key)
    if dep and dep["unit_id"] == to_unit["resource_id"]:
        return {"ticket_id": dep["id"], "action": "already_on_new_flat"}, dep
    if dep:
        title = (
            dep["title"].replace(from_unit["name"], to_unit["name"])
            if from_unit["name"] in dep["title"]
            else f"Departure clean {to_unit['name']}"
        )
        brief = {**(dep["brief"] or {}), "body": title}
        row = await tx.set(
            tickets,
            dep["id"],
            unit_id=to_unit["resource_id"],
            title=title,
            brief=brief,
            updated_at=now,
        )
        assert row is not None
        await ticket_service.add_update(
            tx,
            dep["id"],
            by="engine",
            kind="change",
            body={
                "moved_from_unit": from_unit["resource_id"],
                "moved_to_unit": to_unit["resource_id"],
                "reason": "The stay moved to another flat",
            },
            at=now,
        )
        ticket_service.publish(services, row, "changed")
        return {
            "ticket_id": row["id"],
            "action": "moved",
            "planned_at": row["planned_at"].isoformat() if row["planned_at"] else None,
        }, row
    owner_type, owner_ref = await _cleaning_owner(tx, to_unit, None)
    title = f"Departure clean {to_unit['name']}"
    row, _ = await ticket_service.create(
        tx,
        services,
        type="job",
        title=title,
        owner_type=owner_type,
        owner_ref=owner_ref,
        case_id=case_id,
        unit_id=to_unit["resource_id"],
        reservation_id=rsv["resource_id"],
        brief={"body": title, "checklist": []},
        trade="cleaning",
        planned_at=_at(rsv["departure_date"]),
        due_at=_at(rsv["departure_date"], time(15, 0)),
        goal_key=key,
        proof_type="photo",
    )
    return {
        "ticket_id": row["id"],
        "action": "created",
        "planned_at": row["planned_at"].isoformat() if row["planned_at"] else None,
    }, row


async def _replan_cleans(
    tx: Tx, services: Any, rsv: Row, from_unit: Row, to_unit: Row, case_id: int | None
) -> list[dict[str, Any]]:
    out = []
    dep, dep_row = await _move_departure_clean(tx, services, rsv, from_unit, to_unit, case_id)
    out.append({"what": "departure_clean", **dep})
    rid = rsv["resource_id"]
    # The new flat is clean before this guest arrives ...
    moved = {**dict(rsv), "unit_id": to_unit["resource_id"]}
    out.append(
        {
            "what": "new_flat_before_arrival",
            **await ensure_clean_before(
                tx,
                services,
                to_unit,
                moved,
                ignore_reservation_ids=[],
                case_id=case_id,
                hint=dep_row,
            ),
        }
    )
    # ... and before the next guest after them.
    nxt = await _next_arrival_row(tx, to_unit["resource_id"], rsv["departure_date"], rid)
    if nxt:
        out.append(
            {
                "what": "new_flat_next_arrival",
                **await ensure_clean_before(
                    tx, services, to_unit, nxt, ignore_reservation_ids=[], hint=dep_row
                ),
            }
        )
    # The old flat is still clean for whoever arrives there next.
    old_next = await _next_arrival_row(tx, from_unit["resource_id"], rsv["arrival_date"], rid)
    if old_next:
        out.append(
            {
                "what": "old_flat_next_arrival",
                **await ensure_clean_before(
                    tx, services, from_unit, old_next, ignore_reservation_ids=[rid], hint=dep_row
                ),
            }
        )
    return out


# --------------------------------------------------------------------------- messages


async def hold_scheduled_messages(
    tx: Tx, services: Any, reservation_id: str, *, reason: str, category: str | None = None
) -> list[int]:
    """Hold this stay's messages that have not gone out yet."""
    now = services.now()
    conv_ids = list(
        await tx.scalars(
            tx.select_cols(conversations, conversations.c.id).where(
                conversations.c.reservation_id == reservation_id
            )
        )
    )
    if not conv_ids:
        return []
    where = [
        messages.c.conversation_id.in_(conv_ids),
        messages.c.direction == "out",
        messages.c.held.is_(False),
        sa.or_(messages.c.delivery_status == "scheduled", messages.c.scheduled_for > now),
    ]
    if category:
        where.append(messages.c.category == category)
    rows = await tx.all(tx.select(messages, *where))
    for m in rows:
        await tx.set(messages, m["id"], held=True, delivery_status="held")
        if m["notification_id"]:
            await tx.execute(
                insert(outbound_calls)
                .values(
                    organisation_id=tx.org,
                    idem_key=f"hold:{m['id']}",
                    port="notification",
                    operation="hold",
                    body={"notification_id": m["notification_id"], "reason": reason},
                    message_id=m["id"],
                )
                .on_conflict_do_nothing(index_elements=["idem_key"])
            )
    if rows:
        services.wake.set()
    return [m["id"] for m in rows]


async def queue_checkin_guide(
    tx: Tx, services: Any, rsv: Row, unit: Row, case_id: int | None
) -> dict[str, Any]:
    """The check-in guide for the flat the guest now has, sent two days before arrival."""
    rid, uid = rsv["resource_id"], unit["resource_id"]
    prop_id = unit["property_id"]
    prop = await tx.get(properties, prop_id) if prop_id else None
    address = (
        (((prop["raw"] or {}).get("profile") or {}).get("address") or {}).get("fullAddress")
        if prop
        else None
    )
    handles = set(
        await tx.scalars(
            tx.select_cols(credentials, sa.distinct(credentials.c.handle)).where(
                credentials.c.scope_id.in_([rid, uid, prop_id or ""]),
                credentials.c.status != "superseded",
            )
        )
    )
    text = checkin_guide(
        first_name=rsv["guest_first_name"] or "there",
        unit=unit["raw"],
        reservation=dict(rsv),
        address=address,
        has_door_code=make_handle(rid, "door_code") in handles,
        building_code_scope=prop_id
        if prop_id and make_handle(prop_id, "building_code") in handles
        else None,
        key_box=make_handle(uid, "key_box") in handles,
        wifi=make_handle(uid, "wifi") in handles,
    )
    now = services.now()
    send_at = guide_send_at(rsv["arrival_date"])
    idem = f"checkin_guide:{rid}:{uid}"
    conv = await conversation_for(tx, reservation_id=rid)
    if send_at > now:
        stmt = (
            insert(messages)
            .values(
                organisation_id=tx.org,
                conversation_id=conv["id"],
                case_id=case_id,
                at=send_at,
                direction="out",
                sender_type="automation",
                sender_name="Arbio (automatic message)",
                text=text,
                language=rsv["language"],
                source="engine",
                category="checkin_guide",
                is_automation=True,
                scheduled_for=send_at,
                delivery_status="scheduled",
                idem_key=idem,
            )
            .on_conflict_do_nothing(index_elements=["idem_key"])
            .returning(messages)
        )
        row = await tx.first(stmt) or await tx.first(
            tx.select(messages, messages.c.idem_key == idem)
        )
    else:
        row = await send_outbound(
            tx,
            services,
            conversation=conv,
            text=text,
            sender_type="automation",
            sender_name="Arbio (automatic message)",
            source="engine",
            at=now,
            language=rsv["language"],
            case_id=case_id,
            category="checkin_guide",
            idem_key=idem,
            scheduled_for=now,
        )
    assert row is not None
    return {
        "message_id": row["id"],
        "scheduled_for": row["scheduled_for"].isoformat() if row["scheduled_for"] else None,
    }


# --------------------------------------------------------------------------- summaries


def _summary(change: Row, **extra: Any) -> dict[str, Any]:
    rng = change["nights"]
    return {
        "reservation_change_id": change["id"],
        "kind": change["kind"],
        "reservation_id": change["reservation_id"],
        "from_unit": change["from_unit"],
        "to_unit": change["to_unit"],
        "nights": {
            "from": rng.lower.isoformat() if rng and rng.lower else None,
            "to": rng.upper.isoformat() if rng and rng.upper else None,
        },
        "decision_ticket_id": change["decision_ticket_id"],
        "consent_ticket_id": change["consent_ticket_id"],
        "hold_id": change["hold_id"],
        "adapter_ref": change["adapter_ref"],
        "at": change["at"].isoformat(),
        **extra,
    }


async def _done_change(tx: Tx, reservation_id: str, kind: str, **match: Any) -> Row | None:
    where = [
        reservation_changes.c.reservation_id == reservation_id,
        reservation_changes.c.kind == kind,
        reservation_changes.c.undone_at.is_(None),
    ]
    for col, value in match.items():
        where.append(reservation_changes.c[col] == value)
    return await tx.first(tx.select(reservation_changes, *where).order_by(reservation_changes.c.id))


# --------------------------------------------------------------------------- the two changes


async def move_reservation(
    tx: Tx,
    services: Any,
    *,
    reservation_id: str,
    to_unit_id: str,
    hold_id: int,
    decision_ticket_id: int,
    consent_ticket_id: int,
    case_id: int | None,
) -> dict[str, Any]:
    from app.planning.service import lock_calendar, request_replan

    await lock_calendar(tx)
    rsv = await tx.first(
        tx.select(reservations, reservations.c.resource_id == reservation_id).with_for_update()
    )
    if rsv is None:
        raise StayChangeRefused("unknown_reservation", f"No reservation {reservation_id}")
    done = await _done_change(
        tx, reservation_id, "move", hold_id=hold_id, consent_ticket_id=consent_ticket_id
    )
    if done:  # a repeated call returns the first result
        return _summary(done, repeated=True)
    if rsv["lifecycle_state"] not in LIVE:
        raise StayChangeRefused("not_live", f"The stay is {rsv['lifecycle_state']}")
    to_unit = await tx.get(units, to_unit_id)
    if to_unit is None:
        raise StayChangeRefused("unknown_unit", f"No unit {to_unit_id}")
    if rsv["unit_id"] == to_unit_id:
        raise StayChangeRefused("same_unit", "The stay is already in that flat")
    await require_decision(
        tx,
        decision_ticket_id,
        reservation_id=reservation_id,
        case_id=case_id,
        action="move",
        to_unit_id=to_unit_id,
    )
    await require_consent(
        tx, consent_ticket_id, reservation_id=reservation_id, to_unit_id=to_unit_id
    )
    start, end = remaining_nights(rsv, today(services))
    await require_hold(
        tx, hold_id, unit_id=to_unit_id, reservation_id=reservation_id, start=start, end=end
    )
    if not await is_free(
        tx,
        to_unit_id,
        start,
        end,
        ignore_reservation_ids=[reservation_id],
        ignore_hold_ids=[hold_id],
    ):
        raise StayChangeRefused("not_free", "The new flat is taken on a night of this stay")
    guests = rsv["num_guests"] or 1
    if not fits(to_unit, guests):
        raise StayChangeRefused("does_not_fit", f"The new flat does not fit {guests} guests")

    now = services.now()
    from_unit = await tx.get(units, rsv["unit_id"])
    assert from_unit is not None
    adapter_ref = await booking.move(
        tx, services, reservation_id=reservation_id, to_unit_id=to_unit_id
    )
    await tx.execute(
        tx.update(cases, cases.c.reservation_id == reservation_id, cases.c.status == "open").values(
            unit_id=to_unit_id, updated_at=now
        )
    )
    await tx.set(
        holds, hold_id, status="converted", released_at=now, reason="converted: stay moved"
    )
    change = await tx.insert(
        reservation_changes,
        {
            "reservation_id": reservation_id,
            "case_id": case_id,
            "kind": "move",
            "from_unit": from_unit["resource_id"],
            "to_unit": to_unit_id,
            "nights": night_range(start, end),
            "decision_ticket_id": decision_ticket_id,
            "consent_ticket_id": consent_ticket_id,
            "hold_id": hold_id,
            "adapter_ref": adapter_ref,
            "at": now,
        },
    )
    moved = await tx.get(reservations, reservation_id)
    assert moved is not None
    cleans = await _replan_cleans(tx, services, moved, from_unit, to_unit, case_id)
    valid_from, valid_until = lock_adapter.stay_window(
        rsv["arrival_date"], rsv["departure_date"], rsv["check_in_time"], rsv["check_out_time"]
    )
    access = await lock_adapter.set_access_window(
        tx,
        services,
        reservation_id=reservation_id,
        unit_id=to_unit_id,
        valid_from=valid_from,
        valid_until=valid_until,
    )
    held = await hold_scheduled_messages(
        tx,
        services,
        reservation_id,
        reason=f"Stay moved to {to_unit['name']}",
        category="checkin_guide",
    )
    from app.ontology import ground as ontology_ground

    cascades = await ontology_ground.run_cascades(
        tx,
        services,
        from_key="stay_change:move",
        unit_id=to_unit_id,
        reservation_id=reservation_id,
        case_id=case_id,
    )
    guide = await queue_checkin_guide(tx, services, moved, to_unit, case_id)
    await request_replan(
        tx, services, [rsv["unit_id"], to_unit_id], "booking_moved", key=f"move:{change['id']}"
    )
    services.bus.publish(
        "case.updated",
        case_id,
        f"Stay {reservation_id} moved from {from_unit['name']} to {to_unit['name']}",
        now,
        Audience(reservation_ids=(reservation_id,)),
    )
    return _summary(
        change,
        from_unit_name=from_unit["name"],
        to_unit_name=to_unit["name"],
        cleans=cleans,
        access_codes=access,
        held_message_ids=held,
        ontology_cascades=cascades,
        checkin_guide=guide,
        repeated=False,
    )


async def cancel_reservation(
    tx: Tx,
    services: Any,
    *,
    reservation_id: str,
    decision_ticket_id: int,
    consent_ticket_id: int | None = None,
    case_id: int | None,
    reason: str,
) -> dict[str, Any]:
    from app.planning.service import lock_calendar, request_replan

    await lock_calendar(tx)
    rsv = await tx.first(
        tx.select(reservations, reservations.c.resource_id == reservation_id).with_for_update()
    )
    if rsv is None:
        raise StayChangeRefused("unknown_reservation", f"No reservation {reservation_id}")
    done = await _done_change(tx, reservation_id, "cancel")
    if done:
        return _summary(done, repeated=True)
    if rsv["lifecycle_state"] not in LIVE:
        raise StayChangeRefused("not_live", f"The stay is {rsv['lifecycle_state']}")
    await require_decision(
        tx, decision_ticket_id, reservation_id=reservation_id, case_id=case_id, action="cancel"
    )
    now = services.now()
    start, end = remaining_nights(rsv, today(services))
    adapter_ref = await booking.cancel(tx, services, reservation_id=reservation_id, reason=reason)
    change = await tx.insert(
        reservation_changes,
        {
            "reservation_id": reservation_id,
            "case_id": case_id,
            "kind": "cancel",
            "from_unit": rsv["unit_id"],
            "to_unit": None,
            "nights": night_range(start, end),
            "decision_ticket_id": decision_ticket_id,
            "consent_ticket_id": consent_ticket_id,
            "adapter_ref": adapter_ref,
            "at": now,
        },
    )
    cancelled = []
    open_cleans = await tx.all(
        tx.select(
            tickets,
            tickets.c.reservation_id == reservation_id,
            tickets.c.type == "job",
            tickets.c.trade == "cleaning",
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
        )
    )
    for t in open_cleans:
        row = await ticket_service.transition(tx, services, t, "cancelled", by="engine")
        await ticket_service.add_update(
            tx, t["id"], by="engine", kind="change", body={"cancelled": reason}, at=now
        )
        cancelled.append(row["id"])
    held = await hold_scheduled_messages(
        tx, services, reservation_id, reason=f"Cancelled: {reason}"
    )
    revoked = await lock_adapter.revoke(tx, reservation_id=reservation_id)
    released = await tx.execute(
        tx.update(
            holds, holds.c.for_reservation == reservation_id, holds.c.status == "active"
        ).values(status="released", released_at=now, reason="stay cancelled")
    )
    from app.inventory import service as inv_service

    await inv_service.return_stay_reusables(tx, reservation_id, now=now)
    await request_replan(
        tx, services, [rsv["unit_id"]], "booking_cancelled", key=f"cancel:{change['id']}"
    )
    services.bus.publish(
        "case.updated",
        case_id,
        f"Stay {reservation_id} cancelled",
        now,
        Audience(reservation_ids=(reservation_id,)),
    )
    return _summary(
        change,
        reason=reason,
        cancelled_ticket_ids=cancelled,
        held_message_ids=held,
        revoked_access_codes=revoked,
        released_holds=released.rowcount or 0,
        repeated=False,
    )
