"""The reply pipeline: draft, checks, critic, rewrite, send (plan section 19)."""

from datetime import datetime

import pytest

from app.cases.service import ensure_case
from app.db.models import assist_items, cases, messages, outbound_calls, reply_drafts
from app.ingest.credentials import known_values
from app.messages.store import guest_thread
from app.replies.brief import Brief, Point
from app.replies.pipeline import run_pipeline

pytestmark = pytest.mark.anyio

SARAH = "rsv-03585cf0370c"
EMMA = "rsv-a461f8854adb"  # German guest, Hofgarten Family 7
NEXT = datetime.fromisoformat("2026-11-28T11:00:00+01:00")


def sarah_brief(**extra) -> Brief:
    return Brief(
        reservation_id=SARAH,
        first_name="Sarah",
        kind="update",
        points=[
            Point(key="apology", params={"what": "the cold shower"}),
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
        **extra,
    )


async def _run(services, brief: Brief, key: str, mode: str = "agent", rsv: str = SARAH) -> dict:
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=rsv)
        return await run_pipeline(
            tx, services, case=case, brief=brief, mode=mode, idem_key=key, session_id=None
        )


async def test_sent_reply_is_stored_once_and_updates_the_case(app_client):
    _, services = app_client
    first = await _run(services, sarah_brief(), "p:sent")
    assert first["status"] == "sent", first["checks"]
    assert first["message_id"] and all(c["passed"] for c in first["checks"])
    assert 0.6 <= first["critic"]["score"] <= 1
    again = await _run(services, sarah_brief(), "p:sent")
    assert again["draft_id"] == first["draft_id"]
    assert again["message_id"] == first["message_id"]
    async with services.db.tx() as tx:
        thread = await guest_thread(tx, SARAH)
        sent = [m for m in thread if m["idem_key"] == "p:sent"]
        draft = await tx.get(reply_drafts, first["draft_id"])
        case = await tx.get(cases, sent[0]["case_id"])
        delivery = await tx.count(outbound_calls, outbound_calls.c.message_id == sent[0]["id"])
    assert len(sent) == 1
    assert sent[0]["sender_type"] == "agent" and sent[0]["is_automation"]
    assert sent[0]["reply_draft_id"] == first["draft_id"]
    assert sent[0]["text"].startswith("Hi Sarah,") and "16:00" in sent[0]["text"]
    assert draft["status"] == "sent" and draft["brief"]["first_name"] == "Sarah"
    assert case["last_reply_at"] == services.now()
    assert case["next_update_due_at"] == NEXT
    assert delivery == 1
    logged = [r for r in services.analytics.history["reply_log"] if r["draft_id"] == draft["id"]]
    assert logged and logged[0]["sent_by"] == "agent" and logged[0]["checks_failed"] == 0


async def test_german_guest_gets_german_text_and_english_translation(app_client):
    _, services = app_client
    brief = sarah_brief().model_copy(update={"reservation_id": EMMA, "first_name": "Emma",
                                             "language": "de", "kind": "answer"})  # fmt: skip
    result = await _run(services, brief, "p:de", rsv=EMMA)
    assert result["status"] == "sent", result["checks"]
    assert result["text"].startswith("Hallo Emma,") and "16:00 Uhr" in result["text"]
    assert result["translation_en"].startswith("Hi Emma,")


async def test_credential_value_blocks_and_nothing_is_sent(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        value = sorted(v for v in await known_values(tx, services.vault) if len(v) >= 6)[0]
    brief = sarah_brief()
    brief.points.append(Point(key="custom", params={"text": f"Your code is {value}."}))
    result = await _run(services, brief, "p:cred")
    assert result["status"] == "blocked"
    assert result["message_id"] is None
    async with services.db.tx() as tx:
        draft = await tx.get(reply_drafts, result["draft_id"])
        leaked = await tx.count(messages, messages.c.text.contains(value))
    assert draft["status"] == "blocked"
    assert leaked == 0


async def test_language_without_phrases_goes_to_staff(app_client):
    _, services = app_client
    brief = sarah_brief().model_copy(update={"language": "it"})
    result = await _run(services, brief, "p:it")
    assert result["status"] == "needs_staff"
    assert not {c["name"]: c for c in result["checks"]}["language"]["passed"]
    assert result["message_id"] is None
    assert any(i.body["id"] == result["draft_id"] for i in services.bus.recent("reply.needs_staff"))


async def test_sensitive_brief_goes_to_staff(app_client):
    _, services = app_client
    result = await _run(services, sarah_brief(sensitive=True), "p:sensitive")
    assert result["status"] == "needs_staff" and result["message_id"] is None
    assert all(c["passed"] for c in result["checks"])


async def test_missing_need_point_goes_to_staff_without_a_rewrite(app_client):
    _, services = app_client
    result = await _run(services, sarah_brief(need_ids=[999]), "p:need")
    assert result["status"] == "needs_staff"
    assert result["critic"]["rewritten"] is False


async def test_assist_mode_suggests_and_never_sends(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        before = len(await guest_thread(tx, SARAH))
    result = await _run(services, sarah_brief(), "p:assist", mode="assist")
    assert result["status"] == "suggested"
    assert result["message_id"] is None and result["assist_item_id"]
    async with services.db.tx() as tx:
        item = await tx.get(assist_items, result["assist_item_id"])
        after = len(await guest_thread(tx, SARAH))
    assert after == before
    assert item["kind"] == "suggested_reply"
    assert item["body"]["draft_id"] == result["draft_id"]
    assert item["body"]["text"] == result["text"]
    assert item["body"]["translation_en"] == result["text"]
    assert all(c["passed"] for c in item["body"]["checks"])


async def test_a_point_on_a_disputed_fact_becomes_finding_out_with_a_time(app_client):
    import re

    from app.db.models import facts, promises
    from app.tools.guest import send_brief
    from tests.test_engine import ctx_for

    _, services = app_client
    andreas = "rsv-56d7e9131edb"  # Lindenhof Studio 11; property.pets_allowed is disputed
    ctx = await ctx_for(services, andreas)
    async with services.db.tx() as tx:
        fact = await tx.first(
            tx.select(
                facts,
                facts.c.subject == ctx.case["unit_id"],
                facts.c.attribute == "pets_allowed",
            )
        )
        brief = Brief(
            reservation_id=andreas,
            points=[
                Point(
                    key="fact_answer",
                    params={"label": "Pets", "value": "not allowed"},
                    source=f"fact:{fact['id']}",
                )
            ],
        )
        result = await send_brief(ctx, tx, brief, idem_key="p:disputed")
    assert result["status"] == "sent", result["checks"]
    assert "not allowed" not in result["text"]
    assert re.search(r"\b[0-2]?\d:[0-5]\d\b", result["text"])
    async with services.db.tx() as tx:
        made = await tx.count(promises, promises.c.case_id == ctx.case_id)
    assert made == 1


async def test_the_reply_language_is_the_one_the_guest_writes_in(app_client):
    from app.tools.guest import send_brief
    from tests.test_engine import ctx_for

    _, services = app_client
    ctx = await ctx_for(services, EMMA)  # booked in German
    async with services.db.tx() as tx:
        await tx.set(cases, ctx.case_id, language="en")  # but writes in English
    ctx = await ctx_for(services, EMMA)
    brief = Brief(
        reservation_id=EMMA,
        language="de",
        points=[Point(key="fact_answer", params={"label": "Check-out", "value": "11:00"})],
    )
    async with services.db.tx() as tx:
        english = await send_brief(ctx, tx, brief, idem_key="p:lang-en")
        await tx.set(cases, ctx.case_id, language="de")
    ctx = await ctx_for(services, EMMA)
    async with services.db.tx() as tx:
        german = await send_brief(
            ctx, tx, brief.model_copy(update={"language": "en"}), idem_key="p:lang-de"
        )
        rows = {
            r["idem_key"]: r["language"]
            for r in await tx.all(
                tx.select(
                    reply_drafts, reply_drafts.c.id.in_([english["draft_id"], german["draft_id"]])
                )
            )
        }
    assert rows == {"p:lang-en": "en", "p:lang-de": "de"}


async def test_a_yielding_reply_is_superseded_when_the_guest_wrote(app_client):
    from app.events.envelope import EventIn
    from app.events.queue import enqueue

    _, services = app_client
    async with services.db.tx() as tx:
        await enqueue(
            tx,
            services,
            EventIn(
                kind="guest_message",
                at=services.now(),
                source="guest",
                refs={"reservationResourceId": SARAH},
                text="I'm locked out, the door code does not work",
                dedupe_key="p:superseded:guest",
            ),
        )
        before = len(await guest_thread(tx, SARAH))

    async def run(**extra) -> dict:
        async with services.db.tx() as tx:
            case, _ = await ensure_case(tx, services, reservation_id=SARAH)
            return await run_pipeline(
                tx, services, case=case, brief=sarah_brief(), mode="agent",
                idem_key="p:superseded", session_id=None, **extra,
            )  # fmt: skip

    result = await run(yield_to_guest=True)
    assert result["status"] == "superseded"
    assert result["message_id"] is None and result["draft_id"] is None
    async with services.db.tx() as tx:
        after = len(await guest_thread(tx, SARAH))
        stored = await tx.count(reply_drafts, reply_drafts.c.idem_key == "p:superseded")
    assert after == before
    assert stored == 0  # a retried turn with the same key drafts again
    again = await run()
    assert again["status"] == "sent", again["checks"]
