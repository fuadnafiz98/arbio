"""Exercise production confidence through intake, the board APIs, review and reuse."""

from datetime import timedelta

import pytest

from app.operating_lessons.confidence import assess
from tests.conftest import ADMIN_OPS
from tests.test_operating_lessons import (
    LESSONS,
    OPS_TEAM,
    PM_TEAM,
    SOURCE,
    _accept_and_complete,
    _correct,
    _post,
    _report,
)

pytestmark = pytest.mark.anyio
REPORT = "The bathroom door lock is broken. Can someone check it?"
STAYS = (SOURCE, "rsv-972e641d2606", "rsv-312894b86713", "rsv-158b0b64b3f9")


async def test_review_requires_independent_proven_stays_and_rechecks_evidence(app_client):
    client, services = app_client
    assert services.settings.assignment_lesson_min_stays == 3
    services.settings.assignment_lesson_demo = False
    for index, stay in enumerate(STAYS[:3], start=1):
        ticket, view = await _report(app_client, stay, REPORT)
        assert view["owner_ref"] == OPS_TEAM
        await _correct(client, ticket, "property")
        await _accept_and_complete(client, ticket)
        await _post(client, f"{LESSONS}/review")
        duplicate = await _post(client, f"{LESSONS}/review")
        assert not duplicate["items"]
        items = (await client.get(LESSONS, headers=ADMIN_OPS)).json()["items"]
        lesson = items[0]
        assert lesson["confidence"]["supporting_stays"] == index
        assert lesson["confidence"]["required_stays"] == 3
        if index < 3:
            refusal = await _post(client, f"{LESSONS}/{lesson['id']}/approve", status=409)
            assert refusal["error"]["code"] == "insufficient_evidence"

    approved = await _post(client, f"{LESSONS}/{lesson['id']}/approve")
    assert approved["status"] == "approved"
    assert approved["evidence"]["approval_confidence"]["supporting_stays"] == 3
    _, view = await _report(app_client, STAYS[3], REPORT)
    assert view["owner_ref"] == PM_TEAM and view["decision"]["lesson_id"] == approved["id"]
    assert view["decision"]["confidence"]["demo"] is False
    async with services.db.tx() as tx:
        held = await assess(
            tx, services.settings, approved, now=services.now(), exclude_stay=STAYS[0]
        )
        assert len(held.supporting_ticket_ids) == 2 and held.blocked_reason
        stale = await assess(
            tx, services.settings, approved, now=services.now() + timedelta(days=181)
        )
        assert not stale.supporting_ticket_ids and stale.blocked_reason
        services.settings.assignment_lesson_demo = True
        services.settings.sim_mode = False
        still_production = await assess(tx, services.settings, approved, now=services.now())
        assert still_production.required_stays == 3 and not still_production.demo
        previous_demo = {
            **approved,
            "evidence": {"approval_confidence": {"required_stays": 1, "demo": True}},
        }
        assert still_production.approval_problem(previous_demo)
        assert not still_production.approval_problem(approved)
