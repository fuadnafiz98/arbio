"""Code checks and the phrase table, without a database (plan sections 19 and 28)."""

import re
from datetime import datetime

import pytest

from app.replies import phrases
from app.replies.brief import POINT_KEYS, Brief, Point
from app.replies.checks import (
    code_checks,
    detect_language,
    parse_amounts,
    parse_dates,
    parse_times,
    promised_times,
)
from app.replies.draft import repair

NOW = datetime.fromisoformat("2026-11-28T10:00:00+01:00")
CODE = "4471"  # a value the vault knows, for these tests only


def checks_of(text: str, brief: Brief, previous: list[str] | None = None) -> dict[str, dict]:
    out = code_checks(text, brief, known_values={CODE}, previous_texts=previous or [])
    return {c["name"]: c for c in out}


def planned(language: str = "en", **extra) -> Brief:
    return Brief(
        first_name="Anna",
        language=language,
        points=[
            Point(
                key="planned_work",
                params={
                    "what": "heating and hot water",
                    "until": "2026-11-28T16:00:00+01:00",
                    "source": "HV Brandl",
                },
            )
        ],
        **extra,
    )


# ----------------------------------------------------------------------------- parsing


def test_times_parse_to_one_form():
    assert parse_times("bis 16 Uhr") == {"16:00"}
    assert parse_times("at 4 pm") == {"16:00"}
    assert parse_times("at 4:30pm") == {"16:30"}
    assert parse_times("um 16.30 Uhr") == {"16:30"}
    assert parse_times("by 16:00") == {"16:00"}
    assert parse_times("2026-11-28T15:00:00+00:00") == {"16:00"}
    assert parse_times("12 am and 12 pm") == {"00:00", "12:00"}
    assert parse_times("no time here, 5 minutes") == set()


def test_amounts_and_dates_parse_to_one_form():
    assert parse_amounts("234 EUR") == parse_amounts("234 €") == parse_amounts("234 euros")
    assert parse_amounts("€234") == {234.0}
    assert parse_amounts("121,50 €") == {121.5}
    assert parse_dates("Sunday 29 November") == parse_dates("29.11.") == {"11-29"}
    assert parse_dates("November 29th") == parse_dates("2026-11-29") == {"11-29"}


def test_16_uhr_in_a_german_reply_matches_16_00_in_the_brief():
    brief = planned("de")
    ok = checks_of("Hallo Anna, die Arbeiten an der Heizung dauern bis etwa 16 Uhr.", brief)
    assert ok["values_in_brief"]["passed"], ok["values_in_brief"]
    wrong = checks_of("Hallo Anna, die Arbeiten dauern bis etwa 17 Uhr.", brief)
    assert not wrong["values_in_brief"]["passed"]
    assert "17:00" in wrong["values_in_brief"]["detail"]


def test_4_pm_matches_16_00_in_the_brief():
    brief = planned()
    assert checks_of("Hi Anna, the work ends at about 4 pm.", brief)["values_in_brief"]["passed"]
    assert not checks_of("Hi Anna, the work ends at 5 pm.", brief)["values_in_brief"]["passed"]


def test_amounts_names_and_flat_numbers_must_be_in_the_brief():
    brief = Brief(
        first_name="Owen",
        points=[Point(key="compensation_granted", params={"amount": 234, "kind": "refund"})],
    )
    assert checks_of("Hi Owen, we refund 234 €.", brief)["values_in_brief"]["passed"]
    assert checks_of("Hi Owen, we refund 234 euros.", brief)["values_in_brief"]["passed"]
    assert not checks_of("Hi Owen, we refund 250 EUR.", brief)["values_in_brief"]["passed"]
    assert not checks_of("Hi Sarah, we refund 234 EUR.", brief)["values_in_brief"]["passed"]
    assert not checks_of("Hi Owen, flat 21 is ready.", brief)["values_in_brief"]["passed"]


def test_unparseable_numbers_are_only_a_warning():
    c = checks_of("Hi Anna, you have 3 towels; more come with the cleaner.", planned())
    assert c["values_in_brief"]["passed"]
    assert "could not check: 3" in c["values_in_brief"]["detail"]


# ----------------------------------------------------------------------------- blocking checks


def test_credential_value_is_blocked_and_cannot_pass():
    brief = planned()
    c = checks_of(f"Hi Anna, the key box code is {CODE}.", brief)
    assert not c["no_credential"]["passed"] and c["no_credential"]["blocking"]
    assert CODE not in c["no_credential"]["detail"]


def test_handles_are_allowed_only_for_a_credential_point():
    handle = "{{cred:rsv-03585cf0370c:door_code}}"
    with_point = Brief(
        points=[Point(key="credential", params={"kind": "door_code", "handle": handle})]
    )
    assert checks_of(f"Here is your door code: {handle}", with_point)["no_credential"]["passed"]
    assert not checks_of(f"Here is your door code: {handle}", planned())["no_credential"]["passed"]
    conflicting = Brief(
        points=[
            Point(
                key="credential",
                params={"kind": "door_code", "handle": handle},
                fact_status="conflicting",
            )
        ]
    )
    assert not checks_of(f"Code: {handle}", conflicting)["no_credential"]["passed"]
    rendered = phrases.render(conflicting, "en", NOW)
    assert handle not in rendered


def test_unconfirmed_fact_stated_as_true_is_blocked():
    brief = Brief(
        first_name="Sarah",
        points=[
            Point(
                key="estimate_unconfirmed",
                params={"claimed": "2026-11-30T00:00:00+01:00", "owner": "HV Brandl"},
                fact_status="claimed",
            )
        ],
    )
    c = checks_of("Hi Sarah, the heating works again on Monday.", brief)
    assert not c["no_unconfirmed_fact_as_true"]["passed"]
    assert c["no_unconfirmed_fact_as_true"]["blocking"]
    hedged = checks_of(
        "Hi Sarah, you mentioned the notice says Monday; we are checking this.", brief
    )
    assert hedged["no_unconfirmed_fact_as_true"]["passed"]


def test_must_not_say_is_blocking():
    brief = planned(must_not_say=["open the window"])
    c = checks_of("Hi Anna, please open the window for a while.", brief)
    assert not c["no_unconfirmed_fact_as_true"]["passed"]


def test_vague_time_needs_a_clock_time():
    brief = planned()
    assert not checks_of("We will get back to you shortly.", brief)["no_vague_time"]["passed"]
    assert not checks_of("Bitte warten Sie, wir melden uns gleich.", brief)["no_vague_time"][
        "passed"
    ]
    assert checks_of("We will get back to you shortly, by 16:00.", brief)["no_vague_time"]["passed"]


def test_follow_up_must_carry_something_new():
    brief = planned(kind="update", next_update_at=datetime.fromisoformat("2026-11-28T16:00+01:00"))
    old = "Hi Anna, we are checking what is going on and will come back to you."
    assert not checks_of(old, brief, [old])["follow_up_new"]["passed"]
    new = "Hi Anna, the building management works on the heating until about 16:00."
    assert checks_of(new, brief, [old])["follow_up_new"]["passed"]


def test_language_and_length():
    assert detect_language("Hallo Anna, wir melden uns bis 16 Uhr wieder bei Ihnen.")[0] == "de"
    assert detect_language("Hi Anna, we will update you by 16:00 at the latest.")[0] == "en"
    english = "Hi Anna, the work on the heating is done and we will update you by 16:00."
    assert not checks_of(english, planned("de"))["language"]["passed"]
    assert not checks_of("x" * 901, planned())["length"]["passed"]


def test_promises_are_found_with_their_clock_time():
    found = promised_times("Thanks! We will call you by 18:00. The work lasts until 16:00.", NOW)
    assert [(s, d.isoformat()) for s, d in found] == [
        ("We will call you by 18:00.", "2026-11-28T18:00:00+01:00")
    ]
    ((_, due),) = promised_times("Guten Morgen, wir melden uns bis 9 Uhr.", NOW)
    assert due.isoformat() == "2026-11-29T09:00:00+01:00"  # 09:00 has passed: tomorrow
    assert promised_times("Ich rufe Sie morgen um 10:40 an.", NOW)[0][1].day == 29


# ----------------------------------------------------------------------------- phrase table

SAMPLE = {
    "what": "heating",
    "until": "2026-11-28T16:00:00+01:00",
    "source": "HV Brandl",
    "claimed": "2026-11-30T00:00:00+01:00",
    "owner": "the building management",
    "eta": "2026-11-28T18:30:00+01:00",
    "at": "2026-11-28T11:00:00+01:00",
    "who": "Sophie",
    "when": "2026-11-29T09:00:00+01:00",
    "items": "towels",
    "item": "washing machine",
    "note": "the drum does not spin",
    "reason": "limited stock",
    "name": "Waschcafé",
    "detail": "is open until 22:00",
    "url": "https://example.org/waschcafe",
    "kind": "refund",
    "handle": "{{cred:rsv-03585cf0370c:door_code}}",
    "location": "next to the door",
    "steps": ["Open the gate", "take the stairs"],
    "label": "wifi network",
    "value": "Lindenhof-21",
    "topic": "the parking",
    "by": "2026-11-28T12:00:00+01:00",
    "amount": 121,
    "question": "May we enter the flat at 14:00?",
    "unit_name": "Lindenhof Studio 11",
    "from": "2026-12-04",
    "to": "2026-12-07",
    "team": "property_management_de",
    "text": "The bakery next door opens at 06:30.",
}


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("status", ["confirmed", "claimed"])
@pytest.mark.parametrize("key", sorted(POINT_KEYS))
def test_every_point_key_renders_and_passes_the_checks(key, status, language):
    params = {p: SAMPLE[p] for p in POINT_KEYS[key]}
    point = Point(key=key, params=params, fact_status=status)
    brief = Brief(first_name="Anna", language=language, points=[point])
    text = phrases.render(brief, language, NOW)
    assert text.startswith("Hallo Anna," if language == "de" else "Hi Anna,")
    assert not re.search(r"\{(?!\{cred:)\w+\}", text), text
    c = checks_of(text, brief)
    for name in (
        "values_in_brief",
        "no_unconfirmed_fact_as_true",
        "no_vague_time",
        "length",
        "no_internal_terms",
    ):
        assert c[name]["passed"], (name, c[name], text)
    if key == "credential":
        assert (SAMPLE["handle"] in text) is (status == "confirmed")


def test_times_render_local_with_the_day_when_not_today():
    assert phrases.fmt_when("2026-11-28T15:00:00+00:00", "en", NOW) == "16:00"
    assert phrases.fmt_when("2026-11-28T15:00:00+00:00", "de", NOW) == "16:00 Uhr"
    assert phrases.fmt_when("2026-11-29T09:00:00+01:00", "en", NOW) == "09:00 on Sunday 29 November"
    assert phrases.fmt_when("2026-11-29T09:00:00+01:00", "de", NOW) == "Sonntag, 29.11., 09:00 Uhr"
    assert phrases.fmt_when("2026-11-30", "en", NOW) == "Monday 30 November"
    assert phrases.fmt_amount(121, "en") == "121 EUR"
    assert phrases.fmt_amount(121.5, "de") == "121,50 EUR"


def test_reply_ends_with_ask_if_solved_and_next_update():
    brief = Brief(
        first_name="Sarah",
        points=[
            Point(key="ask_if_solved"),
            Point(key="apology", params={"what": "the cold water"}),
        ],
        next_update_at=datetime.fromisoformat("2026-11-28T11:00:00+01:00"),
    )
    text = phrases.render(brief, "en", NOW)
    assert text.endswith(
        "Please let us know if this solves it. We will update you by 11:00 at the latest."
    )


def test_rewrite_drops_what_a_check_objected_to():
    brief = planned(must_not_say=["Vodafone Station"])
    text = (
        "Hi Anna,\n\nPlease wait a minute. The router is a Vodafone Station. The work ends at "
        "about 16:00."
    )
    fixed = repair(text, brief)
    assert fixed == "Hi Anna,\n\nThe work ends at about 16:00."


def test_next_update_moves_off_a_claimed_time():
    from app.replies.brief import BriefPromise
    from app.tools.guest import _align_next_update

    at = datetime.fromisoformat("2026-11-28T16:00:00+01:00")
    brief = Brief(
        first_name="Daniel",
        points=[
            Point(
                key="estimate_unconfirmed",
                params={"claimed": "2026-11-28T16:00:00+01:00", "owner": "HV Brandl"},
                fact_status="claimed",
            ),
            Point(key="next_update", params={"at": at.isoformat()}),
        ],
        promises=[BriefPromise(text="Update the guest on the heating", due_at=at)],
        next_update_at=at,
    )
    aligned = _align_next_update(brief, NOW)
    assert aligned.next_update_at.isoformat() == "2026-11-28T16:15:00+01:00"
    assert aligned.points[1].params["at"] == "2026-11-28T16:15:00+01:00"
    assert aligned.promises[0].due_at == aligned.next_update_at
    claim = "Hi Daniel, according to HV Brandl the heating should work again around 16:00."
    ok = checks_of(f"{claim} We will update you by 16:15.", aligned)
    assert ok["no_unconfirmed_fact_as_true"]["passed"], ok["no_unconfirmed_fact_as_true"]
    bad = checks_of(f"{claim} We will update you by 16:00.", aligned)
    assert not bad["no_unconfirmed_fact_as_true"]["passed"]


def test_values_stated_in_a_points_own_text_are_licensed():
    point = Point(key="custom", text_en="Check-in is from 15:00; until 12:00 the cleaners work.")
    brief = Brief(first_name="Anna", points=[point])
    text = "Hi Anna,\n\nCheck-in is from 15:00. The cleaners work until 12:00."
    assert checks_of(text, brief)["values_in_brief"]["passed"]
    wrong = checks_of(text + " Early check-in at 11:00 is fine.", brief)["values_in_brief"]
    assert not wrong["passed"] and "11:00" in wrong["detail"]


def test_internal_words_are_caught():
    brief = Brief(first_name="Anna", points=[Point(key="inventory_pending_approval")])
    f35 = "Hi Anna,\n\nYour request for extra towels is currently pending approval."
    assert not checks_of(f35, brief)["no_internal_terms"]["passed"]
    bare = "Hi Anna,\n\nAbout inventory_pending_approval: we will update you by 12:00."
    assert not checks_of(bare, brief)["no_internal_terms"]["passed"]
    fine = Brief(
        first_name="Anna",
        points=[Point(key="fact_answer", params={"label": "wifi", "value": "flat_21_guest"})],
    )
    text = "Hi Anna,\n\nThe wifi is flat_21_guest, see https://example.org/a_b."
    assert checks_of(text, fine)["no_internal_terms"]["passed"]


def test_the_drafter_reads_a_bare_key_as_its_sentence():
    from app.replies.draft import brief_for_model

    brief = Brief(
        first_name="Anna",
        points=[
            Point(
                key="inventory_pending_approval",
                params={"item": "extra towels", "by": "2026-11-28T12:00:00+01:00"},
            )
        ],
    )
    (point,) = brief_for_model(brief, NOW)["points"]
    assert point["text_en"] and "property owner" in point["text_en"]
