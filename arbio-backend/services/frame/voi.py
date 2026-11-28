from __future__ import annotations

import inspect
from typing import Any

from pydantic import Field

from packages.domain.models import ActionProposal, CamelModel

LINDENHOF_FRONT_UNITS: frozenset[str] = frozenset(
    {
        "unt-04d1cfc2733a",  # Lindenhof Studio 11 (VH)
        "unt-6afae923ccc8",  # Lindenhof Flat 21 (VH)
    }
)
LINDENHOF_FRONT_BUILDING_ID = "bld-c4dd6b9eba2c"
LINDENHOF_PUMP_EMAIL_ID = "9acba215-6b9d-4140-afae-b387688639c7"
KANALBLICK_DOOR_CODE_EMAIL_ID = "809c7b4d-424e-4c9c-a73a-828c40769c48"
KANALBLICK_UNITS: frozenset[str] = frozenset(
    {
        "unt-01c572fed84c",
        "unt-467bd4d4d64f",
    }
)

HEATING_WATER_KEYWORDS = (
    "heating",
    "heizung",
    "hot water",
    "warmwasser",
    "water",
    "pump",
    "umwälzpumpe",
    "boiler",
    "radiator",
    "cold shower",
    "no heat",
    "inspect",
    "inspection",
)


class VoIDecision(CamelModel):
    suppress: bool = False
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    recommended_action: str | None = None


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _proposal_text(proposal: ActionProposal) -> str:
    parts = [
        proposal.action_name,
        str(proposal.params.get("name", "")),
        str(proposal.params.get("notes", "")),
        str(proposal.params.get("summary", "")),
        str(proposal.params.get("purpose", "")),
        str(proposal.params.get("purpose_key", "")),
        str(proposal.params.get("target", "")),
        str(proposal.params.get("building_id", "")),
    ]
    return " ".join(p for p in parts if p).lower()


async def evaluate_voi(proposal: ActionProposal, repo: Any) -> VoIDecision:
    """Evaluate Value of Information (VoI) to suppress redundant visits, calls, or duplicate jobs."""
    if proposal.action_name not in (
        "create_job",
        "open_outside_request",
        "place_bounded_call",
        "ask_partner",
    ):
        return VoIDecision(suppress=False)

    if repo is None:
        return VoIDecision(suppress=False)

    unit_id = proposal.unit_id or proposal.params.get("unit_id") or proposal.params.get("unitId")
    building_id = proposal.params.get("building_id") or proposal.params.get("buildingId")
    text = _proposal_text(proposal)

    emails: list[Any] = []
    if hasattr(repo, "list_emails"):
        emails = list(await _maybe_await(repo.list_emails()) or [])

    # ------------------------------------------------------------------
    # Rule 1: Lindenhof Front Building (VH) heating / hot water inspection
    # Already explained by email 9acba215-6b9d-4140-afae-b387688639c7
    # (Frau Weiß / HV Brandl: Saturday 08:00-16:00 circulation pump swap)
    # ------------------------------------------------------------------
    is_lindenhof_vh = (
        unit_id in LINDENHOF_FRONT_UNITS
        or building_id == LINDENHOF_FRONT_BUILDING_ID
        or "vorderhaus" in text
        or "front building" in text
        or "bld-c4dd6b9eba2c" in text
    )
    is_heating_or_water = any(kw in text for kw in HEATING_WATER_KEYWORDS)

    if is_lindenhof_vh and is_heating_or_water:
        for email in emails:
            em_id = getattr(email, "id", "")
            em_subj = (getattr(email, "subject", "") or "").lower()
            em_body = (getattr(email, "body", "") or "").lower()
            if (
                em_id == LINDENHOF_PUMP_EMAIL_ID
                or ("vorderhaus" in em_subj and "heizung" in em_subj)
                or ("umwälzpumpe" in em_body and "08:00" in em_body)
            ):
                return VoIDecision(
                    suppress=True,
                    reason=(
                        f"VoI suppressed: existing ops email {em_id} from Frau Weiß / HV Brandl already confirms "
                        "scheduled Saturday 08:00–16:00 central heating circulation pump replacement in Lindenhof "
                        "Front Building (no heating or hot water during maintenance window). "
                        "Inform affected guests rather than dispatching an inspection visit."
                    ),
                    evidence_refs=[em_id],
                    recommended_action="send_guest_message",
                )

    # ------------------------------------------------------------------
    # Rule 2: Kanalblick December door code call already answered in ops email
    # ------------------------------------------------------------------
    if (
        (unit_id in KANALBLICK_UNITS or "kanalbogen" in text or "kanalblick" in text)
        and any(kw in text for kw in ("door code", "türcode", "building code", "december code", "sommer"))
        and proposal.action_name in ("place_bounded_call", "open_outside_request", "ask_partner")
    ):
        for email in emails:
            em_id = getattr(email, "id", "")
            em_subj = (getattr(email, "subject", "") or "").lower()
            if em_id == KANALBLICK_DOOR_CODE_EMAIL_ID or ("türcode" in em_subj and "kanalbogen" in em_subj):
                return VoIDecision(
                    suppress=True,
                    reason=(
                        f"VoI suppressed: ops email {em_id} from Kanalbogen Hausverwaltung already provides "
                        "the updated 01.12.2026 building door code (stored in vault). No call to HV Sommer required."
                    ),
                    evidence_refs=[em_id],
                    recommended_action="hold_or_supersede_checkin_guide",
                )

    # ------------------------------------------------------------------
    # Rule 3: Duplicate active job with identical purpose_key on same unit
    # ------------------------------------------------------------------
    purpose_key = proposal.params.get("purpose_key") or proposal.params.get("purposeKey")
    if proposal.action_name == "create_job" and purpose_key and unit_id and hasattr(repo, "list_jobs"):
        try:
            jobs = await _maybe_await(repo.list_jobs(unit_id=unit_id))
        except TypeError:
            jobs = await _maybe_await(repo.list_jobs())
        for job in jobs or []:
            if (
                job.unit_resource_id == unit_id
                and job.purpose_key == purpose_key
                and (job.status or "").lower() not in ("completed", "finished", "cancelled", "canceled")
            ):
                return VoIDecision(
                    suppress=True,
                    reason=(
                        f"VoI suppressed: active job #{job.job_id} already exists for unit {unit_id} "
                        f"with purpose_key '{purpose_key}'."
                    ),
                    evidence_refs=[f"job:{job.job_id}"],
                    recommended_action="update_job",
                )

    return VoIDecision(suppress=False)
