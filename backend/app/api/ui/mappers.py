"""Translate persisted engine data into the browser's camelCase contract."""

import re
from collections.abc import Iterable
from datetime import date, datetime

from app.api.ui import schema
from app.db.session import Row
from app.feedback.reply import flaggable
from app.planning.demand import work_notes
from app.routing.leak import LEAK_ASSESSMENT
from app.tickets.decisions import repair_authorized
from app.timeutil import DEFAULT_ZONE as BERLIN


def iso(value: datetime | date | str | None) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else value.isoformat()


def external_id(row: Row) -> str:
    return str(row["pack_id"] or row["id"])


def steps(raw: dict, layer: str) -> Iterable[schema.CheckInStep]:
    for step in sorted(
        (raw.get("accessInfo") or {}).get("checkInSteps") or [],
        key=lambda step: step.get("order") or 0,
    ):
        lock = step.get("lock") or {}
        instructions = [
            step.get("description"),
            *(method.get("instructions") for method in step.get("accessMethods") or []),
        ]
        code = lock.get("defaultCode")
        yield schema.CheckInStep(
            layer=layer,
            title=step.get("name") or step.get("title") or "Access step",
            instructions=" ".join(part.strip() for part in instructions if part),
            smart_lock_resource_id=lock.get("smartLockResourceId")
            or step.get("smartLockResourceId"),
            code=code if isinstance(code, str) and code.startswith("vault:") else None,
        )


def unit(row: Row, layers: dict[str, Row]) -> schema.ArbioUnit:
    raw = row["raw"]
    profile = raw.get("profile") or {}
    prop = layers.get(row["property_id"])
    building = layers.get(row["building_id"])
    city = "Vienna" if row["city"] == "Wien" else row["city"] or ""
    wifi = profile.get("wifiDetails") or {}
    password = wifi.get("password")
    check_in_steps = list(steps(prop["raw"], "property")) if prop else []
    if building:
        check_in_steps.extend(steps(building["raw"], "building"))
    check_in_steps.extend(steps(raw, "unit"))
    return schema.ArbioUnit(
        resource_id=row["resource_id"],
        pms_id=raw.get("pmsId", ""),
        parent_pms_id=raw.get("parent", ""),
        name=row["name"],
        headline=profile.get("headline") or "",
        sku=raw.get("sku") or "",
        city=city,
        property_name=prop["name"] or "" if prop else "",
        building_id=row["building_id"],
        building_name=building["name"] or "" if building else "",
        address=city,
        bedrooms=raw.get("bedrooms") or 0,
        bathrooms=raw.get("bathrooms") or 1,
        max_occupancy=raw.get("maxOccupancy") or 2,
        avg_rating=raw.get("avgRating") or 0,
        floor=profile.get("floor") or 0,
        area=profile.get("area") or 0,
        location_in_building=profile.get("locationInBuilding") or "",
        max_pets_allowed=raw.get("maxPetsAllowed") or 0,
        max_infants_allowed=raw.get("maxInfantsAllowed") or 0,
        wifi=schema.WifiInfo(
            network_name=wifi.get("ssid"),
            ssid=wifi.get("ssid"),
            password=password
            if isinstance(password, str) and password.startswith("vault:")
            else None,
            notes=" — ".join(
                wifi[key].strip() for key in ("routerLocation", "instructions") if wifi.get(key)
            )
            or None,
        )
        if wifi.get("ssid") or password
        else None,
        check_in_steps=check_in_steps,
        lock_ids=list(
            dict.fromkeys(
                step.smart_lock_resource_id
                for step in check_in_steps
                if step.smart_lock_resource_id
            )
        ),
        amenities=[
            schema.AmenityItem(
                name=item.get("name") or "Amenity",
                status=item.get("status") or "operational",
                notes=item.get("statusNote") or item.get("notes"),
            )
            for item in raw.get("equipmentAndAmenities") or []
        ],
        house_rules=raw.get("houseRules") or {},
        operational_notes=(raw.get("operationalInfo") or {}).get("notes") or "",
    )


def reservation(row: Row) -> schema.Reservation:
    raw = row["raw"]
    guest = raw.get("guest") or {}
    pricing = raw.get("pricing") or {}
    ops = raw.get("operationalData") or {}
    return schema.Reservation(
        resource_id=row["resource_id"],
        unit_resource_id=row["unit_id"],
        listing_name=raw.get("listingName") or "",
        channel_name=row["channel"] or "direct",
        lifecycle_state=row["lifecycle_state"],
        payment_state=row["payment_state"] or "paid",
        arrival_date=iso(row["arrival_date"]),
        departure_date=iso(row["departure_date"]),
        check_in_time=row["check_in_time"] or "15:00",
        check_out_time=row["check_out_time"] or "10:00",
        total_price=row["total_price"] or 0,
        total_paid=row["total_paid"] or 0,
        guest=schema.GuestInfo(
            full_name=row["guest_name"] or "Guest",
            email=row["guest_email"] or "",
            phone=row["guest_phone"] or "",
            country=guest.get("country") or "",
            preferred_language=row["language"] or "en",
            composition=schema.GuestComposition.model_validate(guest.get("composition") or {}),
        ),
        guest_notes=ops.get("guestNotes"),
        invoice_to=ops.get("invoiceTo"),
        nightly_rate=pricing.get("nightlyRate"),
        extras=pricing.get("extras") or [],
    )


def lock(row: Row, snapshot_at: str = "") -> schema.SmartLockDevice:
    raw = row["raw"]
    return schema.SmartLockDevice(
        resource_id=row["resource_id"],
        name=row["name"],
        provider=row["provider"] or "vendor_b",
        unit_resource_id=row["unit_id"],
        building_id=row["scope_id"] if row["scope_type"] == "building" else None,
        external_id=raw.get("externalId") or "",
        type=raw.get("type") or "smart_lock",
        device_kind=row["kind"] or "lock",
        has_keypad=raw.get("hasKeypad", True),
        status=row["status"] or "online",
        battery_level=row["battery"],
        lock_state=row["lock_state"],
        last_seen_at=iso(row["last_seen_at"]) or snapshot_at,
    )


def access_code(row: Row) -> schema.AccessCode:
    return schema.AccessCode(
        resource_id=row["resource_id"],
        smart_lock_resource_id=row["lock_id"],
        reservation_resource_id=row["reservation_id"] or "",
        code=row["handle"],
        valid_from=iso(row["valid_from"]),
        valid_until=iso(row["valid_until"]),
        status=row["status"] or "active",
    )


def knowledge(row: Row) -> schema.KnowledgeEntry:
    raw = row["raw"]
    return schema.KnowledgeEntry(
        resource_id=row["resource_id"],
        status=raw.get("status") or "published",
        ai_eligible=raw.get("aiEligible", True),
        title=row["title"],
        body_markdown=row["body"],
        tags=row["tags"],
        created_by=row["created_by"],
        created_at=iso(row["created_at"]),
        links=row["links"],
    )


def person(row: Row) -> schema.PersonRecord:
    return schema.PersonRecord.model_validate(row["raw"])


def email(row: Row) -> schema.OpsEmail:
    return schema.OpsEmail.model_validate(
        {
            **row["raw"],
            "subject": row["subject"],
            "body": row["body"],
            "read": row["status"] == "read",
        }
    )


def job_log(
    entry_id: str,
    at: str,
    actor: str,
    note: str | None,
    photos: Iterable[str],
) -> schema.CaseTimelineItem | None:
    attachments = [
        schema.ProofAttachment(
            id=f"{entry_id}-{index}",
            filename=f"Work photo {index + 1}",
            url=url.replace("/uploads/", "/ui/media/", 1),
        )
        for index, url in enumerate(photos)
        if isinstance(url, str) and re.fullmatch(r"/api/v1/uploads/[\w-]+", url)
    ]
    if not note and not attachments:
        return None
    return schema.CaseTimelineItem(
        id=entry_id,
        at=at,
        actor=actor,
        kind="team",
        text=note or "Work photo submitted",
        attachments=attachments,
    )


def job(row: Row, updates: Iterable[Row] = ()) -> schema.FieldJob:
    logs = []
    for entry in updates:
        body = entry["body"]
        log = job_log(
            f"job-{row['id']}-update-{entry['id']}",
            iso(entry["at"]),
            entry["by"],
            body.get("note"),
            body.get("photos") or [],
        )
        if log:
            logs.append(log)
    for index, item in enumerate(row["proof"] or []):
        if item.get("kind") not in ("photo", "staff_note"):
            continue
        log = job_log(
            f"job-{row['id']}-proof-{index}",
            iso(item.get("at") or row["updated_at"]),
            item.get("by") or "Field team",
            item.get("note"),
            item.get("urls") or [item.get("url")],
        )
        if log:
            logs.append(log)
    brief = row["brief"]
    pack = brief.get("pack") or {}
    quote = brief.get("quote") or {}
    planned = row["planned_at"].astimezone(BERLIN) if row["planned_at"] else None
    result = row["result"] or {}
    status = {"proven": "finished", "closed": "finished", "accepted": "in_progress"}.get(
        row["status"], row["status"]
    )
    unchanged = row["source"] == "pack" and row["status"] == (
        "proven"
        if pack.get("status") == "finished"
        else "accepted"
        if pack.get("scheduledDate")
        else "blocked"
    )
    if unchanged and pack.get("status"):
        status = pack["status"]
    return schema.FieldJob(
        ticket_id=row["id"],
        case_id=str(row["case_id"]) if row["case_id"] else None,
        vendor_id=int(row["owner_ref"])
        if row["owner_type"] == "vendor" and str(row["owner_ref"]).isdigit()
        else None,
        raw_status=row["status"],
        proof_type=row["proof_type"],
        quote_required=bool(brief.get("quote_required")),
        assessment_only=row["kind"] == LEAK_ASSESSMENT and not repair_authorized(row),
        approved_quote_decision_id=quote.get("decision_ticket_id")
        if quote.get("status") == "approved" and repair_authorized(row)
        else None,
        cost_estimate_eur=row["cost_estimate_eur"],
        budget_ceiling_eur=row["budget_ceiling_eur"],
        proof_logs=logs,
        job_id=row["pack_job_id"] or 100000 + row["id"],
        purpose_key=row["goal_key"],
        listing_external_id=pack.get("listingExternalId") or "",
        unit_resource_id=row["unit_id"] or "",
        reservation_resource_id=row["reservation_id"],
        name=row["title"],
        department=pack.get("department") or row["trade"] or "maintenance",
        status=status,
        status_name=(pack.get("statusName") if unchanged else None)
        or status.replace("_", " ").capitalize(),
        scheduled_date=planned.date().isoformat() if planned else None,
        scheduled_time=pack.get("scheduledTime")
        if unchanged
        else planned.strftime("%H:%M")
        if planned
        else None,
        finished_at=result.get("finished_at")
        or (iso(row["updated_at"] if status == "finished" else None) or None),
        assignees=pack.get("assignees") or ([row["accepted_by"]] if row["accepted_by"] else []),
        notes=work_notes(brief),
        checklist=[
            item if isinstance(item, dict) else {"label": item, "done": status == "finished"}
            for item in brief.get("checklist") or []
        ],
        already_checked=brief.get("already_checked") or [],
        blocker=result.get("blocked_on") or brief.get("blocker"),
        offer_generation=max(1, row["offer_count"]),
    )


def attachment(raw: dict, index: int) -> schema.MessageAttachment:
    mime = (
        raw.get("mime_type") or raw.get("mimeType") or raw.get("mime") or "application/octet-stream"
    )
    kind = {"image": "image", "audio": "audio"}.get(mime.split("/")[0], "document")
    return schema.MessageAttachment(
        id=str(raw.get("id") or index),
        kind=raw.get("kind") or kind,
        url=(raw.get("url") or "").replace("/api/v1/uploads/", "/api/v1/ui/media/", 1)
        if (raw.get("url") or "").startswith("/api/v1/uploads/")
        else raw.get("url") or "",
        mime_type=mime,
        filename=raw.get("filename") or raw.get("description"),
        duration_ms=raw.get("durationMs"),
        transcript=raw.get("transcript"),
        metadata=raw.get("metadata") or {},
    )


def message(row: Row, conv: Row) -> schema.ChatMessage:
    incoming = row["direction"] == "in"
    sender = {
        "guest": "guest",
        "automation": "auto_reply",
        "agent": "agent",
        "staff": "human_staff",
    }.get(row["sender_type"], "system")
    files = [
        attachment(raw, i) for i, raw in enumerate(row["attachments"]) if isinstance(raw, dict)
    ]
    modality = row["modality"] or ("photo" if any(a.kind == "image" for a in files) else "text")
    if modality == "call_summary":
        modality = "audio_call_transcript"
    status = row["delivery_status"]
    if status == "received":
        status = "delivered"
    elif status == "sent":
        status = "submitted"
    elif status == "read":
        status = "guest_acknowledged"
    if status not in schema.DeliveryStatus.__args__:
        status = "delivery_unknown"
    return schema.ChatMessage(
        id=external_id(row),
        conversation_id=external_id(conv),
        reservation_resource_id=conv["reservation_id"] or "",
        body=row["text"],
        is_incoming=incoming,
        direction="incoming" if incoming else "outgoing",
        modality=modality,
        author_kind=sender,
        reply_feedback_id=str(row["id"]) if flaggable(row) else None,
        sent_by=row["sender_name"],
        language=row["language"] or "en",
        attachments=files,
        delivery_status=status,
        sent_at=iso(row["at"]),
    )


def conversation(
    row: Row, thread: list[Row], stay: Row | None, case: Row | None
) -> schema.Conversation:
    pack = row["pack_metadata"]
    read_at = row["staff_read_at"]
    read_id = row["staff_read_message_id"] or 0
    unread_message_count = sum(
        1
        for m in thread
        if m["direction"] == "in" and (m["source"] != "pack" or read_at) and m["id"] > read_id
    )
    latest = thread[-1] if thread else None
    latest_at = pack.get("latestActivityAt") if latest and latest["source"] == "pack" else None
    return schema.Conversation(
        id=external_id(row),
        reservation_resource_id=row["reservation_id"] or "",
        channel=row["channel"] or "direct",
        recipient_name=pack.get("recipientName")
        or (stay["guest_name"] if stay else None)
        or row["counterpart_ref"],
        has_unread_messages=bool(unread_message_count)
        or (not read_at and bool(pack.get("hasUnreadMessages"))),
        unread_message_count=unread_message_count,
        speaker="human_staff" if case and case["mode"] == "person" else "ai",
        speaker_pinned=bool(case and case["mode"] == "person"),
        latest_interaction_id=external_id(latest) if latest else None,
        latest_activity_at=latest_at or iso(latest["at"] if latest else row["created_at"]),
        messages=[message(item, row) for item in thread],
    )


def team(value: str | None) -> schema.TeamName:
    value = value or ""
    for prefix, label in (
        ("property_management", "Property Management"),
        ("guest_experience", "Guest Experience"),
        ("central_ops", "Central Ops"),
        ("finops", "FinOps"),
        ("clean", "Cleaning Partner"),
        ("maintenance", "Maintenance"),
    ):
        if value.lower().replace(" ", "_").startswith(prefix):
            return label
    return "Guest Communication"
