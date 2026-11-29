"""End-to-end tests for the inventory database, tools, owner approval flow, delivery, and API."""

from datetime import datetime, timedelta

import pytest

from app.db.models import (
    conversations,
    inventory_allocations,
    inventory_items,
    messages,
    reservations,
    tickets,
)
from app.events.envelope import EventIn, internal
from app.events.queue import enqueue
from app.events.worker import drain
from app.inventory import service as inv_service
from app.playbooks import store as playbook_store
from app.routing.split import offline_split
from tests.conftest import ADMIN_GC, ADMIN_PM, actor

pytestmark = pytest.mark.anyio

# Pack fixtures:
# Lindenhof (prp-0efd576848a5) owner sub: 7744564f62565b04b93a2314
LINDENHOF = "prp-0efd576848a5"
STUDIO_11 = (
    "unt-04d1cfc2733a"  # Lindenhof Studio 11 (has Hair dryer in-room; NO Extra towels in-room)
)
LOFT_31 = "unt-a80ad179fd0b"  # Lindenhof Loft 31
# Kanalblick (prp-2907a8a99479) owner sub: 2fcb089de60880a30459fbe0
KANALBLICK = "prp-2907a8a99479"
KANALBLICK_LOFT = (
    "unt-01c572fed84c"  # Kanalblick Loft (has Extra towels in-room in Wardrobe bedroom 2)
)

PM_LINDENHOF = actor("property_manager", "7744564f62565b04b93a2314", property_ids=[LINDENHOF])
PM_LINDENHOF_STEP_UP = actor(
    "property_manager", "7744564f62565b04b93a2314", property_ids=[LINDENHOF], step_up=True
)
PM_KANALBLICK = actor("property_manager", "2fcb089de60880a30459fbe0", property_ids=[KANALBLICK])


async def _live_stay(services, unit_id: str) -> dict:
    """Return a reservation for ``unit_id`` that is live at services.now()."""
    today = services.now().date()
    async with services.db.tx() as tx:
        r = await tx.first(
            tx.select(
                reservations,
                reservations.c.unit_id == unit_id,
                reservations.c.arrival_date <= today,
                reservations.c.departure_date >= today,
            )
        )
        if r is None:
            r = await tx.first(
                tx.select(reservations, reservations.c.unit_id == unit_id).order_by(
                    reservations.c.arrival_date
                )
            )
        assert r is not None, f"No reservation for {unit_id}"
        return dict(r)


async def _send_guest(services, rsv: dict, text: str, *, key: str) -> list[dict]:
    async with services.db.tx() as tx:
        await enqueue(
            tx,
            services,
            EventIn(
                kind="guest_message",
                at=services.now(),
                source="api",
                by=rsv["guest_name"],
                sender_type="guest",
                refs={"reservation_id": rsv["resource_id"]},
                text=text,
                dedupe_key=f"test-inv:{rsv['resource_id']}:{key}",
            ),
        )
    await drain(services)
    return await _outgoing(services, rsv["resource_id"])


async def _outgoing(services, rid: str) -> list[dict]:
    async with services.db.tx() as tx:
        convs = [
            c["id"]
            for c in await tx.all(tx.select(conversations, conversations.c.reservation_id == rid))
        ]
        if not convs:
            return []
        return [
            dict(m)
            for m in await tx.all(
                tx.select(
                    messages,
                    messages.c.conversation_id.in_(convs),
                    messages.c.direction == "out",
                    messages.c.source != "pack",
                    messages.c.category != "checkin_guide",
                ).order_by(messages.c.id)
            )
        ]


async def test_pack_seeds_in_room_and_extra_inventory(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        # Kanalblick Loft has Extra towels in-room AND property-level extra stock.
        kb_check = await inv_service.check_inventory(
            tx, unit_id=KANALBLICK_LOFT, query="extra towels"
        )
        assert kb_check["match_status"] == "in_room_available"
        assert kb_check["matched_item"]["inventory_type"] == "in_room"
        assert kb_check["matched_item"]["location"] == "Wardrobe bedroom 2"

        # Lindenhof Studio 11 does NOT have Extra towels in-room, so it resolves to property extra stock.
        s11_check = await inv_service.check_inventory(
            tx, unit_id=STUDIO_11, query="do you have extra towels?"
        )
        assert s11_check["match_status"] == "extra_available"
        assert s11_check["matched_item"]["inventory_type"] == "extra"
        assert s11_check["matched_item"]["scope_type"] == "property"
        assert s11_check["matched_item"]["requires_approval"] is True

        # Hair dryer in Studio 11 is in-room.
        hd_check = await inv_service.check_inventory(
            tx, unit_id=STUDIO_11, query="is there a hair dryer?"
        )
        assert hd_check["match_status"] == "in_room_available"
        assert hd_check["matched_item"]["location"] == "Bathroom cabinet"

        # Washing machine in Kanalblick Loft is out_of_order.
        wm_check = await inv_service.check_inventory(
            tx, unit_id=KANALBLICK_LOFT, query="washing machine"
        )
        assert wm_check["match_status"] == "out_of_order"

        # Unknown item returns not_found.
        unk = await inv_service.check_inventory(tx, unit_id=STUDIO_11, query="waffle maker")
        assert unk["match_status"] == "not_found"


async def test_routing_distinguishes_extra_towels_from_dirty_flat(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        pbs = await playbook_store.bodies(tx)

    d1 = offline_split("Do you have extra towels?", pbs)
    assert [d.situation_type for d in d1] == ["inventory_request"]

    d2 = offline_split(
        "Now in the apartment: a full trash bag in the kitchen, the beds are not made, only 3 towels for 5 people.",
        pbs,
    )
    assert "dirty_flat" in [d.situation_type for d in d2]
    assert "inventory_request" not in [d.situation_type for d in d2]

    d3 = offline_split("Do you have a hair dryer?", pbs)
    assert [d.situation_type for d in d3] == ["inventory_request"]

    d4 = offline_split("Do you have parking?", pbs)
    assert [d.situation_type for d in d4] == ["guest_question"]


async def test_in_room_item_answered_directly_without_owner_approval(app_client):
    _, services = app_client
    rsv = await _live_stay(services, KANALBLICK_LOFT)
    before = len(await _outgoing(services, rsv["resource_id"]))

    sent = await _send_guest(services, rsv, "Hi, do you have extra towels?", key="inroom-towels")
    new_msgs = sent[before:]
    assert new_msgs, "Guest should receive an immediate reply"
    reply_text = new_msgs[-1]["text"]
    assert "wardrobe bedroom 2" in reply_text.lower()
    assert "extra towels" in reply_text.lower()

    # No owner_consent decision ticket should be opened for an in-room item.
    async with services.db.tx() as tx:
        owner_tickets = await tx.all(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.kind == "owner_consent",
                tickets.c.reservation_id == rsv["resource_id"],
            )
        )
    assert owner_tickets == []


async def test_extra_item_requires_owner_approval_then_conveys_and_arranges_delivery(app_client):
    client, services = app_client
    rsv = await _live_stay(services, STUDIO_11)
    before = len(await _outgoing(services, rsv["resource_id"]))

    # Record stock before guest asks.
    async with services.db.tx() as tx:
        towel_item = await tx.first(
            tx.select(
                inventory_items,
                inventory_items.c.scope_type == "property",
                inventory_items.c.scope_id == LINDENHOF,
                inventory_items.c.slug == "extra_towels",
            )
        )
        assert towel_item is not None
        qty_before = int(towel_item["quantity_available"])

    # Step 1: Guest asks for extra towels -> stock held + owner_consent opened + guest updated.
    sent = await _send_guest(
        services, rsv, "Hi, could we get 2 extra towels please?", key="extra-towels-req"
    )
    new_msgs = sent[before:]
    assert new_msgs
    first_reply = new_msgs[-1]["text"].lower()
    assert "property owner" in first_reply or "approval" in first_reply

    async with services.db.tx() as tx:
        owner_ticket = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.kind == "owner_consent",
                tickets.c.reservation_id == rsv["resource_id"],
            )
        )
        refreshed = await tx.get(inventory_items, towel_item["id"])
        alloc = await tx.first(
            tx.select(
                inventory_allocations,
                inventory_allocations.c.item_id == towel_item["id"],
                inventory_allocations.c.reservation_id == rsv["resource_id"],
            )
        )
    assert owner_ticket is not None and owner_ticket["status"] == "open"
    assert owner_ticket["owner_type"] == "property_manager"
    assert owner_ticket["owner_ref"] == "7744564f62565b04b93a2314"
    # Zero guest PII in owner consent ticket.
    assert (rsv["guest_name"] or "").lower() not in owner_ticket["title"].lower()
    assert alloc is not None and alloc["status"] == "held" and alloc["quantity"] == 2
    assert alloc["decision_ticket_id"] == owner_ticket["id"]
    assert int(refreshed["quantity_available"]) == qty_before - 2

    # Step 2: Property owner sees the consent request and approves it.
    consents = (await client.get("/api/v1/property/consents", headers=PM_LINDENHOF)).json()["items"]
    assert any(c["id"] == owner_ticket["id"] for c in consents)

    r = await client.post(
        f"/api/v1/property/consents/{owner_ticket['id']}",
        json={"answer": "yes", "note": "Sure, please deliver fresh ones"},
        headers=PM_LINDENHOF,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "decided"

    await drain(services)

    # Step 3: Allocation is committed, delivery ticket opened, and guest is told!
    async with services.db.tx() as tx:
        alloc_after = await tx.get(inventory_allocations, alloc["id"])
        assert alloc_after["status"] == "approved"
        assert alloc_after["delivery_ticket_id"] is not None
        delivery = await tx.get(tickets, alloc_after["delivery_ticket_id"])
        assert delivery is not None

    all_msgs = await _outgoing(services, rsv["resource_id"])
    after_approval = all_msgs[len(sent) :]
    assert after_approval, "Guest should be notified once owner approves"
    approval_text = after_approval[-1]["text"].lower()
    assert "approved" in approval_text
    assert "extra towels" in approval_text


async def test_extra_item_owner_declines_releases_hold_and_notifies_guest(app_client):
    client, services = app_client
    rsv = await _live_stay(services, STUDIO_11)

    async with services.db.tx() as tx:
        blanket = await tx.first(
            tx.select(
                inventory_items,
                inventory_items.c.scope_type == "property",
                inventory_items.c.scope_id == LINDENHOF,
                inventory_items.c.slug == "extra_blankets",
            )
        )
        assert blanket is not None
        qty_before = int(blanket["quantity_available"])

    sent = await _send_guest(
        services, rsv, "Can we get an extra blanket?", key="extra-blanket-decline"
    )
    async with services.db.tx() as tx:
        t = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.kind == "owner_consent",
                tickets.c.reservation_id == rsv["resource_id"],
            ).order_by(tickets.c.id.desc())
        )
        held_item = await tx.get(inventory_items, blanket["id"])
    assert t is not None and int(held_item["quantity_available"]) == qty_before - 1

    # Owner declines.
    r = await client.post(
        f"/api/v1/property/consents/{t['id']}",
        json={"answer": "no", "note": "All spare blankets are at laundry"},
        headers=PM_LINDENHOF,
    )
    assert r.status_code == 200, r.text
    await drain(services)

    # Stock restored immediately and allocation marked rejected.
    async with services.db.tx() as tx:
        restored = await tx.get(inventory_items, blanket["id"])
        alloc = await tx.first(
            tx.select(
                inventory_allocations,
                inventory_allocations.c.decision_ticket_id == t["id"],
            )
        )
    assert int(restored["quantity_available"]) == qty_before
    assert alloc is not None and alloc["status"] == "rejected"

    after = (await _outgoing(services, rsv["resource_id"]))[len(sent) :]
    assert after
    text = after[-1]["text"].lower()
    assert "could not approve" in text or "not" in text
    assert "laundry" in text


async def test_self_pickup_with_fee_and_partial_quantity_approval(app_client):
    client, services = app_client
    rsv = await _live_stay(services, STUDIO_11)

    # Admin adds a paid, self-pickup extra item with qty=3.
    created = await client.post(
        "/api/v1/inventory",
        json={
            "scope_type": "property",
            "scope_id": LINDENHOF,
            "inventory_type": "extra",
            "name": "Yoga mat",
            "aliases": ["yoga mat", "yoga mats"],
            "category": "reusable",
            "quantity_total": 3,
            "location": "Hallway locker B",
            "instructions": "Please return it to locker B before checkout.",
            "delivery_mode": "self_pickup",
            "requires_approval": True,
            "fee_eur": 15,
        },
        headers=ADMIN_PM,
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]

    sent = await _send_guest(services, rsv, "Do you have 2 yoga mats?", key="yoga-mats-partial")
    async with services.db.tx() as tx:
        t = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.kind == "owner_consent",
                tickets.c.reservation_id == rsv["resource_id"],
            ).order_by(tickets.c.id.desc())
        )
        assert (await tx.get(inventory_items, item_id))["quantity_available"] == 1  # 3 - 2 held

    # Fee > 0 requires step_up on property consent.
    r_no_step = await client.post(
        f"/api/v1/property/consents/{t['id']}",
        json={"answer": "yes", "approved_quantity": 1},
        headers=PM_LINDENHOF,
    )
    assert r_no_step.status_code == 403

    r_ok = await client.post(
        f"/api/v1/property/consents/{t['id']}",
        json={"answer": "yes", "approved_quantity": 1},
        headers=PM_LINDENHOF_STEP_UP,
    )
    assert r_ok.status_code == 200, r_ok.text
    await drain(services)

    # Partial approval (1 of 2) restores 1 back to stock -> 2 available, and marks self_pickup fulfilled.
    async with services.db.tx() as tx:
        item_after = await tx.get(inventory_items, item_id)
        alloc = await tx.first(
            tx.select(
                inventory_allocations,
                inventory_allocations.c.decision_ticket_id == t["id"],
            )
        )
    assert int(item_after["quantity_available"]) == 2
    assert alloc["quantity"] == 1 and alloc["status"] == "fulfilled"

    after = (await _outgoing(services, rsv["resource_id"]))[len(sent) :]
    assert after
    msg = after[-1]["text"].lower()
    assert "hallway locker b" in msg
    assert "15 eur" in msg


async def test_concurrent_hold_prevents_double_promising_last_item(app_client):
    client, services = app_client
    rsv_a = await _live_stay(services, STUDIO_11)
    rsv_b = await _live_stay(services, LOFT_31)

    # Only 1 fan available for the entire Lindenhof property.
    created = await client.post(
        "/api/v1/inventory",
        json={
            "scope_type": "property",
            "scope_id": LINDENHOF,
            "inventory_type": "extra",
            "name": "Standing fan",
            "aliases": ["fan", "standing fan"],
            "category": "reusable",
            "quantity_total": 1,
            "delivery_mode": "self_pickup",
            "location": "Storage room",
            "requires_approval": True,
        },
        headers=ADMIN_PM,
    )
    assert created.status_code == 201
    fan_id = created.json()["id"]

    # Guest A requests the last standing fan -> held (available becomes 0).
    await _send_guest(services, rsv_a, "Do you have a standing fan?", key="fan-a")
    async with services.db.tx() as tx:
        assert (await tx.get(inventory_items, fan_id))["quantity_available"] == 0

    # Guest B asks while Guest A's request is pending -> out_of_stock, NOT double-promised.
    before_b = len(await _outgoing(services, rsv_b["resource_id"]))
    sent_b = await _send_guest(services, rsv_b, "Do you have a standing fan?", key="fan-b")
    reply_b = sent_b[before_b:][-1]["text"].lower()
    assert "out of stock" in reply_b or "not available" in reply_b


async def test_stale_freshness_check_when_item_turns_out_of_order_before_approval(app_client):
    client, services = app_client
    rsv = await _live_stay(services, STUDIO_11)

    created = await client.post(
        "/api/v1/inventory",
        json={
            "scope_type": "property",
            "scope_id": LINDENHOF,
            "inventory_type": "extra",
            "name": "Portable projector",
            "aliases": ["projector"],
            "category": "reusable",
            "quantity_total": 1,
            "delivery_mode": "self_pickup",
            "location": "Office closet",
            "requires_approval": True,
        },
        headers=ADMIN_PM,
    )
    assert created.status_code == 201
    proj_id = created.json()["id"]

    sent = await _send_guest(services, rsv, "Can we get a projector?", key="proj-stale")
    async with services.db.tx() as tx:
        t = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.kind == "owner_consent",
                tickets.c.reservation_id == rsv["resource_id"],
            ).order_by(tickets.c.id.desc())
        )

    # Before the owner replies, staff marks the projector out_of_order.
    patch = await client.patch(
        f"/api/v1/inventory/{proj_id}",
        json={"status": "out_of_order"},
        headers=ADMIN_PM,
    )
    assert patch.status_code == 200

    # Owner approves -> freshness check catches stale item and releases hold!
    r = await client.post(
        f"/api/v1/property/consents/{t['id']}",
        json={"answer": "yes"},
        headers=PM_LINDENHOF,
    )
    assert r.status_code == 200
    assert r.json().get("stale") is True
    await drain(services)

    async with services.db.tx() as tx:
        alloc = await tx.first(
            tx.select(
                inventory_allocations,
                inventory_allocations.c.decision_ticket_id == t["id"],
            )
        )
    assert alloc is not None and alloc["status"] == "expired"

    after = (await _outgoing(services, rsv["resource_id"]))[len(sent) :]
    assert after
    assert (
        "not available" in after[-1]["text"].lower() or "out of order" in after[-1]["text"].lower()
    )


async def test_no_approval_extra_item_and_unknown_item_and_checkout_return(app_client):
    client, services = app_client
    rsv = await _live_stay(services, STUDIO_11)

    # 1. Extra item with requires_approval=False is fulfilled immediately with no consent ticket.
    created = await client.post(
        "/api/v1/inventory",
        json={
            "scope_type": "property",
            "scope_id": LINDENHOF,
            "inventory_type": "extra",
            "name": "Adapter plug",
            "aliases": ["adapter", "power adapter"],
            "category": "reusable",
            "quantity_total": 2,
            "delivery_mode": "self_pickup",
            "location": "Entrance key box shelf",
            "requires_approval": False,
        },
        headers=ADMIN_PM,
    )
    assert created.status_code == 201
    adapter_id = created.json()["id"]

    before = len(await _outgoing(services, rsv["resource_id"]))
    sent = await _send_guest(services, rsv, "Do you have a power adapter?", key="auto-adapter")
    assert "entrance key box shelf" in sent[before:][-1]["text"].lower()
    async with services.db.tx() as tx:
        assert (await tx.get(inventory_items, adapter_id))["quantity_available"] == 1

    # 2. Checkout returns reusable items back to stock.
    services.clock.reset(datetime.fromisoformat("2026-11-28T16:00:00+01:00"))
    async with services.db.tx() as tx:
        await enqueue(
            tx,
            services,
            internal(
                "checkout",
                services.now(),
                {"reservation_id": rsv["resource_id"]},
                "Guest checked out",
                dedupe=f"test-checkout:{rsv['resource_id']}",
            ),
        )
    await drain(services)
    async with services.db.tx() as tx:
        assert (await tx.get(inventory_items, adapter_id))["quantity_available"] == 2
        alloc = await tx.first(
            tx.select(
                inventory_allocations,
                inventory_allocations.c.item_id == adapter_id,
                inventory_allocations.c.reservation_id == rsv["resource_id"],
            )
        )
        assert alloc["status"] == "returned"

    # 3. Unknown item never guesses -> opens handover ticket & tells guest we are finding out.
    before_unk = len(await _outgoing(services, rsv["resource_id"]))
    sent_unk = await _send_guest(services, rsv, "Do you have a waffle maker?", key="unk-waffle")
    assert "finding out" in sent_unk[before_unk:][-1]["text"].lower()
    async with services.db.tx() as tx:
        handover = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "handover",
                tickets.c.reservation_id == rsv["resource_id"],
                tickets.c.goal_key.like("inventory:findout:%"),
            )
        )
    assert handover is not None


async def test_inventory_rest_api_crud_stock_adjustments_and_pm_scoping(app_client):
    client, _ = app_client

    # Admin lists Lindenhof Studio 11 inventory.
    r = await client.get(f"/api/v1/inventory?unit_id={STUDIO_11}", headers=ADMIN_GC)
    assert r.status_code == 200
    items = r.json()["items"]
    assert any(i["inventory_type"] == "in_room" for i in items)
    assert any(i["inventory_type"] == "extra" for i in items)

    # Query mode works via API too.
    q = await client.get(
        f"/api/v1/inventory?unit_id={STUDIO_11}&query=extra%20towels", headers=ADMIN_GC
    )
    assert q.status_code == 200
    assert q.json()["match_status"] == "extra_available"

    # PM Lindenhof creates an item on Lindenhof, adjusts stock, deletes it.
    c = await client.post(
        "/api/v1/inventory",
        json={
            "scope_type": "property",
            "scope_id": LINDENHOF,
            "inventory_type": "extra",
            "name": "Umbrella",
            "quantity_total": 3,
        },
        headers=PM_LINDENHOF,
    )
    assert c.status_code == 201
    uid_item = c.json()["id"]

    # PM Kanalblick cannot view or edit Lindenhof's item (404).
    assert (
        await client.get(f"/api/v1/inventory/{uid_item}", headers=PM_KANALBLICK)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/inventory/{uid_item}", json={"quantity_delta": 2}, headers=PM_KANALBLICK
        )
    ).status_code == 404

    # PM Lindenhof restocks +2 via quantity_delta.
    p = await client.patch(
        f"/api/v1/inventory/{uid_item}", json={"quantity_delta": 2}, headers=PM_LINDENHOF
    )
    assert p.status_code == 200
    assert p.json()["quantity_available"] == 5 and p.json()["quantity_total"] == 5

    # Delete item.
    d = await client.delete(f"/api/v1/inventory/{uid_item}", headers=PM_LINDENHOF)
    assert d.status_code == 200 and d.json()["deleted"] == uid_item


async def test_unanswered_owner_approval_expires_releases_hold_and_escalates(app_client):
    _, services = app_client
    rsv = await _live_stay(services, STUDIO_11)

    async with services.db.tx() as tx:
        pillow = await tx.first(
            tx.select(
                inventory_items,
                inventory_items.c.scope_type == "property",
                inventory_items.c.scope_id == LINDENHOF,
                inventory_items.c.slug == "extra_pillows",
            )
        )
        assert pillow is not None
        qty_before = int(pillow["quantity_available"])

    sent = await _send_guest(services, rsv, "Can we get an extra pillow?", key="pillow-timeout")
    async with services.db.tx() as tx:
        t = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.kind == "owner_consent",
                tickets.c.reservation_id == rsv["resource_id"],
            ).order_by(tickets.c.id.desc())
        )
        assert t is not None and t["status"] == "open"
        assert (await tx.get(inventory_items, pillow["id"]))["quantity_available"] == qty_before - 1

    # Advance simulated clock past decide_by and fire the wake timer.
    from app.scheduler.loop import tick

    services.clock.set(t["decide_by"] + timedelta(minutes=5))
    await tick(services)
    await drain(services)

    async with services.db.tx() as tx:
        t_after = await tx.get(tickets, t["id"])
        restored = await tx.get(inventory_items, pillow["id"])
        alloc = await tx.first(
            tx.select(
                inventory_allocations,
                inventory_allocations.c.decision_ticket_id == t["id"],
            )
        )
        followup = await tx.first(
            tx.select(
                tickets,
                tickets.c.goal_key == f"inventory:timeout:{t['id']}",
            )
        )
    assert t_after["status"] == "expired"
    assert int(restored["quantity_available"]) == qty_before
    assert alloc is not None and alloc["status"] == "expired"
    assert followup is not None and followup["type"] == "handover"

    after = (await _outgoing(services, rsv["resource_id"]))[len(sent) :]
    assert after
    assert "finding out" in after[-1]["text"].lower() or "follow up" in after[-1]["text"].lower()
    assert "extra extra" not in after[-1]["text"].lower()


def test_missing_item_flag_is_set_for_missing_towels_not_for_extra_ones():
    from app.routing.split import flags_of

    assert "missing_item" in flags_of("there are no towels in the flat at all")
    assert "missing_item" in flags_of("Die Handtücher fehlen")
    assert "missing_item" in flags_of("non ci sono asciugamani")
    assert "missing_item" not in flags_of("could we get 2 extra towels please?")


async def _towel_ctx(services, rsv: dict, flags: list[str]):
    from app.agent import session as sessions
    from app.cases.service import ensure_case
    from app.db.models import needs
    from app.tools.registry import ToolCtx

    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=rsv["resource_id"])
        s = await sessions.ensure(tx, "case", case["id"])
        version, playbook = await playbook_store.active(tx, "inventory_request")
        need = await tx.insert(
            needs,
            {
                "case_id": case["id"],
                "summary": "Towels",
                "situation_type": playbook.id,
                "playbook_id": playbook.id,
                "playbook_version_id": version["id"],
                "proof": playbook.proof.model_dump(exclude_none=True),
                "flags": flags,
            },
        )
        towel = await tx.first(
            tx.select(
                inventory_items,
                inventory_items.c.scope_type == "property",
                inventory_items.c.scope_id == LINDENHOF,
                inventory_items.c.slug == "extra_towels",
            )
        )
    return ToolCtx(services=services, session=s, case=case, need=need), towel


async def test_missing_towels_are_restocked_without_owner_approval(app_client):
    from app.gate import gate
    from app.tools.registry import registry

    _, services = app_client
    rsv = await _live_stay(services, STUDIO_11)

    # Without the flag, extra towels still need the owner.
    ctx, towel = await _towel_ctx(services, rsv, [])
    extra = {"item_id": towel["id"], "quantity": 1, "note": "extra"}
    plain = await gate.submit(
        ctx,
        registry.get("request_extra_inventory"),
        registry.validate("request_extra_inventory", extra),
    )
    assert plain.status == "pending_approval"
    args = registry.validate("request_extra_inventory", {"item_id": towel["id"], "quantity": 1})

    ctx, towel = await _towel_ctx(services, rsv, ["missing_item"])
    check = registry.validate("check_inventory", {"query": "towels"})
    async with services.db.tx() as tx:
        found = await registry.get("check_inventory").run(ctx, tx, check)
    assert found["match_status"] == "missing_restock"
    assert found["matched_item"]["requires_approval"] is False

    async with services.db.tx() as tx:
        consents_before = await tx.count(
            tickets, tickets.c.kind == "owner_consent", tickets.c.need_id == ctx.need["id"]
        )
    v = await gate.submit(ctx, registry.get("request_extra_inventory"), args)
    assert v.status == "done", v
    assert v.result["restock"] is True and v.result["deliver_by"]
    async with services.db.tx() as tx:
        job = await tx.get(tickets, v.result["delivery_ticket_id"])
        consents = await tx.count(
            tickets, tickets.c.kind == "owner_consent", tickets.c.need_id == ctx.need["id"]
        )
    assert consents == consents_before == 0
    assert job["title"].startswith("Restock") and "approved" not in job["brief"]["body"].lower()
