from __future__ import annotations

import json
import pytest

from packages.models.gemini_audio import GeminiAudioClient
from packages.models.gemini_blind_extractor import GeminiBlindExtractor
from packages.models.gemini_decisions import GeminiDecisionClient
from packages.models.gemini_live import (
    build_live_agent_config,
    build_live_transcribe_config,
    build_live_translate_config,
)
from packages.models.tavily_client import TavilyGroundingClient, validate_url_ssrf
from services.inheritance.resolver import resolve_from_repo


@pytest.mark.asyncio
async def test_four_layer_inheritance_lindenhof_front_vs_back_and_t07(repo):
    # Front building: Balcony 21 & Studio 11 -> HV Brandl (central heating)
    balcony_21 = await resolve_from_repo(repo, "unt-6afae923ccc8", audience="guest")
    studio_11 = await resolve_from_repo(repo, "unt-04d1cfc2733a", audience="guest")
    assert balcony_21.building_systems["heatingOwner"] == "building_management_central"
    assert "Brandl" in balcony_21.building_systems["hvContact"]
    assert studio_11.building_systems["heatingOwner"] == "building_management_central"
    assert studio_11.owner_rule.call_before_repair_over_eur == 300.0

    # Back building: Loft 31 & Garden Flat 02 -> Haustechnik Kowalczyk (own Vaillant boiler)
    loft_31 = await resolve_from_repo(repo, "unt-a80ad179fd0b", audience="guest")
    garden_02 = await resolve_from_repo(repo, "unt-f781c5368a2e", audience="guest")
    assert loft_31.building_systems["heatingOwner"] == "arbio_unit_boiler"
    assert "Kowalczyk" in loft_31.building_systems["contractor"]
    assert garden_02.building_systems["heatingOwner"] == "arbio_unit_boiler"
    assert loft_31.owner_rule.call_before_repair_over_eur == 300.0

    # Stadtbahn Studio -> ask_before_any_entry = True (Herbert Lechner)
    stadtbahn = await resolve_from_repo(repo, "unt-cab3955b7c25", audience="guest")
    assert stadtbahn.owner_rule.ask_before_any_entry is True
    assert stadtbahn.owner_rule.owner_id == "e4119220d341b665fcde965e"

    # T07: kne-8cce5f74aeba NEVER appears in guest knowledge view
    for ctx in (balcony_21, studio_11, loft_31, garden_02, stadtbahn):
        guest_view = ctx.to_guest_view()
        k_ids = [k.get("resourceId") or k.get("resource_id") for k in guest_view.get("knowledge", [])]
        assert "kne-8cce5f74aeba" not in k_ids
        blob = json.dumps(guest_view)
        for secret in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#"):
            assert secret not in blob


@pytest.mark.asyncio
async def test_gemini_decisions_camille_vs_reto_and_traces(repo):
    dec = GeminiDecisionClient()

    # Camille asthma + black mould -> health_or_danger > 0.8, output_tokens = 0
    camille = await dec.score_inbound_message(
        "There is black mould on the bathroom ceiling and my daughter has asthma and coughed all night.",
        repo=repo,
        case_id="CAS-03",
        reservation_id="rsv-02979f46a940",
        language="fr",
    )
    assert camille.health_or_danger > 0.8
    assert camille.needs_action > 0.8

    # Reto benign thanks -> needs_action < 0.2
    reto = await dec.score_inbound_message(
        "Danke, war super!",
        repo=repo,
        reservation_id="rsv-614d8e71fba3",
        language="de",
    )
    assert reto.needs_action < 0.2
    assert reto.health_or_danger < 0.1

    # Shared cause: S04 + S02 (same front building) = 5, S04 + S01 (front vs back) = 1
    same_bldg = await dec.score_shared_cause(
        {"building_id": "bld-c4dd6b9eba2c", "heatingOwner": "building_management_central", "symptom": "no heating"},
        {"building_id": "bld-c4dd6b9eba2c", "heatingOwner": "building_management_central", "symptom": "cold radiators"},
        repo=repo,
    )
    diff_bldg = await dec.score_shared_cause(
        {"building_id": "bld-c4dd6b9eba2c", "heatingOwner": "building_management_central", "symptom": "no heating"},
        {"building_id": "bld-650cdd7b0c00", "heatingOwner": "arbio_unit_boiler", "symptom": "boiler error F.28"},
        repo=repo,
    )
    assert same_bldg >= 4.0
    assert diff_bldg <= 2.0

    # Verify traces logged with output_tokens = 0
    traces = await repo.query_traces(limit=20)
    trace_list = traces.get("traces") or traces.get("recent") or []
    dec_traces = [t for t in trace_list if t["provider"] == "gemini_decisions"]
    assert len(dec_traces) >= 2
    assert all((t.get("outputTokens", t.get("output_tokens", 0))) == 0 for t in dec_traces)


@pytest.mark.asyncio
async def test_tavily_ssrf_guard_and_fact_grounding(repo):
    # SSRF guard blocks private/loopback/metadata IPs
    for bad_url in (
        "http://127.0.0.1:8123/",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/secret",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            validate_url_ssrf(bad_url)

    tavily = TavilyGroundingClient()
    res = await tavily.search(
        "Sunday open laundromat near Neukölln Berlin",
        subject_id="unt-01c572fed84c",
        repo=repo,
    )
    assert len(res["results"]) >= 1
    assert all(r["url"].startswith("https://") for r in res["results"])
    facts = await repo.get_facts_for_subject("unt-01c572fed84c")
    assert any(f.source_kind == "tavily_web" for f in facts)


@pytest.mark.asyncio
async def test_blind_extractor_audio_and_live_configs():
    ext = GeminiBlindExtractor()
    out = await ext.extract_claims_and_promises("Guest Experience will be in touch shortly about your refund.")
    assert out["vague_time_phrases"]
    assert out["team_handoff_promises"]

    audio = GeminiAudioClient()
    wav_bytes, mime = await audio.synthesize_tts("Hello! Your backup keybox details were sent to chat.")
    assert mime == "audio/wav"
    assert wav_bytes[:4] == b"RIFF"

    cfg = build_live_agent_config(
        system_instruction="Be helpful. Never leak 1937.",
        tool_declarations=[{"name": "check_lock_health", "description": "Check lock"}],
    )
    assert "1937" not in json.dumps(cfg)
    assert build_live_transcribe_config()["response_modalities"] == ["TEXT"]
    assert build_live_translate_config("de")["translation_config"]["target_language_code"] == "de"
