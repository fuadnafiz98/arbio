from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
import time
from typing import Any

from packages.config import get_settings
from packages.domain.models import AgentTrace
from services.inheritance.resolver import KNOWN_RAW_SECRETS, scrub_raw_credentials

logger = logging.getLogger(__name__)

_V1_EXTRACTOR_CLIENT_CACHE: tuple[str, Any] | None = None


def _get_warm_extractor_client(api_key: str) -> Any:
    global _V1_EXTRACTOR_CLIENT_CACHE
    if _V1_EXTRACTOR_CLIENT_CACHE is not None and _V1_EXTRACTOR_CLIENT_CACHE[0] == api_key:
        return _V1_EXTRACTOR_CLIENT_CACHE[1]
    from google import genai

    client = genai.Client(api_key=api_key)
    _V1_EXTRACTOR_CLIENT_CACHE = (api_key, client)
    return client

# ---------------------------------------------------------------------------
# Multilingual Deterministic Extractors (EN / DE / FR / ES / IT)
# ---------------------------------------------------------------------------
_VAGUE_TIME_PATTERNS: tuple[str, ...] = (
    r"\bshortly\b",
    r"\bsoon\b",
    r"\bin\s+a\s+bit\b",
    r"\bas\s+soon\s+as\s+possible\b",
    r"\basap\b",
    r"\bin\s+a\s+moment\b",
    r"\bright\s+away\b",
    r"\bbald\b",
    r"\bin\s+kürze\b",
    r"\bin\s+kuerze\b",
    r"\bgleich\b",
    r"\bso\s+schnell\s+wie\s+möglich\b",
    r"\bbientôt\b",
    r"\bbientot\b",
    r"\bsous\s+peu\b",
    r"\btout\s+de\s+suite\b",
    r"\bpronto\b",
    r"\ben\s+breve\b",
    r"\ba\s+breve\b",
    r"\btra\s+poco\b",
)

_CLOCK_OR_DURATION_RE = re.compile(
    r"(?i)(?:"
    r"\b\d{1,2}:\d{2}\b"
    r"|\b\d{1,2}\s*(?:am|pm|uhr|h)\b"
    r"|\b(?:within|in|by|after|before|innerhalb\s+von|dans|en|entro)\s+\d{1,2}\s*"
    r"(?:min(?:ute)?s?|hours?|hrs?|days?|minuten|stunden|tagen|heures|jours|horas|días|ore|giorni)\b"
    r"|\b(?:by|before|until|bis)\s+(?:tonight|tomorrow|noon|midnight|heute\s+abend|morgen|demain|mañana|domani)\b"
    r")"
)

_TEAM_HANDOFF_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:guest\s+experience|property\s+management|central\s+ops|finops|maintenance|cleaning\s+partner|"
    r"our\s+team|my\s+colleagues|colleagues|technician|unser\s+team|meine\s+kollegen|notre\s+équipe|"
    r"nuestro\s+equipo|il\s+nostro\s+team)\b"
    r"[^.!\n]{0,60}?"
    r"\b(?:will\s+be\s+in\s+touch|will\s+get\s+back|will\s+call|will\s+contact|will\s+reach\s+out|"
    r"will\s+follow\s+up|will\s+arrive|is\s+on\s+the\s+way|meldet\s+sich|ruft\s+(?:sie\s+)?an|"
    r"kommt\s+vorbei|vous\s+contactera|se\s+pondrá\s+en\s+contacto|vi\s+contatterà)\b"
    r")"
)

_AMENITY_CLAIM_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:washing\s+machine|washer|waschmaschine|lave-linge|lavadora|lavatrice)\b[^.!\n]{0,45}?\b(?:works?|working|available|ready|fine|funktioniert|marche|funciona|funziona)\b"
    r"|\buse\s+the\s+(?:washer|washing\s+machine|terrace|dryer|dishwasher)\b"
    r"|\bvodafone\s+station\b"
    r"|\bkanalblick-12\b"
    r"|\blindenhof-\d+\b"
    r"|\b(?:wifi|wi-fi|wlan|internet|heating|hot\s+water|boiler|vaillant|elevator|lift|terrace)\b[^.!\n]{0,45}?\b(?:works?|working|online|restored|available|open|funktioniert|verfügbar)\b"
    r")"
)

_MONETARY_CLAIM_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:refund(?:ed|ing)?|reimburs(?:ed|e|ing)|compensat(?:ed|ion)|credit(?:ed)?|discount|erstattung|rückerstattung|rembours(?:é|ement)|reembolso|rimborso)\b"
    r"|€\s*\d+(?:[.,]\d{1,2})?"
    r"|\b\d+(?:[.,]\d{1,2})?\s*(?:€|eur|euro|euros)\b"
    r")"
)

_RELOCATION_HOLD_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:holding\s+(?:an?\s+)?(?:apartment|flat|unit|room)|reserved\s+(?:an?\s+)?(?:apartment|flat|unit|hotel)|"
    r"we\s+(?:have\s+)?moved\s+you\s+to|relocated\s+you\s+to|booked\s+a\s+hotel\s+for\s+you|"
    r"wir\s+haben\s+(?:eine\s+wohnung|ein\s+apartment)\s+(?:reserviert|geblockt)|"
    r"nous\s+avons\s+réservé\s+un\s+autre\s+appartement)\b"
    r")"
)

_PROMISE_SENTENCE_RE = re.compile(
    r"(?i)\b(?:we\s+will|i\s+will|i'll|we'll|will\s+(?:send|call|arrange|dispatch|refund|hold|get\s+back|be\s+in\s+touch|contact|update|confirm)|"
    r"wir\s+werden|ich\s+werde|meldet\s+sich|nous\s+allons|je\s+vais|vamos\s+a|vi\s+contatteremo)\b"
)


async def _log_trace(repo: Any, trace: AgentTrace) -> None:
    if repo is None:
        return
    for method_name in ("record_trace", "add_trace", "insert_agent_trace", "log_trace", "save_trace"):
        fn = getattr(repo, method_name, None)
        if callable(fn):
            try:
                res = fn(trace)
                if inspect.isawaitable(res):
                    await res
                return
            except Exception as exc:  # pragma: no cover
                logger.debug("Trace logging failed via %s: %s", method_name, exc)
                return
    traces_list = getattr(repo, "agent_traces", None)
    if isinstance(traces_list, list):
        traces_list.append(trace)


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p and p.strip()]


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        norm = item.strip()
        key = norm.lower()
        if norm and key not in seen:
            seen.add(key)
            out.append(norm)
    return out


class GeminiBlindExtractor:
    """Stateless blind claim & promise extractor (`gemini-3.5-flash-lite`, `store=False`) + EN/DE/FR/ES/IT rules."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.model = self.settings.gemini_extractor_model
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = _get_warm_extractor_client(self.settings.gemini_api_key)
        return self._client

    def _deterministic_extract(self, draft_text: str) -> dict[str, Any]:
        sentences = _split_sentences(draft_text)

        vague_time_phrases: list[str] = []
        for pat in _VAGUE_TIME_PATTERNS:
            for m in re.finditer(pat, draft_text, flags=re.IGNORECASE):
                vague_time_phrases.append(m.group(0))

        clock_or_duration_claims = [m.group(0) for m in _CLOCK_OR_DURATION_RE.finditer(draft_text)]
        team_handoff_promises = [m.group(0) for m in _TEAM_HANDOFF_RE.finditer(draft_text)]
        amenity_claims = [m.group(0) for m in _AMENITY_CLAIM_RE.finditer(draft_text)]
        monetary_claims = [m.group(0) for m in _MONETARY_CLAIM_RE.finditer(draft_text)]
        relocation_or_hold_claims = [m.group(0) for m in _RELOCATION_HOLD_RE.finditer(draft_text)]

        raw_secrets_detected = [
            secret for secret in KNOWN_RAW_SECRETS if re.search(rf"(?<!\d){re.escape(secret)}(?!\d)", draft_text)
        ]

        claims: list[str] = []
        promises: list[dict[str, str]] = []
        for sent in sentences:
            has_claim = (
                bool(_CLOCK_OR_DURATION_RE.search(sent))
                or bool(_TEAM_HANDOFF_RE.search(sent))
                or bool(_AMENITY_CLAIM_RE.search(sent))
                or bool(_MONETARY_CLAIM_RE.search(sent))
                or bool(_RELOCATION_HOLD_RE.search(sent))
                or any(re.search(p, sent, re.IGNORECASE) for p in _VAGUE_TIME_PATTERNS)
            )
            if has_claim:
                claims.append(scrub_raw_credentials(sent))

            if _PROMISE_SENTENCE_RE.search(sent) or _TEAM_HANDOFF_RE.search(sent):
                time_m = _CLOCK_OR_DURATION_RE.search(sent)
                vague_m = next(
                    (re.search(p, sent, re.IGNORECASE) for p in _VAGUE_TIME_PATTERNS if re.search(p, sent, re.IGNORECASE)),
                    None,
                )
                due_hint = time_m.group(0) if time_m else (vague_m.group(0) if vague_m else "unspecified")
                promises.append(
                    {
                        "summary": scrub_raw_credentials(sent),
                        "due_hint": due_hint,
                        "owed_to": "guest",
                    }
                )

        return {
            "claims": _dedupe_preserve(claims),
            "vague_time_phrases": _dedupe_preserve(vague_time_phrases),
            "clock_or_duration_claims": _dedupe_preserve(clock_or_duration_claims),
            "team_handoff_promises": _dedupe_preserve(team_handoff_promises),
            "amenity_claims": _dedupe_preserve(amenity_claims),
            "monetary_claims": _dedupe_preserve(monetary_claims),
            "relocation_or_hold_claims": _dedupe_preserve(relocation_or_hold_claims),
            "promises": promises,
            "raw_secrets_detected": raw_secrets_detected,
        }

    async def extract(
        self,
        draft_text: str,
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
        language: str = "en",
    ) -> dict[str, Any]:
        """Extract all factual claims, vague ETAs, handoff/amenity/monetary/relocation claims, and promises.

        Always merges stateless LLM extraction (when GEMINI_API_KEY is configured, with store=False)
        with deterministic EN/DE/FR/ES/IT extractors so no risky claim slips through.
        """
        t0 = time.perf_counter()
        base = self._deterministic_extract(draft_text or "")
        safe_draft = scrub_raw_credentials(draft_text or "")

        input_tokens = max(1, len(safe_draft) // 4)
        output_tokens = 0

        if self.settings.has_gemini and safe_draft.strip():
            try:
                client = self._get_client()
                prompt = (
                    "You are a blind claim & promise auditor. Extract ONLY what is stated in this draft reply, "
                    "without seeing any case context. Return strict JSON with keys: "
                    "claims (list[str]), vague_time_phrases (list[str]), clock_or_duration_claims (list[str]), "
                    "team_handoff_promises (list[str]), amenity_claims (list[str]), monetary_claims (list[str]), "
                    "relocation_or_hold_claims (list[str]), promises (list of {summary, due_hint, owed_to}).\n\n"
                    f"DRAFT:\n{safe_draft}"
                )
                ext_kwargs: dict[str, Any] = {
                    "model": self.model,
                    "input": prompt,
                    "store": False,
                }
                if self.model.startswith("gemini-4"):
                    ext_kwargs["generation_config"] = {"thinking_level": "low"}
                interaction = await asyncio.to_thread(
                    client.interactions.create,
                    **ext_kwargs,
                )
                raw = (getattr(interaction, "output_text", None) or "").strip()
                output_tokens = max(1, len(raw) // 4)
                m = re.search(r"\{.*\}", raw, re.DOTALL)
                if m:
                    parsed = json.loads(m.group(0))
                    for key in (
                        "claims",
                        "vague_time_phrases",
                        "clock_or_duration_claims",
                        "team_handoff_promises",
                        "amenity_claims",
                        "monetary_claims",
                        "relocation_or_hold_claims",
                    ):
                        extra = [scrub_raw_credentials(str(x)) for x in (parsed.get(key) or []) if x]
                        base[key] = _dedupe_preserve(base[key] + extra)
                    seen_p = {p["summary"].lower() for p in base["promises"]}
                    for pr in parsed.get("promises") or []:
                        if isinstance(pr, dict) and pr.get("summary"):
                            summ = scrub_raw_credentials(str(pr["summary"]))
                            if summ.lower() not in seen_p:
                                seen_p.add(summ.lower())
                                base["promises"].append(
                                    {
                                        "summary": summ,
                                        "due_hint": str(pr.get("due_hint") or "unspecified"),
                                        "owed_to": str(pr.get("owed_to") or "guest"),
                                    }
                                )
            except Exception as exc:
                logger.warning("Gemini Blind Extractor fallback triggered: %s", exc)

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        base["model"] = self.model
        base["latency_ms"] = latency_ms

        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_blind_extractor",
                model=self.model,
                operation="extract_claims_and_promises",
                guest_language=language,
                latency_ms=latency_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                frame_outcome="executed",
            ),
        )
        return base

    # Convenience alias
    async def extract_claims_and_promises(
        self,
        draft_text: str,
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
        language: str = "en",
    ) -> dict[str, Any]:
        return await self.extract(
            draft_text=draft_text,
            repo=repo,
            case_id=case_id,
            reservation_id=reservation_id,
            language=language,
        )
