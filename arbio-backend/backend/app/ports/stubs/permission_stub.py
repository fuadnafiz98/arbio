from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.identity.claims import ActorClaims
from backend.app.ports.permission import PermissionDecision
from backend.app.settings import get_policy_stub_path


class PermissionStub:
    """Policy-stub-backed PermissionPort evaluating backend/config/policy.stub.json."""

    def __init__(self, policy_path: Path | str | None = None) -> None:
        self._policy_path = Path(policy_path) if policy_path is not None else get_policy_stub_path()
        self._policy: dict[str, Any] = self._load_policy()
        self._unit_to_rule: dict[str, dict[str, Any]] = {}
        self._owner_to_rule: dict[str, dict[str, Any]] = {}
        self._build_indexes()

    def _load_policy(self) -> dict[str, Any]:
        if not self._policy_path.exists():
            return {
                "teams": {},
                "pmOnlyOwnerTeams": ["property_management_de", "property_management_at"],
                "ownerRules": {},
                "forbiddenActions": ["book_hotel", "execute_refund", "message_owner_directly"],
                "slaMinutes": {"urgent": 5, "high": 120, "medium": 480, "low": 1440},
                "hardRules": {},
            }
        return json.loads(self._policy_path.read_text(encoding="utf-8"))

    def _build_indexes(self) -> None:
        self._unit_to_rule.clear()
        self._owner_to_rule.clear()
        owner_rules = self._policy.get("ownerRules", {})
        if not isinstance(owner_rules, dict):
            return
        for key, rule in owner_rules.items():
            if not isinstance(rule, dict):
                continue
            if rule.get("unitId"):
                self._unit_to_rule[str(rule["unitId"])] = rule
            for uid in rule.get("unitIds", []) or []:
                self._unit_to_rule[str(uid)] = rule
            if key.startswith("unt-"):
                self._unit_to_rule[str(key)] = rule
            owner_id = rule.get("ownerId")
            if owner_id and str(owner_id) not in self._owner_to_rule:
                self._owner_to_rule[str(owner_id)] = rule

    def reload(self) -> None:
        """Reload policy.stub.json from disk and rebuild lookup indexes."""
        self._policy = self._load_policy()
        self._build_indexes()

    @property
    def policy(self) -> dict[str, Any]:
        return self._policy

    def _pm_only_teams(self) -> set[str]:
        raw = self._policy.get("pmOnlyOwnerTeams", [])
        return {str(t).strip().lower() for t in raw if str(t).strip()}

    def _forbidden_actions(self) -> set[str]:
        raw = self._policy.get("forbiddenActions", [])
        return {str(a).strip().lower() for a in raw if str(a).strip()}

    def _lookup_owner_rule_sync(
        self,
        *,
        property_id: str | None = None,
        unit_id: str | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        owner_rules = self._policy.get("ownerRules", {})
        if not isinstance(owner_rules, dict):
            return None
        if unit_id:
            if unit_id in owner_rules and isinstance(owner_rules[unit_id], dict):
                return dict(owner_rules[unit_id])
            if unit_id in self._unit_to_rule:
                return dict(self._unit_to_rule[unit_id])
        if property_id and property_id in owner_rules and isinstance(owner_rules[property_id], dict):
            return dict(owner_rules[property_id])
        if owner_id and owner_id in self._owner_to_rule:
            return dict(self._owner_to_rule[owner_id])
        return None

    async def get_owner_rule(
        self,
        *,
        property_id: str | None = None,
        unit_id: str | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        return self._lookup_owner_rule_sync(
            property_id=property_id,
            unit_id=unit_id,
            owner_id=owner_id,
        )

    async def can_message_owner(
        self,
        claims: ActorClaims,
        *,
        owner_id: str | None = None,
    ) -> PermissionDecision:
        pm_teams = self._pm_only_teams()
        team = (claims.team or "").strip().lower()
        rule = self._lookup_owner_rule_sync(owner_id=owner_id) if owner_id else None

        if claims.role not in ("admin", "system"):
            return PermissionDecision(
                allowed=False,
                rule="HR8",
                reason=(
                    f"HR8/T22: Role '{claims.role}' is not authorized to message property owners; "
                    f"only {sorted(pm_teams)} may contact owners."
                ),
                metadata={"ownerId": owner_id, "pmOnlyOwnerTeams": sorted(pm_teams)},
            )

        if team not in pm_teams:
            return PermissionDecision(
                allowed=False,
                rule="HR8",
                reason=(
                    f"HR8/T22: Team '{claims.team or 'none'}' cannot message property owners directly; "
                    f"must route through {sorted(pm_teams)}."
                ),
                metadata={"ownerId": owner_id, "pmOnlyOwnerTeams": sorted(pm_teams)},
            )

        return PermissionDecision(
            allowed=True,
            rule="HR8",
            reason=f"Authorized PM team '{team}' may message owner.",
            metadata={"ownerId": owner_id, "ownerRule": rule},
        )

    async def check_spend_ceiling(
        self,
        claims: ActorClaims,
        amount_eur: float,
        *,
        property_id: str | None = None,
        unit_id: str | None = None,
        cumulative_spend_eur: float = 0.0,
    ) -> PermissionDecision:
        projected_total = float(cumulative_spend_eur) + float(amount_eur)
        owner_rule = self._lookup_owner_rule_sync(property_id=property_id, unit_id=unit_id)

        # 1. Check owner call-before-repair threshold (HR5 / T20)
        if owner_rule is not None and owner_rule.get("callBeforeRepairOverEur") is not None:
            owner_threshold = float(owner_rule["callBeforeRepairOverEur"])
            if projected_total > owner_threshold:
                return PermissionDecision(
                    allowed=False,
                    rule="HR5",
                    requires_owner_approval=True,
                    ceiling_eur=owner_threshold,
                    reason=(
                        f"HR5: Projected repair spend ({projected_total:.2f} EUR) exceeds owner threshold "
                        f"({owner_threshold:.2f} EUR) for {owner_rule.get('propertyName', property_id or unit_id)}; "
                        f"PM team '{owner_rule.get('pmTeam')}' must contact owner before proceeding."
                    ),
                    metadata={
                        "projectedTotalEur": projected_total,
                        "ownerId": owner_rule.get("ownerId"),
                        "pmTeam": owner_rule.get("pmTeam"),
                    },
                )

        # 2. Check team spend ceiling (HR4)
        teams = self._policy.get("teams", {})
        team_key = (claims.team or "").strip().lower()
        team_cfg = teams.get(team_key) if isinstance(teams, dict) else None
        if isinstance(team_cfg, dict) and team_cfg.get("spendCeilingEur") is not None:
            team_ceiling = float(team_cfg["spendCeilingEur"])
            if projected_total > team_ceiling:
                return PermissionDecision(
                    allowed=False,
                    rule="HR4",
                    ceiling_eur=team_ceiling,
                    reason=(
                        f"HR4: Projected spend ({projected_total:.2f} EUR) exceeds team '{team_key}' "
                        f"spend ceiling ({team_ceiling:.2f} EUR)."
                    ),
                    metadata={"projectedTotalEur": projected_total, "team": team_key},
                )
            return PermissionDecision(
                allowed=True,
                rule="HR4",
                ceiling_eur=team_ceiling,
                reason=f"Spend ({projected_total:.2f} EUR) within team '{team_key}' ceiling ({team_ceiling:.2f} EUR).",
                metadata={"projectedTotalEur": projected_total, "team": team_key},
            )

        if claims.role in ("guest", "vendor"):
            return PermissionDecision(
                allowed=False,
                rule="HR4",
                ceiling_eur=0.0,
                reason=f"HR4: Role '{claims.role}' has zero autonomous spend authority.",
                metadata={"projectedTotalEur": projected_total},
            )

        return PermissionDecision(
            allowed=True,
            rule="HR4",
            ceiling_eur=owner_rule.get("callBeforeRepairOverEur") if owner_rule else None,
            reason=f"Spend ({projected_total:.2f} EUR) permitted.",
            metadata={"projectedTotalEur": projected_total},
        )

    async def can_execute_action(
        self,
        claims: ActorClaims,
        action: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> PermissionDecision:
        ctx = context or {}
        normalized_action = action.strip().lower()

        # 1. Explicitly forbidden autonomous actions
        if normalized_action in self._forbidden_actions():
            if normalized_action == "message_owner_directly":
                return await self.can_message_owner(claims, owner_id=ctx.get("owner_id") or ctx.get("ownerId"))
            return PermissionDecision(
                allowed=False,
                rule="POLICY_FORBIDDEN",
                reason=f"Action '{action}' is forbidden by Arbio operational policy.",
                metadata={"action": action},
            )

        # 2. Owner-facing actions (HR8)
        if "owner" in normalized_action and any(
            verb in normalized_action for verb in ("message", "contact", "email", "call", "notify")
        ):
            return await self.can_message_owner(claims, owner_id=ctx.get("owner_id") or ctx.get("ownerId"))

        # 3. Role boundary for non-staff actors
        if claims.role in ("guest", "vendor") and normalized_action not in {
            "send_guest_message",
            "upload_attachment",
            "update_job_status",
            "grant_entry_consent",
        }:
            return PermissionDecision(
                allowed=False,
                rule="ROLE_SCOPE",
                reason=f"Role '{claims.role}' cannot execute operational action '{action}'.",
                metadata={"role": claims.role, "action": action},
            )

        # 4. Entry consent / Stadtbahn owner-ask-before-entry gate (HR2)
        unit_id = ctx.get("unit_id") or ctx.get("unitId")
        property_id = ctx.get("property_id") or ctx.get("propertyId")
        requires_entry = bool(ctx.get("requires_entry") or ctx.get("requiresEntry"))
        if requires_entry:
            owner_rule = self._lookup_owner_rule_sync(property_id=property_id, unit_id=unit_id)
            has_owner_consent = bool(ctx.get("owner_consent_given") or ctx.get("ownerConsentGiven"))
            if owner_rule and owner_rule.get("askBeforeAnyEntry") and not has_owner_consent:
                return PermissionDecision(
                    allowed=False,
                    rule="HR2",
                    requires_owner_approval=True,
                    requires_entry_consent=True,
                    reason=(
                        f"HR2: Owner {owner_rule.get('ownerName')} requires prior approval before ANY "
                        f"entry into {owner_rule.get('unitName', unit_id)}."
                    ),
                    metadata={"ownerId": owner_rule.get("ownerId"), "unitId": unit_id},
                )

        # 5. Spend check if an estimated cost is present
        raw_cost = ctx.get("estimated_cost_eur", ctx.get("estimatedCostEur"))
        if raw_cost is not None and float(raw_cost) > 0:
            cumulative = float(ctx.get("cumulative_spend_eur", ctx.get("cumulativeSpendEur", 0.0)))
            spend_decision = await self.check_spend_ceiling(
                claims,
                float(raw_cost),
                property_id=property_id,
                unit_id=unit_id,
                cumulative_spend_eur=cumulative,
            )
            if not spend_decision.allowed:
                return spend_decision

        return PermissionDecision(
            allowed=True,
            reason=f"Action '{action}' permitted for actor '{claims.actor_id}' ({claims.role}).",
            metadata={"action": action, "role": claims.role, "team": claims.team},
        )
