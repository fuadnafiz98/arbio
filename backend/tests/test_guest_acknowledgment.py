import asyncio
import json

import pytest

from app.cases.service import ensure_case
from app.db.models import cases, messages, reply_drafts
from app.events.worker import run_forever
from app.llm.types import ModelOutput, ToolCall
from app.messages.acknowledgment import ACKNOWLEDGMENT, ACKNOWLEDGMENT_TEMPLATES
from tests.conftest import actor

pytestmark = pytest.mark.anyio
STAY = "rsv-03585cf0370c"
GUEST = actor("guest", f"guest:{STAY}", reservation_ids=[STAY])
REPORT = "The tap in the kitchen is leaking. Can you help?"
QUESTION = "Could you tell me if the water is leaking from the tap or from under the sink?"


@pytest.mark.parametrize("planner_question", [True, False], ids=["with-update", "no-update"])
async def test_receipt_is_visible_and_retryable_while_the_splitter_is_waiting(
    app_client, monkeypatch, planner_question
):
    client, services = app_client
    split_started = asyncio.Event()
    release_split = asyncio.Event()
    original_ask = services.llm.ask
    asked_question = False

    async def slow_split(tier, prompt, **kwargs):
        nonlocal asked_question
        purpose = kwargs.get("purpose", "turn")
        if purpose == "split":
            split_started.set()
            await release_split.wait()
        if purpose == "turn":
            calls = []
            if planner_question and not asked_question:
                asked_question = True
                calls = [
                    ToolCall(
                        "message_guest",
                        {
                            "brief": {
                                "kind": "question",
                                "points": [
                                    {"key": "ack", "text_en": "Thanks for letting us know."},
                                    {
                                        "key": "clarify",
                                        "params": {"question": QUESTION},
                                        "text_en": QUESTION,
                                    },
                                ],
                            }
                        },
                    )
                ]
            return ModelOutput(text=None, tool_calls=calls, model="scripted", tier=tier)
        return await original_ask(tier, prompt, **kwargs)

    monkeypatch.setattr(services.llm, "ask", slow_split)
    queue = services.bus.subscribe()
    worker = asyncio.create_task(run_forever(services, interval=0.01))
    try:
        url = f"/api/v1/conversations/{STAY}/messages"
        payload = {"json": {"body": REPORT}, "headers": {"Idempotency-Key": "leaking-tap"}}
        sent = await asyncio.wait_for(client.post(url, **payload), timeout=5)
        assert sent.status_code == 200, sent.text
        await asyncio.wait_for(split_started.wait(), timeout=5)
        result = sent.json()
        acknowledgment_id = int(result["aiReply"]["id"])
        assert result["aiReply"]["body"] == ACKNOWLEDGMENT_TEMPLATES["en"]
        assert int(result["guestMessage"]["id"]) < acknowledgment_id
        case_id = int(result["case"]["id"])
        async with services.db.tx() as tx:
            case = await tx.get(cases, case_id)
            assert case["last_reply_at"] is None and case["first_reply_due_at"] is not None
            receipt = await tx.get(messages, acknowledgment_id)
            assert receipt["category"] == ACKNOWLEDGMENT and receipt["case_id"] == case_id
            event_id = receipt["event_id"]

        thread = (await client.get("/api/v1/guest/messages", headers=GUEST)).json()
        assert any(item["id"] == acknowledgment_id for item in thread["items"])
        retry = await asyncio.wait_for(client.post(url, **payload), timeout=5)
        assert retry.status_code == 200, retry.text
        assert retry.json()["guestMessage"]["id"] == result["guestMessage"]["id"]
        assert retry.json()["aiReply"]["id"] == result["aiReply"]["id"]
        assert (
            sum(
                item.body["id"] == acknowledgment_id
                for item in services.bus.recent("message.created")
            )
            == 1
        )
        stream = await asyncio.wait_for(client.get("/api/v1/stream?once=true"), timeout=5)
        assert stream.status_code == 200, stream.text
        frames = [
            json.loads(line.removeprefix("data: "))
            for frame in stream.text.strip().split("\n\n")
            if "event: message.created\n" in frame
            for line in frame.splitlines()
            if line.startswith("data: ")
        ]
        [frame] = [frame for frame in frames if frame["id"] == result["aiReply"]["id"]]
        assert frame["body"] == result["aiReply"]["body"]

        release_split.set()
        async with asyncio.timeout(10):
            while True:
                item = await queue.get()
                if item.type == "turn.completed" and event_id in item.body["event_ids"]:
                    assert item.body["status"] == "done"
                    assert item.body["case_ids"] == [case_id]
                    break
        async with services.db.tx() as tx:
            outgoing = await tx.all(
                tx.select(
                    messages, messages.c.case_id == case_id, messages.c.direction == "out"
                ).order_by(messages.c.id)
            )
            assert outgoing[0]["text"] == ACKNOWLEDGMENT_TEMPLATES["en"]
            assert len(outgoing) == (2 if planner_question else 1)
            if planner_question:
                assert QUESTION in outgoing[1]["text"]
                draft = await tx.get(reply_drafts, outgoing[1]["reply_draft_id"])
                assert [point["key"] for point in draft["brief"]["points"]] == ["clarify"]
            else:
                case = await tx.get(cases, case_id)
                assert case["last_reply_at"] is None and case["first_reply_due_at"] is not None
    finally:
        release_split.set()
        services.bus.unsubscribe(queue)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def test_followups_confirmations_urgent_reports_and_staff_cases_skip_receipt(app_client):
    client, services = app_client
    url = "/api/v1/guest/messages"
    for text in (
        "Any news? The tap is still leaking.",
        "The washing machine works now. Thanks.",
        "The washing machine is broken and there is smoke coming out of it.",
    ):
        posted = await client.post(url, headers=GUEST, json={"text": text})
        assert posted.status_code == 202, posted.text
        assert posted.json()["acknowledgment_id"] is None
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=STAY)
        await tx.set(cases, case["id"], mode="person")
    posted = await client.post(url, headers=GUEST, json={"text": REPORT})
    assert posted.status_code == 202, posted.text
    assert posted.json()["acknowledgment_id"] is None
