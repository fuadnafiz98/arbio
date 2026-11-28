"""The reply pipeline: brief, draft, code checks, critic, one rewrite, send (section 19).

``run_pipeline`` always writes one ``reply_drafts`` row, keyed by ``idem_key``: a repeated
key returns the first result and sends nothing twice. In ``agent`` mode a draft that
passes every check is sent through ``send_outbound``; a blocking failure stores the draft
as ``blocked``; any other failure after the rewrite, or a sensitive brief, goes to staff
as ``needs_staff``. In ``assist`` mode (a person is in charge) it becomes a suggested
reply on the assist panel and is never sent.
"""

from typing import Any

from sqlalchemy.dialects.postgresql import insert

from app.cases.service import note_reply
from app.db.models import assist_items, messages, needs, reply_drafts
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.ingest.credentials import known_values
from app.messages.store import conversation_for, send_outbound
from app.replies import critic as critic_mod
from app.replies import draft as draft_mod
from app.replies.brief import Brief
from app.replies.checks import blocking_failed, code_checks, failed

AGENT_SENDER = "Arbio assistant (automated)"


async def previous_texts(tx: Tx, conversation: Row | None, limit: int = 10) -> list[str]:
    if conversation is None:
        return []
    rows = await tx.all(
        tx.select(
            messages,
            messages.c.conversation_id == conversation["id"],
            messages.c.direction == "out",
            # Our replies, not the booking's automatic messages (check-in guide, confirmation).
            messages.c.sender_type.in_(("agent", "staff")),
        )
        .order_by(messages.c.at.desc(), messages.c.id.desc())
        .limit(limit)
    )
    return [r["text"] for r in reversed(rows)]


async def _situation(tx: Tx, brief: Brief, case: Row | None) -> str | None:
    if not case:
        return None
    where = [needs.c.case_id == case["id"]]
    if brief.need_ids:
        where.append(needs.c.id.in_(brief.need_ids))
    row = await tx.first(tx.select(needs, *where).order_by(needs.c.id))
    return row["situation_type"] if row else None


async def _result_from_row(tx: Tx, row: Row) -> dict[str, Any]:
    item = await tx.first(
        tx.select(
            assist_items,
            assist_items.c.kind == "suggested_reply",
            assist_items.c.body["draft_id"].as_integer() == row["id"],
        )
    )
    return {
        "status": row["status"],
        "draft_id": row["id"],
        "message_id": row["message_id"],
        "assist_item_id": item["id"] if item else None,
        "checks": row["checks"],
        "critic": row["critic"] or {},
        "text": row["final"] or row["draft"],
        "translation_en": row["translation_en"],
        "duplicate": True,
    }


def log_reply(
    services: Any,
    *,
    case_id: int | None,
    draft_id: int,
    audience: str,
    language: str | None,
    critic_score: float,
    checks: list[dict[str, Any]],
    staff_edited: bool,
    sent_by: str,
) -> None:
    if services.analytics is None:
        return
    services.analytics.log(
        "reply_log",
        {
            "case_id": case_id or 0,
            "at": services.now(),
            "draft_id": draft_id,
            "audience": audience,
            "language": language or "",
            "critic_score": float(critic_score or 0),
            "checks_failed": min(255, len(failed(checks))),
            "staff_edited": int(staff_edited),
            "guest_reasked": 0,
            "sent_by": sent_by,
        },
    )


async def run_pipeline(
    tx: Tx,
    services: Any,
    *,
    case: Row | None,
    brief: Brief,
    mode: str,
    idem_key: str,
    session_id: int | None = None,
    event_id: int | None = None,
    conversation: Row | None = None,
    sender_name: str = AGENT_SENDER,
) -> dict[str, Any]:
    existing = await tx.first(tx.select(reply_drafts, reply_drafts.c.idem_key == idem_key))
    if existing:
        return await _result_from_row(tx, existing)
    now = services.now()
    case_id = int(case["id"]) if case else None
    reservation_id = brief.reservation_id or (case["reservation_id"] if case else None)
    conv = conversation
    if conv is None and brief.audience == "guest" and reservation_id:
        conv = await conversation_for(tx, reservation_id=reservation_id)
    earlier = await previous_texts(tx, conv)
    known = await known_values(tx, services.vault)
    situation = await _situation(tx, brief, case)

    async def check(text: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        checks = code_checks(text, brief, known_values=known, previous_texts=earlier)
        verdict = await critic_mod.critique(
            services, text, brief, checks, case_id=case_id, session_id=session_id
        )
        return checks, verdict

    draft = await draft_mod.write(
        tx,
        services,
        brief,
        case_id=case_id,
        session_id=session_id,
        previous_texts=earlier,
        situation_type=situation,
    )
    checks, verdict = await check(draft.text)
    rewritten = False
    if not blocking_failed(checks) and (failed(checks) or verdict["score"] < critic_mod.BAR):
        feedback = [f"{c['name']}: {c['detail']}" for c in failed(checks)] + verdict["notes"]
        draft = await draft_mod.write(
            tx,
            services,
            brief,
            case_id=case_id,
            session_id=session_id,
            previous_texts=earlier,
            feedback=feedback,
            previous=draft,
            situation_type=situation,
        )
        checks, verdict = await check(draft.text)
        rewritten = True
    verdict = {**verdict, "rewritten": rewritten}

    if blocking_failed(checks):
        status = "blocked"
    elif mode == "assist":
        status = "suggested"
    elif failed(checks) or brief.sensitive or conv is None:
        status = "needs_staff"
    else:
        status = "sent"

    stmt = (
        insert(reply_drafts)
        .values(
            organisation_id=tx.org,
            case_id=case_id,
            audience=brief.audience,
            recipient_ref=reservation_id if brief.audience == "guest" else None,
            language=brief.language,
            brief=brief.model_dump(mode="json"),
            draft=draft.text,
            translation_en=draft.translation_en,
            checks=checks,
            critic=verdict,
            status="sending" if status == "sent" else status,
            idem_key=idem_key,
            at=now,
        )
        .on_conflict_do_nothing(index_elements=["idem_key"])
        .returning(reply_drafts)
    )
    row = await tx.first(stmt)
    if row is None:  # another worker wrote the same key first
        again = await tx.first(tx.select(reply_drafts, reply_drafts.c.idem_key == idem_key))
        assert again is not None
        return await _result_from_row(tx, again)
    draft_id = int(row["id"])
    message_id: int | None = None
    assist_item_id: int | None = None

    if status == "sent":
        assert conv is not None
        msg = await send_outbound(
            tx,
            services,
            conversation=conv,
            text=draft.text,
            sender_type="agent",
            sender_name=sender_name,
            source="engine",
            at=now,
            language=brief.language,
            case_id=case_id,
            category="reply",
            reply_draft_id=draft_id,
            event_id=event_id,
            idem_key=idem_key,
        )
        message_id = int(msg["id"])
        await tx.set(
            reply_drafts,
            draft_id,
            status="sent",
            final=draft.text,
            sent_by="agent",
            message_id=message_id,
            sent_at=now,
        )
        if case_id:
            await note_reply(tx, services, case_id, now, brief.next_update_at)
    elif status == "suggested" and case_id:
        item = await tx.insert(
            assist_items,
            {
                "case_id": case_id,
                "kind": "suggested_reply",
                "body": {
                    "draft_id": draft_id,
                    "text": draft.text,
                    "translation_en": draft.translation_en,
                    "checks": checks,
                    "language": brief.language,
                },
                "source_refs": [{"type": "reply_draft", "ref": draft_id}]
                + [{"type": "source", "ref": p.source} for p in brief.points if p.source],
                "created_at": now,
            },
        )
        assist_item_id = int(item["id"])
    elif status in ("needs_staff", "blocked"):
        tx.after_commit(
            lambda: services.bus.publish(
                f"reply.{status}",
                draft_id,
                f"reply draft {status}: {', '.join(c['name'] for c in failed(checks)) or 'sensitive'}",
                now,
                Audience(),
                case_id=case_id,
            )
        )

    if status != "suggested":
        log_reply(
            services,
            case_id=case_id,
            draft_id=draft_id,
            audience=brief.audience,
            language=brief.language,
            critic_score=verdict["score"],
            checks=checks,
            staff_edited=False,
            sent_by="agent" if status == "sent" else "",
        )
    return {
        "status": status,
        "draft_id": draft_id,
        "message_id": message_id,
        "assist_item_id": assist_item_id,
        "checks": checks,
        "critic": verdict,
        "text": draft.text,
        "translation_en": draft.translation_en,
    }
