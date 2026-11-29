"""Bind a staff correction to the delivered AI reply and its recorded work."""

from collections.abc import Mapping
from typing import Any

from app.db.models import decisions, messages, needs, playbook_versions, reply_drafts
from app.db.session import Row, Tx
from app.feedback.intake import FeedbackError
from app.playbooks.store import diff


def flaggable(message: Mapping[str, Any]) -> bool:
    return bool(
        message["direction"] == "out"
        and message["sender_type"] == "agent"
        and message["category"] == "reply"
        and message["delivery_status"] in {"sent", "delivered"}
        and message["reply_draft_id"]
        and message["case_id"]
    )


async def source(tx: Tx, message_id: int, *, lock: bool = False) -> tuple[Row, Row, list[Row]]:
    query = tx.select(messages, messages.c.id == message_id)
    message = await tx.first(query.with_for_update() if lock else query)
    if message is None or not flaggable(message):
        raise FeedbackError("reply_not_found", "This AI reply is unavailable for correction.", 404)
    draft = await tx.get(reply_drafts, message["reply_draft_id"])
    if (
        draft is None
        or draft["message_id"] != message_id
        or draft["case_id"] != message["case_id"]
        or draft["audience"] != "guest"
        or draft["status"] != "sent"
    ):
        raise FeedbackError("reply_not_found", "This AI reply is unavailable for correction.", 404)
    brief = draft["brief"] or {}
    topic_ids = set(brief.get("need_ids") or [])
    topic_ids.update(point.get("need_id") for point in brief.get("points", []))
    topics = await tx.all(
        tx.select(
            needs,
            needs.c.case_id == message["case_id"],
            needs.c.id.in_(topic_ids - {None}),
        ).order_by(needs.c.id)
    )
    return message, draft, topics


def matching_decisions(tx: Tx, message: Row):
    return tx.select(
        decisions,
        decisions.c.case_id == message["case_id"],
        decisions.c.tool == "message_guest",
        decisions.c.result["message_id"].as_integer() == message["id"],
    )


async def decision_for(tx: Tx, message: Row, draft: Row, topic: Row | None) -> Row:
    need_id = topic["id"] if topic else None
    existing = await tx.first(
        matching_decisions(tx, message)
        .where(decisions.c.need_id.is_not_distinct_from(need_id))
        .order_by(decisions.c.id)
    )
    if existing:
        return existing
    # The turn can merge several staged tool calls into one delivered reply.
    # Record the exact published reply and selected issue as evidence for feedback.
    return await tx.insert(
        decisions,
        {
            "case_id": message["case_id"],
            "event_id": message["event_id"],
            "need_id": need_id,
            "actor": "agent",
            "tool": "message_guest",
            "decided": "Delivered AI reply",
            "verdict": "done",
            "situation_type": topic["situation_type"] if topic else None,
            "result": {"message_id": message["id"], "draft_id": draft["id"]},
            "at": message["at"],
        },
    )


async def receipt(tx: Tx, row: Mapping[str, Any]) -> dict:
    effect = next(
        (
            effect
            for effect in row["effects"]
            if effect["kind"] in {"playbook_draft", "playbook_draft_exists"}
        ),
        None,
    )
    guidance = None
    if effect and (version := await tx.get(playbook_versions, effect["version_id"])):
        base = await tx.get(playbook_versions, version["based_on"]) if version["based_on"] else None
        guidance = {
            "version": version["version"],
            "status": version["status"],
            "title": version["body"].get("title") or version["playbook_id"],
            "created_by_feedback": effect["kind"] == "playbook_draft",
            "changes": diff(base["body"] if base else {}, version["body"]),
        }
    return {"id": row["id"], "note": row["note"], "guidance": guidance}
