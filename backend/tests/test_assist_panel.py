"""The assist panel and its questions (plan section 20)."""

from datetime import datetime

import pytest

from app.assist import tips
from app.assist.panel import answer_question, assist_turn, current_items
from app.cases.service import ensure_case
from app.db.models import assist_items, cases
from app.faults.service import add_impact, open_fault, record_claim
from app.ingest.credentials import known_values

pytestmark = pytest.mark.anyio

SARAH = "rsv-03585cf0370c"
CARLOS = "rsv-7d4f21c4d58c"
EMMA = "rsv-a461f8854adb"


async def _case(services, rsv: str, *, person: bool = True) -> int:
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=rsv)
        if person:
            await tx.set(cases, case["id"], mode="person", behind_person="u1",
                         behind_person_name="Lena Hartmann")  # fmt: skip
    return int(case["id"])


async def _panel(services, case_id: int) -> dict:
    async with services.db.tx() as tx:
        return await current_items(tx, case_id)


async def test_a_new_turn_supersedes_the_previous_items(app_client):
    _, services = app_client
    case_id = await _case(services, SARAH)
    first = await assist_turn(services, case_id, [])
    second = await assist_turn(services, case_id, [])
    # Nothing changed in between, so the suggested reply is the same draft; the rest is new.
    async with services.db.tx() as tx:
        kept = await tx.all(
            tx.select(assist_items, assist_items.c.id.in_(set(first) & set(second)))
        )
    assert [r["kind"] for r in kept] == ["suggested_reply"]
    async with services.db.tx() as tx:
        live = await tx.all(
            tx.select(
                assist_items,
                assist_items.c.case_id == case_id,
                assist_items.c.dismissed_at.is_(None),
            )
        )
        superseded = await tx.count(
            assist_items,
            assist_items.c.case_id == case_id,
            assist_items.c.dismiss_reason == "superseded",
        )
    assert {r["id"] for r in live} == set(second)
    assert superseded == len(first) - 1
    assert [r["kind"] for r in live].count("next_action") == 1
    assert [r["kind"] for r in live].count("suggested_reply") == 1
    assert any(i.type == "assist.updated" for i in services.bus.recent("assist."))


async def test_claimed_estimate_is_hedged_and_warned_about(app_client):
    _, services = app_client
    case_id = await _case(services, SARAH)
    async with services.db.tx() as tx:
        fault, _ = await open_fault(
            tx,
            services,
            kind="planned_work",
            scope="building",
            scope_id="bld-c4dd6b9eba2c",
            symptom="No heating and no hot water in the front building",
            owner_party="HV Brandl",
            eta_at=datetime.fromisoformat("2026-11-28T16:00:00+01:00"),
            eta_status="confirmed",
            source_ref="eml:9acba215-6b9d-4140-afae-b387688639c7",
        )
        await add_impact(tx, fault["id"], SARAH, case_id, state="confirmed")
        await record_claim(
            tx,
            services,
            fault["id"],
            claimed_eta=datetime.fromisoformat("2026-11-30T00:00:00+01:00"),
            source_ref="msg:test",
        )
    await assist_turn(
        services,
        case_id,
        [{"id": None, "kind": "guest_message", "text": "The notice says Monday. Is that true?"}],
    )
    panel = await _panel(services, case_id)
    text = panel["suggested_reply"]["text"]
    assert all(c["passed"] for c in panel["suggested_reply"]["checks"])
    assert "You mentioned the notice now says Monday 30 November" in text
    assert "we cannot say it is certain" in text
    warnings = [w["text"] for w in panel["warnings"]]
    assert any(w.startswith("Do not confirm Monday 30 November") for w in warnings)
    # The email is now the fault's source: it is cited, not shown as unseen.
    assert not any(i["kind"] == "email" for i in panel["linked_items"])


async def test_suggestion_tells_the_truth_about_the_washing_machine(app_client):
    _, services = app_client
    case_id = await _case(services, CARLOS)
    async with services.db.tx() as tx:
        await tx.set(cases, case_id, language="en")  # his messages are in English
    await assist_turn(services, case_id, [])
    panel = await _panel(services, case_id)
    text = panel["suggested_reply"]["text"]
    assert "washing machine is out of order" in text
    assert all(c["passed"] for c in panel["suggested_reply"]["checks"])
    assert any("washing machine works" in w["text"] for w in panel["warnings"])
    # The door code change email for the building is linked, never the code itself.
    async with services.db.tx() as tx:
        values = await known_values(tx, services.vault)
    flat = str(panel)
    assert not any(v in flat for v in values if len(v) >= 4)


async def test_german_guest_gets_a_german_suggestion_with_translation(app_client):
    _, services = app_client
    case_id = await _case(services, EMMA)
    await assist_turn(services, case_id, [])
    s = (await _panel(services, case_id))["suggested_reply"]
    assert s["text"].startswith("Hallo Emma,")
    assert s["translation_en"].startswith("Hi Emma,")
    assert {c["name"]: c for c in s["checks"]}["language"]["passed"]


async def test_lookups_answer_the_latest_guest_question(app_client):
    _, services = app_client
    case_id = await _case(services, SARAH)
    await assist_turn(
        services,
        case_id,
        [{"id": None, "kind": "guest_message", "text": "Where can we store our luggage?"}],
    )
    lookups = (await _panel(services, case_id))["lookups"]
    assert lookups and "luggage" in lookups[0]["text"].lower()
    assert lookups[0]["source_refs"][0]["ref"]


async def test_answer_question_is_read_only_and_never_reveals_a_code(app_client):
    _, services = app_client
    case_id = await _case(services, SARAH)
    answer = await answer_question(services, case_id, "What is the wifi password?")
    async with services.db.tx() as tx:
        values = await known_values(tx, services.vault)
    assert not any(v in answer["answer"] for v in values)
    assert "on file" in answer["answer"]
    late = await answer_question(services, case_id, "Can she check out late on Sunday?")
    assert late["answer"].startswith("Late check-out")
    assert late["sources"][0]["type"] == "reservation"
    nothing = await answer_question(services, case_id, "zzz qqq")
    assert nothing["sources"] == []


async def test_next_action_owner_and_card(app_client):
    _, services = app_client
    case_id = await _case(services, SARAH)
    async with services.db.tx() as tx:
        case = await tx.get(cases, case_id)
        ctx = await tips.load_context(tx, services, case)
    action = tips.next_action(ctx)
    assert action["owner"] == "Lena Hartmann" and action["owner_type"] == "person"
    assert action["what"].startswith("You owe Sarah an update by")
    card = tips.card(ctx)
    assert card["owed"]["to"] == "Sarah"
    assert card["do_not_say"]
