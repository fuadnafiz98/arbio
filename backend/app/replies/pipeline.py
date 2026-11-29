"""The reply pipeline: brief, draft, code checks, critic, one rewrite, send.

``run_pipeline`` always writes one ``reply_drafts`` row, keyed by ``idem_key``: a repeated
key returns the first result and sends nothing twice. In ``agent`` mode a draft that
passes every check is sent through ``send_outbound``; a blocking failure stores the draft
as ``blocked``; any other failure after the rewrite, or a sensitive brief, goes to staff
as ``needs_staff``. In ``assist`` mode (a person is in charge) it becomes a suggested
reply on the assist panel and is never sent.

Design note: agent mode and assist mode share this pipeline, so a suggestion shown to a
person has passed the same checks as a reply the agent sends itself. A draft gets one
rewrite only; after that it goes to staff instead of looping.
"""

import asyncio
import logging
from datetime import datetime, time, timedelta
from typing import Any

from sqlalchemy.dialects.postgresql import insert

from app.cases.service import note_reply, response_times
from app.db.models import (
    OPEN_TICKET_STATUSES,
    assist_items,
    cases,
    messages,
    needs,
    reply_drafts,
    tickets,
    vendors,
)
from app.db.session import Row, Tx
from app.events.queue import guest_event_pending
from app.events.stream import Audience
from app.ingest.credentials import known_values
from app.messages.store import conversation_for, send_outbound
from app.replies import critic as critic_mod
from app.replies import draft as draft_mod
from app.replies.brief import Brief, Point
from app.replies.checks import blocking_failed, code_checks, failed
from app.tickets.proof import jobs_for_need, repair_work_proven
from app.timeutil import DEFAULT_TZ, combine_local, to_local, tz_for_unit

log = logging.getLogger(__name__)

AGENT_SENDER = "Arbio assistant (automated)"
COSTLY_FLAGS = {"health", "legal", "money", "review_threat", "danger"}


def quiet_hours_release_at(
    services: Any,
    now: datetime,
    tz_name: str = DEFAULT_TZ,
    *,
    band: int = 3,
    last_guest_message_at: datetime | None = None,
    unsolicited: bool = False,
) -> datetime | None:
    """Hold unsolicited messages between 22:00 and 07:00 local time until 07:00.

    Goes out at once if band == 1 or if the guest wrote in the last 30 minutes.
    """
    if not unsolicited or band == 1:
        return None
    if last_guest_message_at is not None and (now - last_guest_message_at) <= timedelta(minutes=30):
        return None
    cfg = response_times(services).get("quiet_hours") or {"from": "22:00", "to": "07:00"}
    q_from = time.fromisoformat(cfg.get("from", "22:00"))
    q_to = time.fromisoformat(cfg.get("to", "07:00"))
    local = to_local(now, tz_name)
    lt = local.time()
    in_quiet = (lt >= q_from or lt < q_to) if q_from > q_to else (q_from <= lt < q_to)
    if not in_quiet:
        return None
    release_day = local.date() + timedelta(days=1) if lt >= q_from else local.date()
    return combine_local(release_day, q_to, tz_name)


def _needs_pre_send_critic(
    case: Row | None, lane: str | None, checks: list[dict[str, Any]], brief: Brief
) -> bool:
    """Run critic before sending only where a mistake is costly."""
    if brief.sensitive or lane == "open":
        return True
    if failed(checks) or any(c.get("unparsed") for c in checks):
        return True
    if case is not None:
        if int(case.get("rank_band") or 3) == 1:
            return True
        if set(case["flags"] or []) & COSTLY_FLAGS:
            return True
    return False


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


async def _estimate_requested(tx: Tx, case_id: int | None, point: Point) -> bool:
    if case_id is None:
        return False
    vendor = await tx.first(tx.select(vendors, vendors.c.name == point.params.get("who")))
    if vendor is None:
        return False
    query = tx.select(
        tickets,
        tickets.c.case_id == case_id,
        tickets.c.owner_type == "vendor",
        tickets.c.owner_ref == str(vendor["id"]),
        tickets.c.kind == "quote_request",
        tickets.c.status.in_(OPEN_TICKET_STATUSES),
    )
    if point.need_id is not None:
        query = query.where(tickets.c.need_id == point.need_id)
    return await tx.first(query.limit(1)) is not None


async def _repair_proof_checks(tx: Tx, case_id: int | None, brief: Brief) -> list[dict]:
    """Check the repair records independently of the drafter's claim or cited source."""
    checks = []
    for need_id in {p.need_id for p in brief.points if p.key == "repair_work_reported"}:
        need = await tx.get(needs, need_id) if need_id else None
        verified = False
        if need and need["case_id"] == case_id and need["situation_type"] == "something_broken":
            verified = repair_work_proven(await jobs_for_need(tx, need))
        checks.append(
            {
                "name": "repair_work_proven",
                "passed": verified,
                "blocking": True,
                "detail": f"Need {need_id} has verified work"
                if verified
                else "Missing linked repair proof",
            }
        )
    for point in brief.points:
        if point.key == "leak_assessment_requested":
            from app.routing.leak import LEAK_ASSESSMENT

            need = await tx.get(needs, point.need_id) if point.need_id else None
            checks.append(
                {
                    "name": "leak_assessment_requested",
                    "passed": bool(
                        need
                        and need["case_id"] == case_id
                        and any(
                            job["kind"] == LEAK_ASSESSMENT
                            and job["status"] in ("offered", "accepted")
                            and job["owner_type"] == "vendor"
                            for job in await jobs_for_need(tx, need)
                        )
                    ),
                    "blocking": True,
                    "detail": "The repair need must have a live technician assessment offer.",
                }
            )
        if point.key == "repair_estimate_requested":
            checks.append(
                {
                    "name": "repair_estimate_requested",
                    "passed": await _estimate_requested(tx, case_id, point),
                    "blocking": True,
                    "detail": "The case must have an open estimate request for this repair and vendor.",
                }
            )
        if point.key != "repair_authorized":
            continue
        from app.tickets.decisions import repair_authorized

        source = (point.source or "").removeprefix("ticket:")
        job = (
            await tx.get(tickets, int(source))
            if source.isascii() and source.isdigit() and len(source) < 19
            else None
        )
        quote = ((job["brief"] or {}).get("quote") or {}) if job else {}
        vendor = await tx.get(vendors, quote["vendor_id"]) if quote.get("vendor_id") else None
        checks.append(
            {
                "name": "repair_authorized",
                "passed": bool(
                    job
                    and job["case_id"] == case_id
                    and job["status"] in ("offered", "accepted", "blocked")
                    and vendor
                    and vendor["name"] == point.params.get("who")
                    and repair_authorized(job)
                ),
                "blocking": True,
                "detail": "The assigned vendor and spending authority must match the current job.",
            }
        )
    return checks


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


_scoring: set[asyncio.Task[None]] = set()


def _score_later(services: Any, **kw: Any) -> None:
    """Start the after-send critic as its own task; keep a reference until it is done."""
    task = asyncio.get_running_loop().create_task(_score_sent(services, **kw))
    _scoring.add(task)
    task.add_done_callback(_scoring.discard)


async def settle_scoring() -> None:
    """Wait for after-send critic tasks still running (shutdown, and tests that read the mark)."""
    while _scoring:
        await asyncio.gather(*list(_scoring), return_exceptions=True)


async def _score_sent(
    services: Any,
    *,
    draft_id: int,
    text: str,
    brief: Brief,
    checks: list[dict[str, Any]],
    case_id: int | None,
    session_id: int | None,
    rewritten: bool,
) -> None:
    try:
        verdict = await critic_mod.critique(
            services, text, brief, checks, case_id=case_id, session_id=session_id
        )
        verdict = {**verdict, "rewritten": rewritten, "post_send": True}
        async with services.db.tx() as tx:
            await tx.set(reply_drafts, draft_id, critic=verdict)
        log_reply(
            services,
            case_id=case_id,
            draft_id=draft_id,
            audience=brief.audience,
            language=brief.language,
            critic_score=verdict["score"],
            checks=checks,
            staff_edited=False,
            sent_by="agent",
        )
    except Exception:  # a mark that fails must never surface in the turn that sent the reply
        log.exception("After-send critic failed for reply draft %s", draft_id)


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
    lane: str | None = None,
    yield_to_guest: bool = False,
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
    tz_name = await tz_for_unit(tx, case["unit_id"]) if case and case["unit_id"] else DEFAULT_TZ

    draft = await draft_mod.write(
        tx,
        services,
        brief,
        case_id=case_id,
        session_id=session_id,
        previous_texts=earlier,
        situation_type=situation,
        tz_name=tz_name,
    )
    checks = code_checks(
        draft.text, brief, known_values=known, previous_texts=earlier, tz_name=tz_name
    )
    pre_critic = _needs_pre_send_critic(case, lane, checks, brief)
    if pre_critic:
        verdict = await critic_mod.critique(
            services, draft.text, brief, checks, case_id=case_id, session_id=session_id
        )
    else:
        verdict = {"score": 1.0, "notes": [], "deferred": True}
    rewritten = False
    # A rewrite cannot fix a missing need answer: that alone goes to staff unchanged.
    rewrite_for = [c for c in failed(checks) if c["name"] != "needs_answered"]
    if not blocking_failed(checks) and (
        rewrite_for or (pre_critic and verdict["score"] < critic_mod.BAR)
    ):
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
            tz_name=tz_name,
        )
        checks = code_checks(
            draft.text, brief, known_values=known, previous_texts=earlier, tz_name=tz_name
        )
        verdict = await critic_mod.critique(
            services, draft.text, brief, checks, case_id=case_id, session_id=session_id
        )
        rewritten = True
    verdict = {**verdict, "rewritten": rewritten}

    checks.extend(await _repair_proof_checks(tx, case_id, brief))

    # Re-read cases.mode under a row lock right before sending.
    # If a person took over while the turn was running, convert the reply to a suggestion!
    effective_mode = mode
    locked_case = case
    if case_id is not None and mode == "agent":
        locked_case = await tx.first(tx.select(cases, cases.c.id == case_id).with_for_update())
        if locked_case is not None and locked_case["mode"] == "person":
            effective_mode = "assist"

    # A background-only turn yields when the guest wrote while the reply was being drafted:
    # nothing is stored or sent, so the retried turn can answer the guest first (F32).
    if (
        yield_to_guest
        and effective_mode == "agent"
        and brief.audience == "guest"
        and reservation_id
        and await guest_event_pending(tx, reservation_id, now=services.now())
    ):
        return {
            "status": "superseded",
            "draft_id": None,
            "message_id": None,
            "assist_item_id": None,
            "checks": checks,
            "critic": verdict,
            "text": draft.text,
            "translation_en": draft.translation_en,
        }

    critic_failed = (pre_critic or rewritten) and verdict.get("score", 1.0) < critic_mod.BAR
    if blocking_failed(checks):
        status = "blocked"
    elif effective_mode == "assist":
        status = "suggested"
    elif failed(checks) or critic_failed or brief.sensitive or conv is None:
        status = "needs_staff"
    else:
        status = "sent"

    scheduled_for = None
    if status == "sent" and brief.audience == "guest":
        unsolicited = brief.kind in ("update", "follow_up")
        band = int(
            (locked_case["rank_band"] if locked_case and "rank_band" in locked_case else None) or 3
        )
        last_in = locked_case["last_guest_message_at"] if locked_case else None
        scheduled_for = quiet_hours_release_at(
            services,
            now,
            tz_name,
            band=band,
            last_guest_message_at=last_in,
            unsolicited=unsolicited,
        )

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
    scored_later = False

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
            scheduled_for=scheduled_for,
        )
        message_id = int(msg["id"])
        # For non-costly replies, score with the critic after sending and record to reply_log.
        if not pre_critic and services.llm.tiers_from(1):
            # A model scores it once the message is committed: the guest does not wait
            # for a mark, and the case row is not held locked during a model call.
            scored_later = True
            verdict = {**verdict, "rewritten": rewritten, "post_send": "pending"}
            tx.after_commit(
                lambda: _score_later(
                    services,
                    draft_id=draft_id,
                    text=draft.text,
                    brief=brief,
                    checks=checks,
                    case_id=case_id,
                    session_id=session_id,
                    rewritten=rewritten,
                )
            )
        elif not pre_critic:
            post_verdict = await critic_mod.critique(
                services, draft.text, brief, checks, case_id=case_id, session_id=session_id
            )
            verdict = {**post_verdict, "rewritten": rewritten, "post_send": True}
        await tx.set(
            reply_drafts,
            draft_id,
            status="sent",
            final=draft.text,
            critic=verdict,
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

    if status != "suggested" and not scored_later:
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
