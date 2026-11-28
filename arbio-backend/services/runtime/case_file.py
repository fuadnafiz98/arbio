from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from packages.domain.models import (
    BatonFact,
    CaseRecord,
    ChatMessage,
    Conversation,
    FieldJob,
    GuestConsent,
    OwedItem,
    Reservation,
    SmartLockDevice,
    utc_now_iso,
)
from services.inheritance.resolver import (
    FORBIDDEN_GUEST_KNOWLEDGE_IDS,
    ResolvedUnitContext,
    scrub_raw_credentials,
)


def _scrub_text(text: str) -> str:
    """Apply vault_guard.scrub_secrets_for_prompt (Hard Rule 3) + resolver fallback."""
    if not text:
        return text
    try:
        from services.interceptor.vault_guard import scrub_secrets_for_prompt

        cleaned = scrub_secrets_for_prompt(text)
    except Exception:
        cleaned = text
    return scrub_raw_credentials(cleaned)


def _scrub_structure(value: Any) -> Any:
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, list):
        return [_scrub_structure(item) for item in value]
    if isinstance(value, dict):
        return {k: _scrub_structure(v) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class ImmutableCaseFile:
    """Immutable, scrubbed, audience-isolated Case File snapshot for LLM reasoning."""

    audience: Literal["guest", "staff"]
    reservation_id: str
    unit_id: str
    case_id: str | None
    file_version: int
    rendered_prompt: str
    structured: dict[str, Any] = field(default_factory=dict)
    licensed_facts: list[dict[str, Any]] = field(default_factory=list)
    disputed_facts: list[dict[str, Any]] = field(default_factory=list)
    built_at: str = field(default_factory=utc_now_iso)


class CaseFileBuilder:
    """Builds immutable, code-rendered Case Files for Guest AI and Staff Copilot.

    Security Invariants:
      - Hard Rule 3: Runs ``scrub_secrets_for_prompt`` over every rendered string and
        structured value so raw access/keybox digits NEVER reach any LLM prompt.
      - Hard Rule 8: Enforces strict audience separation:
        * ``audience="guest"`` uses ``ResolvedUnitContext.to_guest_view()``, explicitly
          strips any ``ai_eligible=False`` or ``kne-8cce5f74aeba`` knowledge entries,
          excludes internal operational notes / owner private contacts, and never
          includes other guests' PII.
        * ``audience="staff"`` uses ``ResolvedUnitContext.to_staff_copilot_view()``
          for internal Staff Copilot cards while still scrubbing raw access digits.
      - T12 Fact Quarantine: Facts with ``status == "disputed"`` or ``status == "closed"``
        are strictly excluded from ``licensed_facts`` so neither the agent nor Claim Check
        can assert contradicted information as verified truth.
    """

    def __init__(self, max_recent_messages: int = 16) -> None:
        self._max_recent_messages = max_recent_messages

    def build(
        self,
        *,
        resolved_context: ResolvedUnitContext,
        reservation: Reservation,
        audience: Literal["guest", "staff"] = "guest",
        case: CaseRecord | None = None,
        conversation: Conversation | None = None,
        messages: list[ChatMessage] | None = None,
        smart_locks: list[SmartLockDevice] | None = None,
        field_jobs: list[FieldJob] | None = None,
        owed_items: list[OwedItem] | None = None,
        guest_consents: list[GuestConsent] | None = None,
        facts: list[BatonFact] | None = None,
    ) -> ImmutableCaseFile:
        # 1. Audience-projected unit context (Hard Rule 8)
        if audience == "guest":
            unit_view = resolved_context.to_guest_view()
            # Double defense: strip any forbidden or non-ai-eligible knowledge
            unit_view["knowledge"] = [
                k
                for k in unit_view.get("knowledge", [])
                if k.get("resourceId") not in FORBIDDEN_GUEST_KNOWLEDGE_IDS
                and k.get("aiEligible", True) is True
                and "internal" not in {str(t).strip().lower() for t in k.get("tags", [])}
            ]
        else:
            unit_view = resolved_context.to_staff_copilot_view()

        # 2. Partition facts into strictly LICENSED (current only) vs DISPUTED (quarantined)
        combined_facts: list[BatonFact] = []
        seen_fact_ids: set[str] = set()
        for src in (resolved_context.active_facts, facts or []):
            for f in src:
                if f.fact_id not in seen_fact_ids:
                    seen_fact_ids.add(f.fact_id)
                    combined_facts.append(f)

        licensed_facts: list[dict[str, Any]] = []
        disputed_facts: list[dict[str, Any]] = []
        for f in combined_facts:
            if audience == "guest" and f.is_credential:
                continue
            entry = {
                "factId": f.fact_id,
                "subjectId": f.subject_id,
                "attribute": f.attribute,
                "value": "[VAULT:CREDENTIAL]" if f.is_credential else _scrub_text(f.value),
                "sourceKind": f.source_kind,
                "sourceRef": f.source_ref,
                "status": f.status,
            }
            if f.status == "current":
                licensed_facts.append(entry)
            elif f.status == "disputed":
                disputed_facts.append(entry)
            # status == "closed" is omitted from licensed statements

        # Also drop disputed facts from unit_view["facts"] so guest view never treats them as licensed
        unit_view["facts"] = [
            f for f in unit_view.get("facts", []) if f.get("status", "current") == "current"
        ]

        # 3. Reservation view (strictly scoped to THIS reservation only)
        reservation_view: dict[str, Any] = {
            "reservationId": reservation.resource_id,
            "unitResourceId": reservation.unit_resource_id,
            "listingName": reservation.listing_name or resolved_context.unit_name,
            "channel": reservation.channel_name,
            "lifecycleState": reservation.lifecycle_state,
            "paymentState": reservation.payment_state,
            "arrivalDate": reservation.arrival_date,
            "departureDate": reservation.departure_date,
            "checkInTime": reservation.check_in_time,
            "checkOutTime": reservation.check_out_time,
            "guestName": reservation.guest.full_name,
            "preferredLanguage": reservation.guest.preferred_language,
            "composition": reservation.guest.composition.model_dump(by_alias=True),
            "guestNotes": _scrub_text(reservation.guest_notes or ""),
        }
        if audience == "staff":
            reservation_view["totalPrice"] = reservation.total_price
            reservation_view["totalPaid"] = reservation.total_paid
            reservation_view["guestEmail"] = reservation.guest.email
            reservation_view["guestPhone"] = reservation.guest.phone

        # 4. Smart locks telemetry (ZERO raw access codes!)
        relevant_locks = [
            {
                "resourceId": lk.resource_id,
                "name": lk.name,
                "provider": lk.provider,
                "deviceKind": lk.device_kind,
                "hasKeypad": lk.has_keypad,
                "status": lk.status,
                "batteryLevel": lk.battery_level,
                "lockState": lk.lock_state,
                "lastSeenAt": lk.last_seen_at,
            }
            for lk in (smart_locks or [])
            if lk.unit_resource_id == resolved_context.unit_id
            or (resolved_context.building_id and lk.building_id == resolved_context.building_id)
            or lk.resource_id in resolved_context.unit.lock_ids
        ]

        # 5. Active field jobs for this unit / reservation
        active_job_states = {"completed", "done", "cancelled", "canceled"}
        relevant_jobs = [
            {
                "jobId": job.job_id,
                "name": job.name,
                "department": job.department,
                "status": job.status,
                "statusName": job.status_name,
                "scheduledDate": job.scheduled_date,
                "scheduledTime": job.scheduled_time,
                "blocker": job.blocker,
                "notes": _scrub_text(job.notes or "") if audience == "staff" else "",
            }
            for job in (field_jobs or [])
            if (
                job.unit_resource_id == resolved_context.unit_id
                or job.reservation_resource_id == reservation.resource_id
            )
            and str(job.status).lower() not in active_job_states
        ]

        # 6. Open OwedItems (promises / obligations)
        open_owed = [
            {
                "id": item.id,
                "kind": item.kind,
                "owner": item.owner,
                "owedTo": item.owed_to,
                "summary": _scrub_text(item.summary),
                "dueAt": item.due_at,
                "status": item.status,
            }
            for item in (owed_items or [])
            if item.status in ("open", "at_risk")
            and (case is None or item.case_id == case.id)
        ]

        # 7. Active GuestConsents for this reservation
        active_consents = [
            {
                "id": c.id,
                "kind": c.kind,
                "windowFrom": c.window_from,
                "windowTo": c.window_to,
                "attendedOnly": c.attended_only,
                "termsSummary": _scrub_text(c.terms_summary),
                "sourceKind": c.source_kind,
                "status": c.status,
            }
            for c in (guest_consents or [])
            if c.reservation_resource_id == reservation.resource_id and c.status == "granted"
        ]

        # 8. Recent conversation messages
        msg_list = messages if messages is not None else (conversation.messages if conversation else [])
        recent_messages = [
            {
                "id": m.id,
                "direction": m.direction,
                "authorKind": m.author_kind,
                "sentBy": m.sent_by or ("Guest" if m.is_incoming else "Arbio"),
                "modality": m.modality,
                "language": m.language,
                "body": _scrub_text(m.body),
                "sentAt": m.sent_at,
                "attachments": [
                    {
                        "kind": a.kind,
                        "mimeType": a.mime_type,
                        "transcript": _scrub_text(a.transcript or "") if a.transcript else None,
                    }
                    for a in m.attachments
                ],
            }
            for m in msg_list[-self._max_recent_messages :]
        ]

        # 9. Case summary (sanitized by audience)
        case_view: dict[str, Any] | None = None
        if case is not None:
            case_view = {
                "caseId": case.id,
                "title": _scrub_text(case.title),
                "summary": _scrub_text(case.summary),
                "priority": case.priority,
                "status": case.status,
                "city": case.city,
                "guestFacingStatus": _scrub_text(case.guest_facing_status),
                "fileVersion": case.file_version,
                "hypotheses": [
                    {
                        "statement": _scrub_text(h.statement),
                        "confidence": h.confidence,
                        "status": h.status,
                    }
                    for h in case.hypotheses
                ],
            }
            if audience == "staff":
                case_view["ownerTeam"] = case.owner_team
                case_view["accountableLead"] = case.accountable_lead
                case_view["behindPerson"] = case.behind_person
                case_view["slaLabel"] = case.sla_label
                case_view["contradiction"] = _scrub_text(case.contradiction or "") or None
                case_view["aiNextMove"] = _scrub_text(case.ai_next_move)
                case_view["cumulativeSpendEur"] = case.cumulative_spend_eur
                case_view["safetyChecks"] = list(case.safety_checks)

        structured = _scrub_structure(
            {
                "audience": audience,
                "builtAt": utc_now_iso(),
                "reservation": reservation_view,
                "unit": unit_view,
                "case": case_view,
                "smartLocks": relevant_locks,
                "activeFieldJobs": relevant_jobs,
                "openOwedItems": open_owed,
                "activeGuestConsents": active_consents,
                "licensedFacts": licensed_facts,
                "disputedAttributes": [d["attribute"] for d in disputed_facts],
                "recentMessages": recent_messages,
            }
        )

        rendered = self._render_prompt(
            audience=audience,
            structured=structured,
            disputed_facts=disputed_facts,
        )
        # Final belt-and-suspenders HR3 scrub across the entire rendered Case File
        rendered = _scrub_text(rendered)

        return ImmutableCaseFile(
            audience=audience,
            reservation_id=reservation.resource_id,
            unit_id=resolved_context.unit_id,
            case_id=case.id if case else None,
            file_version=case.file_version if case else 1,
            rendered_prompt=rendered,
            structured=structured,
            licensed_facts=list(structured["licensedFacts"]),
            disputed_facts=_scrub_structure(disputed_facts),
            built_at=structured["builtAt"],
        )

    def _render_prompt(
        self,
        *,
        audience: Literal["guest", "staff"],
        structured: dict[str, Any],
        disputed_facts: list[dict[str, Any]],
    ) -> str:
        rsv = structured["reservation"]
        unit = structured["unit"]
        case = structured["case"]
        locks = structured["smartLocks"]
        jobs = structured["activeFieldJobs"]
        owed = structured["openOwedItems"]
        consents = structured["activeGuestConsents"]
        licensed = structured["licensedFacts"]
        recent = structured["recentMessages"]

        lines: list[str] = [
            f"=== BATON IMMUTABLE CASE FILE (AUDIENCE: {audience.upper()}) ===",
            f"Built At: {structured['builtAt']}",
            "",
            "[RESERVATION]",
            (
                f"- Reservation: {rsv['reservationId']} | Guest: {rsv['guestName']} "
                f"| Lang: {rsv['preferredLanguage']} | Channel: {rsv['channel']}"
            ),
            (
                f"- Stay: {rsv['arrivalDate']} ({rsv['checkInTime']}) -> "
                f"{rsv['departureDate']} ({rsv['checkOutTime']}) | State: {rsv['lifecycleState']} / {rsv['paymentState']}"
            ),
            f"- Guests: {json.dumps(rsv['composition'], ensure_ascii=False)}",
        ]
        if rsv.get("guestNotes"):
            lines.append(f"- Guest Notes: {rsv['guestNotes']}")

        lines.extend(
            [
                "",
                "[UNIT & 4-LAYER CONTEXT]",
                (
                    f"- Unit: {unit.get('unitName')} ({unit.get('unitId')}) | "
                    f"City: {unit.get('city') or unit.get('lineage', {}).get('cityName', '')} | "
                    f"Address: {unit.get('address', '')}"
                ),
            ]
        )

        # Amenities (explicitly highlight any out_of_order / broken amenities so T11 is respected)
        amenities = unit.get("amenities") or []
        if amenities:
            am_parts = []
            for am in amenities:
                status = am.get("status", "operational")
                note = f" ({am['notes']})" if am.get("notes") else ""
                am_parts.append(f"{am.get('name')}: {status}{note}")
            lines.append("- Amenities: " + "; ".join(am_parts))

        if unit.get("wifi"):
            lines.append(f"- WiFi: {json.dumps(unit['wifi'], ensure_ascii=False)}")

        if unit.get("checkInSteps"):
            lines.append("- Check-in Steps (codes vaulted):")
            for step in unit["checkInSteps"]:
                lines.append(f"  * [{step.get('layer')}] {step.get('title')}: {step.get('instructions')}")

        if audience == "staff":
            if unit.get("buildingSystems"):
                lines.append(
                    f"- Building Systems: {json.dumps(unit['buildingSystems'], ensure_ascii=False)}"
                )
            if unit.get("ownerRule"):
                lines.append(f"- Owner Rule: {json.dumps(unit['ownerRule'], ensure_ascii=False)}")
            if unit.get("operationalNotes"):
                lines.append("- Operational Notes:")
                for note in unit["operationalNotes"]:
                    lines.append(f"  * {note}")

        if unit.get("knowledge"):
            lines.append("- Relevant Knowledge:")
            for k in unit["knowledge"][:8]:
                snippet = str(k.get("bodyMarkdown") or "").strip().replace("\n", " ")[:320]
                lines.append(f"  * [{k.get('resourceId')}] {k.get('title')}: {snippet}")

        lines.append("")
        lines.append("[SMART LOCKS TELEMETRY]")
        if locks:
            for lk in locks:
                batt = f"{lk['batteryLevel']}%" if lk.get("batteryLevel") is not None else "n/a"
                lines.append(
                    f"- {lk['name']} ({lk['resourceId']}): status={lk['status']}, "
                    f"battery={batt}, lockState={lk.get('lockState')}, keypad={lk.get('hasKeypad')}"
                )
        else:
            lines.append("- None linked.")

        if case:
            lines.extend(
                [
                    "",
                    "[ACTIVE CASE]",
                    (
                        f"- Case: {case['caseId']} (v{case['fileVersion']}) | "
                        f"Priority: {case['priority']} | Status: {case['status']}"
                    ),
                    f"- Title: {case['title']}",
                    f"- Summary: {case['summary']}",
                ]
            )
            if case.get("guestFacingStatus"):
                lines.append(f"- Guest-Facing Status: {case['guestFacingStatus']}")
            if audience == "staff":
                lines.append(
                    f"- Owner Team: {case.get('ownerTeam')} | Lead: {case.get('accountableLead')} "
                    f"| Behind: {case.get('behindPerson')} | Spend: €{case.get('cumulativeSpendEur', 0)}"
                )
                if case.get("contradiction"):
                    lines.append(f"- CONTRADICTION: {case['contradiction']}")

        lines.append("")
        lines.append("[ACTIVE FIELD JOBS]")
        if jobs:
            for job in jobs:
                blocker = f" | BLOCKER: {job['blocker']}" if job.get("blocker") else ""
                lines.append(
                    f"- Job #{job['jobId']} ({job['department']}): {job['name']} "
                    f"[{job['statusName']}] {job.get('scheduledDate') or ''} {job.get('scheduledTime') or ''}{blocker}"
                )
        else:
            lines.append("- None active.")

        lines.append("")
        lines.append("[OPEN OWED ITEMS / PROMISES]")
        if owed:
            for item in owed:
                lines.append(
                    f"- ({item['status']}) {item['summary']} | owner={item['owner']} "
                    f"| owed_to={item['owedTo']} | due={item['dueAt']}"
                )
        else:
            lines.append("- None open.")

        lines.append("")
        lines.append("[ACTIVE GUEST CONSENTS]")
        if consents:
            for c in consents:
                lines.append(
                    f"- {c['kind']} ({c['sourceKind']}): {c['termsSummary']} "
                    f"[{c.get('windowFrom') or ''}..{c.get('windowTo') or ''}] attended_only={c['attendedOnly']}"
                )
        else:
            lines.append("- None recorded (ask guest via structured consent before apartment entry or move).")

        lines.append("")
        lines.append("[LICENSED FACTS — SAFE TO CITE]")
        if licensed:
            for f in licensed:
                lines.append(
                    f"- {f['attribute']} = {f['value']} (source={f['sourceKind']}:{f['sourceRef']})"
                )
        else:
            lines.append("- Use only verified reservation/unit/knowledge/tool facts above.")

        if disputed_facts:
            lines.append("")
            lines.append("[DISPUTED / QUARANTINED ATTRIBUTES — DO NOT ASSERT AS FACT]")
            for d in disputed_facts:
                lines.append(f"- DO NOT ASSERT `{d['attribute']}` (contradicted / under verification).")

        lines.append("")
        lines.append("[RECENT CONVERSATION]")
        if recent:
            for m in recent:
                lines.append(f"- [{m['sentAt']}] {m['sentBy']} ({m['modality']}): {m['body']}")
        else:
            lines.append("- No prior messages.")

        lines.extend(
            [
                "",
                "[HARD RULES]",
                "- HR1: On health, asthma, mold, gas, fire, or danger, immediately give emergency number (Berlin 112 / Vienna 122, 144, 112) and escalate to a human.",
                "- HR2: Never enter an occupied flat without recorded GuestConsent.",
                "- HR3: NEVER output raw access/keybox digits; use vaulted delivery actions only.",
                "- HR7: Never assert out-of-order amenities as working, never assert disputed facts, never make vague promises like 'shortly' or 'soon' without a concrete timestamp/owner.",
                "- HR8: Never mention other guests, other reservations, or internal-only staff notes.",
            ]
        )
        return "\n".join(lines)


__all__ = ["CaseFileBuilder", "ImmutableCaseFile"]
