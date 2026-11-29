"""Answers permission checks from ``config/policy.stub.json`` (plan section 25.6)."""

import json
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from app.ports.permission import (
    Approver,
    DeciderAnswer,
    OnShift,
    PermissionAnswer,
    PropertyRules,
)
from app.timeutil import DEFAULT_ZONE as BERLIN


def _holds(when: dict[str, Any], ctx: dict[str, Any]) -> bool:
    for op, spec in when.items():
        if op == "present" and not all(ctx.get(k) not in (None, "", []) for k in spec):
            return False
        if op == "missing" and any(ctx.get(k) not in (None, "", []) for k in spec):
            return False
        for key, value in spec.items() if isinstance(spec, dict) else []:
            have = ctx.get(key)
            if op == "gt" and not (isinstance(have, int | float) and have > value):
                return False
            if op == "eq" and have != value:
                return False
            if op == "ne" and have == value:
                return False
            if op == "in" and have not in value:
                return False
            if op == "not_in" and have in value:
                return False
            if op == "not_prefix" and str(have or "").startswith(value):
                return False
            if op == "ne_field" and have == ctx.get(value):
                return False
    return True


class PermissionStub:
    mode = "stub"

    def __init__(self, config_dir: Path, now: Callable[[], datetime]):
        self.policy = json.loads((config_dir / "policy.stub.json").read_text())
        self.shifts = json.loads((config_dir / "shifts.seed.json").read_text())["shifts"]
        self.now = now
        self.adjustments: list[dict[str, Any]] = []

    # -- helpers ------------------------------------------------------------------------

    def _resolve_ref(self, ref: str, ctx: dict[str, Any]) -> str:
        if ref == "{pm_team}":
            return self.policy["pm_team_by_city"].get(
                ctx.get("city") or "", "property_management_de"
            )
        if ref == "{money_team}":
            amount = float(ctx.get("amount_eur") or 0)
            for step in self.policy["money_approvers"]:
                if amount <= step["up_to_eur"]:
                    return step["team"]
            return self.policy["money_approvers"][-1]["team"]
        if ref == "{owner}":
            rules = self.policy["properties"].get(ctx.get("property_id") or "", {})
            managers = rules.get("managers") or [{"sub": "unknown"}]
            return managers[0]["sub"]
        return ref

    def _shift_matches(self, shift: dict[str, Any], at: datetime) -> tuple[bool, datetime | None]:
        local = at.astimezone(BERLIN)
        start_t, end_t = time.fromisoformat(shift["from"]), time.fromisoformat(shift["to"])
        for day_offset in (0, -1):  # a night shift may have started yesterday
            day = local.date() + timedelta(days=day_offset)
            if day.isoweekday() not in shift["weekdays"]:
                continue
            if shift.get("valid_on"):
                lo, hi = (date.fromisoformat(d) for d in shift["valid_on"])
                if not lo <= day < hi:
                    continue
            start = datetime.combine(day, start_t, BERLIN)
            end = datetime.combine(day, end_t, BERLIN)
            if end <= start:
                end += timedelta(days=1)
            if start <= local < end:
                return True, end
        return False, None

    async def on_shift(self, team: str) -> tuple[list[OnShift], str | None]:
        now = self.now()
        people = []
        for s in self.shifts:
            if s["team"] != team:
                continue
            ok, until = self._shift_matches(s, now)
            if ok and until is not None:
                people.append(OnShift(sub=s["sub"], name=s["name"], until=until.isoformat()))
        if people:
            return people, None
        # Earliest next start within a week.
        for minutes in range(15, 7 * 24 * 60, 15):
            at = now + timedelta(minutes=minutes)
            if any(s["team"] == team and self._shift_matches(s, at)[0] for s in self.shifts):
                return [], at.astimezone(BERLIN).isoformat()
        return [], None

    # -- port ---------------------------------------------------------------------------

    async def check(
        self, actor: dict[str, Any], action: str, resource: dict[str, Any], context: dict[str, Any]
    ) -> PermissionAnswer:
        ctx = {**resource, **context, "actor_team": actor.get("team")}
        if action == "assignment:coverage":
            city = str(ctx.get("city") or "").strip().casefold()
            city = "wien" if city == "vienna" else city
            local_team = {
                name.casefold(): team for name, team in self.policy["pm_team_by_city"].items()
            }.get(city)
            ctx["local_property_team"] = local_team is not None and local_team == ctx.get("team")
        spec = self.policy["actions"].get(action, self.policy["default"])
        chosen: dict[str, Any] = spec
        for rule in spec.get("rules", []):
            if _holds(rule.get("when", {}), ctx):
                chosen = {**spec, **rule}
                break
        decision = chosen["decision"]
        approver = None
        on_shift: list[OnShift] = []
        next_at = None
        if decision == "ask":
            raw = chosen.get("approver") or {"type": "team", "ref": "guest_comm_de_at"}
            ref = self._resolve_ref(raw["ref"], ctx)
            approver = Approver(type=raw["type"], ref=ref)
            if approver.type == "team":
                on_shift, next_at = await self.on_shift(ref)
        limits: dict[str, Any] = {}
        if approver and approver.type == "team":
            limit = self.policy["team_limits_eur"].get(approver.ref)
            if limit is not None:
                limits["max_amount_eur"] = limit
        if ctx.get("property_id"):
            prop = self.policy["properties"].get(ctx["property_id"])
            if prop:
                limits["consent_threshold_eur"] = prop["consent_threshold_eur"]
        return PermissionAnswer(
            decision=decision,
            approver=approver,
            limits=limits,
            on_shift=on_shift,
            next_available_at=next_at,
            undo_window_seconds=chosen.get("undo_window_seconds") if decision == "notify" else None,
            reason=chosen.get("reason"),
            policy_version=self.policy["policy_version"],
        )

    async def check_decider(
        self,
        decider: dict[str, Any],
        action: str,
        context: dict[str, Any],
        granted: dict[str, Any],
        step_up: bool,
    ) -> DeciderAnswer:
        kind = context.get("kind")
        role = decider.get("role")
        if kind == "guest_consent":
            ok = role == "guest" and context.get("reservation_id") in decider.get(
                "reservation_ids", []
            )
            return DeciderAnswer(valid=ok, reason=None if ok else "not_the_guest")
        if kind == "owner_consent":
            if role == "property_manager":
                ok = context.get("property_id") in decider.get("property_ids", [])
                return DeciderAnswer(valid=ok, reason=None if ok else "not_the_owner")
            if role == "admin" and str(decider.get("team", "")).startswith("property_management"):
                return DeciderAnswer(valid=True)
            return DeciderAnswer(valid=False, reason="wrong_team")
        if role != "admin":
            return DeciderAnswer(valid=False, reason="wrong_role")
        team = decider.get("team")
        approver_team = context.get("approver_ref")
        senior = {
            "guest_experience": {"guest_comm_de_at"},
            "finops": {"guest_comm_de_at", "guest_experience"},
        }
        if (
            approver_team
            and team != approver_team
            and approver_team not in senior.get(team or "", set())
        ):
            return DeciderAnswer(valid=False, reason="wrong_team")
        if kind in ("amount", "conditional") and not step_up:
            return DeciderAnswer(valid=False, reason="step_up_required")
        amount = granted.get("amount_eur") or granted.get("ceiling_eur")
        if amount is not None:
            limit = self.policy["team_limits_eur"].get(team or "", 0)
            if float(amount) > limit:
                return DeciderAnswer(valid=False, reason="above_limit", limit_eur=limit)
        return DeciderAnswer(valid=True)

    async def property_rules(self, property_id: str) -> PropertyRules:
        raw = self.policy["properties"].get(property_id)
        return PropertyRules(**raw) if raw else PropertyRules()

    async def propose_adjustment(self, body: dict[str, Any], idem_key: str) -> None:
        if not any(a["idem_key"] == idem_key for a in self.adjustments):
            self.adjustments.append({**body, "idem_key": idem_key})

    def next_team(self, team: str) -> str | None:
        order = [s["team"] for s in self.policy["money_approvers"]]
        return (
            order[order.index(team) + 1]
            if team in order and order.index(team) + 1 < len(order)
            else None
        )

    def team_limit(self, team: str) -> float:
        return float(self.policy["team_limits_eur"].get(team, 0))
