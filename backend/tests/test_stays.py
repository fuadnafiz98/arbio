"""Availability, moves, cancellations and payouts on the pack (plan sections 10, 11 and 28)."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import Range

from app.db.models import (
    access_codes,
    conversations,
    holds,
    messages,
    payouts,
    reservation_changes,
    reservations,
    tickets,
)
from app.identity.claims import Claims
from app.stays.availability import LIVE, find_availability, is_free
from app.stays.changes import StayChangeRefused, cancel_reservation, move_reservation
from app.stays.payouts import PayoutRefused, pay_out
from app.tickets import decisions

pytestmark = pytest.mark.anyio
BERLIN = ZoneInfo("Europe/Berlin")

ROBERT = "rsv-e4c67947410e"  # Kanalblick Work and Stay, 3-6 Dec, 2 guests
MEI = "rsv-35d51096e409"  # Kanalblick Work and Stay, 4-7 Dec, 2 guests
TIM = "rsv-92fda622ad05"  # Kanalblick Loft from 6 Dec
WORK_AND_STAY = "unt-467bd4d4d64f"
LOFT = "unt-01c572fed84c"
STUDIO_11 = "unt-04d1cfc2733a"
D = date

OPS = Claims(role="admin", sub="b98583a0916569eacd8924b7", team="central_ops", step_up=True)
GX = Claims(role="admin", sub="326e4d325e96b1ed479694dd", team="guest_experience", step_up=True)


def guest(rsv: str) -> Claims:
    return Claims(role="guest", sub=f"guest-{rsv}", reservation_ids=[rsv], verified=True)


def free_and_fitting(items: list[dict]) -> list[dict]:
    return [i for i in items if i["free"] and i["fits_guests"]]


async def test_s08_robert_fits_only_kanalblick_loft_until_tim_arrives(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        items = await find_availability(tx, services, reservation_id=ROBERT)
    ok = free_and_fitting(items)
    assert [i["unit_id"] for i in ok] == [LOFT]
    loft = ok[0]
    assert loft["order"] == 1  # same building, same type
    assert loft["free_nights"] == "2026-12-03..2026-12-06"
    assert loft["next_arrival"] == "2026-12-06"  # Tim Krüger
    assert any("Washing machine out of order" in n for n in loft["notes"])
    # Vienna flats are never offered for a Berlin stay.
    assert all(i["unit_id"] not in ("unt-a3bd2dc97b50", "unt-cab3955b7c25") for i in items)
    assert items[0]["unit_id"] == LOFT


async def test_s08_mei_fits_only_lindenhof_studio_11(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        items = await find_availability(tx, services, reservation_id=MEI)
        rsv = await tx.get(reservations, MEI)
    assert (rsv["arrival_date"], rsv["departure_date"]) == (D(2026, 12, 4), D(2026, 12, 7))
    ok = free_and_fitting(items)
    assert [i["unit_id"] for i in ok] == [STUDIO_11]
    assert ok[0]["free_nights"] == "2026-12-04..2026-12-07"
    loft = next(i for i in items if i["unit_id"] == LOFT)
    assert loft["free"] is False
    assert loft["free_nights"] == "2026-12-04..2026-12-06"  # Tim arrives on the 6th
    assert any("2026-12-06" in n for n in loft["notes"])


async def test_is_free_reads_reservations_and_holds(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        assert await is_free(tx, LOFT, D(2026, 12, 3), D(2026, 12, 6))
        assert not await is_free(tx, LOFT, D(2026, 12, 3), D(2026, 12, 7))
        assert await is_free(tx, LOFT, D(2026, 12, 6), D(2026, 12, 8), ignore_reservation_ids=[TIM])
        h = await tx.insert(
            holds,
            {
                "unit_id": LOFT,
                "nights": Range(D(2026, 12, 4), D(2026, 12, 5), bounds="[)"),
                "status": "active",
            },
        )
        assert not await is_free(tx, LOFT, D(2026, 12, 3), D(2026, 12, 6))
        assert await is_free(tx, LOFT, D(2026, 12, 3), D(2026, 12, 6), ignore_hold_ids=[h["id"]])
        # A hold for the stay itself does not hide the flat from its own search.
        await tx.set(holds, h["id"], for_reservation=ROBERT)
        items = await find_availability(tx, services, reservation_id=ROBERT)
        assert free_and_fitting(items)[0]["unit_id"] == LOFT
        await tx.execute(sa.delete(holds).where(holds.c.id == h["id"]))


# --------------------------------------------------------------------------- moves


async def _hold(tx, unit_id: str, start: date, end: date, rsv: str | None = ROBERT) -> int:
    row = await tx.insert(
        holds,
        {
            "unit_id": unit_id,
            "nights": Range(start, end, bounds="[)"),
            "for_reservation": rsv,
            "status": "active",
            "reason": "S08 replacement",
        },
    )
    return row["id"]


async def _decision(tx, services, rsv: str, *, decide: bool = True) -> int:
    t = await decisions.request(
        tx,
        services,
        kind="choice",
        title="Double booking Kanalblick Work and Stay",
        approver_type="team",
        approver_ref="central_ops",
        options=[
            {"id": "move", "label": "Move the guest", "action": "move"},
            {"id": "cancel", "label": "Cancel and refund", "action": "cancel"},
        ],
        reservation_id=rsv,
    )
    if decide:
        await decisions.decide(tx, services, t["id"], OPS, {"option_id": "move"})
    return t["id"]


async def _consent(tx, services, rsv: str, answer: str | None = "yes") -> int:
    t = await decisions.request(
        tx,
        services,
        kind="guest_consent",
        title="Move to Kanalblick Loft?",
        approver_type="guest",
        approver_ref=rsv,
        question="Are you happy to move to the Kanalblick Loft in the same building?",
        options=[{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
        reservation_id=rsv,
    )
    if answer:
        await decisions.decide(tx, services, t["id"], guest(rsv), {"answer": answer})
    return t["id"]


async def _refused(coro) -> str:
    with pytest.raises(StayChangeRefused) as exc:
        await coro
    return exc.value.code


async def test_move_refused_without_decision_consent_or_full_hold(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        hold_id = await _hold(tx, LOFT, D(2026, 12, 3), D(2026, 12, 6))
        open_decision = await _decision(tx, services, ROBERT, decide=False)
        decided = await _decision(tx, services, ROBERT)
        no_answer = await _consent(tx, services, ROBERT, answer=None)
        said_no = await _consent(tx, services, ROBERT, answer="no")
        said_yes = await _consent(tx, services, ROBERT)
        mei_yes = await _consent(tx, services, MEI)
        await tx.set(holds, hold_id, status="released")
        short_hold2 = await _hold(tx, LOFT, D(2026, 12, 3), D(2026, 12, 5))
        other_unit_hold = await _hold(tx, STUDIO_11, D(2026, 12, 4), D(2026, 12, 7))

        def move(**kw):
            args = {
                "reservation_id": ROBERT,
                "to_unit_id": LOFT,
                "hold_id": short_hold2,
                "decision_ticket_id": decided,
                "consent_ticket_id": said_yes,
                "case_id": None,
                **kw,
            }
            return move_reservation(tx, services, **args)

        assert await _refused(move(decision_ticket_id=open_decision)) == "decision_not_decided"
        assert await _refused(move(decision_ticket_id=999999)) == "no_decision"
        assert await _refused(move(decision_ticket_id=said_yes)) == "wrong_decision"
        assert await _refused(move(consent_ticket_id=no_answer)) == "consent_missing"
        assert await _refused(move(consent_ticket_id=said_no)) == "consent_not_yes"
        assert await _refused(move(consent_ticket_id=mei_yes)) == "consent_other_stay"
        assert await _refused(move(consent_ticket_id=decided)) == "no_consent"
        assert await _refused(move()) == "hold_does_not_cover"
        assert await _refused(move(hold_id=other_unit_hold)) == "hold_other_unit"
        assert await _refused(move(hold_id=hold_id)) == "hold_not_active"
        assert await _refused(move(hold_id=None)) == "no_hold"
        assert (
            await _refused(move(to_unit_id=STUDIO_11, hold_id=other_unit_hold))
            == "hold_does_not_cover"
        )
        rsv = await tx.get(reservations, ROBERT)
        assert rsv["unit_id"] == WORK_AND_STAY
        assert await tx.count(reservation_changes) == 0


async def _live_overlaps(tx) -> list[tuple[str, str]]:
    rows = await tx.all(tx.select(reservations, reservations.c.lifecycle_state.in_(LIVE)))
    out = []
    for i, a in enumerate(rows):
        for b in rows[i + 1 :]:
            if (
                a["unit_id"] == b["unit_id"]
                and a["arrival_date"] < b["departure_date"]
                and b["arrival_date"] < a["departure_date"]
            ):
                out.append((a["resource_id"], b["resource_id"]))
    return out


async def _guides(tx, rsv: str) -> list[dict]:
    rows = await tx.all(
        sa.select(messages)
        .join(conversations, conversations.c.id == messages.c.conversation_id)
        .where(
            conversations.c.reservation_id == rsv,
            messages.c.category == "checkin_guide",
            messages.c.organisation_id == tx.org,
        )
        .order_by(messages.c.id)
    )
    return [dict(r) for r in rows]


async def test_s08_move_robert_to_the_loft(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        assert await _live_overlaps(tx) == [(ROBERT, MEI)] or await _live_overlaps(tx) == [
            (MEI, ROBERT)
        ]
        hold_id = await _hold(tx, LOFT, D(2026, 12, 3), D(2026, 12, 6))
        decision_id = await _decision(tx, services, ROBERT)
        consent_id = await _consent(tx, services, ROBERT)
        before = [g for g in await _guides(tx, ROBERT) if g["delivery_status"] == "scheduled"]
        assert len(before) == 1
        out = await move_reservation(
            tx,
            services,
            reservation_id=ROBERT,
            to_unit_id=LOFT,
            hold_id=hold_id,
            decision_ticket_id=decision_id,
            consent_ticket_id=consent_id,
            case_id=None,
        )
        assert out["reservation_change_id"]
        change = await tx.get(reservation_changes, out["reservation_change_id"])
        assert (change["kind"], change["from_unit"], change["to_unit"]) == (
            "move",
            WORK_AND_STAY,
            LOFT,
        )
        assert (change["nights"].lower, change["nights"].upper) == (D(2026, 12, 3), D(2026, 12, 6))
        assert (change["decision_ticket_id"], change["consent_ticket_id"], change["hold_id"]) == (
            decision_id,
            consent_id,
            hold_id,
        )
        rsv = await tx.get(reservations, ROBERT)
        assert rsv["unit_id"] == LOFT and rsv["raw"]["unitResourceId"] == LOFT
        assert (await tx.get(holds, hold_id))["status"] == "converted"
        # No unit has two live stays on any night.
        assert await _live_overlaps(tx) == []

        # Cleans: Robert's departure clean moved to the Loft, before Tim arrives on the 6th.
        dep = await tx.first(
            tx.select(tickets, tickets.c.goal_key == f"reservation:{ROBERT}:departure_clean")
        )
        assert dep["unit_id"] == LOFT and "Kanalblick Loft" in dep["title"]
        tim_arrives = datetime.combine(D(2026, 12, 6), time(15, 0), BERLIN)
        assert dep["planned_at"] <= tim_arrives
        # The Loft has a clean planned before Robert's own arrival on the 3rd.
        robert_arrives = datetime.combine(D(2026, 12, 3), time(15, 0), BERLIN)
        before_robert = await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id == LOFT,
                tickets.c.trade == "cleaning",
                tickets.c.status.notin_(("cancelled", "declined", "expired")),
                tickets.c.planned_at <= robert_arrives,
                tickets.c.planned_at >= datetime.combine(D(2026, 12, 2), time(0), BERLIN),
            )
        )
        assert before_robert
        assert {c["what"] for c in out["cleans"]} >= {
            "departure_clean",
            "new_flat_before_arrival",
            "new_flat_next_arrival",
            "old_flat_next_arrival",
        }

        # The old check-in message is held and a new one for the Loft is queued.
        guides = await _guides(tx, ROBERT)
        old = next(g for g in guides if g["id"] == before[0]["id"])
        assert old["held"] is True and old["delivery_status"] == "held"
        new = next(g for g in guides if g["idem_key"] == f"checkin_guide:{ROBERT}:{LOFT}")
        assert new["held"] is False and new["scheduled_for"] is not None
        assert "Kanalblick Loft" in new["text"]
        assert "{{cred:" in new["text"]  # handles, never values

        # A repeated call returns the first result and changes nothing.
        again = await move_reservation(
            tx,
            services,
            reservation_id=ROBERT,
            to_unit_id=LOFT,
            hold_id=hold_id,
            decision_ticket_id=decision_id,
            consent_ticket_id=consent_id,
            case_id=None,
        )
        assert again["reservation_change_id"] == out["reservation_change_id"]
        assert again["repeated"] is True
        assert await tx.count(reservation_changes) == 1


async def test_s08_move_mei_to_studio_11_sets_the_access_window(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        hold_id = await _hold(tx, STUDIO_11, D(2026, 12, 4), D(2026, 12, 7), rsv=MEI)
        decision_id = await _decision(tx, services, MEI)
        consent_id = await _consent(tx, services, MEI)
        out = await move_reservation(
            tx,
            services,
            reservation_id=MEI,
            to_unit_id=STUDIO_11,
            hold_id=hold_id,
            decision_ticket_id=decision_id,
            consent_ticket_id=consent_id,
            case_id=None,
        )
        assert await _live_overlaps(tx) == []
        codes = await tx.all(tx.select(access_codes, access_codes.c.reservation_id == MEI))
        locks = {c["lock_id"] for c in codes if c["status"] != "revoked"}
        # Courtyard gate, front building door and the flat's own lock.
        assert locks == {"sml-66f47d830895", "sml-32265bcdf9fd", "sml-a8eb8ee4c426"}
        for c in codes:
            assert c["handle"] == f"{{{{cred:{MEI}:door_code}}}}"
            assert c["valid_from"] == datetime.combine(D(2026, 12, 4), time(15, 0), BERLIN)
            assert c["valid_until"] == datetime.combine(D(2026, 12, 7), time(11, 0), BERLIN)
        assert len(out["access_codes"]) == 3
        guide = next(g for g in await _guides(tx, MEI) if g["idem_key"].endswith(STUDIO_11))
        assert f"{{{{cred:{MEI}:door_code}}}}" in guide["text"]


async def test_cancel_needs_a_decision_and_cleans_up(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        open_decision = await _decision(tx, services, MEI, decide=False)
        with pytest.raises(StayChangeRefused) as exc:
            await cancel_reservation(
                tx,
                services,
                reservation_id=MEI,
                decision_ticket_id=open_decision,
                case_id=None,
                reason="guest said no",
            )
        assert exc.value.code == "decision_not_decided"
        t = await decisions.request(
            tx,
            services,
            kind="choice",
            title="Double booking",
            approver_type="team",
            approver_ref="central_ops",
            options=[{"id": "cancel", "label": "Cancel", "action": "cancel"}],
            reservation_id=MEI,
        )
        await decisions.decide(tx, services, t["id"], OPS, {"option_id": "cancel"})
        out = await cancel_reservation(
            tx,
            services,
            reservation_id=MEI,
            decision_ticket_id=t["id"],
            case_id=None,
            reason="guest said no to the move",
        )
        rsv = await tx.get(reservations, MEI)
        assert rsv["lifecycle_state"] == "cancelled"
        change = await tx.get(reservation_changes, out["reservation_change_id"])
        assert change["kind"] == "cancel" and change["decision_ticket_id"] == t["id"]
        clean = await tx.first(
            tx.select(tickets, tickets.c.goal_key == f"reservation:{MEI}:departure_clean")
        )
        assert clean["status"] == "cancelled"
        assert all(g["held"] for g in await _guides(tx, MEI) if g["scheduled_for"])
        assert await _live_overlaps(tx) == []


# --------------------------------------------------------------------------- payouts


async def test_pay_out_never_above_what_was_granted(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        t = await decisions.request(
            tx,
            services,
            kind="amount",
            title="Refund for the cancelled nights",
            approver_type="team",
            approver_ref="guest_experience",
            amount_eur=300,
            reservation_id=MEI,
        )
        with pytest.raises(PayoutRefused) as exc:
            await pay_out(
                tx,
                services,
                decision_ticket_id=t["id"],
                amount_eur=100,
                kind="refund",
                reservation_id=MEI,
                case_id=None,
            )
        assert exc.value.code == "decision_not_decided"
        await decisions.decide(tx, services, t["id"], GX, {"amount_eur": 250})
        with pytest.raises(PayoutRefused) as exc:
            await pay_out(
                tx,
                services,
                decision_ticket_id=t["id"],
                amount_eur=300,
                kind="refund",
                reservation_id=MEI,
                case_id=None,
            )
        assert exc.value.code == "above_granted"
        first = await pay_out(
            tx,
            services,
            decision_ticket_id=t["id"],
            amount_eur=200,
            kind="refund",
            reservation_id=MEI,
            case_id=None,
        )
        assert first["status"] == "sent" and first["amount_eur"] == 200
        with pytest.raises(PayoutRefused) as exc:
            await pay_out(
                tx,
                services,
                decision_ticket_id=t["id"],
                amount_eur=60,
                kind="refund",
                reservation_id=MEI,
                case_id=None,
            )
        assert exc.value.code == "above_granted"
        rest = await pay_out(
            tx,
            services,
            decision_ticket_id=t["id"],
            amount_eur=50,
            kind="compensation",
            reservation_id=MEI,
            case_id=None,
        )
        assert rest["left_eur"] == 0
        with pytest.raises(PayoutRefused) as exc:
            await pay_out(
                tx,
                services,
                decision_ticket_id=t["id"],
                amount_eur=10,
                kind="refund",
                reservation_id=ROBERT,
                case_id=None,
            )
        assert exc.value.code == "decision_other_stay"
        rows = await tx.all(tx.select(payouts, payouts.c.decision_ticket_id == t["id"]))
        assert sorted(float(r["amount_eur"]) for r in rows) == [50.0, 200.0]
        assert all(r["adapter_ref"] and r["status"] == "sent" for r in rows)
