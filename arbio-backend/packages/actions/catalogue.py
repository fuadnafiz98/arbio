from __future__ import annotations

from typing import Any

from packages.actions.schemas import ActionGroup, ActionSpec

# Explicitly forbidden actions — rejected immediately at Step 1 of FrameGate.
FORBIDDEN_ACTIONS: frozenset[str] = frozenset(
    {
        "book_hotel",
        "execute_refund",
        "message_owner_directly",
    }
)

# Gemini Live voice agent subset (9 NON_BLOCKING function declarations)
LIVE_VOICE_ACTIONS: tuple[str, ...] = (
    "check_lock_health",
    "send_vault_credential",
    "dispatch_backup_keybox",
    "report_visual_finding",
    "web_ground_local_fact",
    "create_job",
    "ask_guest_buttons",
    "request_owner_consent",
    "get_resolved_unit",
)


def _obj_schema(
    properties: dict[str, dict[str, Any]],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": properties,
        "required": required or [],
    }


_ACTION_SPECS: tuple[ActionSpec, ...] = (
    # ------------------------------------------------------------------
    # Group 1: Read (11 actions)
    # ------------------------------------------------------------------
    ActionSpec(
        name="get_resolved_unit",
        group="read",
        description="Resolve unit details across city -> property -> building -> unit inheritance layers for the given audience.",
        live_voice_enabled=True,
        required_params=("unit_id",),
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Arbio unit resource ID (e.g. unt-04d1cfc2733a)."},
                "audience": {
                    "type": "STRING",
                    "description": "Target audience (guest, staff, owner, partner, internal).",
                    "enum": ["guest", "staff", "owner", "partner", "internal"],
                },
            },
            required=["unit_id"],
        ),
    ),
    ActionSpec(
        name="get_stay",
        group="read",
        description="Fetch reservation, guest composition, stay dates, check-in/out times, and payment state.",
        required_params=("reservation_id",),
        json_schema=_obj_schema(
            {"reservation_id": {"type": "STRING", "description": "Reservation resource ID."}},
            required=["reservation_id"],
        ),
    ),
    ActionSpec(
        name="get_jobs",
        group="read",
        description="List cleaning and maintenance field jobs for a unit, reservation, or status.",
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Optional unit resource ID."},
                "reservation_id": {"type": "STRING", "description": "Optional reservation resource ID."},
                "status": {"type": "STRING", "description": "Optional job status filter."},
            }
        ),
    ),
    ActionSpec(
        name="get_lock_state",
        group="read",
        description="Read smart lock telemetry (status, battery level, lock state) without exposing raw access codes.",
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Unit resource ID."},
                "lock_id": {"type": "STRING", "description": "Smart lock resource ID."},
            }
        ),
    ),
    ActionSpec(
        name="get_live_roster",
        group="read",
        description="Fetch live staff, on-call team members, and partner availability by city or team.",
        json_schema=_obj_schema(
            {
                "city": {"type": "STRING", "description": "Optional city filter (Berlin or Wien)."},
                "team": {"type": "STRING", "description": "Optional team or role filter."},
            }
        ),
    ),
    ActionSpec(
        name="search_knowledge",
        group="read",
        description="Search published Arbio knowledge base articles, strictly filtering out ai_eligible=False entries for guest audience.",
        json_schema=_obj_schema(
            {
                "query": {"type": "STRING", "description": "Search query text."},
                "unit_id": {"type": "STRING", "description": "Optional unit resource ID."},
                "city": {"type": "STRING", "description": "Optional city name."},
                "audience": {"type": "STRING", "description": "Audience scope (guest/staff/internal)."},
            }
        ),
    ),
    ActionSpec(
        name="get_related_cases",
        group="read",
        description="Fetch open and historical operational cases linked to a unit, building, or reservation.",
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Optional unit resource ID."},
                "reservation_id": {"type": "STRING", "description": "Optional reservation resource ID."},
            }
        ),
    ),
    ActionSpec(
        name="find_replacement_units",
        group="read",
        description="Find available replacement units checking half-open occupancy [arrival, departure), active calendar holds, and guest/infant/pet capacity.",
        required_params=("start_date", "end_date"),
        json_schema=_obj_schema(
            {
                "start_date": {"type": "STRING", "description": "Check-in date YYYY-MM-DD."},
                "end_date": {"type": "STRING", "description": "Check-out date YYYY-MM-DD."},
                "city": {"type": "STRING", "description": "City (Berlin or Vienna/Wien)."},
                "number_of_guests": {"type": "INTEGER", "description": "Total guests."},
                "infants": {"type": "INTEGER", "description": "Number of infants."},
                "pets": {"type": "INTEGER", "description": "Number of pets."},
                "exclude_unit_id": {"type": "STRING", "description": "Current unit ID to exclude."},
            },
            required=["start_date", "end_date"],
        ),
    ),
    ActionSpec(
        name="simulate_schedule_ripple",
        group="read",
        description="Simulate same-day turnover, cleaner shift bounds, and travel-buffer ripple for a checkout or check-in time change.",
        required_params=("unit_id", "target_date"),
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Unit resource ID."},
                "target_date": {"type": "STRING", "description": "Date YYYY-MM-DD."},
                "new_checkout_time": {"type": "STRING", "description": "Requested checkout HH:MM."},
                "new_checkin_time": {"type": "STRING", "description": "Requested check-in HH:MM."},
            },
            required=["unit_id", "target_date"],
        ),
    ),
    ActionSpec(
        name="check_lock_health",
        group="read",
        description="Inspect smart lock online status, keypad reachability, and battery health for a unit or lock device.",
        live_voice_enabled=True,
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Arbio unit resource ID."},
                "lock_id": {"type": "STRING", "description": "Optional smart lock resource ID."},
            }
        ),
    ),
    ActionSpec(
        name="web_ground_local_fact",
        group="read",
        description="Search live public web sources via Tavily for local Berlin/Vienna facts (emergency pharmacy, transit, luggage lockers, public holidays).",
        live_voice_enabled=True,
        required_params=("query",),
        json_schema=_obj_schema(
            {
                "query": {"type": "STRING", "description": "Local factual search query."},
                "city": {"type": "STRING", "description": "Optional city context (Berlin or Vienna)."},
                "max_results": {"type": "INTEGER", "description": "Maximum search results (1-5)."},
            },
            required=["query"],
        ),
    ),
    # ------------------------------------------------------------------
    # Group 2: Communicate (5 actions)
    # ------------------------------------------------------------------
    ActionSpec(
        name="send_guest_message",
        group="communicate",
        description="Send a written message to the guest after passing the 6-stage Outbound Interceptor and vault egress swap.",
        side_effect=True,
        outbound_guest_message=True,
        required_params=("body",),
        json_schema=_obj_schema(
            {
                "body": {"type": "STRING", "description": "Message text (use vault:<handle> instead of raw codes)."},
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
                "language": {"type": "STRING", "description": "ISO language code."},
            },
            required=["body"],
        ),
    ),
    ActionSpec(
        name="ask_guest_buttons",
        group="communicate",
        description="Send structured interactive choice/consent buttons to the guest (e.g. entry consent window or relocation confirmation).",
        side_effect=True,
        outbound_guest_message=True,
        live_voice_enabled=True,
        required_params=("prompt",),
        json_schema=_obj_schema(
            {
                "prompt": {"type": "STRING", "description": "Question or consent prompt for the guest."},
                "options": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Button labels presented to the guest.",
                },
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
                "consent_kind": {
                    "type": "STRING",
                    "description": "Optional consent type (entry, move, fallback_booking, contact).",
                },
            },
            required=["prompt", "options"],
        ),
    ),
    ActionSpec(
        name="ask_partner",
        group="communicate",
        description="Send an operational message to an approved service partner (cleaning or licensed technician).",
        side_effect=True,
        required_params=("message",),
        json_schema=_obj_schema(
            {
                "partner_id": {"type": "STRING", "description": "Partner person/team ID."},
                "partner": {"type": "STRING", "description": "Partner name."},
                "message": {"type": "STRING", "description": "Operational instructions for partner."},
                "unit_id": {"type": "STRING", "description": "Unit resource ID."},
            },
            required=["message"],
        ),
    ),
    ActionSpec(
        name="place_bounded_call",
        group="communicate",
        description="Place a time-bounded outbound operational phone call to an approved partner or on-call staff.",
        side_effect=True,
        required_params=("purpose",),
        json_schema=_obj_schema(
            {
                "target_id": {"type": "STRING", "description": "Target person/partner ID."},
                "target_name": {"type": "STRING", "description": "Target display name."},
                "purpose": {"type": "STRING", "description": "Concise purpose of the bounded call."},
                "max_duration_sec": {"type": "INTEGER", "description": "Max call duration in seconds."},
            },
            required=["purpose"],
        ),
    ),
    ActionSpec(
        name="draft_owner_dossier",
        group="communicate",
        description="Prepare an owner approval dossier for Property Management (sending to owner restricted strictly to Property Management team under HR8).",
        side_effect=True,
        owner_facing=True,
        required_params=("owner_id", "summary"),
        json_schema=_obj_schema(
            {
                "owner_id": {"type": "STRING", "description": "Owner person ID."},
                "unit_id": {"type": "STRING", "description": "Unit resource ID."},
                "summary": {"type": "STRING", "description": "Dossier summary with quote, urgency, and impact."},
                "vendor": {"type": "STRING", "description": "Vendor or technician name."},
                "amount_eur": {"type": "NUMBER", "description": "Estimated spend in EUR."},
                "send": {"type": "BOOLEAN", "description": "Whether to send dossier to owner (PM only)."},
            },
            required=["owner_id", "summary"],
        ),
    ),
    # ------------------------------------------------------------------
    # Group 3: Work & Diagnosis (8 actions)
    # ------------------------------------------------------------------
    ActionSpec(
        name="create_job",
        group="work",
        description="Create a cleaning, field-ops, or licensed technician job (subject to VoI, HR2 entry consent, HR5 owner spend cap, and HR9 partner scope).",
        side_effect=True,
        live_voice_enabled=True,
        required_params=("unit_id", "name"),
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Arbio unit resource ID."},
                "name": {"type": "STRING", "description": "Concise job title."},
                "department": {"type": "STRING", "description": "Department (maintenance, cleaning, field_ops)."},
                "purpose_key": {"type": "STRING", "description": "Deduplication key for job purpose."},
                "scheduled_date": {"type": "STRING", "description": "Scheduled date YYYY-MM-DD."},
                "scheduled_time": {"type": "STRING", "description": "Scheduled time HH:MM."},
                "assignees": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Assigned technician or staff names/IDs.",
                },
                "notes": {"type": "STRING", "description": "Detailed job instructions."},
                "requires_entry": {"type": "BOOLEAN", "description": "Whether the job requires entering the apartment."},
            },
            required=["unit_id", "name"],
        ),
    ),
    ActionSpec(
        name="update_job",
        group="work",
        description="Update an existing field job status, schedule, notes, or assignees.",
        side_effect=True,
        required_params=("job_id",),
        json_schema=_obj_schema(
            {
                "job_id": {"type": "INTEGER", "description": "Existing field job ID."},
                "status": {"type": "STRING", "description": "Updated status."},
                "notes": {"type": "STRING", "description": "Additional notes."},
            },
            required=["job_id"],
        ),
    ),
    ActionSpec(
        name="hold_job",
        group="work",
        description="Place an active field job on hold pending consent, owner approval, or parts.",
        side_effect=True,
        required_params=("job_id",),
        json_schema=_obj_schema(
            {
                "job_id": {"type": "INTEGER", "description": "Existing field job ID."},
                "blocker": {"type": "STRING", "description": "Reason the job is held."},
            },
            required=["job_id"],
        ),
    ),
    ActionSpec(
        name="transfer_job",
        group="work",
        description="Reassign a field job to another eligible partner or staff member (enforces HR9 scope).",
        side_effect=True,
        required_params=("job_id",),
        json_schema=_obj_schema(
            {
                "job_id": {"type": "INTEGER", "description": "Existing field job ID."},
                "assignees": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "New assignees."},
                "department": {"type": "STRING", "description": "Target department."},
            },
            required=["job_id"],
        ),
    ),
    ActionSpec(
        name="hand_over_to_team",
        group="work",
        description="Hand over a case or operational task to an internal Arbio team with an explicit OwedItem due_at.",
        side_effect=True,
        required_params=("team", "summary"),
        json_schema=_obj_schema(
            {
                "team": {"type": "STRING", "description": "Target Arbio team."},
                "summary": {"type": "STRING", "description": "Handover context and expected action."},
                "due_at": {"type": "STRING", "description": "Explicit ISO deadline."},
            },
            required=["team", "summary"],
        ),
    ),
    ActionSpec(
        name="open_outside_request",
        group="work",
        description="Open an external request with building management (HV), utility, or external vendor.",
        side_effect=True,
        required_params=("target", "summary"),
        json_schema=_obj_schema(
            {
                "target": {"type": "STRING", "description": "External entity (e.g. HV Brandl, Kowalczyk)."},
                "summary": {"type": "STRING", "description": "Request details."},
                "unit_id": {"type": "STRING", "description": "Unit resource ID."},
            },
            required=["target", "summary"],
        ),
    ),
    ActionSpec(
        name="update_hypothesis",
        group="work",
        description="Record or update a diagnostic hypothesis on the active case with evidence references.",
        side_effect=True,
        required_params=("statement",),
        json_schema=_obj_schema(
            {
                "statement": {"type": "STRING", "description": "Diagnostic hypothesis statement."},
                "confidence": {"type": "NUMBER", "description": "Confidence score 0.0-1.0."},
                "status": {"type": "STRING", "description": "active, confirmed, or refuted."},
                "evidence_refs": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
            required=["statement"],
        ),
    ),
    ActionSpec(
        name="report_visual_finding",
        group="work",
        description="Log a multimodal visual finding observed during a live video call or from guest-submitted photos (e.g. boiler F.28 error, keypad blinking red 3x, mold, dead lock).",
        side_effect=True,
        live_voice_enabled=True,
        required_params=("finding",),
        json_schema=_obj_schema(
            {
                "finding": {"type": "STRING", "description": "Observed visual diagnosis."},
                "severity": {
                    "type": "STRING",
                    "description": "Severity level (low, medium, high, critical).",
                    "enum": ["low", "medium", "high", "critical"],
                },
                "device_or_area": {"type": "STRING", "description": "Observed device or area (e.g. Vaillant boiler, Nuki keypad)."},
                "confidence": {"type": "NUMBER", "description": "Confidence score 0.0-1.0."},
            },
            required=["finding", "severity"],
        ),
    ),
    # ------------------------------------------------------------------
    # Group 4: Access & Calendar (6 actions)
    # ------------------------------------------------------------------
    ActionSpec(
        name="change_code_validity",
        group="access_calendar",
        description="Extend or modify validity window of a reservation smart-lock access code without exposing raw digits.",
        side_effect=True,
        required_params=("reservation_id",),
        json_schema=_obj_schema(
            {
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
                "valid_from": {"type": "STRING", "description": "ISO start timestamp."},
                "valid_until": {"type": "STRING", "description": "ISO end timestamp."},
            },
            required=["reservation_id"],
        ),
    ),
    ActionSpec(
        name="send_vault_credential",
        group="access_calendar",
        description="Dispatch an authorized vaulted credential handle to the guest via written channel ONLY (never spoken aloud on voice).",
        side_effect=True,
        live_voice_enabled=True,
        required_params=("vault_handle",),
        json_schema=_obj_schema(
            {
                "vault_handle": {"type": "STRING", "description": "Vault handle (e.g. vault:access_code:...)."},
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
                "channel": {
                    "type": "STRING",
                    "description": "Written delivery channel (chat, sms, email).",
                    "enum": ["chat", "sms", "email"],
                },
            },
            required=["vault_handle"],
        ),
    ),
    ActionSpec(
        name="dispatch_backup_keybox",
        group="access_calendar",
        description="Authorize and dispatch backup keybox instructions via written guest channel when primary smart lock is offline or battery-depleted (never speaks raw code).",
        side_effect=True,
        live_voice_enabled=True,
        required_params=("unit_id",),
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Arbio unit resource ID."},
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
                "reason": {"type": "STRING", "description": "Reason for fallback keybox dispatch."},
                "channel": {
                    "type": "STRING",
                    "description": "Written delivery channel (chat, sms, email).",
                    "enum": ["chat", "sms", "email"],
                },
            },
            required=["unit_id"],
        ),
    ),
    ActionSpec(
        name="hold_unit_nights",
        group="access_calendar",
        description="Place an active CalendarHold on a replacement unit for specific dates [start_date, end_date).",
        side_effect=True,
        required_params=("unit_id", "start_date", "end_date"),
        json_schema=_obj_schema(
            {
                "unit_id": {"type": "STRING", "description": "Unit resource ID to hold."},
                "start_date": {"type": "STRING", "description": "Start date YYYY-MM-DD."},
                "end_date": {"type": "STRING", "description": "End date YYYY-MM-DD."},
            },
            required=["unit_id", "start_date", "end_date"],
        ),
    ),
    ActionSpec(
        name="release_hold",
        group="access_calendar",
        description="Release a previously created CalendarHold.",
        side_effect=True,
        required_params=("hold_id",),
        json_schema=_obj_schema(
            {"hold_id": {"type": "STRING", "description": "CalendarHold ID to release."}},
            required=["hold_id"],
        ),
    ),
    ActionSpec(
        name="hold_or_supersede_checkin_guide",
        group="access_calendar",
        description="Pause or supersede an outdated automated check-in guide when access codes or lock state changed.",
        side_effect=True,
        required_params=("reservation_id", "reason"),
        json_schema=_obj_schema(
            {
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
                "reason": {"type": "STRING", "description": "Reason check-in guide must be held or superseded."},
                "replacement_note": {"type": "STRING", "description": "Optional updated guidance note."},
            },
            required=["reservation_id", "reason"],
        ),
    ),
    # ------------------------------------------------------------------
    # Group 5: Governance & Knowledge (11 actions)
    # ------------------------------------------------------------------
    ActionSpec(
        name="make_promise",
        group="governance",
        description="Record an explicit time-bounded operational promise in the OwedItem ledger.",
        side_effect=True,
        required_params=("summary", "owner", "owed_to", "due_at"),
        json_schema=_obj_schema(
            {
                "summary": {"type": "STRING", "description": "What is promised."},
                "owner": {"type": "STRING", "description": "Accountable person or team."},
                "owed_to": {"type": "STRING", "description": "Recipient (guest, owner, partner)."},
                "due_at": {"type": "STRING", "description": "Explicit ISO due timestamp."},
            },
            required=["summary", "owner", "owed_to", "due_at"],
        ),
    ),
    ActionSpec(
        name="request_grant",
        group="governance",
        description="Request a financial or operational Grant from an approver (PM / Guest Experience / FinOps).",
        side_effect=True,
        required_params=("category",),
        json_schema=_obj_schema(
            {
                "category": {"type": "STRING", "description": "Grant category (compensation, move, repair, refund)."},
                "ceiling_eur": {"type": "NUMBER", "description": "Requested spending ceiling in EUR."},
                "tier": {"type": "STRING", "description": "Approval tier (pm, guest_experience, finops)."},
                "reason": {"type": "STRING", "description": "Justification for the grant."},
            },
            required=["category"],
        ),
    ),
    ActionSpec(
        name="request_owner_consent",
        group="governance",
        description="Create a pending OwnerConsent task for Property Management to obtain verbal call or written owner approval.",
        side_effect=True,
        live_voice_enabled=True,
        owner_facing=True,
        required_params=("owner_id", "covers_scope"),
        json_schema=_obj_schema(
            {
                "owner_id": {"type": "STRING", "description": "Owner person ID."},
                "covers_scope": {"type": "STRING", "description": "Scope of repair, entry, or flat change."},
                "how": {
                    "type": "STRING",
                    "description": "Required consent mode (call or written).",
                    "enum": ["call", "written"],
                },
                "ceiling_eur": {"type": "NUMBER", "description": "Optional EUR spend ceiling."},
            },
            required=["owner_id", "covers_scope"],
        ),
    ),
    ActionSpec(
        name="propose_move",
        group="governance",
        description="Execute or finalize a guest unit relocation (strictly requires Grant + GuestConsent + active CalendarHold under HR6).",
        side_effect=True,
        requires_grant=True,
        required_params=("target_unit_id", "start_date", "end_date"),
        json_schema=_obj_schema(
            {
                "target_unit_id": {"type": "STRING", "description": "Replacement unit resource ID."},
                "start_date": {"type": "STRING", "description": "Move start date YYYY-MM-DD."},
                "end_date": {"type": "STRING", "description": "Move end date YYYY-MM-DD."},
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
            },
            required=["target_unit_id", "start_date", "end_date"],
        ),
    ),
    ActionSpec(
        name="propose_compensation",
        group="governance",
        description="Propose or issue guest compensation within an authorized Grant ceiling (HR4).",
        side_effect=True,
        requires_grant=True,
        required_params=("amount_eur", "reason"),
        json_schema=_obj_schema(
            {
                "amount_eur": {"type": "NUMBER", "description": "Compensation amount in EUR."},
                "reason": {"type": "STRING", "description": "Basis for compensation."},
                "reservation_id": {"type": "STRING", "description": "Reservation resource ID."},
            },
            required=["amount_eur", "reason"],
        ),
    ),
    ActionSpec(
        name="dispute_fact",
        group="governance",
        description="Mark a stale or contradicted operational fact as disputed so outbound drafts cannot assert it as truth (T12).",
        side_effect=True,
        required_params=("subject_id", "attribute", "reason"),
        json_schema=_obj_schema(
            {
                "fact_id": {"type": "STRING", "description": "Optional BatonFact ID."},
                "subject_id": {"type": "STRING", "description": "Unit or entity ID."},
                "attribute": {"type": "STRING", "description": "Disputed attribute (e.g. wifi, door_code)."},
                "reason": {"type": "STRING", "description": "Evidence contradicting the fact."},
            },
            required=["subject_id", "attribute", "reason"],
        ),
    ),
    ActionSpec(
        name="propose_knowledge_diff",
        group="governance",
        description="Propose an update diff to an Arbio knowledge article for staff review.",
        side_effect=True,
        required_params=("resource_id", "proposed_change"),
        json_schema=_obj_schema(
            {
                "resource_id": {"type": "STRING", "description": "Knowledge entry ID."},
                "proposed_change": {"type": "STRING", "description": "Proposed markdown diff or correction."},
            },
            required=["resource_id", "proposed_change"],
        ),
    ),
    ActionSpec(
        name="capture_precedent",
        group="governance",
        description="Record a resolved operational precedent for future case retrieval.",
        side_effect=True,
        required_params=("summary",),
        json_schema=_obj_schema(
            {
                "summary": {"type": "STRING", "description": "Lesson learned / operational precedent."},
                "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
            required=["summary"],
        ),
    ),
    ActionSpec(
        name="set_next_check",
        group="governance",
        description="Schedule a deterministic follow-up check timer for a case or owed item.",
        side_effect=True,
        required_params=("check_at", "reason"),
        json_schema=_obj_schema(
            {
                "check_at": {"type": "STRING", "description": "ISO timestamp for next check."},
                "reason": {"type": "STRING", "description": "Condition to verify at check time."},
            },
            required=["check_at", "reason"],
        ),
    ),
    ActionSpec(
        name="write_belief",
        group="governance",
        description="Persist an updated operational belief or case state transition (closing as resolved enforces HR10).",
        side_effect=True,
        required_params=("summary",),
        json_schema=_obj_schema(
            {
                "summary": {"type": "STRING", "description": "Updated operational belief or note."},
                "status": {"type": "STRING", "description": "Optional case status update."},
            },
            required=["summary"],
        ),
    ),
    ActionSpec(
        name="report_stuck",
        group="governance",
        description="Escalate cleanly to human operations when blocked by missing consent, grant, or ambiguity.",
        side_effect=True,
        required_params=("reason",),
        json_schema=_obj_schema(
            {
                "reason": {"type": "STRING", "description": "Why autonomous handling is blocked."},
                "recommended_owner": {"type": "STRING", "description": "Recommended human team or lead."},
            },
            required=["reason"],
        ),
    ),
)

ACTION_CATALOGUE: dict[str, ActionSpec] = {spec.name: spec for spec in _ACTION_SPECS}


def is_forbidden_action(action_name: str) -> bool:
    return action_name in FORBIDDEN_ACTIONS


def is_known_action(action_name: str) -> bool:
    return action_name in ACTION_CATALOGUE


def get_action_spec(action_name: str) -> ActionSpec | None:
    return ACTION_CATALOGUE.get(action_name)


def list_actions(group: ActionGroup | None = None) -> list[ActionSpec]:
    if group is None:
        return list(ACTION_CATALOGUE.values())
    return [spec for spec in ACTION_CATALOGUE.values() if spec.group == group]


def get_live_voice_tool_declarations() -> list[dict[str, Any]]:
    """Return Gemini Live NON_BLOCKING function declarations for the voice agent subset."""
    declarations: list[dict[str, Any]] = []
    for name in LIVE_VOICE_ACTIONS:
        spec = ACTION_CATALOGUE[name]
        declarations.append(
            {
                "name": spec.name,
                "description": spec.description,
                "behavior": "NON_BLOCKING",
                "parameters": spec.json_schema,
            }
        )
    return declarations
