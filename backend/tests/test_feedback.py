"""Feedback intake and effects (plan sections 23 and 24.12)."""

import pytest

from app.db.models import (
    cases,
    decisions,
    events,
    feedback,
    needs,
    playbook_rules,
    playbook_versions,
    precedents,
)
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
