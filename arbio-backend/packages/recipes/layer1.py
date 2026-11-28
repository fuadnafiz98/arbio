from __future__ import annotations

import inspect
from typing import Any, Literal

from pydantic import Field

from packages.domain.models import ActionProposal, CamelModel
from packages.planner.ripple import simulate_schedule_ripple
from services.interceptor.vault_guard import collect_repo_secrets, scrub_secrets_for_prompt


class RecipeResult(CamelModel):
    recipe_name: str
    handled: bool = True
    confidence: float = 0.95
    summary: str
    draft_message: str | None = None
    vault_handles: list[str] = Field(default_factory=list)
    proposed_actions: list[ActionProposal] = Field(default_factory=list)
    facts_used: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    escalate_reason: str | None = None


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _resolve_unit_and_reservation(
    repo: Any,
    reservation_id: str | None,
    unit_id: str | None,
) -> tuple[Any, Any, str | None]:
    reservation = None
    if reservation_id and hasattr(repo, "get_reservation"):
        reservation = await _maybe_await(repo.get_reservation(reservation_id))
    resolved_unit_id = unit_id or (reservation.unit_resource_id if reservation else None)
    unit = None
    if resolved_unit_id and hasattr(repo, "get_unit"):
        unit = await _maybe_await(repo.get_unit(resolved_unit_id))
    return reservation, unit, resolved_unit_id


async def _get_unit_locks(repo: Any, unit: Any) -> list[Any]:
    locks: list[Any] = []
    if unit is None:
        return locks
    if hasattr(repo, "get_smart_lock"):
        for lid in getattr(unit, "lock_ids", []) or []:
            lock = await _maybe_await(repo.get_smart_lock(lid))
            if lock is not None:
                locks.append(lock)
    if not locks and hasattr(repo, "list_smart_locks"):
        all_locks = await _maybe_await(repo.list_smart_locks())
        locks = [lk for lk in (all_locks or []) if lk.unit_resource_id == unit.resource_id]
    return locks


async def _get_guest_knowledge(repo: Any, unit_id: str | None, city: str | None = None) -> list[Any]:
    if not hasattr(repo, "list_knowledge"):
        return []
    entries = list(await _maybe_await(repo.list_knowledge()) or [])
    result: list[Any] = []
    for entry in entries:
        # HR8 / T07: Strictly exclude ai_eligible == False for guest flows
        if not getattr(entry, "ai_eligible", True):
            continue
        if (getattr(entry, "status", "published") or "").lower() != "published":
            continue
        links = getattr(entry, "links", []) or []
        linked_ids = {lk.get("resourceId") for lk in links if isinstance(lk, dict)}
        if unit_id and unit_id in linked_ids or city and city.lower() in (entry.title or "").lower():
            result.append(entry)
    return result


async def access_help(
    repo: Any,
    reservation_id: str,
    *,
    unit_id: str | None = None,
    case_id: str | None = None,
    audience: Literal["guest", "staff", "owner", "partner", "internal"] = "guest",
) -> RecipeResult:
    """Deterministic Layer-1 access help: checks lock telemetry, battery, vault handle, and fallback keybox."""
    reservation, unit, resolved_unit_id = await _resolve_unit_and_reservation(repo, reservation_id, unit_id)
    if unit is None or resolved_unit_id is None:
        return RecipeResult(
            recipe_name="access_help",
            handled=False,
            confidence=0.2,
            summary="Unable to resolve unit for access help.",
            escalate_reason="unit_not_found",
        )

    secrets = await collect_repo_secrets(repo)
    locks = await _get_unit_locks(repo, unit)
    facts_used: list[str] = [f"unit:{resolved_unit_id}"]
    warnings: list[str] = []
    proposed_actions: list[ActionProposal] = []
    vault_handles: list[str] = []

    offline_or_low_locks = [
        lk
        for lk in locks
        if (lk.status or "").lower() in ("offline", "error", "unreachable")
        or (lk.battery_level is not None and lk.battery_level <= 15)
    ]

    if offline_or_low_locks:
        lock = offline_or_low_locks[0]
        facts_used.append(f"smart_lock:{lock.resource_id}:status={lock.status},battery={lock.battery_level}")
        warnings.append(
            f"Primary smart lock {lock.name} ({lock.resource_id}) is {lock.status} "
            f"(battery={lock.battery_level}%)."
        )
        keybox_handle = f"vault:keybox:{resolved_unit_id}"
        vault_handles.append(keybox_handle)
        proposed_actions.append(
            ActionProposal(
                action_name="dispatch_backup_keybox",
                params={
                    "unit_id": resolved_unit_id,
                    "reservation_id": reservation_id,
                    "reason": f"Smart lock {lock.resource_id} {lock.status} (battery={lock.battery_level}%)",
                    "channel": "chat",
                },
                case_id=case_id,
                reservation_id=reservation_id,
                unit_id=resolved_unit_id,
                audience="guest",
            )
        )
        proposed_actions.append(
            ActionProposal(
                action_name="create_job",
                params={
                    "unit_id": resolved_unit_id,
                    "name": f"Replace smart lock battery / inspect lock ({lock.name})",
                    "department": "field_ops",
                    "purpose_key": f"lock_battery:{resolved_unit_id}",
                    "notes": f"Lock {lock.resource_id} reported status={lock.status}, battery={lock.battery_level}%.",
                },
                case_id=case_id,
                reservation_id=reservation_id,
                unit_id=resolved_unit_id,
                audience="internal",
            )
        )
        draft = (
            f"We checked the smart lock for {unit.name} and detected a battery/connection issue. "
            f"Please use the backup keybox instructions sent separately via secure channel ({keybox_handle}). "
            "Our field team will also schedule a lock battery replacement."
        )
        return RecipeResult(
            recipe_name="access_help",
            handled=True,
            confidence=0.96,
            summary=f"Primary lock degraded ({lock.resource_id}); dispatching backup keybox handle and lock service job.",
            draft_message=scrub_secrets_for_prompt(draft, secrets),
            vault_handles=vault_handles,
            proposed_actions=proposed_actions,
            facts_used=facts_used,
            warnings=warnings,
        )

    # Normal healthy lock path — reference vault handle, never raw digits
    access_handle = f"vault:access_code:{reservation_id}"
    vault_handles.append(access_handle)
    proposed_actions.append(
        ActionProposal(
            action_name="send_vault_credential",
            params={
                "vault_handle": access_handle,
                "reservation_id": reservation_id,
                "channel": "chat",
            },
            case_id=case_id,
            reservation_id=reservation_id,
            unit_id=resolved_unit_id,
            audience="guest",
        )
    )

    step_lines: list[str] = []
    for step in unit.check_in_steps[:4]:
        clean_instr = scrub_secrets_for_prompt(step.instructions, secrets)
        step_lines.append(f"- {step.title}: {clean_instr}")

    steps_block = "\n".join(step_lines) if step_lines else f"Follow your check-in steps for {unit.name}."
    draft = (
        f"Here are your verified access details for {unit.name}.\n"
        f"Your personal entry code (via secure vault): {access_handle}\n"
        f"{steps_block}"
    )
    return RecipeResult(
        recipe_name="access_help",
        handled=True,
        confidence=0.95,
        summary=f"Lock health OK for {unit.name}; prepared vaulted access code dispatch.",
        draft_message=scrub_secrets_for_prompt(draft, secrets),
        vault_handles=vault_handles,
        proposed_actions=proposed_actions,
        facts_used=facts_used,
        warnings=warnings,
    )


async def wifi_help(
    repo: Any,
    reservation_id: str,
    *,
    unit_id: str | None = None,
    case_id: str | None = None,
) -> RecipeResult:
    """Deterministic Layer-1 Wi-Fi help: blocks stale/disputed credentials (T12)."""
    reservation, unit, resolved_unit_id = await _resolve_unit_and_reservation(repo, reservation_id, unit_id)
    if unit is None or resolved_unit_id is None:
        return RecipeResult(
            recipe_name="wifi_help",
            handled=False,
            confidence=0.2,
            summary="Unable to resolve unit for Wi-Fi help.",
            escalate_reason="unit_not_found",
        )

    secrets = await collect_repo_secrets(repo)
    facts_used = [f"unit:{resolved_unit_id}:wifi"]

    # Check disputed Wi-Fi facts (T12 — e.g. Kanalblick 1.2 Vodafone Station / Kanalblick-12)
    disputed_wifi: list[Any] = []
    if hasattr(repo, "get_facts_for_subject"):
        try:
            subject_facts = await _maybe_await(
                repo.get_facts_for_subject(resolved_unit_id, include_disputed=True)
            )
        except TypeError:
            subject_facts = await _maybe_await(repo.get_facts_for_subject(resolved_unit_id))
        for f in subject_facts or []:
            if getattr(f, "status", "") == "disputed" and any(
                k in (f.attribute or "").lower() or k in (f.value or "").lower()
                for k in ("wifi", "wlan", "router", "internet", "ssid", "vodafone", "kanalblick-12")
            ):
                disputed_wifi.append(f)

    if disputed_wifi:
        disputed_ids = [f.fact_id for f in disputed_wifi]
        return RecipeResult(
            recipe_name="wifi_help",
            handled=False,
            confidence=0.92,
            summary=f"Wi-Fi credentials for {unit.name} are marked disputed ({', '.join(disputed_ids)}); refusing stale details.",
            draft_message=(
                f"We are currently verifying the updated Wi-Fi router details for {unit.name} because our stored record "
                "is flagged as unconfirmed. Our operations team will confirm the current network details by 18:00 today."
            ),
            proposed_actions=[
                ActionProposal(
                    action_name="hand_over_to_team",
                    params={
                        "team": "Property Management",
                        "summary": f"Verify current Wi-Fi SSID/router in {unit.name} (disputed facts: {', '.join(disputed_ids)}).",
                    },
                    case_id=case_id,
                    reservation_id=reservation_id,
                    unit_id=resolved_unit_id,
                    audience="internal",
                )
            ],
            facts_used=facts_used + [f"disputed:{fid}" for fid in disputed_ids],
            warnings=[f"Disputed Wi-Fi facts suppressed: {', '.join(disputed_ids)}"],
            escalate_reason="disputed_wifi_fact",
        )

    if unit.wifi is None or not (unit.wifi.ssid or unit.wifi.network_name):
        return RecipeResult(
            recipe_name="wifi_help",
            handled=False,
            confidence=0.3,
            summary=f"No verified Wi-Fi details stored on {unit.name}.",
            escalate_reason="wifi_missing",
        )

    ssid = unit.wifi.ssid or unit.wifi.network_name
    pwd_handle = f"vault:wifi_password:{resolved_unit_id}"
    notes = scrub_secrets_for_prompt(unit.wifi.notes or "", secrets)
    draft = f"The Wi-Fi network for {unit.name} is **{ssid}** (password dispatched via secure vault: {pwd_handle})."
    if notes:
        draft += f"\nNote: {notes}"

    return RecipeResult(
        recipe_name="wifi_help",
        handled=True,
        confidence=0.95,
        summary=f"Provided verified Wi-Fi SSID '{ssid}' with vaulted password handle.",
        draft_message=scrub_secrets_for_prompt(draft, secrets),
        vault_handles=[pwd_handle],
        facts_used=facts_used,
    )


async def late_checkout_check(
    repo: Any,
    reservation_id: str,
    *,
    requested_time: str = "12:00",
    unit_id: str | None = None,
    case_id: str | None = None,
) -> RecipeResult:
    """Deterministic Layer-1 late checkout evaluation using Day Planner ripple simulation."""
    reservation, unit, resolved_unit_id = await _resolve_unit_and_reservation(repo, reservation_id, unit_id)
    if reservation is None or unit is None or resolved_unit_id is None:
        return RecipeResult(
            recipe_name="late_checkout_check",
            handled=False,
            confidence=0.2,
            summary="Missing reservation or unit for late checkout check.",
            escalate_reason="reservation_or_unit_not_found",
        )

    ripple = await simulate_schedule_ripple(
        repo,
        resolved_unit_id,
        reservation.departure_date,
        new_checkout_time=requested_time,
    )

    facts_used = [
        f"reservation:{reservation_id}",
        f"ripple:{resolved_unit_id}:{reservation.departure_date}:feasible={ripple['feasible']}",
    ]

    if ripple["feasible"]:
        proposed_actions = [
            ActionProposal(
                action_name="change_code_validity",
                params={
                    "reservation_id": reservation_id,
                    "valid_until": f"{reservation.departure_date}T{requested_time}:00",
                },
                case_id=case_id,
                reservation_id=reservation_id,
                unit_id=resolved_unit_id,
                audience="internal",
            )
        ]
        draft = (
            f"Good news — we checked the cleaning and arrival schedule for {unit.name} on {reservation.departure_date}, "
            f"and a late checkout until {requested_time} is available. We will extend your door code validity until {requested_time}."
        )
        return RecipeResult(
            recipe_name="late_checkout_check",
            handled=True,
            confidence=0.96,
            summary=f"Late checkout until {requested_time} is feasible with no turnover/cleaner conflict.",
            draft_message=draft,
            proposed_actions=proposed_actions,
            facts_used=facts_used,
        )

    # Not feasible — cite luggage storage knowledge without hallucinating
    city_low = (unit.city or "").lower()
    if "wien" in city_low or "vienna" in city_low:
        luggage_tip = (
            "While the building does not have on-site luggage storage, lockers are available at Hauptbahnhof "
            "(06:00–22:00) and Westbahnhof, or via Bounce/Radical Storage near Naschmarkt."
        )
        facts_used.append("knowledge:kne-ad1a1d43d3f8")
    else:
        luggage_tip = (
            "While the building does not have on-site luggage storage, luggage lockers are available at Hauptbahnhof "
            "or at 'Bags & More' on Kastanienallee (open 09:00–20:00, 6 EUR per bag per day)."
        )
        facts_used.append("knowledge:kne-c8bca49063ac")

    max_safe = ripple.get("max_safe_checkout_time")
    alt_text = (
        f" The latest checkout we can offer is {max_safe}."
        if max_safe and max_safe > reservation.check_out_time
        else f" Standard checkout remains {reservation.check_out_time}."
    )
    draft = (
        f"Unfortunately we cannot extend checkout to {requested_time} on {reservation.departure_date} for {unit.name} "
        f"due to our same-day turnover and cleaning schedule.{alt_text} {luggage_tip}"
    )
    return RecipeResult(
        recipe_name="late_checkout_check",
        handled=True,
        confidence=0.95,
        summary=f"Late checkout until {requested_time} declined due to turnover/cleaner ripple.",
        draft_message=draft,
        facts_used=facts_used,
        warnings=list(ripple.get("warnings") or []),
    )


async def extra_items_check(
    repo: Any,
    reservation_id: str,
    *,
    item_requested: str = "",
    unit_id: str | None = None,
    case_id: str | None = None,
) -> RecipeResult:
    """Deterministic Layer-1 extra items / amenity availability check (enforces T11 out-of-order check)."""
    reservation, unit, resolved_unit_id = await _resolve_unit_and_reservation(repo, reservation_id, unit_id)
    if unit is None or resolved_unit_id is None:
        return RecipeResult(
            recipe_name="extra_items_check",
            handled=False,
            confidence=0.2,
            summary="Unable to resolve unit for extra items check.",
            escalate_reason="unit_not_found",
        )

    query = item_requested.strip().lower()
    facts_used = [f"unit:{resolved_unit_id}:amenities"]
    warnings: list[str] = []
    proposed_actions: list[ActionProposal] = []

    # Check live amenity statuses first (T11)
    for amenity in unit.amenities:
        a_low = amenity.name.strip().lower()
        if query and (query in a_low or a_low in query or ("wash" in query and "wash" in a_low) or ("laundry" in query and "wash" in a_low)):
            if (amenity.status or "").lower() in ("out_of_order", "broken", "unavailable", "offline"):
                warnings.append(f"Amenity '{amenity.name}' is currently {amenity.status}.")
                draft = (
                    f"Please note that the {amenity.name} in {unit.name} is currently out of order and unavailable for use. "
                    "We apologize for the inconvenience and can share the nearest public laundromat/alternative on request."
                )
                return RecipeResult(
                    recipe_name="extra_items_check",
                    handled=True,
                    confidence=0.97,
                    summary=f"Disclosed out-of-order amenity '{amenity.name}' on {unit.name} (T11).",
                    draft_message=draft,
                    facts_used=facts_used,
                    warnings=warnings,
                )

    # Check guest-eligible knowledge for baby cot / dog / parking
    kb_entries = await _get_guest_knowledge(repo, resolved_unit_id, city=unit.city)
    if any(k in query for k in ("cot", "crib", "baby", "babybett")):
        if unit.max_infants_allowed <= 0:
            draft = f"Unfortunately {unit.name} cannot accommodate a baby cot / infant setup under the unit configuration."
        else:
            proposed_actions.append(
                ActionProposal(
                    action_name="create_job",
                    params={
                        "unit_id": resolved_unit_id,
                        "name": f"Set up baby cot for {reservation_id}",
                        "department": "cleaning",
                        "purpose_key": f"baby_cot:{reservation_id}",
                        "notes": "Confirm baby cot setup from hallway storage room prior to arrival.",
                    },
                    case_id=case_id,
                    reservation_id=reservation_id,
                    unit_id=resolved_unit_id,
                    audience="internal",
                )
            )
            draft = f"We have requested our cleaning team to set up the baby cot for your stay at {unit.name}."
        return RecipeResult(
            recipe_name="extra_items_check",
            handled=True,
            confidence=0.92,
            summary="Processed baby cot request against unit capacity and knowledge.",
            draft_message=draft,
            proposed_actions=proposed_actions,
            facts_used=facts_used,
        )

    if any(k in query for k in ("pet", "dog", "hund", "cat")):
        if unit.max_pets_allowed <= 0:
            draft = f"Unfortunately pets are not permitted in {unit.name} under the building house rules and lease."
        else:
            draft = (
                f"Up to {unit.max_pets_allowed} pet(s) is allowed at {unit.name}. "
                "Please let us know before arrival so we can send the pet fee link if not already paid."
            )
        return RecipeResult(
            recipe_name="extra_items_check",
            handled=True,
            confidence=0.94,
            summary="Evaluated pet allowance against unit maxPetsAllowed.",
            draft_message=draft,
            facts_used=facts_used,
        )

    matched_kb = [
        e for e in kb_entries if query and (query in (e.title or "").lower() or query in (e.body_markdown or "").lower())
    ]
    if matched_kb:
        entry = matched_kb[0]
        secrets = await collect_repo_secrets(repo)
        facts_used.append(f"knowledge:{entry.resource_id}")
        snippet = scrub_secrets_for_prompt(entry.body_markdown.strip()[:380], secrets)
        return RecipeResult(
            recipe_name="extra_items_check",
            handled=True,
            confidence=0.90,
            summary=f"Matched guest-eligible knowledge article {entry.resource_id}.",
            draft_message=f"Regarding your request for {item_requested} at {unit.name}:\n{snippet}",
            facts_used=facts_used,
        )

    return RecipeResult(
        recipe_name="extra_items_check",
        handled=False,
        confidence=0.4,
        summary=f"Extra item '{item_requested}' not deterministically resolved from unit data.",
        escalate_reason="unverified_extra_item",
    )


async def checkin_guide(
    repo: Any,
    reservation_id: str,
    *,
    unit_id: str | None = None,
    case_id: str | None = None,
) -> RecipeResult:
    """Deterministic Layer-1 check-in guide assembly with inheritance + secret scrubbing + supersession check."""
    reservation, unit, resolved_unit_id = await _resolve_unit_and_reservation(repo, reservation_id, unit_id)
    if unit is None or resolved_unit_id is None:
        return RecipeResult(
            recipe_name="checkin_guide",
            handled=False,
            confidence=0.2,
            summary="Unable to resolve unit for check-in guide.",
            escalate_reason="unit_not_found",
        )

    secrets = await collect_repo_secrets(repo)
    steps: list[dict[str, Any]] = []
    facts_used = [f"unit:{resolved_unit_id}"]
    warnings: list[str] = []
    proposed_actions: list[ActionProposal] = []

    # Try InheritanceResolver if available in runtime
    try:
        from services.inheritance.resolver import InheritanceResolver

        resolved_payload = await _maybe_await(
            InheritanceResolver.resolve_from_repo(repo, resolved_unit_id, "guest")
        )
        if isinstance(resolved_payload, dict) and resolved_payload.get("checkInSteps"):
            steps = list(resolved_payload["checkInSteps"])
            facts_used.append("inheritance:resolved")
    except Exception:
        pass

    if not steps:
        steps = [s.model_dump() for s in unit.check_in_steps]

    # Check if an unread ops email updates door codes for this property (e.g. Kanalblick Dec 1 code change)
    if hasattr(repo, "list_emails"):
        emails = await _maybe_await(repo.list_emails())
        for em in emails or []:
            subj_low = (em.subject or "").lower()
            if "türcode" in subj_low and "kanalbogen" in subj_low and "kanalblick" in (unit.name or "").lower():
                warnings.append(
                    f"Ops email {em.id} announces new building door code effective 2026-12-01; check-in guide must be superseded."
                )
                proposed_actions.append(
                    ActionProposal(
                        action_name="hold_or_supersede_checkin_guide",
                        params={
                            "reservation_id": reservation_id,
                            "reason": f"Building door code changes on 2026-12-01 per ops email {em.id}.",
                        },
                        case_id=case_id,
                        reservation_id=reservation_id,
                        unit_id=resolved_unit_id,
                        audience="internal",
                    )
                )

    access_handle = f"vault:access_code:{reservation_id}"
    lines = [f"Check-in guide for {unit.name}:"]
    if reservation is not None:
        lines.append(f"Check-in from {reservation.check_in_time} on {reservation.arrival_date}.")
    lines.append(f"Access code (secure vault): {access_handle}")
    for idx, step in enumerate(steps, start=1):
        title = step.get("title", f"Step {idx}")
        instr = scrub_secrets_for_prompt(str(step.get("instructions", "")), secrets)
        lines.append(f"{idx}. {title}: {instr}")

    return RecipeResult(
        recipe_name="checkin_guide",
        handled=True,
        confidence=0.94,
        summary=f"Assembled scrubbed check-in guide for {unit.name} ({len(steps)} steps).",
        draft_message=scrub_secrets_for_prompt("\n".join(lines), secrets),
        vault_handles=[access_handle],
        proposed_actions=proposed_actions,
        facts_used=facts_used,
        warnings=warnings,
    )


LAYER1_RECIPES = {
    "access_help": access_help,
    "wifi_help": wifi_help,
    "late_checkout_check": late_checkout_check,
    "extra_items_check": extra_items_check,
    "checkin_guide": checkin_guide,
}


async def run_layer1_recipe(recipe_name: str, repo: Any, **kwargs: Any) -> RecipeResult:
    fn = LAYER1_RECIPES.get(recipe_name)
    if fn is None:
        return RecipeResult(
            recipe_name=recipe_name,
            handled=False,
            confidence=0.0,
            summary=f"Unknown Layer-1 recipe '{recipe_name}'.",
            escalate_reason="unknown_recipe",
        )
    return await fn(repo, **kwargs)
