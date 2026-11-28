from __future__ import annotations

import json
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar

from backend.app.identity.claims import ActorClaims
from backend.app.settings import get_policy_stub_path

T = TypeVar("T")

_DEFAULT_PM_OWNER_TEAMS: frozenset[str] = frozenset(
    {"property_management_de", "property_management_at"}
)


@lru_cache(maxsize=4)
def _load_policy_cached(path_str: str) -> dict[str, Any]:
    path = Path(path_str)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _get_policy() -> dict[str, Any]:
    return _load_policy_cached(str(get_policy_stub_path()))


def _pm_only_owner_teams() -> set[str]:
    policy = _get_policy()
    teams = policy.get("pmOnlyOwnerTeams")
    if isinstance(teams, list) and teams:
        return {str(t).strip().lower() for t in teams if str(t).strip()}
    return set(_DEFAULT_PM_OWNER_TEAMS)


def _owner_unit_ids_and_names(owner_id: str | None) -> tuple[set[str], set[str]]:
    if not owner_id:
        return set(), set()
    target = owner_id.strip().lower()
    unit_ids: set[str] = set()
    owner_names: set[str] = set()
    owner_rules = _get_policy().get("ownerRules", {})
    if isinstance(owner_rules, dict):
        for rule in owner_rules.values():
            if not isinstance(rule, dict):
                continue
            rule_owner_id = str(rule.get("ownerId", "")).strip().lower()
            if rule_owner_id == target:
                for uid in rule.get("unitIds", []) or []:
                    unit_ids.add(str(uid))
                if rule.get("unitId"):
                    unit_ids.add(str(rule["unitId"]))
                for field in ("ownerName", "contactPerson"):
                    val = rule.get(field)
                    if val:
                        owner_names.add(str(val).strip().lower())
    return unit_ids, owner_names


def _read_attr(item: Any, *keys: str) -> Any:
    if isinstance(item, dict):
        for key in keys:
            if key in item:
                return item[key]
        return None
    for key in keys:
        if hasattr(item, key):
            return getattr(item, key)
    return None


def can_message_owner(claims: ActorClaims) -> bool:
    """Enforce HR8 / T22: ONLY Property Management DE/AT may message property owners directly.

    Guests, vendors, AI auto-reply, guest_comm_de_at, guest_experience, central_ops,
    finops, and unteamed admins are explicitly denied.
    """
    if claims.role not in ("admin", "system"):
        return False
    if not claims.team:
        return False
    normalized_team = claims.team.strip().lower()
    return normalized_team in _pm_only_owner_teams()


def scope_cases(cases: Iterable[T], claims: ActorClaims) -> list[T]:
    """Filter cases based on the actor's role and ownership boundaries."""
    items = list(cases)
    if claims.role in ("admin", "system"):
        return items

    if claims.role == "guest":
        if not claims.reservation_id:
            return []
        res_id = claims.reservation_id.strip()
        scoped: list[T] = []
        for case in items:
            res_ids = _read_attr(case, "reservation_resource_ids", "reservationResourceIds") or []
            if res_id in res_ids:
                scoped.append(case)
        return scoped

    if claims.role == "property":
        owner_units, _ = _owner_unit_ids_and_names(claims.owner_id)
        if not owner_units and not claims.owner_id:
            return []
        scoped = []
        for case in items:
            case_owner_id = _read_attr(case, "owner_id", "ownerId")
            if claims.owner_id and case_owner_id and str(case_owner_id) == claims.owner_id:
                scoped.append(case)
                continue
            unit_ids = _read_attr(case, "unit_resource_ids", "unitResourceIds") or []
            if owner_units and any(str(uid) in owner_units for uid in unit_ids):
                scoped.append(case)
        return scoped

    if claims.role == "vendor":
        markers = [
            m.strip().lower()
            for m in (claims.vendor_name, claims.name, claims.actor_id)
            if m and m.strip()
        ]
        if not markers:
            return []
        scoped = []
        for case in items:
            tasks = _read_attr(case, "tasks") or []
            matched = False
            for task in tasks:
                assignee = str(_read_attr(task, "assignee") or "").lower()
                title = str(_read_attr(task, "title") or "").lower()
                if any(marker in assignee or marker in title for marker in markers):
                    matched = True
                    break
            if not matched:
                summary = str(_read_attr(case, "summary") or "").lower()
                title = str(_read_attr(case, "title") or "").lower()
                if any(marker in summary or marker in title for marker in markers):
                    matched = True
            if matched:
                scoped.append(case)
        return scoped

    return []


def scope_jobs(jobs: Iterable[T], claims: ActorClaims) -> list[T]:
    """Filter field jobs based on actor role."""
    items = list(jobs)
    if claims.role in ("admin", "system"):
        return items

    if claims.role == "guest":
        if not claims.reservation_id:
            return []
        res_id = claims.reservation_id.strip()
        return [
            job
            for job in items
            if str(_read_attr(job, "reservation_resource_id", "reservationResourceId") or "") == res_id
        ]

    if claims.role == "vendor":
        markers = [
            m.strip().lower()
            for m in (claims.vendor_name, claims.name, claims.actor_id)
            if m and m.strip()
        ]
        if not markers:
            return []
        scoped: list[T] = []
        for job in items:
            assignees = _read_attr(job, "assignees") or []
            assignees_lower = [str(a).lower() for a in assignees]
            department = str(_read_attr(job, "department") or "").lower()
            notes = str(_read_attr(job, "notes") or "").lower()
            if any(
                any(marker in a for a in assignees_lower) or marker in department or marker in notes
                for marker in markers
            ):
                scoped.append(job)
        return scoped

    if claims.role == "property":
        owner_units, _ = _owner_unit_ids_and_names(claims.owner_id)
        if not owner_units:
            return []
        return [
            job
            for job in items
            if str(_read_attr(job, "unit_resource_id", "unitResourceId") or "") in owner_units
        ]

    return []


def scope_conversations(conversations: Iterable[T], claims: ActorClaims) -> list[T]:
    """Filter guest conversations by actor role.

    Vendors and property owners never see raw guest conversations (HR8 boundary).
    Guests only see conversations linked to their own reservation_id.
    """
    items = list(conversations)
    if claims.role in ("admin", "system"):
        return items

    if claims.role == "guest":
        if not claims.reservation_id:
            return []
        res_id = claims.reservation_id.strip()
        return [
            conv
            for conv in items
            if str(_read_attr(conv, "reservation_resource_id", "reservationResourceId") or "") == res_id
        ]

    # Vendors and property owners have zero access to guest conversations.
    return []


def scope_owner_approvals(approvals: Iterable[T], claims: ActorClaims) -> list[T]:
    """Filter owner approvals by actor role.

    Guests and vendors never see owner approvals. Property owners only see approvals
    belonging to their owner_id / owned units.
    """
    items = list(approvals)
    if claims.role in ("admin", "system"):
        return items

    if claims.role == "property":
        owner_units, owner_names = _owner_unit_ids_and_names(claims.owner_id)
        if claims.name:
            owner_names.add(claims.name.strip().lower())
        if not owner_units and not owner_names and not claims.owner_id:
            return []
        scoped: list[T] = []
        for approval in items:
            approval_owner_id = _read_attr(approval, "owner_id", "ownerId")
            if claims.owner_id and approval_owner_id and str(approval_owner_id) == claims.owner_id:
                scoped.append(approval)
                continue
            unit_id = str(_read_attr(approval, "unit_resource_id", "unitResourceId") or "")
            if unit_id and unit_id in owner_units:
                scoped.append(approval)
                continue
            approval_owner_name = str(_read_attr(approval, "owner_name", "ownerName") or "").strip().lower()
            if approval_owner_name and any(
                name in approval_owner_name or approval_owner_name in name for name in owner_names
            ):
                scoped.append(approval)
        return scoped

    # Guests and vendors never see owner approvals.
    return []
