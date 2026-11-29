"""``queue_wait``: band 1 or band 2 events waiting past first-reply deadline (plan sections 7, 21).

Also flags the team handover if a band 1 case assigned to a person has not been acted on
within 5 minutes.
"""

from datetime import timedelta
from typing import Any

from app.agent.handover import hand_over
from app.db.models import cases, events
from app.events.stream import Audience
from app.scheduler.handlers.base import add_finding, result

BAND1_PAGE_MINUTES = 5


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    found = 0
    emitted = 0
    async with services.db.tx() as tx:
        # 1. Queued events belonging to band 1 or band 2 cases that passed first_reply_due_at.
        queued = await tx.all(
            tx.select(events, events.c.status == "queued", events.c.at <= now).order_by(
                events.c.at, events.c.id
            )
        )
        urgent_cases = await tx.all(
            tx.select(
                cases,
                cases.c.status == "open",
                cases.c.rank_band.in_((1, 2)),
                cases.c.first_reply_due_at.isnot(None),
                cases.c.first_reply_due_at <= now,
            )
        )
        by_rsv = {c["reservation_id"]: c for c in urgent_cases if c["reservation_id"]}
        by_id = {c["id"]: c for c in urgent_cases}

        flagged_ids: set[int] = set()
        for ev in queued:
            refs = ev["refs"] or {}
            c = None
            cid = refs.get("case_id")
            if cid and int(cid) in by_id:
                c = by_id[int(cid)]
            else:
                rid = refs.get("reservationResourceId") or refs.get("reservation_id")
                if rid and rid in by_rsv:
                    c = by_rsv[rid]
            if c is None or c["id"] in flagged_ids:
                continue
            flagged_ids.add(int(c["id"]))
            if c["mode"] == "agent":
                await hand_over(
                    tx,
                    services,
                    c,
                    f"Queue wait alarm: band {c['rank_band']} event waited past first-reply deadline",
                )
            finding = await add_finding(
                tx,
                services,
                task,
                check="queue_wait",
                dedupe_key=f"queue_wait:{c['id']}:{ev['id']}",
                summary=f"Band {c['rank_band']} case {c['id']} waited in queue past first-reply deadline",
                subject_ref=c["reservation_id"] or str(c["id"]),
                affected_stays=[c["reservation_id"]] if c["reservation_id"] else [],
                deadline_at=c["first_reply_due_at"],
                severity=100 if c["rank_band"] == 1 else 80,
                case_id=c["id"],
            )
            if finding is not None:
                found += 1

        # 2. Flag staff-owned band 1 cases with no staff action within 5 minutes.
        band1_person = await tx.all(
            tx.select(
                cases,
                cases.c.status == "open",
                cases.c.rank_band == 1,
                cases.c.mode == "person",
                cases.c.staff_actions == 0,
                cases.c.taken_over_at.isnot(None),
                cases.c.taken_over_at <= now - timedelta(minutes=BAND1_PAGE_MINUTES),
            )
        )
        for c in band1_person:
            flags = set(c["flags"] or [])
            if "on_call_attention_required" in flags:
                continue
            c = await hand_over(
                tx, services, c, "Band 1 case still needs staff attention", due_at=now
            )
            await tx.set(
                cases, c["id"], flags=sorted(set(c["flags"] or []) | {"on_call_attention_required"})
            )
            tx.after_commit(
                lambda cid=c["id"]: services.bus.publish(
                    "case.updated",
                    cid,
                    "Band 1 case unworked for 5 minutes; staff attention required",
                    now,
                    Audience(),
                    case_id=cid,
                    staff_attention_required=True,
                )
            )
            found += 1

    return result(emitted, found)
