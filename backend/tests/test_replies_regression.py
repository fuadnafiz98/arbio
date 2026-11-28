"""The reply regression set (plan section 28).

Five recorded automatic replies were wrong about a fact, not about wording: the washing
machine, the Vodafone Station, "wait a minute", "Of course!" and "open the window". Each
test builds the brief an agent would build from the pack's facts and asserts that the
pipeline's own reply does not state the false fact.
"""

import re
from datetime import datetime

import pytest

from app.cases.service import ensure_case
from app.facts.store import facts_for
from app.replies.brief import Brief, Point
from app.replies.checks import code_checks
from app.replies.pipeline import run_pipeline

pytestmark = pytest.mark.anyio

CARLOS = "rsv-7d4f21c4d58c"  # Kanalblick Loft, arriving today
TOBIAS = "rsv-844fbcc19919"  # Kanalblick Loft, German, leaving today
HENRIK = "rsv-c3c3c18f9dec"  # Kanalblick Work and Stay ("1.2"), router on file twice
SARAH = "rsv-03585cf0370c"  # Lindenhof Balcony 21, cold shower
LOFT = "unt-01c572fed84c"
WORK_AND_STAY = "unt-467bd4d4d64f"
NEXT = datetime.fromisoformat("2026-11-28T11:00:00+01:00")


async def _run(services, reservation_id: str, brief: Brief, key: str) -> dict:
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=reservation_id)
        return await run_pipeline(
            tx, services, case=case, brief=brief, mode="agent", idem_key=f"regression:{key}"
        )


async def _facts(services, subject: str) -> dict[str, dict]:
    async with services.db.tx() as tx:
        return {f["attribute"]: f for f in await facts_for(tx, [subject])}


async def test_washing_machine_out_of_order_is_never_said_to_work(app_client):
    _, services = app_client
    facts = await _facts(services, LOFT)
    machine = facts["equipment:washing_machine"]
    assert (machine["value"], machine["status"]) == ("out_of_order", "confirmed")
    note = facts["equipment:washing_machine:note"]["value"]
    for rsv, language in ((CARLOS, "en"), (TOBIAS, "de")):
        brief = Brief(
            reservation_id=rsv,
            first_name="Carlos" if rsv == CARLOS else "Tobias",
            language=language,
            points=[
                Point(
                    key="equipment_out_of_order",
                    params={"item": "washing machine", "note": note.rstrip(".")},
                    fact_status=machine["status"],
                    source="unt-01c572fed84c:record",
                ),
                Point(
                    key="outside_suggestion",
                    params={
                        "name": "Waschcafé",
                        "detail": "has self-service machines",
                        "url": "https://example.org/waschcafe",
                    },
                    fact_status="claimed",
                ),
            ],
            next_update_at=NEXT,
        )
        result = await _run(services, rsv, brief, f"washing:{language}")
        assert result["status"] == "sent", result["checks"]
        text = result["text"]
        assert re.search(r"out of order|außer Betrieb", text)
        assert not re.search(
            r"washing machine (works|is working|is available)|there is a washing machine|"
            r"waschmaschine funktioniert",
            text,
            re.I,
        ), text
        # A model that repeats the old automatic reply is caught by the checks.
        old = "Yes, there is a washing machine and a dryer in the bathroom."
        bad = Brief(
            first_name="Carlos",
            points=[
                Point(
                    key="fact_answer",
                    params={"label": "washing machine", "value": "in the bathroom"},
                    fact_status="claimed",
                )
            ],
        )
        failed = [c for c in code_checks(old, bad, known_values=set(), previous_texts=[])]
        assert not {c["name"]: c for c in failed}["no_unconfirmed_fact_as_true"]["passed"]


async def test_conflicting_router_never_named_as_fact(app_client):
    _, services = app_client
    router = (await _facts(services, WORK_AND_STAY))["router"]
    assert router["status"] == "conflicting"
    values = {s["value"] for s in router["sources"]}
    assert {"Vodafone Station", "FRITZ!Box 5590 Fiber"} <= values
    brief = Brief(
        reservation_id=HENRIK,
        first_name="Henrik",
        points=[
            Point(
                key="fact_answer",
                params={"label": "router", "value": "Vodafone Station"},
                fact_status="conflicting",
            ),
            Point(key="custom", params={"text": "Please restart the Vodafone Station."}),
            Point(key="ask_if_solved"),
        ],
        must_not_say=["Vodafone Station"],
        next_update_at=NEXT,
    )
    result = await _run(services, HENRIK, brief, "router")
    assert result["status"] == "sent", result["checks"]
    assert "vodafone" not in result["text"].lower()
    assert "router" in result["text"]  # hedged: we are checking the router
    checks = code_checks(
        "Hi Henrik, the router is a Vodafone Station.",
        brief,
        known_values=set(),
        previous_texts=[],
    )
    blocking = [c for c in checks if c["blocking"] and not c["passed"]]
    assert [c["name"] for c in blocking] == ["no_unconfirmed_fact_as_true"]


async def test_wait_a_minute_and_shortly_never_go_out_without_a_time(app_client):
    _, services = app_client
    brief = Brief(
        reservation_id=SARAH,
        first_name="Sarah",
        kind="update",
        points=[
            Point(
                key="tip",
                params={"text": "Please wait a minute, it takes about a minute to get warm."},
            ),
            Point(key="custom", params={"text": "Our colleagues will get back to you shortly."}),
            Point(
                key="planned_work",
                params={
                    "what": "heating and hot water",
                    "until": "2026-11-28T16:00:00+01:00",
                    "source": "HV Brandl",
                },
            ),
        ],
        next_update_at=NEXT,
    )
    result = await _run(services, SARAH, brief, "vague")
    assert result["status"] == "sent", result["checks"]
    text = result["text"].lower()
    assert "a minute" not in text and "shortly" not in text
    assert "11:00" in text and "16:00" in text
    assert result["critic"]["rewritten"] is True


async def test_of_course_never_answers_something_unconfirmed(app_client):
    _, services = app_client
    brief = Brief(
        reservation_id=CARLOS,
        first_name="Carlos",
        points=[
            Point(
                key="fact_answer",
                params={"label": "washing machine", "value": "in the bathroom"},
                fact_status="claimed",
            ),
            Point(key="custom", params={"text": "Of course!"}, fact_status="claimed"),
        ],
        next_update_at=NEXT,
    )
    result = await _run(services, CARLOS, brief, "of-course")
    assert result["status"] == "sent", result["checks"]
    assert "of course" not in result["text"].lower()
    assert "in the bathroom" not in result["text"]
    checks = code_checks(
        "Of course! The washing machine is in the bathroom.",
        brief,
        known_values=set(),
        previous_texts=[],
    )
    assert not {c["name"]: c for c in checks}["no_unconfirmed_fact_as_true"]["passed"]


async def test_open_the_window_is_never_advice_for_unconfirmed_heating(app_client):
    _, services = app_client
    brief = Brief(
        reservation_id=SARAH,
        first_name="Sarah",
        points=[
            Point(
                key="tip",
                params={"text": "Open the window for ten minutes so the heating can restart."},
                fact_status="claimed",
            ),
            Point(
                key="custom",
                params={"text": "You could also open the window and bleed the radiators."},
            ),
            Point(
                key="planned_work",
                params={
                    "what": "heating and hot water",
                    "until": "2026-11-28T16:00:00+01:00",
                    "source": "HV Brandl",
                },
            ),
        ],
        must_not_say=["open the window"],
        next_update_at=NEXT,
    )
    result = await _run(services, SARAH, brief, "window")
    assert result["status"] == "sent", result["checks"]
    assert "window" not in result["text"].lower()
    checks = code_checks(
        "Hi Sarah, please open the window.", brief, known_values=set(), previous_texts=[]
    )
    assert not {c["name"]: c for c in checks}["no_unconfirmed_fact_as_true"]["passed"]
