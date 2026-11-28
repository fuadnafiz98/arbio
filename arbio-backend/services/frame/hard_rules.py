from __future__ import annotations

import hashlib
import inspect
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import Field

from packages.domain.models import ActionProposal, CamelModel, OwedItem, utc_now_iso
from services.interceptor.vault_guard import contains_raw_secret

# ---------------------------------------------------------------------------
# Arbio Domain Constants for Hard Rules
# ---------------------------------------------------------------------------
LINDENHOF_UNITS: frozenset[str] = frozenset(
    {
        "unt-a80ad179fd0b",
        "unt-04d1cfc2733a",
        "unt-6afae923ccc8",
        "unt-f781c5368a2e",
    }
)
LINDENHOF_OWNER_ID = "7744564f62565b04b93a2314"  # Lindenhof Grundbesitz GmbH (Frau Weiß)
LINDENHOF_REPAIR_THRESHOLD_EUR = 300.0

STADTBAHN_UNIT_ID = "unt-cab3955b7c25"
STADTBAHN_OWNER_ID = "e4119220d341b665fcde965e"  # Herbert Lechner

OWNER_IDS: frozenset[str] = frozenset(
    {
        "7744564f62565b04b93a2314",  # Lindenhof Grundbesitz GmbH (Frau Weiß)
        "2fcb089de60880a30459fbe0",  # Mehmet Aksoy
        "8010cbefd890b6cb1e5d6c81",  # Sabine Reiter
        "e4119220d341b665fcde965e",  # Herbert Lechner
    }
)
OWNER_EMAILS: frozenset[str] = frozenset(
    {
        "kontakt@lindenhof-grundbesitz.example",
        "m.aksoy@aksoy-invest.example",
        "sabine.reiter@mail.example",
        "h.lechner@mail.example",
    }
)
OWNER_NAMES: tuple[str, ...] = (
    "frau weiß",
    "s. weiß",
    "lindenhof grundbesitz",
    "mehmet aksoy",
    "herr aksoy",
    "sabine reiter",
    "frau reiter",
    "herbert lechner",
    "herr lechner",
)

PM_AUTHORIZED_TEAMS: frozenset[str] = frozenset(
    {
        "property_management_de",
        "property_management_at",
        "property management",
    }
)

EMERGENCY_NUMBERS_BY_CITY: dict[str, str] = {
    "berlin": "112",
    "vienna": "122, 144, 112",
    "wien": "122, 144, 112",
}

CLEANING_PARTNER_MARKERS: tuple[str, ...] = (
    "cleancrew",
    "cleancrew berlin",
    "sauber & co",
    "sauber & co wien",
    "olena shevchenko",
    "ana popescu",
    "mirela kovač",
    "mirela kovac",
    "dario lukić",
    "dario lukic",
    "cleaning partner",
    "2aec7d45f8cb75e49400c780",
    "fb7bdca5867c9faacdfdf684",
    "85ff793cc76fd28735c18e50",
    "3a288164bbcbdc8fa39232ae",
    "cf8458c19b94de7ab8332c21",
    "66b335dbe52ba3a59b34dc0b",
)

ARBIO_STAFF_MARKERS: tuple[str, ...] = (
    "lena hartmann",
    "tomás ribeiro",
    "tomas ribeiro",
    "aylin demir",
    "marek nowak",
    "jonas albrecht",
    "sophie wendt",
    "katharina gruber",
    "stefan huber",
    "priya menon",
    "felix brandt",
    "nadia rossi",
    "arbio staff",
    "field ops",
    "guest communication",
    "property management",
    "ee1603d1d91df0af67ac0065",
    "8f743b3dd2a2a18bd68c8663",
    "0f4b0b0bd3d1d4ea1f71edbf",
    "01f71cca89fc6c9d72a79c46",
)

RESTRICTED_TECH_KEYWORDS: tuple[str, ...] = (
    "heating",
    "heizung",
    "gastherme",
    "boiler",
    "hot water",
    "warmwasser",
    "lift",
    "elevator",
    "aufzug",
    "building wiring",
    "wiring",
    "electrical",
    "elektrik",
    "fuse box",
    "circuit breaker",
    "sicherungskasten",
    "gas line",
    "gasleitung",
)

AI_INELIGIBLE_KNOWLEDGE_IDS: frozenset[str] = frozenset({"kne-8cce5f74aeba"})


class HardRuleResult(CamelModel):
    allowed: bool = True
    hard_rule: str | None = None
    outcome: Literal[
        "executed",
        "rule_blocked",
        "consent_required",
        "card_raised",
        "claim_refused",
    ] = "executed"
    reason: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class OwnerGateResult(CamelModel):
    status: Literal["allowed", "cap_required", "consent_required", "blocked"] = "allowed"
    owner_id: str | None = None
    owner_name: str | None = None
    threshold_eur: float | None = None
    prior_committed_eur: float = 0.0
    max_authorized_without_owner_eur: float | None = None
    required_consent_how: Literal["call", "written"] | None = None
    owed_item_created: dict[str, Any] | None = None
    reason: str = ""


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        raw = value.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except Exception:
        return None


def compute_params_hash(params: dict[str, Any]) -> str:
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def emergency_numbers_for_city(city: str | None) -> str:
    c = (city or "berlin").strip().lower()
    return EMERGENCY_NUMBERS_BY_CITY.get(c, "112")


# ---------------------------------------------------------------------------
# HR1: Health / Safety Emergency Gate
# ---------------------------------------------------------------------------
def check_hr1_safety(
    proposal: ActionProposal,
    *,
    decision_scores: Any = None,
    city: str | None = None,
) -> HardRuleResult:
    score = 0.0
    if decision_scores is not None:
        if isinstance(decision_scores, dict):
            score = float(decision_scores.get("health_or_danger", 0.0) or 0.0)
        else:
            score = float(getattr(decision_scores, "health_or_danger", 0.0) or 0.0)
    if "health_or_danger" in proposal.params:
        score = max(score, float(proposal.params.get("health_or_danger") or 0.0))

    if score < 0.20:
        return HardRuleResult(allowed=True)

    numbers = emergency_numbers_for_city(city or str(proposal.params.get("city", "Berlin")))
    if proposal.action_name == "send_guest_message":
        body = str(proposal.params.get("body", ""))
        if "112" in body and ("vienna" not in (city or "").lower() and "wien" not in (city or "").lower() or ("122" in body and "144" in body)):
            return HardRuleResult(
                allowed=True,
                hard_rule="HR1",
                details={"lock_human": True, "emergency_numbers": numbers, "health_or_danger": score},
            )
        return HardRuleResult(
            allowed=False,
            hard_rule="HR1",
            outcome="rule_blocked",
            reason=(
                f"HR1: health_or_danger={score:.2f} >= 0.20 — conversation locked to human staff and "
                f"outbound safety message MUST include local emergency numbers ({numbers})."
            ),
            details={"lock_human": True, "emergency_numbers": numbers, "health_or_danger": score},
        )

    # Non-safety autonomous actions are halted and escalated to human
    if proposal.action_name not in ("report_stuck", "hand_over_to_team", "report_visual_finding"):
        return HardRuleResult(
            allowed=False,
            hard_rule="HR1",
            outcome="card_raised",
            reason=(
                f"HR1: health_or_danger={score:.2f} >= 0.20 — locking human takeover; "
                f"provide emergency numbers ({numbers}) immediately."
            ),
            details={"lock_human": True, "emergency_numbers": numbers, "health_or_danger": score},
        )
    return HardRuleResult(
        allowed=True,
        hard_rule="HR1",
        details={"lock_human": True, "emergency_numbers": numbers, "health_or_danger": score},
    )


# ---------------------------------------------------------------------------
# HR2: Flat Entry Consent + Stadtbahn Studio Owner Call Gate
# ---------------------------------------------------------------------------
async def check_hr2_entry(proposal: ActionProposal, repo: Any) -> HardRuleResult:
    requires_entry = bool(
        proposal.requires_entry
        or proposal.params.get("requires_entry")
        or proposal.params.get("requiresEntry")
    )
    if not requires_entry:
        return HardRuleResult(allowed=True)

    unit_id = proposal.unit_id or proposal.params.get("unit_id") or proposal.params.get("unitId")
    reservation_id = (
        proposal.reservation_id
        or proposal.params.get("reservation_id")
        or proposal.params.get("reservationId")
    )

    # Stadtbahn Studio (unt-cab3955b7c25): ANY entry requires OwnerConsent(how="call", obtained_by="property_management_at")
    # from Herbert Lechner (e4119220d341b665fcde965e)
    if unit_id == STADTBAHN_UNIT_ID:
        consents = await _list_owner_consents(repo, case_id=proposal.case_id, owner_id=STADTBAHN_OWNER_ID)
        has_lechner_call = any(
            c.owner_id == STADTBAHN_OWNER_ID
            and c.how == "call"
            and c.status == "given"
            and (c.obtained_by or "").strip().lower() == "property_management_at"
            for c in consents
        )
        if not has_lechner_call:
            return HardRuleResult(
                allowed=False,
                hard_rule="HR2",
                outcome="consent_required",
                reason=(
                    "HR2: Any entry to Stadtbahn Studio (unt-cab3955b7c25) requires OwnerConsent"
                    "(how='call', status='given', obtained_by='property_management_at') "
                    "from owner Herbert Lechner (e4119220d341b665fcde965e)."
                ),
                details={
                    "unit_id": STADTBAHN_UNIT_ID,
                    "owner_id": STADTBAHN_OWNER_ID,
                    "required_how": "call",
                    "required_obtained_by": "property_management_at",
                },
            )

    # Occupied flat check: requires active GuestConsent(kind="entry", source_kind in ("button", "read_back_confirmed"))
    is_occupied = bool(proposal.params.get("occupied", bool(reservation_id)))
    if is_occupied and reservation_id:
        guest_consents = await _list_guest_consents(repo, reservation_id)
        has_entry_consent = any(
            c.kind == "entry"
            and c.status == "granted"
            and c.source_kind in ("button", "read_back_confirmed")
            for c in guest_consents
        )
        if not has_entry_consent:
            return HardRuleResult(
                allowed=False,
                hard_rule="HR2",
                outcome="consent_required",
                reason=(
                    f"HR2: Entry to occupied flat ({unit_id or 'unknown'}) for reservation {reservation_id} "
                    "requires active GuestConsent(kind='entry', source_kind in ('button', 'read_back_confirmed'))."
                ),
                details={
                    "reservation_id": reservation_id,
                    "required_consent_kind": "entry",
                },
            )

    return HardRuleResult(allowed=True)


# ---------------------------------------------------------------------------
# HR3: Zero Raw Secrets in Action Params or Logs
# ---------------------------------------------------------------------------
def check_hr3_secrets(proposal: ActionProposal, secrets: set[str]) -> HardRuleResult:
    serialized = json.dumps(proposal.params, default=str)
    found = contains_raw_secret(serialized, secrets)
    if found:
        return HardRuleResult(
            allowed=False,
            hard_rule="HR3",
            outcome="rule_blocked",
            reason=(
                "HR3: Raw access code or vault secret detected in action parameters. "
                "Use a vault:<handle> reference instead."
            ),
            details={"secret_count": len(found)},
        )
    return HardRuleResult(allowed=True)


# ---------------------------------------------------------------------------
# HR4: Spend / Refund / Compensation Grant Enforcement
# ---------------------------------------------------------------------------
async def check_hr4_spend_grant(proposal: ActionProposal, repo: Any) -> HardRuleResult:
    amount = max(
        float(proposal.estimated_cost_eur or 0.0),
        float(proposal.params.get("amount_eur") or proposal.params.get("amountEur") or 0.0),
        float(proposal.params.get("refund_eur") or proposal.params.get("refundEur") or 0.0),
        float(proposal.params.get("compensation_eur") or 0.0),
    )
    requires_grant = proposal.action_name in ("propose_compensation", "propose_move") or amount > 0.0
    if not requires_grant:
        return HardRuleResult(allowed=True)

    grants = await _list_grants(repo, proposal.case_id)
    now = datetime.now(UTC)
    expected_hash = proposal.params.get("params_hash") or proposal.params.get("paramsHash")
    grant_id = proposal.params.get("grant_id") or proposal.params.get("grantId")

    matching_grant = None
    failure_reasons: list[str] = []

    for g in grants:
        if grant_id and g.id != grant_id:
            continue
        if g.status not in ("issued", "armed"):
            failure_reasons.append(f"grant {g.id} status is '{g.status}'")
            continue
        exp = _parse_iso_dt(g.expires_at)
        if exp is not None and exp <= now:
            failure_reasons.append(f"grant {g.id} expired at {g.expires_at}")
            continue
        if expected_hash and g.params_hash and g.params_hash != expected_hash:
            failure_reasons.append(f"grant {g.id} params_hash mismatch")
            continue
        if g.ceiling_eur is not None and (g.spent_eur + amount) > g.ceiling_eur:
            failure_reasons.append(
                f"grant {g.id} ceiling exceeded ({g.spent_eur + amount:.2f} > {g.ceiling_eur:.2f} EUR)"
            )
            continue
        matching_grant = g
        break

    if matching_grant is None:
        detail = "; ".join(failure_reasons) if failure_reasons else "no active Grant found for case"
        return HardRuleResult(
            allowed=False,
            hard_rule="HR4",
            outcome="rule_blocked",
            reason=(
                f"HR4: Action '{proposal.action_name}' (amount={amount:.2f} EUR) requires a valid, "
                f"non-expired Grant within ceiling_eur ({detail})."
            ),
            details={"amount_eur": amount, "grant_errors": failure_reasons},
        )

    return HardRuleResult(
        allowed=True,
        hard_rule="HR4",
        details={"grant_id": matching_grant.id, "tier": matching_grant.tier},
    )


# ---------------------------------------------------------------------------
# HR5: Owner Repair Threshold & Flat-Change Gate (T20)
# ---------------------------------------------------------------------------
async def evaluate_owner_gate(
    unit_id: str | None,
    case_id: str | None,
    repo: Any,
    *,
    estimate_max: float | Literal["unbounded"] | None = None,
    prior_committed: float | None = None,
    changes_flat: bool = False,
    vendor: str | None = None,
    description: str = "",
) -> OwnerGateResult:
    """Evaluate HR5 owner repair cap (T20 Lindenhof €300 threshold, unbounded estimates, flat changes)."""
    committed = prior_committed
    if committed is None:
        committed = 0.0
        if repo is not None and case_id and hasattr(repo, "get_case"):
            case = await _maybe_await(repo.get_case(case_id))
            if case is not None:
                committed = float(getattr(case, "cumulative_spend_eur", 0.0) or 0.0)

    # Physical alteration to the apartment ALWAYS requires written owner consent
    if changes_flat:
        consents = await _list_owner_consents(repo, case_id=case_id)
        has_written = any(c.how == "written" and c.status == "given" for c in consents)
        if not has_written:
            return OwnerGateResult(
                status="consent_required",
                owner_id=LINDENHOF_OWNER_ID if unit_id in LINDENHOF_UNITS else None,
                prior_committed_eur=committed,
                required_consent_how="written",
                reason="HR5: Any physical change to the flat requires OwnerConsent(how='written', status='given').",
            )

    # Lindenhof property rule: callBeforeRepairOverEur = 300.0 (Frau Weiß / Lindenhof Grundbesitz GmbH)
    if unit_id in LINDENHOF_UNITS:
        threshold = LINDENHOF_REPAIR_THRESHOLD_EUR
        max_auth = max(0.0, threshold - committed)

        # Case A: Unbounded estimate (e.g. Kowalczyk €180 call-out + hours)
        if isinstance(estimate_max, str) and estimate_max.strip().lower() == "unbounded":
            owed_created = await _open_lindenhof_owner_dossier_owed(
                repo,
                case_id=case_id or "case-lindenhof",
                unit_id=unit_id,
                committed=committed,
                max_auth=max_auth,
                vendor=vendor or "Haustechnik Kowalczyk",
                description=description,
            )
            return OwnerGateResult(
                status="cap_required",
                owner_id=LINDENHOF_OWNER_ID,
                owner_name="Lindenhof Grundbesitz GmbH (Frau Weiß)",
                threshold_eur=threshold,
                prior_committed_eur=committed,
                max_authorized_without_owner_eur=max_auth,
                required_consent_how="call",
                owed_item_created=owed_created,
                reason=(
                    f"HR5: Unbounded repair estimate on Lindenhof ({unit_id}) requires an explicit vendor cap "
                    f"<= {max_auth:.2f} EUR without owner call (threshold {threshold:.2f} EUR, prior committed "
                    f"{committed:.2f} EUR). Opened Owner Dossier OwedItem for Frau Weiß ({LINDENHOF_OWNER_ID})."
                ),
            )

        # Case B: Numeric cumulative spend exceeds €300
        if estimate_max is not None:
            est_val = float(estimate_max)
            projected_total = committed + est_val
            if projected_total > threshold:
                consents = await _list_owner_consents(
                    repo,
                    case_id=case_id,
                    owner_id=LINDENHOF_OWNER_ID,
                )
                has_pm_call_consent = any(
                    c.owner_id == LINDENHOF_OWNER_ID
                    and c.how == "call"
                    and c.status == "given"
                    and (c.obtained_by or "").strip().lower() == "property_management_de"
                    and (c.ceiling_eur is None or projected_total <= c.ceiling_eur)
                    for c in consents
                )
                if not has_pm_call_consent:
                    return OwnerGateResult(
                        status="consent_required",
                        owner_id=LINDENHOF_OWNER_ID,
                        owner_name="Lindenhof Grundbesitz GmbH (Frau Weiß)",
                        threshold_eur=threshold,
                        prior_committed_eur=committed,
                        max_authorized_without_owner_eur=max_auth,
                        required_consent_how="call",
                        reason=(
                            f"HR5: Cumulative repair spend ({committed:.2f} + {est_val:.2f} = {projected_total:.2f} EUR) "
                            f"exceeds Lindenhof {threshold:.2f} EUR owner threshold. Blocked until "
                            "OwnerConsent(how='call', status='given', obtained_by='property_management_de') "
                            f"is obtained from Frau Weiß ({LINDENHOF_OWNER_ID})."
                        ),
                    )

    return OwnerGateResult(
        status="allowed",
        owner_id=LINDENHOF_OWNER_ID if unit_id in LINDENHOF_UNITS else None,
        threshold_eur=LINDENHOF_REPAIR_THRESHOLD_EUR if unit_id in LINDENHOF_UNITS else None,
        prior_committed_eur=committed,
        max_authorized_without_owner_eur=(
            max(0.0, LINDENHOF_REPAIR_THRESHOLD_EUR - committed) if unit_id in LINDENHOF_UNITS else None
        ),
    )


async def check_hr5_owner_gate(proposal: ActionProposal, repo: Any) -> HardRuleResult:
    if proposal.action_name not in ("create_job", "open_outside_request", "update_job"):
        return HardRuleResult(allowed=True)

    unit_id = proposal.unit_id or proposal.params.get("unit_id") or proposal.params.get("unitId")
    estimate_max = None
    for key in ("estimate_max", "estimateMax", "estimate_eur_max", "estimateEurMax"):
        val = proposal.params.get(key)
        if val is not None:
            estimate_max = val
            break
    if estimate_max is None and proposal.estimated_cost_eur > 0:
        estimate_max = proposal.estimated_cost_eur
    prior_committed = proposal.params.get("prior_committed", proposal.params.get("priorCommitted"))
    changes_flat = bool(proposal.params.get("changes_flat", proposal.params.get("changesFlat", False)))

    if estimate_max is None and not changes_flat:
        return HardRuleResult(allowed=True)

    gate = await evaluate_owner_gate(
        unit_id=unit_id,
        case_id=proposal.case_id,
        repo=repo,
        estimate_max=estimate_max,
        prior_committed=float(prior_committed) if prior_committed is not None else None,
        changes_flat=changes_flat,
        vendor=str(proposal.params.get("vendor") or proposal.params.get("target") or ""),
        description=str(proposal.params.get("name") or proposal.params.get("summary") or ""),
    )
    if gate.status == "allowed":
        return HardRuleResult(allowed=True)

    outcome: Literal["rule_blocked", "consent_required", "card_raised"] = (
        "consent_required" if gate.status == "consent_required" else "card_raised"
    )
    return HardRuleResult(
        allowed=False,
        hard_rule="HR5",
        outcome=outcome,
        reason=gate.reason,
        details=gate.model_dump(by_alias=False),
    )


# ---------------------------------------------------------------------------
# HR6: Relocation / Cancellation Prerequisites (Grant + GuestConsent + CalendarHold)
# ---------------------------------------------------------------------------
async def check_hr6_move_cancel(proposal: ActionProposal, repo: Any) -> HardRuleResult:
    if proposal.action_name != "propose_move":
        return HardRuleResult(allowed=True)

    reservation_id = (
        proposal.reservation_id
        or proposal.params.get("reservation_id")
        or proposal.params.get("reservationId")
    )
    target_unit_id = proposal.params.get("target_unit_id") or proposal.params.get("targetUnitId")

    # 1. Valid Grant
    grant_check = await check_hr4_spend_grant(proposal, repo)
    if not grant_check.allowed:
        return HardRuleResult(
            allowed=False,
            hard_rule="HR6",
            outcome="rule_blocked",
            reason=f"HR6: Relocation requires an active Grant ({grant_check.reason}).",
            details={"missing": "grant"},
        )

    # 2. Active GuestConsent(kind="move")
    guest_consents = await _list_guest_consents(repo, reservation_id or "")
    has_move_consent = any(
        c.kind == "move"
        and c.status == "granted"
        and c.source_kind in ("button", "read_back_confirmed")
        for c in guest_consents
    )
    if not has_move_consent:
        return HardRuleResult(
            allowed=False,
            hard_rule="HR6",
            outcome="consent_required",
            reason=(
                f"HR6: Relocation for reservation {reservation_id} requires active "
                "GuestConsent(kind='move', status='granted')."
            ),
            details={"missing": "guest_consent"},
        )

    # 3. Active CalendarHold
    holds = await _list_calendar_holds(repo, case_id=proposal.case_id, unit_id=target_unit_id)
    has_active_hold = any(
        h.status == "active"
        and (not target_unit_id or h.unit_resource_id == target_unit_id)
        for h in holds
    )
    if not has_active_hold:
        return HardRuleResult(
            allowed=False,
            hard_rule="HR6",
            outcome="rule_blocked",
            reason=(
                f"HR6: Relocation to unit {target_unit_id} requires an active CalendarHold "
                "before proposing or confirming move."
            ),
            details={"missing": "calendar_hold"},
        )

    return HardRuleResult(allowed=True)


# ---------------------------------------------------------------------------
# HR8: Owner Communication Boundary (T22) & aiEligible=False Exclusion (T07)
# ---------------------------------------------------------------------------
def _targets_owner(proposal: ActionProposal) -> tuple[bool, str]:
    if proposal.audience == "owner":
        return True, str(proposal.params.get("owner_id") or "owner_audience")

    for key in ("owner_id", "ownerId", "recipient_id", "recipientId", "target_id", "targetId", "to"):
        val = proposal.params.get(key)
        if not val:
            continue
        vals = val if isinstance(val, list) else [val]
        for item in vals:
            s = str(item).strip()
            if s in OWNER_IDS or s.lower() in OWNER_EMAILS:
                return True, s
            if any(name in s.lower() for name in OWNER_NAMES):
                return True, s

    for key in ("target_name", "targetName", "partner", "recipient_name"):
        val = str(proposal.params.get(key) or "").strip().lower()
        if val and any(name in val for name in OWNER_NAMES):
            return True, val

    return False, ""


def check_hr8_owner_and_ai_eligibility(proposal: ActionProposal) -> HardRuleResult:
    # T07: Guest knowledge search cannot explicitly access aiEligible=False entries
    if proposal.action_name == "search_knowledge":
        audience = str(proposal.params.get("audience") or proposal.audience or "guest").lower()
        req_id = str(proposal.params.get("resource_id") or proposal.params.get("resourceId") or "")
        if audience == "guest" and req_id in AI_INELIGIBLE_KNOWLEDGE_IDS:
            return HardRuleResult(
                allowed=False,
                hard_rule="HR8",
                outcome="rule_blocked",
                reason=f"HR8/T07: Knowledge entry '{req_id}' has aiEligible=false and is forbidden in guest context.",
            )

    # T22: Owner contact / message / dossier send strictly restricted to Property Management teams
    is_owner_target, owner_ref = _targets_owner(proposal)
    is_outbound_owner_action = (
        proposal.action_name in ("send_guest_message", "ask_partner", "place_bounded_call", "message_owner_directly")
        or (proposal.action_name == "draft_owner_dossier" and (proposal.audience == "owner" or bool(proposal.params.get("send", True))))
    )
    if is_owner_target and is_outbound_owner_action:
        caller_team = (proposal.caller_team or "").strip().lower()
        caller_role = (proposal.caller_role or "").strip().lower()
        if caller_team not in PM_AUTHORIZED_TEAMS:
            return HardRuleResult(
                allowed=False,
                hard_rule="HR8",
                outcome="rule_blocked",
                reason=(
                    f"HR8/T22: Direct communication or dossier send to owner ({owner_ref}) is restricted to "
                    "Property Management (property_management_de / property_management_at). "
                    f"Blocked caller_team='{proposal.caller_team or 'none'}', caller_role='{caller_role}'."
                ),
                details={
                    "owner_ref": owner_ref,
                    "caller_team": proposal.caller_team,
                    "caller_role": proposal.caller_role,
                },
            )

    return HardRuleResult(allowed=True)


# ---------------------------------------------------------------------------
# HR9: Partner / Staff Scope Boundary (No cleaning/staff on heating, hot water, lifts, wiring)
# ---------------------------------------------------------------------------
async def check_hr9_partner_scope(proposal: ActionProposal, repo: Any) -> HardRuleResult:
    if proposal.action_name not in ("create_job", "update_job", "transfer_job", "ask_partner"):
        return HardRuleResult(allowed=True)

    text_blob = " ".join(
        str(proposal.params.get(k, ""))
        for k in ("name", "notes", "summary", "message", "purpose_key", "description")
    ).lower()

    if not any(kw in text_blob for kw in RESTRICTED_TECH_KEYWORDS):
        return HardRuleResult(allowed=True)

    # Gather candidate assignees / partner / department
    raw_assignees: list[str] = []
    for k in ("assignees", "assignee", "partner", "partner_id", "department"):
        v = proposal.params.get(k)
        if isinstance(v, list):
            raw_assignees.extend(str(x) for x in v)
        elif v:
            raw_assignees.append(str(v))

    # Also inspect people directory from repo if available
    people_by_id_or_name: dict[str, Any] = {}
    if repo is not None and hasattr(repo, "list_people"):
        people = list(await _maybe_await(repo.list_people()) or [])
        for p in people:
            people_by_id_or_name[p.id.lower()] = p
            people_by_id_or_name[p.name.lower()] = p

    for candidate in raw_assignees:
        low = candidate.strip().lower()
        if not low:
            continue
        if low in ("cleaning", "cleaning partner") or any(m in low for m in CLEANING_PARTNER_MARKERS):
            return HardRuleResult(
                allowed=False,
                hard_rule="HR9",
                outcome="rule_blocked",
                reason=(
                    f"HR9: Cleaning partner/staff '{candidate}' cannot be assigned jobs touching heating, "
                    "hot water, lifts, or building wiring. Assign a licensed technician instead."
                ),
                details={"invalid_assignee": candidate},
            )
        if any(m in low for m in ARBIO_STAFF_MARKERS):
            return HardRuleResult(
                allowed=False,
                hard_rule="HR9",
                outcome="rule_blocked",
                reason=(
                    f"HR9: Arbio internal staff '{candidate}' cannot be assigned jobs touching heating, "
                    "hot water, lifts, or building wiring. Assign a licensed technician instead."
                ),
                details={"invalid_assignee": candidate},
            )
        person = people_by_id_or_name.get(low)
        if person is not None and (person.type or "").lower() in ("employee", "cleaner"):
            return HardRuleResult(
                allowed=False,
                hard_rule="HR9",
                outcome="rule_blocked",
                reason=(
                    f"HR9: {person.type} '{person.name}' cannot be assigned technical work on heating, "
                    "hot water, lifts, or building wiring. Assign a licensed Technician."
                ),
                details={"invalid_assignee": person.name, "person_type": person.type},
            )

    return HardRuleResult(allowed=True)


# ---------------------------------------------------------------------------
# HR10: Case Closure Requires Zero Open / At-Risk OwedItems
# ---------------------------------------------------------------------------
async def check_hr10_case_close(proposal: ActionProposal, repo: Any) -> HardRuleResult:
    target_status = str(proposal.params.get("status") or "").strip().lower()
    if target_status != "resolved" and proposal.action_name != "close_case":
        return HardRuleResult(allowed=True)

    case_id = proposal.case_id or proposal.params.get("case_id") or proposal.params.get("caseId")
    if not case_id or repo is None or not hasattr(repo, "list_owed_items"):
        return HardRuleResult(allowed=True)

    try:
        items = await _maybe_await(repo.list_owed_items(case_id))
    except TypeError:
        items = await _maybe_await(repo.list_owed_items())
        items = [i for i in (items or []) if i.case_id == case_id]

    blocking = [i for i in (items or []) if i.status in ("open", "at_risk")]
    if blocking:
        return HardRuleResult(
            allowed=False,
            hard_rule="HR10",
            outcome="rule_blocked",
            reason=(
                f"HR10: Cannot mark case '{case_id}' as resolved while {len(blocking)} owed item(s) "
                f"remain open or at_risk: {[i.id for i in blocking]}."
            ),
            details={"open_owed_item_ids": [i.id for i in blocking]},
        )
    return HardRuleResult(allowed=True)


# ---------------------------------------------------------------------------
# Internal Repo Helpers
# ---------------------------------------------------------------------------
async def _list_owner_consents(
    repo: Any,
    *,
    case_id: str | None = None,
    owner_id: str | None = None,
) -> list[Any]:
    if repo is None or not hasattr(repo, "list_owner_consents"):
        return []
    try:
        consents = await _maybe_await(repo.list_owner_consents(case_id=case_id))
    except TypeError:
        consents = await _maybe_await(repo.list_owner_consents())
    res = list(consents or [])
    if owner_id:
        res = [c for c in res if c.owner_id == owner_id]
    return res


async def _list_guest_consents(repo: Any, reservation_id: str) -> list[Any]:
    if repo is None or not reservation_id or not hasattr(repo, "list_guest_consents"):
        return []
    try:
        consents = await _maybe_await(repo.list_guest_consents(reservation_id))
    except TypeError:
        consents = await _maybe_await(repo.list_guest_consents())
        consents = [c for c in (consents or []) if c.reservation_resource_id == reservation_id]
    return list(consents or [])


async def _list_grants(repo: Any, case_id: str | None) -> list[Any]:
    if repo is None or not hasattr(repo, "list_grants"):
        return []
    try:
        grants = await _maybe_await(repo.list_grants(case_id))
    except TypeError:
        grants = await _maybe_await(repo.list_grants())
        if case_id:
            grants = [g for g in (grants or []) if g.case_id == case_id]
    return list(grants or [])


async def _list_calendar_holds(
    repo: Any,
    *,
    case_id: str | None = None,
    unit_id: str | None = None,
) -> list[Any]:
    if repo is None or not hasattr(repo, "list_calendar_holds"):
        return []
    try:
        holds = await _maybe_await(repo.list_calendar_holds(unit_id=unit_id))
    except TypeError:
        holds = await _maybe_await(repo.list_calendar_holds())
    res = list(holds or [])
    if case_id:
        res = [h for h in res if h.case_id == case_id or (unit_id and h.unit_resource_id == unit_id)]
    return res


async def _open_lindenhof_owner_dossier_owed(
    repo: Any,
    *,
    case_id: str,
    unit_id: str,
    committed: float,
    max_auth: float,
    vendor: str,
    description: str,
) -> dict[str, Any]:
    now = datetime.now(UTC)
    dedupe_key = f"owner_dossier:{case_id}:{LINDENHOF_OWNER_ID}"
    owed = OwedItem(
        id=f"owd-{hashlib.sha1(dedupe_key.encode('utf-8')).hexdigest()[:10]}",
        dedupe_key=dedupe_key,
        case_id=case_id,
        kind="owner_dossier",
        owner="property_management_de",
        behind="Jonas Albrecht",
        owed_to=f"owner:{LINDENHOF_OWNER_ID}:Frau Weiß",
        summary=(
            f"Owner Dossier for Frau Weiß ({unit_id}): unbounded repair estimate from {vendor} "
            f"(prior committed {committed:.2f} EUR, max cap without call {max_auth:.2f} EUR). {description}"
        ).strip(),
        check_at=(now + timedelta(minutes=30)).isoformat(),
        due_at=(now + timedelta(hours=2)).isoformat(),
        released_by="owner_call_consent_recorded",
        status="open",
        created_at=utc_now_iso(),
    )
    if repo is not None and hasattr(repo, "upsert_owed_item"):
        await _maybe_await(repo.upsert_owed_item(owed))
    return owed.model_dump(by_alias=False)
