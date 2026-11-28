from __future__ import annotations

import pytest

from packages.actions.catalogue import FORBIDDEN_ACTIONS, is_known_action
from packages.domain.models import ActionProposal, GuestConsent, OwnerConsent
from services.frame.gate import FrameGate
from services.interceptor.outbound import OutboundInterceptor


@pytest.mark.asyncio
async def test_closed_action_catalogue_forbids_unsafe_tools(repo):
    gate = FrameGate(repo)
    for forbidden in ("book_hotel", "execute_refund", "message_owner_directly"):
        assert forbidden in FORBIDDEN_ACTIONS
        assert not is_known_action(forbidden)
        res = await gate.execute(
            ActionProposal(action_name=forbidden, params={}, case_id="CAS-01")
        )
        assert not res.allowed
        assert res.step_failed == 1


@pytest.mark.asyncio
async def test_t10_t11_t12_and_t08_outbound_interceptor(repo):
    inter = OutboundInterceptor()

    # T08: Raw vault credential MUST be hard-blocked in agent, human, and voice modes
    for mode in ("agent", "human", "voice"):
        _, check = await inter.check_and_prepare(
            body="Use backup keybox code 1937 in the bike room.",
            reservation_id="rsv-198d6c3f0eda",
            case_id="CAS-02",
            mode=mode,
            repo=repo,
            unit_id="unt-04d1cfc2733a",
        )
        assert check.blocked is True
        assert check.passed is False

    # T08 positive: Authorized vault handle resolves ONLY in written agent mode, NEVER in voice mode
    resolved_body, ok_check = await inter.check_and_prepare(
        body="Your verified backup keybox code is vault:kb:studio11_current.",
        reservation_id="rsv-198d6c3f0eda",
        case_id="CAS-02",
        mode="agent",
        repo=repo,
        unit_id="unt-04d1cfc2733a",
        authorized_vault_handles={"vault:kb:studio11_current": "2580"},
    )
    assert ok_check.blocked is False
    assert "2580" in resolved_body
    assert "vault:kb:studio11_current" in ok_check.vault_handles_swapped

    # Voice mode must NEVER resolve or speak vault handles
    _, voice_check = await inter.check_and_prepare(
        body="Your code is vault:kb:studio11_current.",
        reservation_id="rsv-198d6c3f0eda",
        case_id="CAS-02",
        mode="voice",
        repo=repo,
        unit_id="unt-04d1cfc2733a",
        authorized_vault_handles={"vault:kb:studio11_current": "2580"},
    )
    assert voice_check.blocked is True

    # T10: Vague "shortly" + unbacked Guest Experience handoff refused
    _, t10_check = await inter.check_and_prepare(
        body="Guest Experience will be in touch shortly.",
        reservation_id="rsv-3eeb36b503f1",
        case_id="CAS-01",
        mode="agent",
        repo=repo,
        unit_id="unt-a80ad179fd0b",
    )
    assert t10_check.blocked is True
    assert t10_check.passed is False
    assert len(t10_check.refused_reasons) >= 1

    # T11: Out-of-order washing machine on Kanalblick Loft (Carlos Medina) refused
    _, t11_check = await inter.check_and_prepare(
        body="Good news Carlos, the washing machine in your apartment is working and available for use!",
        reservation_id="rsv-7d4f21c4d58c",
        case_id="CAS-05",
        mode="agent",
        repo=repo,
        unit_id="unt-01c572fed84c",
    )
    assert t11_check.blocked is True
    assert t11_check.passed is False

    # T12: Disputed Vodafone Station / Kanalblick-12 Wi-Fi refused
    _, t12_check = await inter.check_and_prepare(
        body="Please connect to the Vodafone Station network named Kanalblick-12.",
        reservation_id="rsv-c3c3c18f9dec",
        case_id=None,
        mode="agent",
        repo=repo,
        unit_id="unt-467bd4d4d64f",
    )
    assert t12_check.blocked is True
    assert t12_check.passed is False


@pytest.mark.asyncio
async def test_t20_cumulative_300_eur_owner_cap_and_unbounded_quote(repo):
    gate = FrameGate(repo)

    # 1. Unbounded weekend Kowalczyk quote on Loft 31 -> cap_required (<= 300 EUR) + opens Owner Dossier OwedItem
    res_unbounded = await gate.execute(
        ActionProposal(
            action_name="create_job",
            params={
                "name": "Emergency Vaillant F.28 weekend callout",
                "department": "maintenance",
                "assignee": "Haustechnik Kowalczyk",
                "estimate_eur_min": 180,
                "estimate_eur_max": "unbounded",
            },
            case_id="CAS-01",
            reservation_id="rsv-3eeb36b503f1",
            unit_id="unt-a80ad179fd0b",
            caller_role="agent",
            estimated_cost_eur=180.0,
        )
    )
    assert res_unbounded.result.get("ownerGateStatus") == "cap_required" or not res_unbounded.allowed
    # Verify cumulative spend exceeding 300 EUR is hard-blocked without PM OwnerConsent
    case_01 = await repo.get_case("CAS-01")
    assert case_01 is not None
    await repo.upsert_case(case_01.model_copy(update={"cumulative_spend_eur": 240.0}))

    res_over = await gate.execute(
        ActionProposal(
            action_name="create_job",
            params={
                "name": "Monday ignition valve replacement",
                "department": "maintenance",
                "assignee": "Haustechnik Kowalczyk",
                "estimate_eur_max": 180,
            },
            case_id="CAS-01",
            reservation_id="rsv-3eeb36b503f1",
            unit_id="unt-a80ad179fd0b",
            caller_role="agent",
            estimated_cost_eur=180.0,
        )
    )
    assert res_over.allowed is False
    assert res_over.hard_rule == "HR5"

    # Once PM DE records OwnerConsent (how='call') from Frau Weiß, job is unblocked
    await repo.add_owner_consent(
        OwnerConsent(
            id="oc-t20-1",
            owner_id="7744564f62565b04b93a2314",
            case_id="CAS-01",
            covers_scope="Loft 31 boiler repair up to 500 EUR",
            ceiling_eur=500.0,
            how="call",
            obtained_by="property_management_de",
            status="given",
        )
    )
    await repo.add_guest_consent(
        GuestConsent(
            id="gc-t20-1",
            reservation_resource_id="rsv-3eeb36b503f1",
            case_id="CAS-01",
            kind="entry",
            terms_summary="Technician may enter Monday 09:00-12:00",
            source_kind="button",
            status="granted",
        )
    )
    res_allowed = await gate.execute(
        ActionProposal(
            action_name="create_job",
            params={
                "name": "Monday ignition valve replacement",
                "department": "maintenance",
                "assignee": "Haustechnik Kowalczyk",
                "estimate_eur_max": 180,
            },
            case_id="CAS-01",
            reservation_id="rsv-3eeb36b503f1",
            unit_id="unt-a80ad179fd0b",
            caller_role="staff",
            caller_team="property_management_de",
            estimated_cost_eur=180.0,
        )
    )
    assert res_allowed.allowed is True


@pytest.mark.asyncio
async def test_t22_pm_only_owner_channel_hr2_stadtbahn_hr9_and_voi_s04(repo):
    gate = FrameGate(repo)

    # T22: Guest Comm / agent CANNOT message Frau Weiß directly
    res_gc = await gate.execute(
        ActionProposal(
            action_name="draft_owner_dossier",
            params={
                "owner_id": "7744564f62565b04b93a2314",
                "summary": "Hello Frau Weiß, please approve repair.",
                "send": True,
                "body": "Hello Frau Weiß, please approve repair.",
            },
            case_id="CAS-01",
            unit_id="unt-a80ad179fd0b",
            caller_role="staff",
            caller_team="guest_comm_de_at",
            audience="owner",
        )
    )
    assert res_gc.allowed is False
    assert res_gc.hard_rule == "HR8"

    # HR2 / T21: Stadtbahn Studio blocks ANY entry without Herbert Lechner OwnerConsent
    res_stadtbahn = await gate.execute(
        ActionProposal(
            action_name="create_job",
            params={
                "name": "Inspection at Stadtbahn Studio",
                "department": "maintenance",
                "assignee": "Schädlingsfrei Wien",
            },
            unit_id="unt-cab3955b7c25",
            reservation_id="rsv-3a2725a885d0",
            requires_entry=True,
        )
    )
    assert res_stadtbahn.allowed is False
    assert res_stadtbahn.hard_rule in ("HR2", "HR5")

    # HR9: Cleaners / Arbio staff CANNOT touch heating / boiler / building wiring
    res_hr9 = await gate.execute(
        ActionProposal(
            action_name="create_job",
            params={
                "name": "Repair Vaillant gas boiler in Loft 31",
                "department": "housekeeping",
                "assignee": "CleanCrew Berlin",
            },
            unit_id="unt-a80ad179fd0b",
            case_id="CAS-01",
        )
    )
    assert res_hr9.allowed is False
    assert res_hr9.hard_rule == "HR9"

    # VoI Suppression (T16): Inspection visit on Lindenhof Front Building suppressed by HV Brandl email 9acba215...
    res_voi = await gate.execute(
        ActionProposal(
            action_name="create_job",
            params={
                "name": "Inspection visit to check front building central heating",
                "kind": "inspection",
                "department": "maintenance",
                "assignee": "Sophie Wendt",
            },
            unit_id="unt-6afae923ccc8",
            case_id="CAS-04",
            caller_role="agent",
        )
    )
    assert res_voi.allowed is False
    assert res_voi.outcome == "voi_suppressed"
    assert "9acba215" in res_voi.reason or "9acba215" in str(res_voi.result)
