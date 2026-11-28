from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from apps.api.deps import get_repo, maybe_await
from backend.app.identity.claims import ActorClaims, extract_actor_claims
from backend.app.identity.scope import can_message_owner
from packages.config import WORKSPACE_ROOT
from services.inheritance.resolver import (
    _OWNER_RULE_BY_UNIT_ID,
    _OWNER_RULES_BY_PROPERTY_ID,
    OwnerRule,
    resolve_from_repo,
    scrub_raw_credentials,
)

router = APIRouter(tags=["dashboards-property"])

_POLICY_STUB_PATH: Path = WORKSPACE_ROOT / "backend" / "config" / "policy.stub.json"

_EXPLICIT_PM_ROLE_HEADERS: frozenset[str] = frozenset(
    {
        "pm",
        "property_manager",
        "property_management",
        "property_management_de",
        "property_management_at",
    }
)


def _normalize(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _load_policy_thresholds() -> dict[str, Any]:
    """Load owner thresholds from ``backend/config/policy.stub.json`` or ``PermissionStub``."""
    if _POLICY_STUB_PATH.is_file():
        try:
            loaded = json.loads(_POLICY_STUB_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except Exception:
            pass

    try:
        from backend.app.ports.stubs.permission_stub import PermissionStub

        stub = PermissionStub()
        for attr in ("policy", "_policy", "config", "rules"):
            val = getattr(stub, attr, None)
            if isinstance(val, dict):
                return val
    except Exception:
        pass
    return {}


def _resolve_owner_rule(owner_identifier: str) -> tuple[str, OwnerRule] | None:
    needle = _normalize(owner_identifier)
    if not needle:
        return None
    for prop_id, rule in _OWNER_RULES_BY_PROPERTY_ID.items():
        if (
            _normalize(rule.owner_id) == needle
            or _normalize(prop_id) == needle
            or _normalize(rule.owner_name) == needle
            or needle in _normalize(rule.owner_name)
        ):
            return prop_id, rule
    return None


def _lookup_threshold_eur(
    policy: dict[str, Any],
    owner_rule: OwnerRule,
    property_id: str,
) -> float | None:
    """Resolve owner repair approval threshold from ``policy.stub.json`` with OwnerRule fallback."""
    owners_section = (
        policy.get("ownerRules")
        or policy.get("owner_rules")
        or policy.get("owner_thresholds")
        or policy.get("ownerThresholds")
        or policy.get("owners")
        or {}
    )
    if isinstance(owners_section, dict):
        for key in (property_id, owner_rule.owner_id, owner_rule.owner_name):
            entry = owners_section.get(key)
            if isinstance(entry, (int, float)):
                return float(entry)
            if isinstance(entry, dict):
                for field in (
                    "callBeforeRepairOverEur",
                    "call_before_repair_over_eur",
                    "thresholdEur",
                    "threshold_eur",
                    "budgetLimitEur",
                    "budget_limit_eur",
                ):
                    if entry.get(field) is not None:
                        return float(entry[field])
        for entry in owners_section.values():
            if isinstance(entry, dict) and entry.get("ownerId") == owner_rule.owner_id:
                for field in (
                    "callBeforeRepairOverEur",
                    "call_before_repair_over_eur",
                    "thresholdEur",
                    "threshold_eur",
                ):
                    if entry.get(field) is not None:
                        return float(entry[field])
    return owner_rule.call_before_repair_over_eur


def _authorize_property_access(
    request: Request,
    claims: ActorClaims,
    owner_id_param: str,
    resolved_rule: OwnerRule | None,
) -> None:
    """Enforce HR8 / T22: ONLY Property Management (PM) or the matching Property Owner may access."""
    # 1. PM-only owner channel check via shared identity scope helper
    if can_message_owner(claims):
        return

    # 2. Explicit PM role header without team override (e.g. X-Actor-Role: pm)
    raw_role_header = (request.headers.get("x-actor-role") or "").strip().lower()
    if raw_role_header in _EXPLICIT_PM_ROLE_HEADERS and (
        not claims.team or claims.team.strip().lower() in _EXPLICIT_PM_ROLE_HEADERS
    ):
        return

    # 3. Matching property owner (X-Actor-Role: owner / property + matching X-Owner-Id)
    if claims.role == "property":
        claim_owner = claims.owner_id or claims.actor_id
        if not claim_owner or claim_owner == "dev-property":
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "hr8_owner_identity_required",
                    "hardRule": "HR8/T22",
                    "message": "Owner callers must supply matching X-Owner-Id or X-Actor-Id.",
                },
            )
        cand = _normalize(str(claim_owner))
        valid_ids = {_normalize(owner_id_param)}
        if resolved_rule is not None:
            valid_ids.add(_normalize(resolved_rule.owner_id))
            valid_ids.add(_normalize(resolved_rule.owner_name))
        if cand in valid_ids or (
            resolved_rule is not None and cand in _normalize(resolved_rule.owner_name)
        ):
            return
        raise HTTPException(
            status_code=403,
            detail={
                "error": "hr8_cross_owner_violation",
                "hardRule": "HR8/T22",
                "message": "Owners may only access their own property dashboard.",
            },
        )

    # 4. Block all unauthorized callers (guests, vendors, non-PM staff/guest_comm/agent, etc.)
    raise HTTPException(
        status_code=403,
        detail={
            "error": "hr8_pm_or_owner_only",
            "hardRule": "HR8/T22",
            "message": (
                "Unauthorized caller for property owner dashboard. "
                "Requires Property Management (X-Actor-Team: property_management_de|at) "
                "or matching Owner (X-Actor-Role: owner + X-Owner-Id)."
            ),
        },
    )


@router.get("/dashboards/property/{owner_id}")
async def get_property_owner_dashboard(
    owner_id: str,
    request: Request,
    claims: ActorClaims = Depends(extract_actor_claims),
) -> dict[str, Any]:
    """Owner-scoped property portfolio dashboard (HR8 / T22 enforced).

    Returns:
      - Owner profile & policy rule
      - Owner-scoped units (via ``ResolvedUnitContext.to_owner_view()``, zero guest PII & zero raw codes)
      - Owner approvals
      - Owner messages
      - Cumulative spend per unit vs owner approval threshold (from ``policy.stub.json``)
    """
    resolved = _resolve_owner_rule(owner_id)

    # Enforce strict authorization BEFORE returning any portfolio details
    _authorize_property_access(
        request=request,
        claims=claims,
        owner_id_param=owner_id,
        resolved_rule=resolved[1] if resolved else None,
    )

    if resolved is None:
        raise HTTPException(status_code=404, detail=f"Property owner not found: {owner_id}")

    property_id, owner_rule = resolved
    repo = get_repo()
    policy = _load_policy_thresholds()
    threshold_eur = _lookup_threshold_eur(policy, owner_rule, property_id)

    owned_unit_ids = [
        uid for uid, pid in _OWNER_RULE_BY_UNIT_ID.items() if pid == property_id
    ]
    owned_unit_set = set(owned_unit_ids)

    unit_views: list[dict[str, Any]] = []
    for uid in owned_unit_ids:
        try:
            ctx = await resolve_from_repo(repo, uid, audience="owner")
            unit_views.append(ctx.to_owner_view())
        except KeyError:
            continue

    all_approvals = await maybe_await(repo.list_owner_approvals())
    owner_name_norm = _normalize(owner_rule.owner_name)
    scoped_approvals = [
        a
        for a in all_approvals
        if a.unit_resource_id in owned_unit_set
        or _normalize(a.owner_name) == owner_name_norm
        or _normalize(a.owner_name) in owner_name_norm
        or owner_name_norm in _normalize(a.owner_name)
    ]

    all_messages = await maybe_await(repo.list_owner_messages())
    scoped_messages = [
        m
        for m in all_messages
        if _normalize(m.owner_name) == owner_name_norm
        or _normalize(m.owner_name) in owner_name_norm
        or owner_name_norm in _normalize(m.owner_name)
    ]

    all_cases = await maybe_await(repo.list_cases())
    spend_by_unit: list[dict[str, Any]] = []
    total_portfolio_spend = 0.0

    for uview in unit_views:
        uid = uview["unitId"]
        unit_cases = [c for c in all_cases if uid in c.unit_resource_ids]
        case_spend = sum(float(c.cumulative_spend_eur or 0.0) for c in unit_cases)
        approved_quotes = sum(
            float(a.amount_eur or 0.0)
            for a in scoped_approvals
            if a.unit_resource_id == uid and a.status == "approved"
        )
        pending_quotes = sum(
            float(a.amount_eur or 0.0)
            for a in scoped_approvals
            if a.unit_resource_id == uid and a.status == "pending"
        )
        cumulative_eur = round(max(case_spend, approved_quotes), 2)
        total_portfolio_spend += cumulative_eur

        exceeded = bool(
            owner_rule.ask_before_any_entry
            or (threshold_eur is not None and cumulative_eur > threshold_eur)
        )
        headroom = (
            round(max(0.0, threshold_eur - cumulative_eur), 2)
            if threshold_eur is not None
            else None
        )
        spend_by_unit.append(
            {
                "unitId": uid,
                "unitName": uview["unitName"],
                "caseSpendEur": round(case_spend, 2),
                "approvedQuotesEur": round(approved_quotes, 2),
                "pendingQuotesEur": round(pending_quotes, 2),
                "cumulativeSpendEur": cumulative_eur,
                "thresholdEur": threshold_eur,
                "remainingHeadroomEur": headroom,
                "askBeforeAnyEntry": owner_rule.ask_before_any_entry,
                "thresholdExceeded": exceeded,
            }
        )

    return {
        "scope": "property_owner",
        "owner": {
            "ownerId": owner_rule.owner_id,
            "ownerName": owner_rule.owner_name,
            "propertyId": property_id,
            "pmTeam": owner_rule.pm_team,
            "hvContact": owner_rule.hv_contact,
            "thresholdEur": threshold_eur,
            "askBeforeAnyEntry": owner_rule.ask_before_any_entry,
            "writtenConsentForChanges": owner_rule.written_consent_for_changes,
            "notes": owner_rule.notes,
        },
        "units": unit_views,
        "approvals": [
            {
                **a.model_dump(by_alias=True),
                "summary": scrub_raw_credentials(a.summary),
            }
            for a in scoped_approvals
        ],
        "messages": [
            {
                **m.model_dump(by_alias=True),
                "body": scrub_raw_credentials(m.body),
            }
            for m in scoped_messages
        ],
        "spendByUnit": spend_by_unit,
        "totalCumulativeSpendEur": round(total_portfolio_spend, 2),
    }
