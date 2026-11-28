import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.clock import RealClock, SimulatedClock
from app.replay.situations import read_timeline

PACK = Path(__file__).resolve().parents[2] / "arbio-bbh-2026" / "data"


def test_order_and_conditional_events_in_supplied_pack():
    timeline = read_timeline(PACK)
    assert len(timeline.events) == 73
    assert sum(e.conditional for e in timeline.events) == 21
    assert len({e.dedupe_key for e in timeline.events}) == 73
    assert [e.at for e in timeline.events] == sorted(e.at for e in timeline.events)
    assert str(timeline.snapshot.timezone) == "Europe/Berlin"
    assert timeline.snapshot.snapshot_at.isoformat() == "2026-11-28T10:00:00+01:00"

    cold_shower = [e for e in timeline.events if e.situation_id == "S04"]
    assert [(e.at.strftime("%H:%M"), e.kind, e.conditional) for e in cold_shower] == [
        ("10:40", "guest_message", False),
        ("11:00", "technician_note", True),
        ("16:10", "guest_message", False),
        ("16:30", "phone_call", True),
        ("23:40", "arrival", False),
    ]
    assert cold_shower[2].refs["reservationResourceId"] == "rsv-03585cf0370c"


def test_adjacent_replay_windows_include_every_event_once():
    timeline = read_timeline(PACK)
    start = timeline.snapshot.snapshot_at
    boundary = datetime.fromisoformat("2026-11-28T09:20:00+00:00")
    end = timeline.events[-1].at
    first = timeline.between(start, boundary)
    assert len([e for e in first if e.at == boundary]) == 2
    assert first + timeline.between(boundary, end) == timeline.events
    assert timeline.between(boundary, boundary) == ()
    with pytest.raises(ValueError, match="before"):
        timeline.between(boundary, start)


def test_clock_rejects_naive_and_backwards_moves_without_changing_time():
    start = read_timeline(PACK).snapshot.snapshot_at
    clock = SimulatedClock(start)
    clock.advance(start + timedelta(minutes=30))
    expected = clock.now()
    with pytest.raises(ValueError, match="backwards"):
        clock.advance(start)
    with pytest.raises(ValueError, match="UTC offset"):
        clock.advance(datetime(2026, 11, 28, 11))
    assert expected == start + timedelta(minutes=30) == clock.now()
    assert RealClock().now().tzinfo is UTC


def test_invalid_pack_cannot_generate_a_partial_timeline(tmp_path):
    (tmp_path / "_meta.json").write_bytes((PACK / "_meta.json").read_bytes())
    situations = json.loads((PACK / "situations.json").read_bytes())
    target = tmp_path / "situations.json"
    target.write_text(json.dumps(situations[:-1]))
    with pytest.raises(ValueError, match="count"):
        read_timeline(tmp_path)
    situations[0]["whatCanStillHappen"][0]["at"] = "2026-11-28T10:20:00"
    target.write_text(json.dumps(situations))
    with pytest.raises(ValidationError):
        read_timeline(tmp_path)
