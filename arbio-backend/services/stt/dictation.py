from __future__ import annotations

import asyncio
import base64
import inspect
import io
import json
import logging
import os
import re
import tempfile
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Literal

from fastapi import WebSocket, WebSocketDisconnect

from packages.config import get_settings
from packages.domain.models import AgentTrace, utc_now_iso
from services.interceptor.vault_guard import collect_repo_secrets, scrub_secrets_for_prompt

logger = logging.getLogger(__name__)

# Warm singleton Gemini clients (avoid cold TLS/HTTP2 handshake per dictation!)
_V1_CLIENT_CACHE: tuple[str, Any] | None = None
_V1BETA_CLIENT_CACHE: tuple[str, Any] | None = None

# Ultra-fast 5s TTL cache for context vocabulary, context summaries, and secrets (< 0.1 ms on hit)
_VOCAB_CACHE: dict[tuple[Any, ...], tuple[float, list[str]]] = {}
_CONTEXT_CACHE: dict[tuple[Any, ...], tuple[float, str]] = {}
_SECRETS_CACHE: dict[int, tuple[float, set[str]]] = {}
_CACHE_TTL_SEC = 5.0
_BG_TASKS: set[asyncio.Task[Any]] = set()


async def _get_cached_secrets(repo: Any) -> set[str]:
    key = id(repo)
    now_mono = time.monotonic()
    cached = _SECRETS_CACHE.get(key)
    if cached is not None and (now_mono - cached[0]) < _CACHE_TTL_SEC:
        return cached[1]
    secrets = await collect_repo_secrets(repo)
    _SECRETS_CACHE[key] = (now_mono, secrets)
    return secrets


def _fire_and_forget_trace(repo: Any, trace: AgentTrace) -> None:
    """Log ClickHouse/memory trace off the critical STT latency path (0.0 ms added latency)."""
    if repo is None or not hasattr(repo, "log_trace"):
        return

    async def _runner() -> None:
        try:
            await _maybe_await(repo.log_trace(trace))
        except Exception:
            pass

    try:
        task = asyncio.create_task(_runner())
        _BG_TASKS.add(task)
        task.add_done_callback(_BG_TASKS.discard)
    except RuntimeError:
        pass

# Inline base64 audio limit for single-hop gemini-3.5-transcribe (saves ~400-700 ms upload RTT!)
_INLINE_AUDIO_MAX_BYTES = 10 * 1024 * 1024
_FAST_POLISH_MODEL = "gemini-3.5-flash-lite"


def _get_v1_client(api_key: str) -> Any:
    global _V1_CLIENT_CACHE
    if _V1_CLIENT_CACHE is not None and _V1_CLIENT_CACHE[0] == api_key:
        return _V1_CLIENT_CACHE[1]
    from google import genai

    client = genai.Client(api_key=api_key)
    _V1_CLIENT_CACHE = (api_key, client)
    return client


def _get_v1beta_client(api_key: str) -> Any:
    global _V1BETA_CLIENT_CACHE
    if _V1BETA_CLIENT_CACHE is not None and _V1BETA_CLIENT_CACHE[0] == api_key:
        return _V1BETA_CLIENT_CACHE[1]
    from google import genai

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    _V1BETA_CLIENT_CACHE = (api_key, client)
    return client


def _needs_second_pass_polish(raw_text: str, source_text: str = "") -> bool:
    """Fast heuristic: skip the extra LLM hop when gemini-3.5-transcribe SMART already produced clean text."""
    if not raw_text.strip():
        return False
    if source_text.strip():
        return True
    if _SELF_CORRECT_RE.search(raw_text) or _FILLER_RE.search(raw_text):
        return True
    # Catch spoken digit runs (e.g. 'plus four nine one seven...') or vague deictic refs
    if re.search(r"(?i)\b(?:plus\s+(?:four|three|one)|the\s+guy|the\s+thing\s+in\s+the|that\s+place)\b", raw_text):
        return True
    return False

# High-value domain vocabulary always safe for any audience (zero secrets, zero PII)
BASE_DOMAIN_VOCABULARY: tuple[str, ...] = (
    "Arbio",
    "Berlin",
    "Wien",
    "Vienna",
    "Vorderhaus",
    "Hinterhaus",
    "Gastherme",
    "Vaillant",
    "Vaillant ecoTEC",
    "F.28",
    "FRITZ!Box",
    "FRITZ!Box 5590",
    "Nuki",
    "Späti",
    "Notdienstapotheke",
    "Hausverwaltung",
    "Übernachtungsteuer",
    "Check-in",
    "Check-out",
    "Keybox",
    "Neukölln",
    "Kreuzberg",
    "Trafik",
)

# Extra technical/vendor vocabulary safe for staff/admin/vendor/property roles (HR8)
STAFF_DOMAIN_VOCABULARY: tuple[str, ...] = (
    "Lindenhof",
    "Lindenhofer Straße 38",
    "Kanalblick",
    "Am Kanalbogen 7",
    "Hofgarten Residenz",
    "Hofgartengasse 12",
    "Stadtbahnbogen",
    "Stadtbahn Studio",
    "Haustechnik Kowalczyk",
    "ElektroBlitz Berlin",
    "Installateur Wagner",
    "Schädlingsfrei Wien",
    "CleanCrew Berlin",
    "Sauber & Co Wien",
    "HV Brandl",
    "HV Pichler & Söhne",
    "Lindenhof Grundbesitz GmbH",
    "Guest Experience",
    "Central Ops",
    "FinOps",
    "Property Management",
)

_ALLOWED_AUDIO_EXTS: dict[str, str] = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/flac": ".flac",
}

_FILLER_RE = re.compile(
    r"(?i)\b(?:um+|uh+|er+|erm+|ah+|hmm+|ähm?|äh+|euh+|bah+|like,\s+you\s+know)\b[,]?\s*"
)
_SELF_CORRECT_RE = re.compile(
    r"(?i)(?:[^.!?\n,;]+?)\s*(?:,?\s*\b(?:wait\s+no|no\s+wait|actually\s+no|sorry\s+no|scratch\s+that|"
    r"i\s+mean|not\s+that|nein\s+warte|warte\s+nein|ich\s+meine|eher|non\s+attends)\b[,:\s]*)"
)


async def _maybe_await(val: Any) -> Any:
    if inspect.isawaitable(val):
        return await val
    return val


def _dedupe_vocab(terms: list[str], secrets: set[str], max_terms: int = 120) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in terms:
        item = scrub_secrets_for_prompt(str(raw or "").strip(), secrets)
        if not item or len(item) < 2 or len(item) > 80:
            continue
        if "[REDACTED" in item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
        if len(cleaned) >= max_terms:
            break
    return cleaned


def _format_address(addr: Any) -> list[str]:
    if isinstance(addr, str) and addr.strip():
        return [addr.strip()]
    if isinstance(addr, dict):
        parts = [str(addr.get(k) or "").strip() for k in ("street", "zipCode", "city")]
        out = [p for p in parts if p]
        if out:
            return [" ".join(out), *out]
    return []


async def build_domain_vocabulary(
    repo: Any,
    *,
    role: str = "guest",
    reservation_id: str | None = None,
    unit_id: str | None = None,
    case_id: str | None = None,
    location_hint: str | None = None,
    extra_terms: list[str] | None = None,
    max_terms: int = 120,
) -> list[str]:
    """Build HR3-scrubbed, HR8-scoped custom vocabulary for Gemini 3.5 Transcribe.

    Pulls from 5 context layers:
      1. 4-layer inherited unit/building/property/city context (including ``nearby[]`` landmarks,
         stations, ``checkInSteps`` titles, amenities, and ``buildingSystems``)
      2. Active reservation & case context (scoped per audience)
      3. Current ``baton_facts`` (including live ``tavily_web`` local businesses around the unit)
      4. Optional user ``location_hint`` / ``extra_terms``
      5. Portfolio buildings, streets, vendors & HVs (staff/admin/vendor/property roles only)
    """
    cache_key = (
        id(repo),
        role,
        reservation_id,
        unit_id,
        case_id,
        location_hint,
        tuple(extra_terms or ()),
        max_terms,
    )
    now_mono = time.monotonic()
    cached = _VOCAB_CACHE.get(cache_key)
    if cached is not None and (now_mono - cached[0]) < _CACHE_TTL_SEC:
        return list(cached[1])

    secrets = await _get_cached_secrets(repo)
    terms: list[str] = []
    if extra_terms:
        terms.extend(extra_terms)
    if location_hint and location_hint.strip():
        terms.append(location_hint.strip())

    role_norm = (role or "guest").strip().lower()
    is_privileged = role_norm in ("admin", "staff", "system", "operator", "property")
    audience: Literal["guest", "staff", "owner"] = "staff" if is_privileged else "guest"

    resolved_unit_id = unit_id
    if repo is not None and reservation_id and hasattr(repo, "get_reservation"):
        rsv = await _maybe_await(repo.get_reservation(reservation_id))
        if rsv is not None:
            resolved_unit_id = resolved_unit_id or rsv.unit_resource_id
            if rsv.listing_name:
                terms.append(rsv.listing_name)
            if rsv.guest and rsv.guest.full_name:
                terms.append(rsv.guest.full_name)

    if repo is not None and case_id and hasattr(repo, "get_case"):
        case = await _maybe_await(repo.get_case(case_id))
        if case is not None:
            if not resolved_unit_id and case.unit_resource_ids:
                resolved_unit_id = case.unit_resource_ids[0]
            if is_privileged and case.accountable_lead:
                terms.append(case.accountable_lead)
            if is_privileged and case.behind_person:
                terms.append(case.behind_person)

    # Layer 1: Full 4-layer inheritance (unit -> building -> property -> city + nearby landmarks!)
    if repo is not None and resolved_unit_id:
        try:
            from services.inheritance.resolver import resolve_from_repo

            ctx = await resolve_from_repo(repo, resolved_unit_id, audience=audience)
            for field_val in (
                ctx.unit_name,
                ctx.property_name,
                ctx.building_name,
                ctx.city_name,
                ctx.address,
            ):
                if field_val:
                    terms.append(str(field_val))
            # Inherited nearby landmarks, stations, airports, local spots around the building
            for nb in ctx.nearby or []:
                if isinstance(nb, dict) and nb.get("title"):
                    terms.append(str(nb["title"]))
            # Check-in location cues (courtyard gate, bike room, front building door, etc.)
            for step in ctx.check_in_steps or []:
                title = getattr(step, "title", None) or (step.get("title") if isinstance(step, dict) else None)
                if title:
                    terms.append(str(title))
            # Building systems (boiler model, HV contact, contractor — contractor/HV only for staff or unit boiler model)
            if ctx.building_systems:
                if ctx.building_systems.get("boilerModel"):
                    terms.append(str(ctx.building_systems["boilerModel"]))
                if is_privileged:
                    for k in ("hvContact", "contractor"):
                        if ctx.building_systems.get(k):
                            terms.append(str(ctx.building_systems[k]))
            # Knowledge entry titles (already aiEligible-filtered for guest!)
            for kn in ctx.knowledge or []:
                k_title = getattr(kn, "title", None) or (kn.get("title") if isinstance(kn, dict) else None)
                if k_title:
                    terms.append(str(k_title))
        except Exception:
            pass

        if hasattr(repo, "get_unit"):
            unit = await _maybe_await(repo.get_unit(resolved_unit_id))
            if unit is not None:
                for field_val in (unit.name, unit.property_name, unit.building_name, unit.city):
                    if field_val:
                        terms.append(field_val)
                terms.extend(_format_address(unit.address))
                if unit.wifi and unit.wifi.network_name:
                    terms.append(unit.wifi.network_name)
                for am in unit.amenities:
                    if am.name:
                        terms.append(am.name)

        # Layer 3: Live bi-temporal facts (including tavily_web local discoveries around this unit!)
        if hasattr(repo, "get_facts_for_subject"):
            facts = await _maybe_await(repo.get_facts_for_subject(resolved_unit_id, include_disputed=False))
            for f in facts[:10]:
                if getattr(f, "is_credential", 0) == 0 and getattr(f, "source_kind", "") == "tavily_web":
                    # Extract short capitalized entity phrases from Tavily local titles
                    val_str = str(getattr(f, "value", "") or "")
                    head = val_str.split("—")[0].split(":")[0].strip()
                    if 3 <= len(head) <= 60:
                        terms.append(head)

    if is_privileged and repo is not None:
        terms.extend(STAFF_DOMAIN_VOCABULARY)
        if hasattr(repo, "list_units"):
            for u in await _maybe_await(repo.list_units()):
                terms.extend([u.name, u.property_name, u.building_name])
                terms.extend(_format_address(u.address))
        if hasattr(repo, "list_people"):
            for p in await _maybe_await(repo.list_people()):
                if p.type in ("Team", "Employee", "Technician", "CleanerTeam", "Owner"):
                    terms.append(p.name)
    elif role_norm == "vendor":
        terms.extend(STAFF_DOMAIN_VOCABULARY)

    terms.extend(BASE_DOMAIN_VOCABULARY)
    result = _dedupe_vocab(terms, secrets, max_terms=max_terms)
    _VOCAB_CACHE[cache_key] = (now_mono, result)
    return list(result)


async def _build_safe_context_summary(
    repo: Any,
    *,
    role: str,
    reservation_id: str | None,
    unit_id: str | None,
    case_id: str | None,
    conversation_id: str | None = None,
    location_hint: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
) -> str:
    ctx_key = (id(repo), role, reservation_id, unit_id, case_id, conversation_id, location_hint, lat, lng)
    now_mono = time.monotonic()
    cached = _CONTEXT_CACHE.get(ctx_key)
    if cached is not None and (now_mono - cached[0]) < _CACHE_TTL_SEC:
        return cached[1]

    secrets = await _get_cached_secrets(repo)
    role_norm = (role or "guest").strip().lower()
    is_privileged = role_norm in ("admin", "staff", "system", "operator", "property")
    audience: Literal["guest", "staff", "owner"] = "staff" if is_privileged else "guest"

    lines: list[str] = [f"Speaker role: {role}"]
    if location_hint:
        lines.append(f"User current location hint: {location_hint}")
    if lat is not None and lng is not None:
        lines.append(f"User GPS coordinates: {lat:.5f}, {lng:.5f}")

    resolved_unit_id = unit_id

    if repo is not None and reservation_id and hasattr(repo, "get_reservation"):
        rsv = await _maybe_await(repo.get_reservation(reservation_id))
        if rsv is not None:
            resolved_unit_id = resolved_unit_id or rsv.unit_resource_id
            lines.append(
                f"Active stay: {rsv.listing_name} ({rsv.arrival_date} to {rsv.departure_date}, "
                f"guest: {rsv.guest.full_name}, lang: {rsv.guest.preferred_language})"
            )

    # Full 4-layer inherited building, street, amenities, nearby landmarks & systems
    if repo is not None and resolved_unit_id:
        try:
            from services.inheritance.resolver import resolve_from_repo

            ctx = await resolve_from_repo(repo, resolved_unit_id, audience=audience)
            lines.append(
                f"Unit & Building: {ctx.unit_name} | Property: {ctx.property_name} | "
                f"Building: {ctx.building_name} | City: {ctx.city_name}"
                + (f" | Address: {ctx.address}" if ctx.address else "")
            )
            if ctx.nearby:
                nearby_titles = [
                    f"{nb.get('title')} ({nb.get('type') or 'place'})"
                    for nb in ctx.nearby[:8]
                    if isinstance(nb, dict) and nb.get("title")
                ]
                if nearby_titles:
                    lines.append("Nearby landmarks & transit: " + ", ".join(nearby_titles))
            if ctx.amenities:
                am_parts = []
                for a in ctx.amenities[:10]:
                    aname = getattr(a, "name", None) or (a.get("name") if isinstance(a, dict) else None)
                    astatus = getattr(a, "status", None) or (a.get("status") if isinstance(a, dict) else None)
                    if aname:
                        am_parts.append(f"{aname} [{astatus or 'working'}]")
                if am_parts:
                    lines.append("Apartment equipment/amenities: " + ", ".join(am_parts))
            if ctx.building_systems:
                sys_bits = []
                if ctx.building_systems.get("boilerModel"):
                    sys_bits.append(f"boiler={ctx.building_systems['boilerModel']}")
                if ctx.building_systems.get("heatingOwner"):
                    sys_bits.append(f"heating={ctx.building_systems['heatingOwner']}")
                if is_privileged and ctx.building_systems.get("contractor"):
                    sys_bits.append(f"contractor={ctx.building_systems['contractor']}")
                if is_privileged and ctx.building_systems.get("hvContact"):
                    sys_bits.append(f"hv={ctx.building_systems['hvContact']}")
                if sys_bits:
                    lines.append("Building systems: " + ", ".join(sys_bits))
        except Exception:
            if hasattr(repo, "get_unit"):
                unit = await _maybe_await(repo.get_unit(resolved_unit_id))
                if unit is not None:
                    addr = ", ".join(_format_address(unit.address)[:1])
                    lines.append(
                        f"Active unit: {unit.name} | Property: {unit.property_name} | "
                        f"Building: {unit.building_name} | City: {unit.city}"
                        + (f" | Address: {addr}" if addr else "")
                    )

        # Include non-credential local Tavily facts around this unit
        if hasattr(repo, "get_facts_for_subject"):
            facts = await _maybe_await(repo.get_facts_for_subject(resolved_unit_id, include_disputed=False))
            local_facts = [
                f.value[:140]
                for f in facts[:5]
                if getattr(f, "is_credential", 0) == 0 and getattr(f, "source_kind", "") == "tavily_web"
            ]
            if local_facts:
                lines.append("Known local places near building: " + " | ".join(local_facts))

    # Recent conversation turns (last 4 messages) so pronouns / references resolve accurately!
    if repo is not None:
        conv = None
        if conversation_id and hasattr(repo, "get_conversation"):
            conv = await _maybe_await(repo.get_conversation(conversation_id))
        elif reservation_id and hasattr(repo, "get_conversation_by_reservation"):
            conv = await _maybe_await(repo.get_conversation_by_reservation(reservation_id))
        if conv is not None and conv.messages:
            recent_lines = [
                f"  - {m.author_kind}: {m.body[:160]}"
                for m in conv.messages[-4:]
            ]
            lines.append("Recent conversation context:\n" + "\n".join(recent_lines))

    if is_privileged and repo is not None and case_id and hasattr(repo, "get_case"):
        cs = await _maybe_await(repo.get_case(case_id))
        if cs is not None:
            lines.append(f"Active case: {cs.id} — {cs.title} (owner team: {cs.owner_team})")

    result_ctx = scrub_secrets_for_prompt("\n".join(lines), secrets)
    _CONTEXT_CACHE[ctx_key] = (now_mono, result_ctx)
    return result_ctx


def _deterministic_polish(
    raw_text: str,
    *,
    source_text: str = "",
    vocabulary: list[str] | None = None,
) -> dict[str, Any]:
    """Offline fallback cleaner handling fillers, inline self-corrections, and phone/entity casing."""
    text = (raw_text or "").strip()
    corrections: list[str] = []
    entities: list[str] = []

    if _SELF_CORRECT_RE.search(text):
        cleaned = _SELF_CORRECT_RE.sub("", text).strip()
        if cleaned:
            corrections.append("Resolved spoken self-correction phrase")
            text = cleaned

    text = _FILLER_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    if text and text[0].islower():
        text = text[0].upper() + text[1:]

    # Canonicalize casing for known domain vocabulary terms
    for term in vocabulary or []:
        if len(term) >= 4:
            pat = re.compile(rf"(?i)\b{re.escape(term)}\b")
            if pat.search(text) and term not in text:
                text = pat.sub(term, text)
                entities.append(term)

    if source_text.strip() and text:
        low = text.lower()
        if low.startswith(("add ", "append ")):
            addition = re.sub(r"(?i)^(?:add|append)\s+", "", text).strip()
            text = f"{source_text.rstrip()} {addition}".strip()
            corrections.append("Appended spoken text to existing source_text")
        elif "delete everything" in low or "clear all" in low:
            text = ""
            corrections.append("Cleared source_text per voice command")

    return {
        "text": text,
        "selfCorrectionsApplied": corrections,
        "entitiesNormalized": entities,
        "detectedLanguage": "auto",
        "model": "deterministic_fallback",
    }


async def polish_transcript_with_context(
    raw_text: str,
    *,
    source_text: str = "",
    field_type: str = "freeform",
    role: str = "guest",
    reservation_id: str | None = None,
    unit_id: str | None = None,
    case_id: str | None = None,
    conversation_id: str | None = None,
    location_hint: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    vocabulary: list[str] | None = None,
    language: str = "auto",
    repo: Any = None,
) -> dict[str, Any]:
    """Use frontier `gemini-4-neon` (stateless `store=False`) to resolve rambling, mumbling,
    self-corrections ('wait no, not that, this...'), and complex proper nouns/addresses/mobile numbers.
    """
    t0 = time.perf_counter()
    settings = get_settings()
    secrets = await _get_cached_secrets(repo)
    safe_raw = scrub_secrets_for_prompt(raw_text or "", secrets)
    safe_source = scrub_secrets_for_prompt(source_text or "", secrets)

    vocab = vocabulary or await build_domain_vocabulary(
        repo,
        role=role,
        reservation_id=reservation_id,
        unit_id=unit_id,
        case_id=case_id,
        location_hint=location_hint,
    )
    context_block = await _build_safe_context_summary(
        repo,
        role=role,
        reservation_id=reservation_id,
        unit_id=unit_id,
        case_id=case_id,
        conversation_id=conversation_id,
        location_hint=location_hint,
        lat=lat,
        lng=lng,
    )

    if not safe_raw.strip() and not safe_source.strip():
        return {
            "text": "",
            "selfCorrectionsApplied": [],
            "entitiesNormalized": [],
            "detectedLanguage": language,
            "model": settings.gemini_agent_model,
        }

    if settings.has_gemini:
        try:
            client = _get_v1_client(settings.gemini_api_key)
            polish_model = _FAST_POLISH_MODEL
            system_instruction = (
                "You are an ultra-fast precision dictation editor for Arbio hospitality operations.\n"
                "Turn spoken dictation into clean, accurate, ready-to-send text.\n"
                "Rules: (1) Resolve all self-corrections/restarts/mumbling; "
                "(2) Apply voice edits against EXISTING_TEXT if provided; "
                "(3) Keep speaker's language & intent; "
                "(4) Spell buildings, streets, landmarks, vendors accurately from CONTEXT & DOMAIN_VOCABULARY; "
                "(5) Format phone numbers, dates, 24h times, EUR cleanly; (6) Never invent facts/codes. "
                'Return ONLY compact JSON: {"text": string, "selfCorrectionsApplied": string[], '
                '"entitiesNormalized": string[], "detectedLanguage": string}.'
            )
            user_payload = (
                f"FIELD_TYPE: {field_type}\n"
                f"CONTEXT:\n{context_block}\n\n"
                f"DOMAIN_VOCABULARY: {', '.join(vocab[:100])}\n\n"
                f"EXISTING_TEXT: {safe_source or '(empty)'}\n\n"
                f"SPOKEN_DICTATION:\n{safe_raw}"
            )
            interaction = await asyncio.to_thread(
                client.interactions.create,
                model=polish_model,
                input=user_payload,
                system_instruction=system_instruction,
                store=False,
            )
            raw_out = (getattr(interaction, "output_text", None) or "").strip()
            # Parse JSON object cleanly (handle optional ```json fences)
            fence_m = re.search(r"\{.*\}", raw_out, flags=re.DOTALL)
            parsed: dict[str, Any] = {}
            if fence_m:
                try:
                    parsed = json.loads(fence_m.group(0))
                except Exception:
                    parsed = {}

            final_text = scrub_secrets_for_prompt(
                str(parsed.get("text") if "text" in parsed else raw_out).strip(),
                secrets,
            )
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            if repo is not None and hasattr(repo, "log_trace"):
                _fire_and_forget_trace(
                    repo,
                    AgentTrace(
                        case_id=case_id or "",
                        reservation_id=reservation_id or "",
                        provider="gemini_interactions",
                        model=polish_model,
                        operation="stt_context_polish",
                        guest_language=str(parsed.get("detectedLanguage") or language or "auto"),
                        latency_ms=latency_ms,
                        input_tokens=max(1, len(user_payload) // 4),
                        output_tokens=max(1, len(final_text) // 4),
                        frame_outcome="executed",
                    ),
                )
            return {
                "text": final_text,
                "selfCorrectionsApplied": [
                    str(x) for x in (parsed.get("selfCorrectionsApplied") or []) if str(x).strip()
                ],
                "entitiesNormalized": [
                    str(x) for x in (parsed.get("entitiesNormalized") or []) if str(x).strip()
                ],
                "detectedLanguage": str(parsed.get("detectedLanguage") or language or "auto"),
                "model": polish_model,
                "latencyMs": latency_ms,
            }
        except Exception as exc:
            logger.warning("Context polish fallback triggered: %s", exc)

    res = _deterministic_polish(safe_raw, source_text=safe_source, vocabulary=vocab)
    res["latencyMs"] = max(1, int((time.perf_counter() - t0) * 1000))
    return res


def _save_audio_bytes(audio_bytes: bytes, mime_type: str, filename: str | None = None) -> str:
    settings = get_settings()
    audio_dir = settings.resolved_upload_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    ext = _ALLOWED_AUDIO_EXTS.get((mime_type or "").split(";")[0].strip().lower())
    if not ext and filename:
        cand = Path(filename).suffix.lower()
        if cand in (".wav", ".webm", ".ogg", ".mp3", ".m4a", ".flac"):
            ext = cand
    ext = ext or ".webm"
    safe_name = f"dictation-{uuid.uuid4().hex[:12]}{ext}"
    target = (audio_dir / safe_name).resolve()
    if not target.is_relative_to(audio_dir.resolve()):
        raise ValueError("Unsafe upload path")
    target.write_bytes(audio_bytes)
    return f"/api/v1/uploads/audio/{safe_name}"


def _pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


async def transcribe_dictation(
    audio_bytes: bytes,
    *,
    filename: str = "dictation.webm",
    mime_type: str = "audio/webm",
    source_text: str = "",
    mode: Literal["smart", "verbatim"] = "smart",
    context_polish: bool = True,
    save_audio: bool = False,
    language_hints: list[str] | None = None,
    role: str = "guest",
    reservation_id: str | None = None,
    unit_id: str | None = None,
    case_id: str | None = None,
    conversation_id: str | None = None,
    location_hint: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    field_type: str = "freeform",
    extra_vocabulary: list[str] | None = None,
    transcript_hint: str | None = None,
    repo: Any = None,
) -> dict[str, Any]:
    """Universal batch speech-to-text with `gemini-3.5-transcribe` (`smart` + `source_text` +
    `custom_vocabulary`) and optional `gemini-4-neon` context-aware polish & optional audio storage.
    """
    t0 = time.perf_counter()
    settings = get_settings()
    secrets = await _get_cached_secrets(repo)

    audio_url: str | None = None
    if save_audio and audio_bytes:
        audio_url = _save_audio_bytes(audio_bytes, mime_type=mime_type, filename=filename)

    vocabulary = await build_domain_vocabulary(
        repo,
        role=role,
        reservation_id=reservation_id,
        unit_id=unit_id,
        case_id=case_id,
        location_hint=location_hint,
        extra_terms=extra_vocabulary,
    )

    raw_transcript = ""
    transcribe_model_used = settings.gemini_transcribe_model
    safe_source = scrub_secrets_for_prompt(source_text or "", secrets)

    if settings.has_gemini and audio_bytes:
        tmp_path: str | None = None
        try:
            client = _get_v1beta_client(settings.gemini_api_key)
            transcription_cfg: dict[str, Any] = {
                "language_codes": list(language_hints or []),
                "custom_vocabulary": vocabulary[:100],
            }
            if mode == "smart":
                if safe_source.strip():
                    transcription_cfg["mode"] = {
                        "type": "smart",
                        "source_text": safe_source[:60000],
                    }
                else:
                    transcription_cfg["mode"] = "smart"
            else:
                transcription_cfg["mode"] = {"type": "verbatim"}

            # Fast path: single-hop inline base64 audio (no disk I/O, no files.upload RTT!)
            clean_mime = (mime_type or "audio/wav").split(";")[0].strip().lower()
            response = None
            if len(audio_bytes) <= _INLINE_AUDIO_MAX_BYTES:
                try:
                    response = await asyncio.to_thread(
                        client.interactions.create,
                        model=settings.gemini_transcribe_model,
                        input=[
                            {
                                "type": "audio",
                                "data": base64.b64encode(audio_bytes).decode("ascii"),
                                "mime_type": clean_mime,
                            }
                        ],
                        generation_config={"transcription_config": transcription_cfg},
                    )
                except Exception as inline_exc:
                    logger.debug("Inline transcribe fallback to files.upload: %s", inline_exc)

            if response is None:
                suffix = _ALLOWED_AUDIO_EXTS.get(clean_mime, ".wav")
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
                    tf.write(audio_bytes)
                    tmp_path = tf.name
                uploaded = await asyncio.to_thread(client.files.upload, file=tmp_path)
                response = await asyncio.to_thread(
                    client.interactions.create,
                    model=settings.gemini_transcribe_model,
                    input=[
                        {
                            "type": "audio",
                            "uri": uploaded.uri,
                            "mime_type": uploaded.mime_type or clean_mime,
                        }
                    ],
                    generation_config={"transcription_config": transcription_cfg},
                )

            raw_transcript = scrub_secrets_for_prompt(
                (getattr(response, "output_text", None) or "").strip(),
                secrets,
            )
            if repo is not None and hasattr(repo, "log_trace"):
                _fire_and_forget_trace(
                    repo,
                    AgentTrace(
                        case_id=case_id or "",
                        reservation_id=reservation_id or "",
                        provider="gemini_transcribe",
                        model=settings.gemini_transcribe_model,
                        operation="stt_batch_dictation",
                        guest_language=(language_hints[0] if language_hints else "auto"),
                        latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                        input_tokens=max(1, len(audio_bytes) // 320),
                        output_tokens=max(1, len(raw_transcript) // 4),
                        frame_outcome="executed",
                    ),
                )
        except Exception as exc:
            logger.warning("gemini-3.5-transcribe fallback triggered: %s", exc)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    if not raw_transcript:
        raw_transcript = scrub_secrets_for_prompt((transcript_hint or "").strip(), secrets)
        if not raw_transcript:
            transcribe_model_used = "deterministic_fallback"
            raw_transcript = "Voice dictation received."

    # Smart fast-path: if live gemini-3.5-transcribe SMART already returned clean, self-corrected text
    # with no residual fillers/corrections/edit cues, skip the extra LLM hop for instant response!
    should_polish = bool(context_polish and mode == "smart") and (
        not settings.has_gemini or _needs_second_pass_polish(raw_transcript, source_text="")
    )
    polish_result: dict[str, Any]
    if should_polish:
        polish_result = await polish_transcript_with_context(
            raw_transcript,
            source_text=safe_source if not settings.has_gemini else "",
            field_type=field_type,
            role=role,
            reservation_id=reservation_id,
            unit_id=unit_id,
            case_id=case_id,
            conversation_id=conversation_id,
            location_hint=location_hint,
            lat=lat,
            lng=lng,
            vocabulary=vocabulary,
            language=(language_hints[0] if language_hints else "auto"),
            repo=repo,
        )
    else:
        polish_result = {
            "text": raw_transcript,
            "selfCorrectionsApplied": [],
            "entitiesNormalized": [],
            "detectedLanguage": language_hints[0] if language_hints else "auto",
            "model": None,
        }

    total_latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
    return {
        "text": polish_result["text"],
        "rawTranscript": raw_transcript,
        "mode": mode,
        "contextPolished": bool(context_polish and mode == "smart"),
        "selfCorrectionsApplied": polish_result.get("selfCorrectionsApplied", []),
        "entitiesNormalized": polish_result.get("entitiesNormalized", []),
        "language": polish_result.get("detectedLanguage", "auto"),
        "audioSaved": audio_url is not None,
        "audioUrl": audio_url,
        "vocabularyCount": len(vocabulary),
        "models": {
            "transcribe": transcribe_model_used,
            "polish": polish_result.get("model") if context_polish else None,
        },
        "latencyMs": total_latency_ms,
        "timestamp": utc_now_iso(),
    }


class RealtimeDictationBridge:
    """Universal WebSocket streaming Speech-to-Text & Voice Editing bridge backed by
    `gemini-3.5-transcribe-live` (`mode="SMART"`, `custom_vocabulary`, `source_text`, Hybrid VAD)
    + optional `gemini-4-neon` commit polish & optional WAV audio storage.
    """

    def __init__(
        self,
        *,
        repo: Any,
        role: str = "guest",
        reservation_id: str | None = None,
        unit_id: str | None = None,
        case_id: str | None = None,
        conversation_id: str | None = None,
        location_hint: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        field_type: str = "freeform",
        source_text: str = "",
        mode: Literal["SMART", "VERBATIM"] = "SMART",
        save_audio: bool = False,
        context_polish: bool = True,
        language_hints: list[str] | None = None,
    ) -> None:
        self.settings = get_settings()
        self.repo = repo
        self.role = role
        self.reservation_id = reservation_id
        self.unit_id = unit_id
        self.case_id = case_id
        self.conversation_id = conversation_id
        self.location_hint = location_hint
        self.lat = lat
        self.lng = lng
        self.field_type = field_type
        self.source_text = source_text
        self.mode: Literal["SMART", "VERBATIM"] = mode
        self.save_audio = save_audio
        self.context_polish = context_polish
        self.language_hints = list(language_hints or [])

        self.vocabulary: list[str] = []
        self.pcm_buffer = bytearray()
        self.latest_final_text: str = source_text
        self.latest_interim_text: str = ""
        self.is_live_connected: bool = False
        self._live_session: Any = None
        self._live_cm: Any = None
        self._receive_task: asyncio.Task[Any] | None = None

    async def handle_websocket(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.vocabulary = await build_domain_vocabulary(
            self.repo,
            role=self.role,
            reservation_id=self.reservation_id,
            unit_id=self.unit_id,
            case_id=self.case_id,
            location_hint=self.location_hint,
        )
        secrets = await collect_repo_secrets(self.repo)
        self.source_text = scrub_secrets_for_prompt(self.source_text, secrets)
        self.latest_final_text = self.source_text

        # Start Gemini 3.5 Transcribe Live session if live key is configured
        await self._connect_live(websocket)

        await websocket.send_json(
            {
                "type": "session_ready",
                "model": self.settings.gemini_live_transcribe_model,
                "mode": self.mode,
                "liveConnected": self.is_live_connected,
                "vocabularyCount": len(self.vocabulary),
                "saveAudio": self.save_audio,
                "contextPolish": self.context_polish,
                "replaceBufferOnFinal": self.mode == "SMART",
            }
        )

        try:
            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break

                raw_bytes = msg.get("bytes")
                if raw_bytes:
                    # Accept either 0x01-prefixed PCM 16kHz OR raw PCM 16kHz bytes
                    pcm = raw_bytes[1:] if raw_bytes[0] == 0x01 else raw_bytes
                    if self.save_audio:
                        self.pcm_buffer.extend(pcm)
                    if self._live_session is not None:
                        try:
                            from google.genai import types

                            await self._live_session.send_realtime_input(
                                audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                            )
                        except Exception as exc:
                            logger.debug("Live transcribe audio send failed: %s", exc)
                    continue

                text_frame = msg.get("text")
                if not text_frame:
                    continue
                try:
                    frame = json.loads(text_frame)
                except json.JSONDecodeError:
                    continue

                ftype = str(frame.get("type") or "")
                if ftype == "configure":
                    if "sourceText" in frame:
                        self.source_text = scrub_secrets_for_prompt(
                            str(frame.get("sourceText") or ""), secrets
                        )
                        self.latest_final_text = self.source_text
                    if "saveAudio" in frame:
                        self.save_audio = bool(frame["saveAudio"])
                    if "contextPolish" in frame:
                        self.context_polish = bool(frame["contextPolish"])
                    if "fieldType" in frame:
                        self.field_type = str(frame["fieldType"] or "freeform")
                    if "extraVocabulary" in frame and isinstance(frame["extraVocabulary"], list):
                        self.vocabulary = await build_domain_vocabulary(
                            self.repo,
                            role=self.role,
                            reservation_id=self.reservation_id,
                            unit_id=self.unit_id,
                            case_id=self.case_id,
                            extra_terms=[str(x) for x in frame["extraVocabulary"]],
                        )
                    await websocket.send_json(
                        {
                            "type": "configured",
                            "vocabularyCount": len(self.vocabulary),
                            "saveAudio": self.save_audio,
                            "contextPolish": self.context_polish,
                        }
                    )

                elif ftype == "audio_stream_end":
                    if self._live_session is not None:
                        try:
                            await self._live_session.send_realtime_input(audio_stream_end=True)
                        except Exception:
                            pass
                    await websocket.send_json({"type": "turn_flushed"})

                elif ftype == "text_sim":
                    # Deterministic dictation simulation / keyboard voice-edit test frame
                    spoken = scrub_secrets_for_prompt(str(frame.get("text") or ""), secrets)
                    await websocket.send_json({"type": "interim", "text": spoken})
                    polished = await polish_transcript_with_context(
                        spoken,
                        source_text=self.latest_final_text,
                        field_type=self.field_type,
                        role=self.role,
                        reservation_id=self.reservation_id,
                        unit_id=self.unit_id,
                        case_id=self.case_id,
                        conversation_id=self.conversation_id,
                        location_hint=self.location_hint,
                        lat=self.lat,
                        lng=self.lng,
                        vocabulary=self.vocabulary,
                        repo=self.repo,
                    )
                    self.latest_final_text = polished["text"]
                    await websocket.send_json(
                        {
                            "type": "final",
                            "text": polished["text"],
                            "rawText": spoken,
                            "replaceBuffer": True,
                            "selfCorrectionsApplied": polished.get("selfCorrectionsApplied", []),
                            "entitiesNormalized": polished.get("entitiesNormalized", []),
                        }
                    )

                elif ftype == "commit":
                    audio_url: str | None = None
                    if self.save_audio and self.pcm_buffer:
                        wav_bytes = _pcm16_to_wav_bytes(bytes(self.pcm_buffer), sample_rate=16000)
                        audio_url = _save_audio_bytes(wav_bytes, mime_type="audio/wav", filename="dictation.wav")

                    raw_final = self.latest_final_text or self.latest_interim_text
                    # Instant zero-wait commit when live SMART already produced clean text;
                    # only invoke 450ms gemini-3.5-flash-lite polish if residual fillers/edits remain!
                    if (
                        self.context_polish
                        and raw_final.strip()
                        and _needs_second_pass_polish(raw_final, source_text="")
                    ):
                        polished = await polish_transcript_with_context(
                            raw_final,
                            source_text="",
                            field_type=self.field_type,
                            role=self.role,
                            reservation_id=self.reservation_id,
                            unit_id=self.unit_id,
                            case_id=self.case_id,
                            conversation_id=self.conversation_id,
                            location_hint=self.location_hint,
                            lat=self.lat,
                            lng=self.lng,
                            vocabulary=self.vocabulary,
                            repo=self.repo,
                        )
                    else:
                        polished = {
                            "text": raw_final,
                            "selfCorrectionsApplied": [],
                            "entitiesNormalized": [],
                            "detectedLanguage": "auto",
                        }

                    await websocket.send_json(
                        {
                            "type": "committed",
                            "instant": True,
                            "text": polished["text"],
                            "rawText": raw_final,
                            "audioSaved": audio_url is not None,
                            "audioUrl": audio_url,
                            "selfCorrectionsApplied": polished.get("selfCorrectionsApplied", []),
                            "entitiesNormalized": polished.get("entitiesNormalized", []),
                            "language": polished.get("detectedLanguage", "auto"),
                        }
                    )
                    break
        except WebSocketDisconnect:
            pass
        finally:
            await self._disconnect_live()

    async def _connect_live(self, websocket: WebSocket) -> None:
        if not self.settings.has_gemini:
            self.is_live_connected = False
            return
        try:
            from google.genai import types

            client = _get_v1beta_client(self.settings.gemini_api_key)
            tx_kwargs: dict[str, Any] = {
                "language_codes": self.language_hints,
                "custom_vocabulary": self.vocabulary[:100],
            }
            # Attach SMART mode + optional source_text if supported by SDK version
            try:
                cfg_obj = types.AudioTranscriptionConfig(
                    mode=self.mode,
                    source_text=self.source_text or None,
                    **tx_kwargs,
                )
            except Exception:
                try:
                    cfg_obj = types.AudioTranscriptionConfig(mode=self.mode, **tx_kwargs)
                except Exception:
                    cfg_obj = types.AudioTranscriptionConfig()

            live_cfg = types.LiveConnectConfig(
                response_modalities=["TEXT"],
                input_audio_transcription=cfg_obj,
            )
            self._live_cm = client.aio.live.connect(
                model=self.settings.gemini_live_transcribe_model,
                config=live_cfg,
            )
            self._live_session = await self._live_cm.__aenter__()
            self.is_live_connected = True
            self._receive_task = asyncio.create_task(self._forward_live_events(websocket))
        except Exception as exc:
            logger.warning("gemini-3.5-transcribe-live connect fallback: %s", exc)
            self.is_live_connected = False
            self._live_session = None
            self._live_cm = None

    async def _forward_live_events(self, websocket: WebSocket) -> None:
        if self._live_session is None:
            return
        secrets = await collect_repo_secrets(self.repo)
        try:
            async for response in self._live_session.receive():
                sc = getattr(response, "server_content", None)
                if not sc:
                    continue
                interim = getattr(sc, "interim_input_transcription", None)
                if interim and getattr(interim, "text", None) is not None:
                    self.latest_interim_text = scrub_secrets_for_prompt(interim.text, secrets)
                    await websocket.send_json(
                        {
                            "type": "interim",
                            "text": self.latest_interim_text,
                        }
                    )
                final = getattr(sc, "input_transcription", None)
                if final is not None:
                    # Per Gemini 3.5 Transcribe Live SMART mode docs:
                    # unset text (e.g. after "Delete everything") means "" and SMART returns full replacement text!
                    raw_final = getattr(final, "text", None) or ""
                    clean_final = scrub_secrets_for_prompt(raw_final, secrets)
                    self.latest_final_text = clean_final
                    self.latest_interim_text = ""
                    await websocket.send_json(
                        {
                            "type": "final",
                            "text": clean_final,
                            "rawText": clean_final,
                            "replaceBuffer": self.mode == "SMART",
                        }
                    )
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.debug("Live transcribe receive loop ended: %s", exc)

    async def _disconnect_live(self) -> None:
        if self._receive_task is not None:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except Exception:
                pass
            self._receive_task = None
        if self._live_cm is not None:
            try:
                await self._live_cm.__aexit__(None, None, None)
            except Exception:
                pass
            self._live_cm = None
            self._live_session = None
        self.is_live_connected = False
