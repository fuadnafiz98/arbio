"""Unit tests for IMPLEMENTATION_PLAN.md Revisions 10, 11, and 12 (plan section 28).

Covers:
- Fact vocabulary, snapshot hashing, and two-tier fact_attr matching
- Rule schema validation (unknown facts/tools/steps, active rule conflicts, hard rule conflicts)
- Rule evaluator fixed order, unknown facts not matching, done advancement, immediate retirement,
  pinned ruleset_seq
- Lane selection (Rule / Constrained / Open, dropping a lane after 3 turns or fix failed)
- Backtesting rules against past decision snapshots
- Ranking bands (fixed in code), score weights from rank rules, danger-first inside band 1,
  ticket own band from deadline
- Two event queues (live vs background)
- Staged TurnReply merging multiple needs into one reply
- Quiet hours (22:00-07:00 local time vs band 1 override vs recent guest reply)
- Templated replies (safety, credential, holding)
- UTC formatting ending in Z and DST-safe cron scheduling (March clock change)
- Closed tool registry matching section 10 (no start_playbook/advance_step/switch_playbook)
- Seed rules validation against seed playbooks
- LLM_CACHE_MODE=replay raising CacheMissError on miss
"""

import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api.deps import jsonable
from app.events.envelope import EventIn, queue_for
from app.llm.router import CacheMissError, Router
from app.llm.types import Prompt, Turn
from app.playbooks.schema import validate_body
from app.ranking.bands import case_band, ticket_own_band
from app.ranking.score import score_case_snapshot
from app.replies.brief import Brief, Point, TurnReply
from app.replies.pipeline import quiet_hours_release_at
from app.replies.templates import render_credential, render_holding, render_safety
from app.routing.danger import danger_kind
from app.rules.backtest import backtest_snapshots
from app.rules.evaluator import advance_while_done, evaluate_step, filter_applicable, matches
from app.rules.lanes import Lane, pick_lane
from app.rules.schema import validate_rule
from app.rules.snapshot import FactSnapshot
from app.rules.vocabulary import is_known_fact, vocabulary_list
from app.scheduler.loop import cron_next
from app.settings import Settings
from app.timeutil import combine_local, format_utc, tz_name_for_city
from app.tools.names import ALL_TOOLS
from app.tools.registry import load_all

BACKEND = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- tools & seeds


def test_closed_tool_registry_matches_section_10():
    reg = load_all()
    assert reg.missing() == set()
    for forbidden in ("start_playbook", "advance_step", "switch_playbook"):
        assert forbidden not in ALL_TOOLS
    for required in (
        "propose_rule",
        "propose_playbook_change",
        "playbook_does_not_fit",
        "finish_turn",
    ):
        assert required in ALL_TOOLS


def test_seed_playbooks_and_seed_rules_are_valid():
    seed_dir = BACKEND / "app" / "playbooks" / "seed"
    playbooks = {}
    for p in sorted(seed_dir.glob("*.json")):
        if p.name == "rules.seed.json":
            continue
        pb, errs = validate_body(json.loads(p.read_text()))
        assert pb is not None, f"{p.name}: {errs}"
        playbooks[pb.id] = pb

    rules = json.loads((seed_dir / "rules.seed.json").read_text())
    assert len(rules) >= 15
    for rule in rules:
        pid = rule.get("playbook_id")
        steps = [s.step_id(i) for i, s in enumerate(playbooks[pid].steps)] if pid else None
        parsed, errs = validate_rule(rule, playbook_steps=steps)
        assert parsed is not None, f"{rule}: {errs}"


# --------------------------------------------------------------------------- rules & lanes


def test_rule_validation_rejects_unknown_fact_tool_step_and_conflicts():
    # Unknown fact
    _, errs = validate_rule(
        {
            "playbook_id": "cannot_get_in",
            "step": "backup_key",
            "kind": "do",
            "when": {"fact": "unicorn.magic", "is": True},
            "then": {"tool": "send_credential", "args": {"kind": "backup_key"}},
        },
        playbook_steps=["resend_code", "backup_key"],
    )
    assert any("unknown fact" in e for e in errs)

    # Unknown tool
    _, errs = validate_rule(
        {
            "playbook_id": "cannot_get_in",
            "step": "backup_key",
            "kind": "do",
            "when": {"fact": "guest.verified", "is": True},
            "then": {"tool": "launch_rocket", "args": {}},
        },
        playbook_steps=["resend_code", "backup_key"],
    )
    assert any("known tool" in e for e in errs)

    # Unknown step
    _, errs = validate_rule(
        {
            "playbook_id": "cannot_get_in",
            "step": "nonexistent_step",
            "kind": "do",
            "when": {"fact": "guest.verified", "is": True},
            "then": {"tool": "send_credential", "args": {"kind": "backup_key"}},
        },
        playbook_steps=["resend_code", "backup_key"],
    )
    assert any("unknown step" in e for e in errs)

    # Conflict with hard rule 3 (send_credential when unverified)
    _, errs = validate_rule(
        {
            "playbook_id": "cannot_get_in",
            "step": "backup_key",
            "kind": "do",
            "when": {"fact": "guest.verified", "is": False},
            "then": {"tool": "send_credential", "args": {"kind": "backup_key"}},
        },
        playbook_steps=["resend_code", "backup_key"],
    )
    assert any("hard rule 3" in e for e in errs)

    # Conflict with active rule (same condition, different outcome)
    active = [
        {
            "id": 7,
            "status": "active",
            "playbook_id": "cannot_get_in",
            "step": "backup_key",
            "kind": "do",
            "when": {"fact": "guest.verified", "is": True},
            "then": {"tool": "send_credential", "args": {"kind": "backup_key"}},
        }
    ]
    _, errs = validate_rule(
        {
            "playbook_id": "cannot_get_in",
            "step": "backup_key",
            "kind": "do",
            "when": {"fact": "guest.verified", "is": True},
            "then": {"tool": "open_tickets", "args": {}},
        },
        playbook_steps=["resend_code", "backup_key"],
        active_rules=active,
    )
    assert any("conflicts with active rule 7" in e for e in errs)

    # Rank rule cannot change bands
    _, errs = validate_rule(
        {
            "playbook_id": None,
            "step": None,
            "kind": "rank",
            "when": {"fact": "case.vulnerable", "is": True},
            "then": {"band": 1, "weight": 20},
        }
    )
    assert any("ranking bands are fixed" in e for e in errs)


def test_unknown_fact_does_not_match_and_gather_runs_first():
    snap = FactSnapshot(facts={"lock.reachable": "unknown", "guest.verified": True})
    assert not matches({"fact": "lock.reachable", "is": False}, snap)
    assert matches({"fact": "lock.reachable", "is": "unknown"}, snap)

    rules = [
        {
            "id": 1,
            "kind": "do",
            "priority": 90,
            "status": "active",
            "when": {"fact": "guest.verified", "is": True},
            "then": {"tool": "send_credential", "args": {"kind": "backup_key"}},
        },
        {
            "id": 2,
            "kind": "gather",
            "priority": 10,
            "status": "active",
            "when": {"fact": "lock.reachable", "is": "unknown"},
            "then": {"tool": "get_lock_state", "args": {}},
        },
    ]
    res = evaluate_step(rules, snap)
    assert res.action is not None
    assert res.action.kind == "gather"
    assert res.action.tool == "get_lock_state"


def test_fact_attr_rule_matches_db_facts_without_deploy():
    snap = FactSnapshot(
        facts={},
        db_facts={"unit.pets_allowed": {"value": False, "status": "confirmed", "subject": "unt-1"}},
    )
    assert matches({"fact_attr": "unit.pets_allowed", "status": "confirmed", "is": False}, snap)
    assert not matches({"fact_attr": "unit.pets_allowed", "status": "confirmed", "is": True}, snap)
    assert not matches({"fact_attr": "unit.pets_allowed", "status": "claimed", "is": False}, snap)


def test_ruleset_seq_pinning_and_immediate_retirement():
    rules = [
        {"id": 1, "step": "s1", "status": "active", "active_from_seq": 5},
        {"id": 2, "step": "s1", "status": "active", "active_from_seq": 10},
        {"id": 3, "step": "s1", "status": "retired", "active_from_seq": 1},
    ]
    # A need pinned at seq 7 sees rule 1, NOT rule 2 (activated later), and NOT rule 3 (retired).
    seen = filter_applicable(rules, ruleset_seq=7, step="s1")
    assert [r["id"] for r in seen] == [1]


def test_done_advancement_and_lane_selection():
    snap = FactSnapshot(
        facts={
            "lock.reachable": False,
            "guest.verified": True,
            "backup_key.code_status": "confirmed",
        }
    )
    rules = [
        {
            "id": 10,
            "step": "resend_code",
            "kind": "done",
            "priority": 80,
            "status": "active",
            "when": {"fact": "lock.reachable", "is": False},
            "then": {"next_step": "backup_key"},
        },
        {
            "id": 11,
            "step": "backup_key",
            "kind": "do",
            "priority": 80,
            "status": "active",
            "when": {"fact": "guest.verified", "is": True},
            "then": {"tool": "send_credential", "args": {"kind": "backup_key"}},
        },
    ]
    step, closed, fired = advance_while_done(
        ["resend_code", "backup_key"], "resend_code", rules, snap
    )
    assert step == "backup_key" and not closed and fired == [10]

    step_rules = [r for r in rules if r["step"] == "backup_key"]
    assert pick_lane(playbook_id="cannot_get_in", step_rules=step_rules, snap=snap) is Lane.RULE
    # Set aside rule 11 -> drops to constrained
    assert (
        pick_lane(playbook_id="cannot_get_in", step_rules=step_rules, snap=snap, set_aside={11})
        is Lane.CONSTRAINED
    )
    # Three turns in rule lane without finishing -> drops to constrained
    assert (
        pick_lane(playbook_id="cannot_get_in", step_rules=step_rules, snap=snap, step_turns=3)
        is Lane.CONSTRAINED
    )
    # Guest says fix did not work -> drops to constrained
    snap_bad = FactSnapshot(facts={**snap.facts, "guest.says_fixed": False})
    assert (
        pick_lane(playbook_id="cannot_get_in", step_rules=step_rules, snap=snap_bad)
        is Lane.CONSTRAINED
    )
    # Unknown playbook or low confidence -> open lane
    assert pick_lane(playbook_id="default_unknown", step_rules=[], snap=snap) is Lane.OPEN
    assert (
        pick_lane(playbook_id="cannot_get_in", step_rules=step_rules, snap=snap, confidence=0.3)
        is Lane.OPEN
    )


def test_backtest_snapshots_counts_matches_and_agreements():
    past = [
        {
            "tool": "send_credential",
            "need_status": "met",
            "snapshot": {"facts": {"lock.reachable": False, "guest.verified": True}},
        },
        {
            "tool": "open_tickets",
            "need_status": "open",
            "snapshot": {"facts": {"lock.reachable": False, "guest.verified": True}},
        },
        {
            "tool": "message_guest",
            "need_status": "met",
            "snapshot": {"facts": {"lock.reachable": True, "guest.verified": True}},
        },
    ]
    rule = {
        "kind": "do",
        "when": {
            "all_of": [
                {"fact": "lock.reachable", "is": False},
                {"fact": "guest.verified", "is": True},
            ]
        },
        "then": {"tool": "send_credential"},
    }
    bt = backtest_snapshots(rule, past)
    assert bt == {
        "total_decisions": 3,
        "would_fire": 2,
        "agreed": 1,
        "disagreed": 1,
        "met_after": 1,
    }


def test_snapshot_hash_is_deterministic():
    s1 = FactSnapshot(facts={"b": 2, "a": 1})
    s2 = FactSnapshot(facts={"a": 1, "b": 2})
    assert s1.snapshot_hash() == s2.snapshot_hash()
    assert is_known_fact("lock.reachable")
    assert len(vocabulary_list()) >= 20


# --------------------------------------------------------------------------- ranking


def test_ranking_bands_and_scores():
    # Daniel at 23:47 at the door with unreachable lock -> Band 1
    at_door = FactSnapshot(
        facts={
            "guest.at_door": True,
            "lock.reachable": False,
            "case.guest_waiting_minutes": 6,
            "stay.phase": "during_stay",
        }
    )
    band, reasons = case_band(at_door)
    assert band == 1 and any("lock not responding" in r for r in reasons)

    # Daniel at 10:00 arriving tonight with 9% battery -> Band 2
    before_arrival_low_batt = FactSnapshot(
        facts={
            "stay.minutes_to_arrival": 780,
            "lock.battery_pct": 9,
            "stay.phase": "before_arrival",
        }
    )
    band2, reasons2 = case_band(before_arrival_low_batt)
    assert band2 == 2 and any("9 %" in r for r in reasons2)

    # Inside band 1, danger always ranks above non-danger
    danger_snap = FactSnapshot(facts={"case.danger": True, "case.guest_waiting_minutes": 1})
    r_danger = score_case_snapshot(danger_snap, [])
    r_door = score_case_snapshot(at_door, [])
    assert r_danger.band == r_door.band == 1
    assert r_danger.score > r_door.score

    # Ticket with no linked case gets its band from its deadline
    now = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)
    assert ticket_own_band({"due_at": now + timedelta(minutes=90)}, now)[0] == 1
    assert ticket_own_band({"due_at": now + timedelta(hours=12)}, now)[0] == 2
    assert ticket_own_band({"due_at": now + timedelta(hours=48)}, now)[0] == 3


# --------------------------------------------------------------------------- queues, replies, time


def test_event_queue_routing_live_vs_background():
    assert queue_for(EventIn(kind="guest_message", text="Help")) == "live"
    assert queue_for(EventIn(kind="timer", text="wake")) == "live"
    assert queue_for(EventIn(kind="finding", text="low battery")) == "background"
    assert queue_for(EventIn(kind="timer", source="scheduler", text="sweep")) == "background"


def test_turn_reply_merges_multiple_needs_into_one_brief():
    tr = TurnReply(reservation_id="rsv-1", language="en")
    tr.add_brief(Brief(need_ids=[1], points=[Point(key="ack", text_en="Thanks", need_id=1)]))
    tr.add_brief(
        Brief(
            need_ids=[2],
            points=[Point(key="fact_answer", params={"label": "Wifi", "value": "ok"}, need_id=2)],
        )
    )
    tr.add_say_rule(
        {"must_say": "We are checking the estimate.", "must_not_say": "confirmed Monday"}, need_id=3
    )
    merged = tr.build()
    assert merged is not None
    assert merged.need_ids == [1, 2, 3]
    assert len(merged.points) == 3
    assert "confirmed Monday" in merged.must_not_say


def test_quiet_hours_holds_band_3_until_0700_local_but_sends_band_1_immediately():
    services = SimpleNamespace(settings=Settings())
    # 02:00 Berlin local (01:00 UTC in November)
    night_utc = datetime(2026, 11, 29, 1, 0, tzinfo=UTC)
    held = quiet_hours_release_at(
        services, night_utc, "Europe/Berlin", band=3, last_guest_message_at=None, unsolicited=True
    )
    assert held == combine_local(date(2026, 11, 29), time(7, 0), "Europe/Berlin")
    # Band 1 goes out at once
    assert (
        quiet_hours_release_at(
            services,
            night_utc,
            "Europe/Berlin",
            band=1,
            last_guest_message_at=None,
            unsolicited=True,
        )
        is None
    )
    # Guest wrote 10 minutes ago -> goes out at once
    assert (
        quiet_hours_release_at(
            services,
            night_utc,
            "Europe/Berlin",
            band=3,
            last_guest_message_at=night_utc - timedelta(minutes=10),
            unsolicited=True,
        )
        is None
    )


def test_templates_and_utc_z_and_dst_cron():
    assert "112" in render_safety("de")
    for kind in ("generic", "gas", "fire", "water_electric", "person"):
        for lang in ("en", "de"):
            assert "112" in render_safety(lang, kind=kind)
    assert "windows" in render_safety("en", kind="gas")
    assert "Fenster" in render_safety("de", kind="gas")
    assert render_safety("en", kind="unknown") == render_safety("en")
    assert render_safety("fr", kind="gas") == render_safety("fr")
    assert danger_kind("There is smoke and a smell of gas!") == "gas"
    assert danger_kind("I smell gas in the hallway") == "gas"
    assert danger_kind("Es brennt in der Küche") == "fire"
    assert danger_kind("The smoke detector is beeping, there is fire") == "fire"
    assert danger_kind("Water is dripping from the ceiling near the light!") == "water_electric"
    assert danger_kind("My daughter locked herself in the bathroom") == "person"
    assert danger_kind("Someone is threatening us") == "generic"
    assert "{{cred:unt-1:backup_key}}" in render_credential(
        "en", kind="backup_key", handle="{{cred:unt-1:backup_key}}", location="Box 11"
    )
    # 11:00 UTC in winter is 12:00 Europe/Berlin
    assert "12:00" in render_holding("de", next_update_at=datetime(2026, 11, 28, 11, 0, tzinfo=UTC))

    # API jsonable outputs Z suffix for UTC
    ts = jsonable({"at": datetime(2026, 11, 28, 22, 47, tzinfo=UTC)})["at"]
    assert ts == "2026-11-28T22:47:00Z"
    assert format_utc(datetime(2026, 11, 28, 23, 0, tzinfo=UTC)) == "2026-11-28T23:00:00Z"
    assert tz_name_for_city("Vienna") == "Europe/Vienna"

    # Daily 12:00 task across the March DST clock change (2026-03-29 in Europe/Berlin)
    before_dst = datetime(2026, 3, 28, 12, 0, tzinfo=UTC)  # 13:00 CET
    nxt = cron_next("0 12 * * *", before_dst, tz_name="Europe/Berlin")
    # On 2026-03-29 (CEST, UTC+2), 12:00 local is 10:00 UTC!
    assert nxt == datetime(2026, 3, 29, 10, 0, tzinfo=UTC)


@pytest.mark.anyio
async def test_llm_cache_replay_mode_fails_on_miss():
    settings = Settings(
        llm_enabled=True,
        gemini_api_key="test-key",
        llm_cache_mode="replay",
        llm_tier1_model="gemini-4-hydrogen",
    )
    tx = MagicMock()
    tx.get = AsyncMock(return_value=None)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=tx)
    cm.__aexit__ = AsyncMock(return_value=None)
    db = MagicMock()
    db.tx.return_value = cm
    services = SimpleNamespace(
        settings=settings, db=db, analytics=None, now=lambda: datetime.now(UTC)
    )
    router = Router(services)
    with pytest.raises(CacheMissError):
        await router.ask(1, Prompt(system="sys", turns=[Turn(role="user", text="hi")]))


def test_fixes_redaction_webhooks_turn_reply_feedback_clickhouse_templates():
    from app.feedback.intake import REASONS
    from app.ingest.redact import Redactor, Scope
    from app.integrations.clickhouse import _value as ch_value
    from app.replies.templates import maybe_template

    # 1. Empty-refs inbound credential redaction still scrubs via fallback_id.
    red = Redactor()
    cleaned, found = red.scrub(
        "New building door code from 2026-12-01: 8492#",
        Scope(fallback_id="evt-123456789abc"),
    )
    assert cleaned is not None and "8492" not in cleaned
    assert "{{cred:evt-123456789abc:building_code}}" in cleaned
    assert len(found) == 1 and found[0].scope_type == "event"

    # 2. Section 25.5 dot-separated webhook kinds map cleanly on EventIn.
    assert EventIn(kind="message.inbound", sender_type="guest", text="Hi").kind == "guest_message"
    assert EventIn(kind="message.sent_by_person", text="Hi").kind == "staff_message"
    assert EventIn(kind="notification.delivered").kind == "notification_status"
    assert EventIn(kind="verification.completed").kind == "verification_result"
    assert EventIn(kind="policy.changed").kind == "policy_changed"

    # 3. TurnReply preserves unsolicited update / follow_up kind for quiet hours.
    tr = TurnReply(reservation_id="rsv-1", language="en")
    tr.add_brief(Brief(kind="update", points=[Point(key="ack", text_en="Update")]))
    built = tr.build()
    assert built is not None and built.kind == "update"

    # 4. Feedback intake accepts wrong_rule and wrong_rank.
    assert "wrong_rule" in REASONS and "wrong_rank" in REASONS

    # 5. ClickHouse _value maps None on string columns to "" and ints to 0.
    assert ch_value(None, "tool") == ""
    assert ch_value(None, "case_id") == 0

    # 6. Credential template refuses unconfirmed/conflicting credential points.
    unconfirmed = Point(
        key="credential",
        params={"kind": "backup_key", "handle": "{{cred:unt-1:backup_key}}"},
        fact_status="conflicting",
    )
    assert maybe_template("answer", [unconfirmed], language="en", next_update_at=None) is None
