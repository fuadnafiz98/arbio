"""Feedback intake and effects (plan sections 23 and 24.12)."""

import asyncio
from datetime import timedelta

import pytest

from app.db.models import (
    cases,
    conversations,
    decisions,
    events,
    feedback,
    messages,
    needs,
    ontology_predicates,
    playbook_rules,
    playbook_versions,
    precedents,
    units,
)
from app.llm.types import ModelOutput
from app.rules import store as rule_store
from app.rules.snapshot import build_snapshot
from tests.conftest import ADMIN_GC, actor

pytestmark = pytest.mark.anyio
DANIEL = "rsv-198d6c3f0eda"
STUDIO_11 = "unt-04d1cfc2733a"


async def _decision(
    services,
    *,
    version_id: int | None,
    tool: str = "move_job",
    level: str = "notify",
    situation_type: str = "late_checkout_early_checkin",
) -> int:
    async with services.db.tx() as tx:
        case = await tx.insert(
            cases, {"reservation_id": DANIEL, "sender_ref": DANIEL, "unit_id": STUDIO_11}
        )
        need = await tx.insert(
            needs,
            {
                "case_id": case["id"],
                "summary": "Late check-out",
                "situation_type": situation_type,
                "playbook_version_id": version_id,
            },
        )
        row = await tx.insert(
            decisions,
            {
                "case_id": case["id"],
                "need_id": need["id"],
                "tool": tool,
                "decided": "ran",
                "level": level,
                "situation_type": situation_type,
                "at": services.now(),
            },
        )
    return row["id"]


async def _version(services) -> dict:
    async with services.db.tx() as tx:
        row = await tx.first(
            tx.select(playbook_versions, playbook_versions.c.status == "active").order_by(
                playbook_versions.c.id
            )
        )
    return dict(row)


def kinds(effects: list[dict]) -> list[str]:
    return [e["kind"] for e in effects]


async def test_feedback_effects_case_playbook_permission_and_tier(app_client):
    client, services = app_client
    version = await _version(services)
    ids = [await _decision(services, version_id=version["id"]) for _ in range(3)]

    r = await client.post(
        "/api/v1/feedback",
        json={"decision_id": ids[0], "reason": "wrong_timing", "note": "Moved the clean too early"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 201, r.text
    first = r.json()
    assert kinds(first["effects"]) == [
        "case_event",
        "precedent",
        "playbook_correction",
        "permission_proposal",
    ]
    perm = first["effects"][-1]
    assert perm["action"] == "tool:move_job" and perm["change"] == "demote"
    assert perm["to_level"] == "ask" and perm["status"] == "proposed"
    adjustments = services.permission.adjustments
    assert adjustments[-1]["action"] == "tool:move_job"
    assert adjustments[-1]["situation_type"] == "late_checkout_early_checkin"
    async with services.db.tx() as tx:
        ev = await tx.get(events, first["effects"][0]["event_id"])
        prec = await tx.get(precedents, first["effects"][1]["precedent_id"])
    assert ev["kind"] == "feedback"
    assert ev["refs"]["decision_id"] == ids[0] and ev["refs"]["reason"] == "wrong_timing"
    assert ev["refs"]["source"] == "admin"
    assert prec["outcome"] == "corrected" and prec["decided_by_team"] == "guest_comm_de_at"

    r = await client.post(
        "/api/v1/feedback",
        json={"decision_id": ids[1], "reason": "wrong_timing", "note": "Wait for the guest"},
        headers=ADMIN_GC,
    )
    second = r.json()
    draft = next(e for e in second["effects"] if e["kind"] == "playbook_draft")
    async with services.db.tx() as tx:
        new = await tx.get(playbook_versions, draft["version_id"])
        old = await tx.get(playbook_versions, version["id"])
    assert new["status"] == "draft" and new["based_on"] == version["id"]
    assert sorted(new["evidence"]) == sorted(ids[:2])
    assert old["corrections"] == 2 and old["status"] == "active"
    assert "tier_up" not in kinds(second["effects"])

    r = await client.post(
        "/api/v1/feedback",
        json={"decision_id": ids[2], "reason": "wrong_step", "note": "Ask first"},
        headers=ADMIN_GC,
    )
    third = r.json()
    assert "playbook_draft_exists" in kinds(third["effects"])
    tier = next(e for e in third["effects"] if e["kind"] == "tier_up")
    assert tier["situation_type"] == "late_checkout_early_checkin"
    # The tier step is recorded once.
    extra = await _decision(services, version_id=version["id"])
    r = await client.post(
        "/api/v1/feedback", json={"decision_id": extra, "reason": "other"}, headers=ADMIN_GC
    )
    assert "tier_up" not in kinds(r.json()["effects"])
    # Policy is never changed by feedback: the stub's policy answer is the same.
    answer = await services.permission.check(
        {"type": "user", "sub": "x", "role": "admin", "team": None}, "tool:move_job", {}, {}
    )
    assert answer.decision == "notify"


async def test_wrong_message_drafts_after_one_and_no_demotion_for_allow(app_client):
    client, services = app_client
    version = await _version(services)
    did = await _decision(services, version_id=version["id"], tool="message_guest", level="allow")
    r = await client.post(
        "/api/v1/feedback",
        json={"decision_id": did, "reason": "wrong_message", "note": "the washing machine works"},
        headers=ADMIN_GC,
    )
    effects = r.json()["effects"]
    assert "playbook_draft" in kinds(effects)
    assert "permission_proposal" not in kinds(effects)
    draft = next(e for e in effects if e["kind"] == "playbook_draft")
    async with services.db.tx() as tx:
        new = await tx.get(playbook_versions, draft["version_id"])
    assert "the washing machine works" in new["body"]["never"]


async def test_feedback_validation_and_listing(app_client):
    client, services = app_client
    did = await _decision(services, version_id=None)
    r = await client.post(
        "/api/v1/feedback", json={"decision_id": did, "reason": "rude"}, headers=ADMIN_GC
    )
    assert r.status_code == 422
    r = await client.post(
        "/api/v1/feedback", json={"decision_id": 999999, "reason": "other"}, headers=ADMIN_GC
    )
    assert r.status_code == 404
    r = await client.post(
        "/api/v1/feedback",
        json={"decision_id": did, "reason": "wrong_team"},
        headers=actor("guest", "g", reservation_ids=[DANIEL]),
    )
    assert r.status_code == 403
    r = await client.post(
        "/api/v1/feedback",
        json={"decision_id": did, "reason": "wrong_team", "note": "Field Ops, not GC"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 201
    effects = r.json()["effects"]
    assert kinds(effects) == ["case_event", "precedent", "rule_draft"]
    draft = effects[-1]
    assert draft["playbook_id"] == "late_checkout_early_checkin"
    listed = await client.get("/api/v1/feedback", params={"decision_id": did}, headers=ADMIN_GC)
    items = listed.json()["items"]
    assert [i["reason"] for i in items] == ["wrong_team"]
    assert items[0]["from_type"] == "admin" and items[0]["from_sub"]
    assert items[0]["effects"] == effects
    async with services.db.tx() as tx:
        assert await tx.count(feedback, feedback.c.decision_id == did) == 1
        rule = await tx.get(playbook_rules, draft["rule_id"])
    assert rule["status"] == "draft" and rule["evidence"] == [did]


async def test_wrong_rule_feedback_drafts_one_scoped_certification_gated_pair(
    app_client, monkeypatch
):
    client, services = app_client
    playbook_id = "cannot_get_in"
    now = services.now()
    async with services.db.tx() as tx:
        unit = await tx.get(units, STUDIO_11)
        other_unit = await tx.first(tx.select(units, units.c.property_id != unit["property_id"]))
        conversation = await tx.first(
            tx.select(conversations, conversations.c.reservation_id == DANIEL)
        )
        case = await tx.insert(cases, {"reservation_id": DANIEL, "unit_id": STUDIO_11})
        same_property_case = await tx.insert(cases, {"unit_id": STUDIO_11})
        other_property_case = await tx.insert(cases, {"unit_id": other_unit["resource_id"]})
        need = await tx.insert(
            needs,
            {
                "case_id": case["id"],
                "summary": "Lock access issue",
                "playbook_id": playbook_id,
                "situation_type": playbook_id,
            },
        )
        fired = await tx.first(
            tx.select(
                playbook_rules,
                playbook_rules.c.playbook_id == playbook_id,
                playbook_rules.c.kind == "gather",
            )
        )
        await tx.set(needs, need["id"], step_id=fired["step"])
        base = {
            "case_id": case["id"],
            "need_id": need["id"],
            "situation_type": playbook_id,
            "tool": "get_lock_state",
            "decided": "ran",
            "rule_ids": [fired["id"]],
            "at": now,
        }
        snapshot = {
            "facts": {"stay.ended": True, "lock.reachable": False},
            "meta": {"unit_id": STUDIO_11, "property_id": unit["property_id"]},
        }
        corrected = await tx.insert(decisions, {**base, "snapshot": snapshot})
        await tx.insert(
            decisions,
            {
                **base,
                "case_id": same_property_case["id"],
                "need_id": None,
                "snapshot": snapshot,
                "tool": "get_facts",
            },
        )
        await tx.insert(
            decisions,
            {
                **base,
                "case_id": other_property_case["id"],
                "need_id": None,
                "snapshot": {
                    **snapshot,
                    "meta": {
                        "unit_id": other_unit["resource_id"],
                        "property_id": other_unit["property_id"],
                    },
                },
            },
        )
        message = {
            "conversation_id": conversation["id"],
            "direction": "incoming",
            "sender_type": "guest",
            "source": "test",
        }
        await tx.insert(
            messages,
            {
                **message,
                "case_id": case["id"],
                "at": now,
                "text": "Source guest reported the issue after checkout. Door code 9753186.",
            },
        )
        await tx.insert(
            messages,
            {
                **message,
                "case_id": case["id"],
                "at": now + timedelta(minutes=1),
                "text": "Future message marker.",
            },
        )
        await tx.insert(
            messages,
            {
                **message,
                "case_id": other_property_case["id"],
                "at": now,
                "text": "Unrelated case marker.",
            },
        )

    prompts = []

    async def scripted(tier, prompt, **options):
        assert tier == 3 and options["purpose"] == "ontology_feedback"
        assert options["case_id"] == case["id"] and options["capture_content"] is False
        prompts.append(prompt.turns[0].text)
        return ModelOutput(None, [], "scripted", tier, data=options["schema"](fact="stay.ended"))

    monkeypatch.setattr(services.llm, "ask", scripted)
    body = {
        "decision_id": corrected["id"],
        "reason": "wrong_rule",
        "note": "The stay ended. Do not retry the lock. Password: sample-staff-only",
    }
    responses = await asyncio.gather(
        client.post("/api/v1/feedback", headers=ADMIN_GC, json=body),
        client.post("/api/v1/feedback", headers=ADMIN_GC, json=body),
    )
    assert all(response.status_code == 201 for response in responses)
    receipt, replay = (response.json() for response in responses)
    assert receipt == replay
    assert len(prompts) == 1 and "Source guest reported" in prompts[0]
    assert "[access detail removed]" in prompts[0]
    for excluded in (
        "9753186",
        "sample-staff-only",
        "Future message marker",
        "Unrelated case marker",
    ):
        assert excluded not in prompts[0]
    assert "sample-staff-only" not in receipt["note"]

    [draft] = [effect for effect in receipt["effects"] if effect["kind"] == "rule_draft"]
    predicate_id = draft["ontology_predicate_id"]
    rule_id = draft["rule_id"]
    async with services.db.tx() as tx:
        predicate = await tx.get(ontology_predicates, predicate_id)
        rule = await tx.get(playbook_rules, rule_id)
        slug = predicate["slug"]
        assert predicate["status"] == rule["status"] == "draft"
        assert rule["ontology_predicate_id"] == predicate_id
        assert rule["evidence"] == [corrected["id"]]
        assert rule["backtest"]["agreed"] == rule["backtest"]["disagreed"] == 1
        assert rule["backtest"]["would_fire"] == rule["backtest"]["total_decisions"] == 2
        assert (
            await tx.count(playbook_rules, playbook_rules.c.ontology_predicate_id == predicate_id)
            == 1
        )
        assert await tx.count(feedback, feedback.c.decision_id == corrected["id"]) == 1
        with pytest.raises(rule_store.RuleError, match="is certified"):
            await rule_store.set_status(
                tx, services, rule_id, "shadow", by="test", endorsed_by_admin=True
            )

    certified = await client.post(
        f"/api/v1/ontology/predicate/{predicate_id}/certify", headers=ADMIN_GC, json={}
    )
    assert certified.status_code == 200, certified.text
    assert certified.json()["unblocked_rule_ids"] == [rule_id]
    async with services.db.tx() as tx:
        same = await build_snapshot(tx, services, case=case, need=need)
        other = await build_snapshot(tx, services, case=other_property_case)
        assert type(same.get(slug)) is bool and same.get(slug) == same.get("stay.ended")
        assert slug not in other.facts
        assert (await tx.get(playbook_rules, rule_id))["status"] == "draft"
        promoted = await rule_store.set_status(
            tx, services, rule_id, "shadow", by="test", endorsed_by_admin=True
        )
        assert promoted["status"] == "shadow"


async def test_inbox_reply_feedback_returns_and_reopens_the_actual_draft(app_client):
    from app.events.worker import drain

    client, services = app_client
    reservation_id = "rsv-03585cf0370c"
    guest = actor("guest", "test-guest", reservation_ids=[reservation_id])
    sent = await client.post(
        "/api/v1/guest/messages",
        headers=guest,
        json={"text": "The dishwasher stops mid-cycle and leaves the dishes dirty."},
    )
    assert sent.status_code == 202
    await drain(services)
    bootstrap = (await client.get("/api/v1/bootstrap", headers=ADMIN_GC)).json()
    conversation = next(
        item
        for item in bootstrap["conversations"]
        if item["reservationResourceId"] == reservation_id
    )
    reply_message = next(
        item for item in reversed(conversation["messages"]) if item.get("replyFeedbackId")
    )
    inbound = next(item for item in reversed(conversation["messages"]) if item["isIncoming"])
    assert inbound.get("replyFeedbackId") is None
    path = f"/api/v1/messages/{reply_message['replyFeedbackId']}/reply-feedback"
    denied = await client.post(path, headers=guest, json={"note": "Do not send this"})
    assert denied.status_code == 403
    source = await client.get(path, headers=ADMIN_GC)
    assert source.status_code == 200 and source.json()["saved"] is None
    topic_id = source.json()["topics"][0]["id"]
    invalid = await client.post(
        path, headers=ADMIN_GC, json={"need_id": 9999999, "note": "Wrong issue"}
    )
    assert invalid.status_code == 422

    body = {"need_id": topic_id, "note": "The cleaner is confirmed for noon."}
    first, repeat = await asyncio.gather(
        client.post(path, headers=ADMIN_GC, json=body),
        client.post(path, headers=ADMIN_GC, json=body),
    )
    assert first.status_code == repeat.status_code == 201
    result = first.json()
    assert result == repeat.json()
    guidance = result["guidance"]
    assert guidance["status"] == "draft" and guidance["created_by_feedback"]
    restriction = next(change for change in guidance["changes"] if change["path"] == "never")
    assert body["note"] in restriction["new"] and body["note"] not in restriction["old"]
    assert (await client.get(path, headers=ADMIN_GC)).json()["saved"] == result

    async with services.db.tx() as tx:
        saved = await tx.get(feedback, result["id"])
        logged = await tx.get(decisions, saved["decision_id"])
        assert logged["result"]["message_id"] == int(reply_message["replyFeedbackId"])
        assert logged["need_id"] == topic_id
        assert not any(effect["kind"] == "case_event" for effect in saved["effects"])
