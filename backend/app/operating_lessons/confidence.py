"""Count independent, proven human assignments for the same property and work."""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import sqlalchemy as sa

from app.db.models import assignment_corrections as corrections
from app.db.models import operating_lessons as lessons
from app.db.models import ticket_updates, tickets, units
from app.db.session import Row, Tx
from app.operating_lessons.review import completion_evidence
from app.settings import Settings


@dataclass(frozen=True)
class Confidence:
    supporting_ticket_ids: list[int]
    required_stays: int
    demo: bool

    @property
    def blocked_reason(self) -> str | None:
        count = len(self.supporting_ticket_ids)
        if count < self.required_stays:
            return f"{count} of {self.required_stays} independent stays support this route."
        return None

    def approval_problem(self, lesson: Row) -> str | None:
        if self.demo or lesson["status"] != "approved":
            return None
        receipt = (lesson["evidence"] or {}).get("approval_confidence") or {}
        if (
            receipt.get("demo") is not False
            or receipt.get("required_stays", 0) < self.required_stays
        ):
            return "A lead must approve this route under the current evidence policy."
        return None

    def public(self) -> dict:
        return {**asdict(self), "supporting_stays": len(self.supporting_ticket_ids)}


async def assess(
    tx: Tx,
    settings: Settings,
    lesson: Row,
    *,
    now: datetime,
    exclude_case: int | None = None,
    exclude_stay: str | None = None,
    lock_evidence: bool = False,
) -> Confidence:
    demo = settings.sim_mode and settings.assignment_lesson_demo
    required = 1 if demo else settings.assignment_lesson_min_stays
    c = corrections.c
    newer = corrections.alias("newer")
    replaced = sa.exists().where(
        newer.c.organisation_id == tx.org, newer.c.ticket_id == c.ticket_id, newer.c.id > c.id
    )
    reopened = sa.exists().where(
        ticket_updates.c.organisation_id == tx.org,
        ticket_updates.c.ticket_id == c.ticket_id,
        ticket_updates.c.kind.in_(("lock_work_reopened", "assignment_work_reopened")),
        ticket_updates.c.body["correction_id"].astext == sa.cast(c.id, sa.Text),
    )
    # A lead explicitly corrected this automatic route for the property.
    # Older confirmations cannot silently restore it on the next review.
    override = corrections.alias("overridden_route")
    last_override = (
        sa.select(sa.func.coalesce(sa.func.max(override.c.id), 0))
        .where(
            override.c.organisation_id == tx.org,
            override.c.property_id == lesson["property_id"],
            override.c.work_type == lesson["work_type"],
            override.c.scope == "property",
            override.c.before["lesson_id"].astext.is_not(None),
            override.c.before["status"].astext != "on_hold",
            override.c.before["team"].astext == lesson["owner_ref"],
            override.c.owner_ref != lesson["owner_ref"],
        )
        .scalar_subquery()
    )
    evidence = (
        tx.select_cols(
            corrections,
            *tickets.c,
            c.scope,
            c.property_id,
            c.work_type,
            c.assigned_at,
            c.owner_ref.label("corrected_owner"),
            lessons.c.status.label("review_status"),
            lessons.c.source_event_id,
            lessons.c.replay,
        )
        .join_from(corrections, tickets, tickets.c.id == c.ticket_id)
        .join(units, units.c.resource_id == tickets.c.unit_id)
        .outerjoin(
            lessons, sa.and_(lessons.c.correction_id == c.id, lessons.c.organisation_id == tx.org)
        )
        .where(
            tickets.c.organisation_id == tx.org,
            units.c.organisation_id == tx.org,
            units.c.property_id == c.property_id,
            c.id > last_override,
            c.property_id == lesson["property_id"],
            c.work_type == lesson["work_type"],
            c.scope == "property",
            c.assigned_at.between(
                now - timedelta(days=settings.assignment_lesson_evidence_days), now
            ),
            tickets.c.status == "proven",
            ~replaced,
            ~reopened,
        )
        .order_by(c.id.desc())
    )
    if lock_evidence:
        evidence = evidence.with_for_update(read=True, of=tickets)
    stays, cases, events = set(), set(), set()
    supporting = []
    for row in await tx.all(evidence):
        correction = {k: row[k] for k in ("scope", "property_id", "work_type", "assigned_at")}
        correction["owner_ref"] = row["corrected_owner"]
        if completion_evidence(correction, row) is None:
            continue
        # Conflicting completed work ends this streak, even before its nightly review.
        if row["owner_ref"] != lesson["owner_ref"]:
            break
        replay = row["replay"] or {}
        after = replay.get("after") or {}
        if (
            row["review_status"] not in {"pending", "approved", "superseded"}
            or not replay.get("matched")
            or after.get("status") != "open"
            or after.get("team") != lesson["owner_ref"]
        ):
            continue
        stay, case, event = row["reservation_id"], row["case_id"], row["source_event_id"]
        if not stay or not case or not event or stay == exclude_stay or case == exclude_case:
            continue
        if stay in stays or case in cases or event in events:
            continue
        stays.add(stay)
        cases.add(case)
        events.add(event)
        supporting.append(row["id"])
    return Confidence(supporting, required, demo)
