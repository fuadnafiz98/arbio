from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from packages.domain.models import CamelModel

ActionGroup = Literal["read", "communicate", "work", "access_calendar", "governance"]


class ActionSpec(BaseModel):
    name: str
    group: ActionGroup
    description: str
    side_effect: bool = False
    requires_case: bool = False
    requires_grant: bool = False
    requires_entry_consent: bool = False
    requires_owner_consent: bool = False
    outbound_guest_message: bool = False
    owner_facing: bool = False
    live_voice_enabled: bool = False
    required_params: tuple[str, ...] = ()
    json_schema: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Typed Parameter Schemas (accept both snake_case and camelCase via CamelModel)
# ---------------------------------------------------------------------------
class GetResolvedUnitParams(CamelModel):
    unit_id: str
    audience: Literal["guest", "staff", "owner", "partner", "internal"] = "guest"


class GetStayParams(CamelModel):
    reservation_id: str


class GetJobsParams(CamelModel):
    unit_id: str | None = None
    reservation_id: str | None = None
    status: str | None = None


class GetLockStateParams(CamelModel):
    unit_id: str | None = None
    lock_id: str | None = None


class CheckLockHealthParams(CamelModel):
    unit_id: str | None = None
    lock_id: str | None = None


class SearchKnowledgeParams(CamelModel):
    query: str = ""
    unit_id: str | None = None
    city: str | None = None
    audience: Literal["guest", "staff", "owner", "partner", "internal"] = "guest"
    resource_id: str | None = None


class FindReplacementUnitsParams(CamelModel):
    start_date: str
    end_date: str
    city: str | None = None
    number_of_guests: int = 1
    infants: int = 0
    pets: int = 0
    exclude_unit_id: str | None = None
    exclude_reservation_id: str | None = None


class SimulateScheduleRippleParams(CamelModel):
    unit_id: str
    target_date: str
    new_checkout_time: str | None = None
    new_checkin_time: str | None = None
    travel_buffer_minutes: int = 30
    cleaning_duration_minutes: int = 120


class WebGroundLocalFactParams(CamelModel):
    query: str
    city: str | None = None
    url: str | None = None
    max_results: int = 3


class SendGuestMessageParams(CamelModel):
    body: str
    reservation_id: str | None = None
    language: str = "en"
    mode: Literal["agent", "human", "voice"] = "agent"
    authorized_vault_handles: dict[str, str] = Field(default_factory=dict)
    extract_promises: bool = True


class AskGuestButtonsParams(CamelModel):
    prompt: str
    options: list[str] = Field(default_factory=list)
    reservation_id: str | None = None
    consent_kind: Literal["entry", "move", "fallback_booking", "contact"] | None = None


class AskPartnerParams(CamelModel):
    partner_id: str | None = None
    partner: str | None = None
    message: str
    unit_id: str | None = None


class PlaceBoundedCallParams(CamelModel):
    target_id: str | None = None
    target_name: str | None = None
    purpose: str
    max_duration_sec: int = 180


class DraftOwnerDossierParams(CamelModel):
    owner_id: str
    unit_id: str | None = None
    summary: str
    vendor: str | None = None
    amount_eur: float | None = None
    send: bool = False


class CreateJobParams(CamelModel):
    unit_id: str
    name: str
    department: str = "maintenance"
    purpose_key: str | None = None
    scheduled_date: str | None = None
    scheduled_time: str | None = None
    assignees: list[str] = Field(default_factory=list)
    notes: str | None = None
    requires_entry: bool = False
    estimate_max: float | Literal["unbounded"] | None = None
    prior_committed: float | None = None
    changes_flat: bool = False


class UpdateJobParams(CamelModel):
    job_id: int
    status: str | None = None
    status_name: str | None = None
    notes: str | None = None
    assignees: list[str] | None = None
    scheduled_date: str | None = None
    scheduled_time: str | None = None


class ReportVisualFindingParams(CamelModel):
    finding: str
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    device_or_area: str = ""
    confidence: float = 0.8
    media_url: str | None = None


class SendVaultCredentialParams(CamelModel):
    vault_handle: str
    reservation_id: str | None = None
    channel: Literal["chat", "sms", "email"] = "chat"


class DispatchBackupKeyboxParams(CamelModel):
    unit_id: str
    reservation_id: str | None = None
    reason: str = "Primary smart lock unavailable"
    channel: Literal["chat", "sms", "email"] = "chat"


class HoldUnitNightsParams(CamelModel):
    unit_id: str
    start_date: str
    end_date: str
    case_id: str | None = None


class ReleaseHoldParams(CamelModel):
    hold_id: str


class MakePromiseParams(CamelModel):
    summary: str
    owner: str
    owed_to: str
    due_at: str
    check_at: str | None = None
    released_by: str = "confirmation"
    kind: str = "promise"


class RequestOwnerConsentParams(CamelModel):
    owner_id: str
    covers_scope: str
    how: Literal["call", "written"] = "call"
    ceiling_eur: float | None = None


class ProposeMoveParams(CamelModel):
    target_unit_id: str
    start_date: str
    end_date: str
    reservation_id: str | None = None
    reason: str = ""


class ProposeCompensationParams(CamelModel):
    amount_eur: float
    reason: str
    reservation_id: str | None = None
    grant_id: str | None = None
    params_hash: str | None = None


class DisputeFactParams(CamelModel):
    fact_id: str | None = None
    subject_id: str
    attribute: str
    reason: str


PARAM_MODELS: dict[str, type[BaseModel]] = {
    "get_resolved_unit": GetResolvedUnitParams,
    "get_stay": GetStayParams,
    "get_jobs": GetJobsParams,
    "get_lock_state": GetLockStateParams,
    "check_lock_health": CheckLockHealthParams,
    "search_knowledge": SearchKnowledgeParams,
    "find_replacement_units": FindReplacementUnitsParams,
    "simulate_schedule_ripple": SimulateScheduleRippleParams,
    "web_ground_local_fact": WebGroundLocalFactParams,
    "send_guest_message": SendGuestMessageParams,
    "ask_guest_buttons": AskGuestButtonsParams,
    "ask_partner": AskPartnerParams,
    "place_bounded_call": PlaceBoundedCallParams,
    "draft_owner_dossier": DraftOwnerDossierParams,
    "create_job": CreateJobParams,
    "update_job": UpdateJobParams,
    "report_visual_finding": ReportVisualFindingParams,
    "send_vault_credential": SendVaultCredentialParams,
    "dispatch_backup_keybox": DispatchBackupKeyboxParams,
    "hold_unit_nights": HoldUnitNightsParams,
    "release_hold": ReleaseHoldParams,
    "make_promise": MakePromiseParams,
    "request_owner_consent": RequestOwnerConsentParams,
    "propose_move": ProposeMoveParams,
    "propose_compensation": ProposeCompensationParams,
    "dispute_fact": DisputeFactParams,
}


def validate_action_params(
    action_name: str,
    params: dict[str, Any],
    *,
    fallback_unit_id: str | None = None,
    fallback_reservation_id: str | None = None,
    fallback_case_id: str | None = None,
) -> tuple[bool, dict[str, Any], str]:
    """Validate action parameters against the typed schema if present."""
    if not isinstance(params, dict):
        return False, {}, "Action params must be a JSON object."

    merged = dict(params)
    if fallback_unit_id and "unit_id" not in merged and "unitId" not in merged:
        merged["unit_id"] = fallback_unit_id
    if fallback_reservation_id and "reservation_id" not in merged and "reservationId" not in merged:
        merged["reservation_id"] = fallback_reservation_id
    if fallback_case_id and "case_id" not in merged and "caseId" not in merged:
        merged["case_id"] = fallback_case_id

    model_cls = PARAM_MODELS.get(action_name)
    if model_cls is None:
        return True, merged, ""

    try:
        validated = model_cls.model_validate(merged)
        return True, validated.model_dump(by_alias=False), ""
    except Exception as exc:
        return False, {}, f"Invalid parameters for '{action_name}': {exc}"
