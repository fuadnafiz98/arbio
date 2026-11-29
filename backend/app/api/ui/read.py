"""Read the same engine records for bootstrap, mutation responses and live updates."""

from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import sqlalchemy as sa

from app.api.deps import ApiError
from app.api.guest import _visible, status_text
from app.api.ui import mappers, schema
from app.assist.panel import current_items
from app.db import models as db
from app.db.session import Row, Tx
from app.ingest.redact import HANDLE_RE
from app.replay.situations import read_situations
from app.services import Services
from app.timeutil import format_utc


def public_payload(services: Services, payload: schema.CamelModel | dict) -> dict:
    data = (
        payload.model_dump(mode="json", by_alias=True)
        if isinstance(payload, schema.CamelModel)
        else payload
    )
    safe, _ = services.redactor.scrub_json(data)

    def handles(value):
        if isinstance(value, str):
            return HANDLE_RE.sub(r"vault:\1:\2", value)
        if isinstance(value, list):
            return [handles(item) for item in value]
        if isinstance(value, dict):
            return {key: handles(item) for key, item in value.items()}
        return value

    return handles(safe)


async def conversation_row(tx: Tx, value: str) -> Row:
    row = await tx.first(tx.select(db.conversations, db.conversations.c.pack_id == value))
    if row is None and value.isascii() and value.isdecimal() and len(value) < 19:
        row = await tx.get(db.conversations, int(value))
    if row is None:
        raise ApiError(404, "not_found", "Conversation unavailable")
    return row


async def current_case(tx: Tx, conv: Row) -> Row | None:
    scope = (
        db.cases.c.reservation_id == conv["reservation_id"]
        if conv["reservation_id"]
        else sa.and_(
            db.cases.c.sender_type == conv["counterpart_type"],
            db.cases.c.sender_ref == conv["counterpart_ref"],
        )
    )
    return await tx.first(
        tx.select(db.cases, scope).order_by(
            (db.cases.c.status == "open").desc(), db.cases.c.id.desc()
        )
    )


async def thread(tx: Tx, services: Services, conv: Row) -> schema.Conversation:
    rows = await tx.all(
        tx.select(db.messages, db.messages.c.conversation_id == conv["id"]).order_by(
            db.messages.c.at, db.messages.c.id
        )
    )
    stay = await tx.get(db.reservations, conv["reservation_id"]) if conv["reservation_id"] else None
    return mappers.conversation(
        conv, [m for m in rows if _visible(m, services.now())], stay, await current_case(tx, conv)
    )


async def conversation_for_case(tx: Tx, case: Row) -> Row | None:
    scope = (
        sa.and_(
            db.conversations.c.reservation_id == case["reservation_id"],
            db.conversations.c.counterpart_type == "guest",
        )
        if case["reservation_id"]
        else sa.and_(
            db.conversations.c.counterpart_type == case["sender_type"],
            db.conversations.c.counterpart_ref == case["sender_ref"],
        )
    )
    return await tx.first(tx.select(db.conversations, scope).order_by(db.conversations.c.id))


async def card(tx: Tx, services: Services, conv: Row, case: Row | None) -> schema.CopilotCard:
    items = await current_items(tx, case["id"]) if case else {}
    next_action = (items.get("next_action") or {}).get("what")
    warnings = [w["text"] for w in items.get("warnings", []) if w.get("text")]
    promises = (
        await tx.all(
            tx.select(
                db.promises,
                db.promises.c.case_id == case["id"],
                db.promises.c.status.in_(("open", "at_risk")),
            )
        )
        if case
        else []
    )
    return schema.CopilotCard(
        conversation_id=mappers.external_id(conv),
        case_id=str(case["id"]) if case else None,
        owed=[p["text"] for p in promises],
        do_next=[next_action] if next_action else [],
        dont=warnings,
        warnings=warnings,
        draft_reply=(items.get("suggested_reply") or {}).get("text") or "",
        language=(case["language"] if case else None) or "en",
        updated_at=mappers.iso(services.now()),
    )


async def case_record(tx: Tx, case: Row) -> schema.CaseRecord:
    case_id = case["id"]
    needs = await tx.all(tx.select(db.needs, db.needs.c.case_id == case_id).order_by(db.needs.c.id))
    need_ids = [n["id"] for n in needs]
    linked = tx.select_cols(db.ticket_links, db.ticket_links.c.ticket_id).where(
        sa.or_(
            sa.and_(
                db.ticket_links.c.subject_type == "case", db.ticket_links.c.subject_id == case_id
            ),
            sa.and_(
                db.ticket_links.c.subject_type == "need", db.ticket_links.c.subject_id.in_(need_ids)
            ),
        )
    )
    ticket_rows = await tx.all(
        tx.select(
            db.tickets,
            sa.or_(
                db.tickets.c.case_id == case_id,
                db.tickets.c.case_ids.any(case_id),
                db.tickets.c.need_id.in_(need_ids),
                db.tickets.c.id.in_(linked),
            ),
        ).order_by(db.tickets.c.id)
    )
    open_needs = [n for n in needs if n["status"] == "open"]
    waiting = {n["waiting_on"] for n in open_needs if n["waiting_on"]}
    status = "open"
    if case["status"] != "open":
        status = "closed_unresolved" if any(n["status"] == "unmet" for n in needs) else "resolved"
    elif "guest" in waiting:
        status = "waiting_guest"
    elif "owner" in waiting or any(w.startswith("property_manager:") for w in waiting):
        status = "waiting_owner"
    elif waiting:
        status = "waiting_team"
    unit = await tx.get(db.units, case["unit_id"]) if case["unit_id"] else None
    lead_need = (open_needs or needs or [None])[0]
    fault = (
        await tx.get(db.faults, lead_need["fault_id"])
        if lead_need and lead_need["fault_id"]
        else None
    )
    relevant = [r for r in ticket_rows if r["status"] in db.OPEN_TICKET_STATUSES]
    guest_status = status_text(lead_need, relevant, fault)[0] if lead_need else ""
    session = await tx.first(
        tx.select(
            db.agent_sessions,
            db.agent_sessions.c.subject_type == "case",
            db.agent_sessions.c.subject_id == case_id,
        )
    )
    history = (
        await tx.all(
            tx.select(
                db.session_messages, db.session_messages.c.session_id == session["id"]
            ).order_by(db.session_messages.c.seq)
        )
        if session
        else []
    )
    items = await current_items(tx, case_id)
    drafts = await tx.all(
        tx.select(db.reply_drafts, db.reply_drafts.c.case_id == case_id)
        .order_by(db.reply_drafts.c.id.desc())
        .limit(1)
    )
    latest_draft = drafts[0] if drafts else None
    conflicts = await tx.scalars(
        tx.select_cols(db.facts, db.facts.c.attribute).where(
            db.facts.c.subject.in_(
                [
                    value
                    for value in (
                        case["reservation_id"],
                        case["unit_id"],
                        unit["property_id"] if unit else None,
                    )
                    if value
                ]
            ),
            db.facts.c.status == "conflicting",
        )
    )
    event_ids = {item["event_id"] for item in history if item["event_id"]}
    event_ids.update(n["source_event_id"] for n in needs if n["source_event_id"])
    replayed = await tx.scalars(
        tx.select_cols(db.events, db.events.c.dedupe_key)
        .where(
            db.events.c.id.in_(event_ids),
            db.events.c.source == "replay",
        )
        .order_by(db.events.c.id)
    )
    deadline = min(
        filter(None, (case["next_update_due_at"], case["first_reply_due_at"])), default=None
    )
    timeline_kinds = {"staff": "team", "guest": "guest", "voice_turn": "guest"}
    return schema.CaseRecord(
        id=str(case_id),
        title=case["title"] or (lead_need["summary"] if lead_need else "Guest conversation"),
        summary="\n".join(n["summary"] for n in open_needs or needs),
        scope=(fault["scope"] if fault else None)
        or ("reservation" if case["reservation_id"] else "unit"),
        priority=next(
            (
                label
                for limit, label in ((20, "urgent"), (30, "high"), (50, "medium"))
                if case["priority_rank"] <= limit
            ),
            "low",
        ),
        status=status,
        city=(unit["city"] or "") if unit else "",
        unit_resource_ids=[case["unit_id"]] if case["unit_id"] else [],
        reservation_resource_ids=[case["reservation_id"]] if case["reservation_id"] else [],
        owner_team=mappers.team(case["behind_team"]),
        accountable_lead=case["behind_person_name"] or "",
        behind_person=case["behind_person_name"] or "",
        sla_label=("Overdue · " if case["overdue"] else "") + mappers.iso(deadline),
        guest_facing_status=guest_status,
        contradiction=", ".join(conflicts) or None,
        ai_next_move=(items.get("next_action") or {}).get("what") or "",
        ai_draft_reply=(items.get("suggested_reply") or {}).get("text") or "",
        safety_checks=[
            *(case["flags"] or []),
            *(
                check.get("detail") or check.get("name") or "Reply check failed"
                for check in (latest_draft["checks"] or [])
                if not check.get("passed", True)
            ),
        ]
        if latest_draft
        else case["flags"],
        tasks=[
            schema.CaseTask(
                id=str(t["id"]),
                title=t["title"],
                team=mappers.team(t["owner_ref"]),
                assignee=t["accepted_by"],
                done=t["status"] in ("proven", "closed", "decided"),
                due_label=mappers.iso(t["due_at"] or t["decide_by"]),
                ticket_type=t["type"],
                owner_type=t["owner_type"],
                owner_ref=t["owner_ref"],
                raw_status=t["status"],
            )
            for t in ticket_rows
        ],
        timeline=[
            schema.CaseTimelineItem(
                id=str(item["id"]),
                at=mappers.iso(item["at"]),
                actor=item["role"],
                kind=timeline_kinds.get(item["role"], "system"),
                text=item["text"],
            )
            for item in history
            if item["text"] and item["role"] in ("staff", "guest", "voice_turn", "event", "system")
        ],
        situation_id=replayed[-1].split(":")[0] if replayed else None,
        replayed_count=len(replayed),
        opened_at=mappers.iso(case["created_at"]),
        updated_at=mappers.iso(case["updated_at"]),
    )


async def vendor_job_updates(tx: Tx, job_ids: list[int]) -> dict[int, list[Row]]:
    updates = defaultdict(list)
    rows = await tx.all(
        tx.select(
            db.ticket_updates,
            db.ticket_updates.c.ticket_id.in_(job_ids),
            db.ticket_updates.c.kind.in_(("note", "photo", "blocked", "estimate")),
            db.ticket_updates.c.body["vendor_id"].astext.isnot(None),
            # Completion evidence is already projected from tickets.proof.
            db.ticket_updates.c.body["outcome"].astext.is_(None),
        ).order_by(db.ticket_updates.c.id)
    )
    for row in rows:
        updates[row["ticket_id"]].append(row)
    return updates


async def field_job(tx: Tx, services: Services, job: Row, updates: list[Row]) -> schema.FieldJob:
    from app.planning.demand import cleanup_blocker
    from app.routing.leak import LEAK_ASSESSMENT

    view = mappers.job(job, updates)
    if blocker := await cleanup_blocker(tx, job["brief"] or {}):
        view.blocker = " ".join(filter(None, (view.blocker, blocker)))
    view.worker_id = job["worker_id"]
    if job["kind"] == LEAK_ASSESSMENT and view.worker_id:
        worker = await tx.get(db.vendor_workers, view.worker_id)
        view.assignees = [worker["name"]] if worker else []
    if work := await tx.get(db.planning_work, job["id"]):
        view.planner_managed = True
        view.started_at = format_utc(work["started_at"])
        view.offer_generation = job["offer_count"]
        view.duration_minutes = work["duration_minutes"]
        view.work_window_end = format_utc(work["window_end"])
        view.planned_start = format_utc(job["planned_at"])
        if job["planned_at"]:
            view.planned_end = format_utc(
                job["planned_at"] + timedelta(minutes=work["duration_minutes"])
            )
        worker = await tx.get(db.vendor_workers, view.worker_id) if view.worker_id else None
        vendor = await tx.get(db.vendors, view.vendor_id) if view.vendor_id and not worker else None
        assignee = worker or vendor
        view.assignees = [assignee["name"]] if assignee else []
        view.scheduled_time = (
            job["planned_at"].astimezone(mappers.BERLIN).strftime("%H:%M")
            if job["planned_at"]
            else None
        )
        if work["started_at"] and job["status"] in ("accepted", "blocked"):
            view.status, view.status_name = ("in_progress", "In progress")
    if (
        view.quote_required
        and job["status"] == "accepted"
        and job["unit_id"]
        and not (job["brief"] or {}).get("repair_outside_flat")
    ):
        from app.api.vendor import _consent_for, _live_stay
        from app.tickets.decisions import repair_authorized

        if repair_authorized(job):
            stay = await _live_stay(tx, job["unit_id"], job["planned_at"] or services.now())
            view.entry_required = stay is not None and await _consent_for(tx, job, stay) is None
    return view


def is_entry_consent_card(row: Row) -> bool:
    terms = row["decision"] or {}
    return (
        row["type"] == "decision"
        and row["kind"] == "guest_consent"
        and row["owner_type"] == "guest"
        and bool(row["reservation_id"])
        and row["owner_ref"] == row["reservation_id"]
        and row["case_id"] is not None
        and terms.get("consent_kind") == "entry"
        and isinstance(terms.get("for_ticket_id"), int)
        and isinstance(terms.get("vendor_id"), int)
        and isinstance(terms.get("repair_quote_update_id"), int)
        and isinstance(terms.get("visit_at"), str)
    )


async def entry_consent_card(tx: Tx, services: Services, row: Row) -> schema.GuestEntryConsent:
    from app.tickets.decisions import matches_repair_entry, repair_authorized

    terms = row["decision"]
    answer = (row["result"] or {}).get("answer")
    status = {
        "open": "pending",
        "decided": {"yes": "granted", "no": "declined"}.get(answer, "cancelled"),
        "expired": "expired",
    }.get(row["status"], "cancelled")
    updated_at = row["updated_at"]
    if status == "pending":
        job = await tx.get(db.tickets, terms["for_ticket_id"])
        if (
            job is None
            or job["status"] not in ("accepted", "blocked")
            or not repair_authorized(job)
            or not matches_repair_entry(job, row)
        ):
            status = "cancelled"
            if job:
                updated_at = max(updated_at, job["updated_at"])
        elif row["decide_by"] and services.now() >= row["decide_by"]:
            status = "expired"
            updated_at = row["decide_by"]
    vendor = await tx.get(db.vendors, terms["vendor_id"])
    return schema.GuestEntryConsent(
        decision_ticket_id=row["id"],
        reservation_resource_id=row["reservation_id"],
        case_id=str(row["case_id"]),
        job_ticket_id=terms["for_ticket_id"],
        vendor_name=vendor["name"] if vendor else None,
        visit_at=terms["visit_at"],
        question=terms.get("question") or row["title"],
        status=status,
        requested_at=mappers.iso(row["created_at"]),
        answered_at=mappers.iso(row["decided_at"]) if row["decided_at"] else None,
        answer=answer if answer in ("yes", "no") else None,
        updated_at=mappers.iso(updated_at),
        revision=1 if status == "pending" else 2,
    )


async def guest_entry_consents(tx: Tx, services: Services) -> list[schema.GuestEntryConsent]:
    rows = await tx.all(
        tx.select(
            db.tickets,
            db.tickets.c.type == "decision",
            db.tickets.c.kind == "guest_consent",
            db.tickets.c.owner_type == "guest",
            db.tickets.c.decision["repair_quote_update_id"].astext.is_not(None),
        ).order_by(db.tickets.c.id)
    )
    return [
        await entry_consent_card(tx, services, row) for row in rows if is_entry_consent_card(row)
    ]


async def bootstrap(services: Services) -> schema.BootstrapPayload:
    async with services.db.tx() as tx:
        state = await tx.get(db.sim_state, tx.org)
        snapshot_at = mappers.iso(state["snapshot_at"] if state else services.now())
        layers = {row["resource_id"]: row for row in await tx.all(tx.select(db.properties))}
        units = await tx.all(tx.select(db.units))
        stays = {row["resource_id"]: row for row in await tx.all(tx.select(db.reservations))}
        case_rows = await tx.all(
            tx.select(db.cases).order_by((db.cases.c.status == "open").desc(), db.cases.c.id.desc())
        )
        by_stay = {}
        for case in case_rows:
            if case["reservation_id"]:
                by_stay.setdefault(case["reservation_id"], case)
        threads = defaultdict(list)
        for row in await tx.all(
            tx.select(db.messages).order_by(db.messages.c.at, db.messages.c.id)
        ):
            if _visible(row, services.now()):
                threads[row["conversation_id"]].append(row)
        convs = await tx.all(tx.select(db.conversations).order_by(db.conversations.c.id))
        jobs = await tx.all(
            tx.select(db.tickets, db.tickets.c.type == "job").order_by(db.tickets.c.id)
        )
        job_updates = await vendor_job_updates(tx, [j["id"] for j in jobs])
        path = (
            Path(state["pack_path"])
            if state and state["pack_path"]
            else services.settings.pack_path
        )
        return schema.BootstrapPayload(
            snapshot_at=snapshot_at,
            units=[mappers.unit(row, layers) for row in units],
            smart_locks=[
                mappers.lock(row, snapshot_at) for row in await tx.all(tx.select(db.locks))
            ],
            access_codes=[
                mappers.access_code(row) for row in await tx.all(tx.select(db.access_codes))
            ],
            reservations=[mappers.reservation(row) for row in stays.values()],
            conversations=[
                mappers.conversation(
                    row,
                    threads[row["id"]],
                    stays.get(row["reservation_id"]),
                    by_stay.get(row["reservation_id"]),
                )
                for row in convs
                if row["counterpart_type"] == "guest"
            ],
            jobs=[await field_job(tx, services, row, job_updates[row["id"]]) for row in jobs],
            knowledge=[mappers.knowledge(row) for row in await tx.all(tx.select(db.knowledge))],
            people=[mappers.person(row) for row in await tx.all(tx.select(db.people))],
            emails=[mappers.email(row) for row in await tx.all(tx.select(db.emails))],
            situations=[
                schema.SituationRecord.model_validate(s.model_dump(mode="json", by_alias=True))
                for s in read_situations(path)
            ]
            if state
            else [],
            cases=[await case_record(tx, case) for case in case_rows],
            owner_approvals=await approvals(tx, layers),
            guest_entry_consents=await guest_entry_consents(tx, services),
            owner_messages=[
                schema.OwnerMessage(
                    id=mappers.external_id(msg),
                    owner_name=row["counterpart_ref"],
                    sender="owner" if msg["direction"] == "in" else "pm",
                    sender_name=msg["sender_name"] or "",
                    body=msg["text"],
                    sent_at=mappers.iso(msg["at"]),
                )
                for row in convs
                if row["counterpart_type"] in ("owner", "property_manager")
                for msg in threads[row["id"]]
            ],
            active_calls=[
                schema.CallSession.model_validate(row["body"])
                for row in await tx.all(
                    tx.select(
                        db.call_sessions,
                        db.call_sessions.c.status.in_(
                            (
                                "ringing",
                                "connecting",
                                "active_ai",
                                "handoff_ringing",
                                "active_human",
                            )
                        ),
                    )
                )
            ],
        )


async def approvals(tx: Tx, layers: dict[str, Row]) -> list[schema.OwnerApproval]:
    rows = await tx.all(
        tx.select(
            db.tickets,
            db.tickets.c.type == "decision",
            db.tickets.c.owner_type == "property_manager",
            db.tickets.c.status.in_(("open", "decided")),
        ).order_by(db.tickets.c.id)
    )
    return [await approval(tx, row, layers) for row in rows]


async def approval(tx: Tx, row: Row, layers: dict[str, Row] | None = None) -> schema.OwnerApproval:
    decision = row["decision"] or {}
    answer = row["result"] or {}
    if row["status"] == "open" and row["kind"] == "owner_consent":
        callback = await tx.first(
            tx.select(
                db.ticket_updates,
                db.ticket_updates.c.ticket_id == row["id"],
                db.ticket_updates.c.body["answer"].astext == "call_me",
            ).order_by(db.ticket_updates.c.id.desc())
        )
        if callback:
            answer = callback["body"]
    owner = await tx.get(db.people, row["owner_ref"])
    unit = await tx.get(db.units, row["unit_id"]) if row["unit_id"] else None
    property_id = (decision.get("property_ids") or [unit["property_id"] if unit else None])[0]
    prop = layers.get(property_id) if layers is not None else None
    if layers is None and property_id:
        prop = await tx.get(db.properties, property_id)
    case = await tx.get(db.cases, row["case_id"]) if row["case_id"] else None
    name = owner["name"] if owner else row["owner_ref"]
    contacts = (owner["raw"].get("contacts") or []) if owner else []
    status = {"yes": "approved", "no": "declined", "call_me": "call_requested"}.get(
        answer.get("answer"),
        "pending",
    )
    vendor_name = decision.get("vendor") or ""
    vendor_id = (decision.get("repair") or {}).get("vendor_id")
    if not vendor_name and vendor_id:
        vendor = await tx.get(db.vendors, vendor_id)
        vendor_name = vendor["name"] if vendor else ""
    return schema.OwnerApproval(
        id=str(row["id"]),
        owner_actor_sub=row["owner_ref"],
        property_id=property_id,
        owner_name=name,
        owner_contact=next((c["value"] for c in contacts if c.get("value")), ""),
        property_manager=(case["behind_person_name"] if case else None) or "",
        property_name=(prop["name"] if prop else None) or "",
        unit_resource_id=row["unit_id"] or "",
        unit_name=unit["name"] if unit else "",
        case_id=str(row["case_id"]) if row["case_id"] else "",
        title=row["title"],
        vendor=vendor_name,
        amount_eur=decision.get("amount_eur") or 0,
        budget_limit_eur=(decision.get("limits") or {}).get("consent_threshold_eur") or 0,
        summary=decision.get("quote_scope")
        or decision.get("why")
        or decision.get("question")
        or "",
        job_ticket_id=decision.get("for_ticket_id"),
        quote_ref=decision.get("quote_ref"),
        status=status,
        created_at=mappers.iso(row["created_at"]),
        decision_note=answer.get("note"),
    )
