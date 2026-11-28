from __future__ import annotations

import json
import pytest

from packages.adapters.seed import detect_reused_keybox_hashes
from packages.domain.models import CalendarHold


@pytest.mark.asyncio
async def test_seed_counts_and_bootstrap_shape(repo):
    payload = await repo.get_bootstrap_payload()
    assert len(payload.units) == 10
    assert len(payload.reservations) == 95
    assert len(payload.conversations) == 39
    assert len(payload.jobs) == 99
    assert len(payload.smart_locks) == 11
    assert len(payload.access_codes) == 70
    assert len(payload.people) == 33
    assert len(payload.emails) == 5
    assert len(payload.situations) == 14
    assert len(payload.cases) >= 5

    # Knowledge T07: kne-8cce5f74aeba is ai_eligible=False
    all_k = await repo.list_knowledge(ai_eligible_only=False)
    ai_k = await repo.list_knowledge(ai_eligible_only=True)
    assert len(all_k) == 18
    assert len(ai_k) == 17
    assert all(k.resource_id != "kne-8cce5f74aeba" for k in ai_k)

    # Kanalblick Loft washing machine is out_of_order (T11 precondition)
    kb_loft = await repo.get_unit("unt-01c572fed84c")
    assert kb_loft is not None
    washer = [a for a in kb_loft.amenities if "wash" in a.name.lower()]
    assert washer and washer[0].status == "out_of_order"


@pytest.mark.asyncio
async def test_hard_rule_3_vault_isolation_and_t08_hash_reuse(repo):
    # All bootstrap access codes must be masked as vault handles
    payload = await repo.get_bootstrap_payload()
    assert all(ac.code.startswith("vault:") for ac in payload.access_codes)

    raw_secrets = await repo.get_all_secret_values()
    for known in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#"):
        assert known in raw_secrets

    # Zero raw digits in baton_facts or baton_ocel_events
    facts = await repo.list_all_facts(limit=500)
    ocel = await repo.query_ocel(limit=500)
    facts_blob = json.dumps([f.model_dump(by_alias=True) for f in facts])
    ocel_blob = json.dumps(ocel)
    for secret in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#"):
        assert secret not in facts_blob, f"Raw secret {secret} leaked into baton_facts"
        assert secret not in ocel_blob, f"Raw secret {secret} leaked into baton_ocel_events"

    # T08: Reused keybox codes detected via SHA-256 hash without leaking digits
    reused = await detect_reused_keybox_hashes(repo)
    reused_blob = json.dumps(reused)
    assert "3307" not in reused_blob
    assert "8852" not in reused_blob
    flagged_resources = {r.get("resourceId") or r.get("unitResourceId") for r in reused}
    assert "unt-01c572fed84c" in flagged_resources
    assert "unt-467bd4d4d64f" in flagged_resources


@pytest.mark.asyncio
async def test_disputed_vodafone_fact_and_calendar_hold_conflict(repo):
    # T12: kne-4ce8284acf81 Vodafone Station is disputed in seeded facts
    all_facts = await repo.get_facts_for_subject("unt-467bd4d4d64f", include_disputed=True)
    current_facts = await repo.get_facts_for_subject("unt-467bd4d4d64f", include_disputed=False)
    assert any(f.status == "disputed" and "vodafone" in f.value.lower() for f in all_facts)
    assert not any(f.status == "disputed" for f in current_facts)

    # Calendar hold overlap check
    h1 = await repo.add_calendar_hold(
        CalendarHold(
            id="hold-test-1",
            unit_resource_id="unt-a80ad179fd0b",
            case_id="CAS-01",
            start_date="2026-12-10",
            end_date="2026-12-14",
            status="active",
        )
    )
    assert h1.status == "active"

    # Overlapping hold on same unit should mark conflict or raise
    try:
        h2 = await repo.add_calendar_hold(
            CalendarHold(
                id="hold-test-2",
                unit_resource_id="unt-a80ad179fd0b",
                case_id="CAS-02",
                start_date="2026-12-12",
                end_date="2026-12-16",
                status="active",
            )
        )
        assert h2.status == "conflict"
    except ValueError:
        pass
