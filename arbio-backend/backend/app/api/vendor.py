from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from apps.api.deps import get_repo, maybe_await
from backend.app.identity.claims import ActorClaims, extract_actor_claims
from backend.app.identity.scope import scope_jobs
from packages.config import WORKSPACE_ROOT
from services.inheritance.resolver import scrub_raw_credentials

router = APIRouter(tags=["dashboards-vendor"])

_VENDORS_SEED_PATH: Path = WORKSPACE_ROOT / "backend" / "config" / "vendors.seed.json"


def _load_vendor_seed() -> list[dict[str, Any]]:
    if _VENDORS_SEED_PATH.is_file():
        try:
            raw = json.loads(_VENDORS_SEED_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [item for item in raw if isinstance(item, dict)]
            if isinstance(raw, dict):
                vendors = raw.get("vendors")
                if isinstance(vendors, list):
                    return [item for item in vendors if isinstance(item, dict)]
        except Exception:
            pass
    return []


def _normalize(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _names_match(a: str, b: str) -> bool:
    na = _normalize(a)
    nb = _normalize(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if len(na) >= 3 and len(nb) >= 3:
        return na in nb or nb in na
    return False


def _vendor_matches_assignee(
    vendor_name: str,
    assignee: str,
    aliases: list[str] | None = None,
) -> bool:
    """Check whether a job assignee matches a vendor's canonical name or any of its aliases/members."""
    if _names_match(vendor_name, assignee):
        return True
    for alias in aliases or []:
        if _names_match(str(alias), assignee):
            return True
    return False


def _query_matches_vendor(query: str, entry: dict[str, Any]) -> bool:
    """Check whether a lookup query (path param or caller vendor claim) matches a vendor directory entry."""
    if _normalize(str(entry.get("id") or "")) == _normalize(query):
        return True
    if _names_match(query, str(entry.get("name") or "")):
        return True
    for alias in entry.get("aliases") or []:
        if _names_match(query, str(alias)):
            return True
    return False


def _format_address(raw_addr: Any) -> str:
    if isinstance(raw_addr, str):
        return raw_addr
    if isinstance(raw_addr, dict):
        if raw_addr.get("fullAddress"):
            return str(raw_addr["fullAddress"])
        parts = [
            f"{raw_addr.get('street', '')} {raw_addr.get('houseNumber', '')}".strip(),
            f"{raw_addr.get('zipCode', '')} {raw_addr.get('city', '')}".strip(),
        ]
        return ", ".join(p for p in parts if p)
    return ""


def _sanitize_job_for_vendor(job: Any, unit_map: dict[str, Any]) -> dict[str, Any]:
    """Build strictly vendor-scoped job view.

    HR8 & HR3 Guarantees:
      - ZERO guest private emails, phones, or guest names
      - ZERO other units' data
      - ZERO raw access/keybox digits
    """
    unit = unit_map.get(job.unit_resource_id)
    safe_notes = scrub_raw_credentials(job.notes or "") if job.notes else None
    safe_blocker = scrub_raw_credentials(job.blocker or "") if job.blocker else None
    safe_checklist = []
    for item in job.checklist or []:
        if isinstance(item, dict):
            cleaned_item = {}
            for k, v in item.items():
                cleaned_item[k] = scrub_raw_credentials(v) if isinstance(v, str) else v
            safe_checklist.append(cleaned_item)
        else:
            safe_checklist.append(item)

    return {
        "jobId": job.job_id,
        "name": scrub_raw_credentials(job.name),
        "department": job.department,
        "status": job.status,
        "statusName": job.status_name,
        "scheduledDate": job.scheduled_date,
        "scheduledTime": job.scheduled_time,
        "finishedAt": job.finished_at,
        "assignees": list(job.assignees),
        "notes": safe_notes,
        "blocker": safe_blocker,
        "checklist": safe_checklist,
        "unit": {
            "unitId": job.unit_resource_id,
            "name": unit.name if unit else job.unit_resource_id,
            "city": unit.city if unit else "",
            "buildingName": unit.building_name if unit else "",
            "address": _format_address(unit.address) if unit else "",
            "floor": unit.floor if unit else None,
            "locationInBuilding": unit.location_in_building if unit else "",
        },
    }


async def _build_directory(repo: Any) -> list[dict[str, Any]]:
    seed_vendors = _load_vendor_seed()
    by_norm: dict[str, dict[str, Any]] = {}
    id_to_name: dict[str, str] = {}

    for item in seed_vendors:
        vid = str(item.get("id") or "").strip()
        vname = str(item.get("name") or item.get("vendorName") or "").strip()
        if vid and vname:
            id_to_name[vid] = vname

    for item in seed_vendors:
        name = str(item.get("name") or item.get("vendorName") or "").strip()
        if not name:
            continue
        aliases = [str(a) for a in (item.get("aliases") or [])]
        for extra in (item.get("company"), item.get("contactPerson")):
            if extra and str(extra).strip() not in aliases:
                aliases.append(str(extra).strip())
        for member_id in item.get("members") or []:
            member_name = id_to_name.get(str(member_id))
            if member_name and member_name not in aliases:
                aliases.append(member_name)
        by_norm[_normalize(name)] = {
            **item,
            "name": name,
            "aliases": aliases,
        }

    people = await maybe_await(repo.list_people())
    for person in people:
        ptype = (person.type or "").lower()
        if ptype in {"contractor", "vendor", "partner", "cleaner", "technician", "company"}:
            norm = _normalize(person.name)
            if norm not in by_norm:
                by_norm[norm] = {
                    "id": person.id,
                    "name": person.name,
                    "trade": person.description or ptype,
                    "city": person.attributes.get("city", ""),
                    "aliases": [person.name.lower()],
                }

    jobs = await maybe_await(repo.list_jobs())
    for job in jobs:
        for assignee in job.assignees:
            norm = _normalize(assignee)
            if norm and norm not in by_norm:
                by_norm[norm] = {
                    "id": f"assignee-{norm.replace(' ', '-')}",
                    "name": assignee,
                    "trade": job.department,
                    "city": "",
                    "aliases": [norm],
                }

    directory: list[dict[str, Any]] = []
    for entry in by_norm.values():
        aliases = [str(a) for a in (entry.get("aliases") or [])]
        matched = [
            j
            for j in jobs
            if any(_vendor_matches_assignee(entry["name"], a, aliases) for a in j.assignees)
        ]
        directory.append(
            {
                **entry,
                "assignedJobCount": len(matched),
                "openJobCount": sum(
                    1
                    for j in matched
                    if j.status.lower() not in ("finished", "cancelled", "completed")
                ),
            }
        )
    directory.sort(key=lambda item: item["name"].lower())
    return directory


@router.get("/dashboards/vendor")
async def get_vendor_directory(
    claims: ActorClaims = Depends(extract_actor_claims),
) -> dict[str, Any]:
    """Return the Arbio vendor directory (from ``backend/config/vendors.seed.json`` + repo contractors).

    HR8: Guests and property owners are blocked; a vendor caller sees only their own directory entry.
    """
    if claims.role in ("guest", "property"):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "hr8_vendor_scope_violation",
                "hardRule": "HR8",
                "message": f"Role '{claims.role}' is not authorized to view vendor operations.",
            },
        )

    repo = get_repo()
    directory = await _build_directory(repo)

    if claims.role == "vendor":
        needle = claims.vendor_name or claims.name or claims.actor_id
        if needle:
            directory = [v for v in directory if _query_matches_vendor(needle, v)]

    return {
        "scope": "vendor_directory",
        "count": len(directory),
        "vendors": directory,
    }


@router.get("/dashboards/vendor/{vendor_name}")
async def get_vendor_dashboard(
    vendor_name: str,
    claims: ActorClaims = Depends(extract_actor_claims),
) -> dict[str, Any]:
    """Strictly vendor-scoped assigned field jobs view (HR8 & HR3 enforced).

    Contains ZERO guest private emails/phones/names, ZERO other units' data,
    and ZERO raw access/keybox digits.
    """
    if claims.role in ("guest", "property"):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "hr8_vendor_scope_violation",
                "hardRule": "HR8",
                "message": f"Role '{claims.role}' is not authorized to access vendor dashboards.",
            },
        )

    repo = get_repo()
    directory = await _build_directory(repo)
    vendor_profile = next(
        (v for v in directory if _query_matches_vendor(vendor_name, v)),
        None,
    )
    aliases: list[str] = list(vendor_profile.get("aliases") or []) if vendor_profile else []
    canonical_name = vendor_profile["name"] if vendor_profile else vendor_name

    if claims.role == "vendor":
        caller_vendor = claims.vendor_name or claims.name or claims.actor_id
        matches_caller = False
        if caller_vendor:
            if vendor_profile is not None:
                matches_caller = _query_matches_vendor(caller_vendor, vendor_profile)
            else:
                matches_caller = _names_match(caller_vendor, vendor_name)
        if caller_vendor and not matches_caller:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "hr8_cross_vendor_violation",
                    "hardRule": "HR8",
                    "message": "Vendor actors may only view their own assigned jobs.",
                },
            )

    all_jobs = await maybe_await(repo.list_jobs())
    if claims.role == "vendor":
        # Expand scope_jobs with canonical vendor + member aliases so team dashboards match member cleaners
        scoped_direct = scope_jobs(all_jobs, claims)
        scoped_by_alias = [
            j
            for j in all_jobs
            if any(
                _vendor_matches_assignee(canonical_name, assignee, aliases)
                or _vendor_matches_assignee(vendor_name, assignee, aliases)
                for assignee in j.assignees
            )
        ]
        seen_ids = {j.job_id for j in scoped_direct}
        assigned_jobs = list(scoped_direct)
        for j in scoped_by_alias:
            if j.job_id not in seen_ids:
                seen_ids.add(j.job_id)
                assigned_jobs.append(j)
    else:
        assigned_jobs = [
            j
            for j in all_jobs
            if any(
                _vendor_matches_assignee(canonical_name, assignee, aliases)
                or _vendor_matches_assignee(vendor_name, assignee, aliases)
                for assignee in j.assignees
            )
        ]

    units = await maybe_await(repo.list_units())
    unit_map = {u.resource_id: u for u in units}
    sanitized_jobs = [_sanitize_job_for_vendor(job, unit_map) for job in assigned_jobs]

    return {
        "scope": "vendor",
        "vendorName": canonical_name,
        "vendor": vendor_profile
        or {
            "name": canonical_name,
            "trade": "contractor",
            "assignedJobCount": len(sanitized_jobs),
        },
        "assignedJobsCount": len(sanitized_jobs),
        "openJobsCount": sum(
            1
            for j in sanitized_jobs
            if str(j.get("status", "")).lower() not in ("finished", "cancelled", "completed")
        ),
        "jobs": sanitized_jobs,
    }
