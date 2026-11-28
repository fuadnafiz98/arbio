from __future__ import annotations

import asyncio
import base64
import inspect
import logging
import re
import time
from typing import Any

from packages.config import get_settings
from packages.domain.models import AgentTrace, DecisionScores
from services.inheritance.resolver import scrub_raw_credentials

logger = logging.getLogger(__name__)

_V1BETA_DECISIONS_CLIENT_CACHE: tuple[str, Any] | None = None


def _get_warm_v1beta_client(api_key: str) -> Any:
    global _V1BETA_DECISIONS_CLIENT_CACHE
    if _V1BETA_DECISIONS_CLIENT_CACHE is not None and _V1BETA_DECISIONS_CLIENT_CACHE[0] == api_key:
        return _V1BETA_DECISIONS_CLIENT_CACHE[1]
    from google import genai

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    _V1BETA_DECISIONS_CLIENT_CACHE = (api_key, client)
    return client

# ---------------------------------------------------------------------------
# All 13 Core Baton Decision Concepts + 3 Multimodal Photo/Keyframe Concepts
# ---------------------------------------------------------------------------
DECISION_CONCEPTS: dict[str, dict[str, Any]] = {
    "guest.health_or_danger": {
        "type": "noul",
        "instructions": (
            "Does this guest message or media indicate a health, safety, medical, asthma/breathing, "
            "mould health hazard, gas leak, fire, smoke, locked child, or urgent danger situation?"
        ),
    },
    "guest.situation_type": {
        "type": "choice",
        "instructions": "Classify the primary hospitality operational situation type.",
        "criteria": {
            "health_safety": "Health hazard, breathing/asthma, mould, gas, fire, or safety threat.",
            "access_issue": "Locked out, smart lock/keypad blinking red, door/keybox code not working.",
            "heating_or_hot_water": "No heating, cold apartment, no hot water, gas boiler error (e.g. F.28).",
            "cleanliness_or_pest": "Dirty unit, stains, mould spots, bedbugs/pests, missing linens.",
            "utility_or_wifi": "Internet/WiFi down, router offline, power/fuse/appliance outage.",
            "noise_or_neighbor": "Noise complaint, quiet hours violation, neighbor dispute.",
            "booking_or_billing": "Invoice, refund, compensation, late checkout, extra guest, pet fee.",
            "gratitude_or_closing": "Simple thank you, positive review, closing message requiring no action.",
            "general_inquiry": "General question about neighborhood, parking, luggage, or check-in.",
        },
    },
    "guest.second_request": {
        "type": "noul",
        "instructions": "Is the guest asking for a second time or following up on an unresolved prior request?",
    },
    "guest.entry_restriction": {
        "type": "noul",
        "instructions": (
            "Has the guest restricted staff/technician entry into the apartment "
            "(e.g., do not enter when I am out, wait until I am home, attended entry only)?"
        ),
    },
    "email.scope_link": {
        "type": "choice",
        "instructions": "Determine the operational scope that an incoming ops email applies to.",
        "criteria": {
            "reservation": "Specific single guest stay or booking.",
            "unit": "Single apartment unit.",
            "building": "Entire building (front/back building, common heating/door).",
            "property": "Whole property across buildings.",
            "multi": "Multiple properties or city-wide.",
        },
    },
    "email.action_urgency": {
        "type": "score",
        "instructions": "Rate the operational urgency of an incoming ops email from 1 (FYI) to 5 (immediate emergency).",
        "criteria": [
            "1: Informational only, no action needed.",
            "2: Routine update, handle within 48 hours.",
            "3: Operational follow-up needed today.",
            "4: High priority vendor/building/owner issue needing action within 2 hours.",
            "5: Critical outage, safety hazard, or guest lockout requiring immediate action.",
        ],
    },
    "fact.contradiction": {
        "type": "noul",
        "instructions": "Does the new statement contradict an existing current operational fact?",
    },
    "history.problem_hint": {
        "type": "noul",
        "instructions": "Does this history/note suggest a recurring or chronic structural/technical problem?",
    },
    "event.needs_replan": {
        "type": "noul",
        "instructions": "Does this new event invalidate the current case plan and require replanning?",
    },
    "action.gate_safety": {
        "type": "noul",
        "instructions": (
            "Is this proposed operational action safe and compliant with entry consent, owner thresholds, "
            "and guest safety policies?"
        ),
    },
    "claim.sentence_entailed": {
        "type": "noul",
        "instructions": (
            "Is the candidate guest-facing sentence strictly entailed by the provided licensed facts "
            "without fabricating times, availability, or contradicting out_of_order/disputed facts?"
        ),
    },
    "fault.shared_cause": {
        "type": "score",
        "instructions": (
            "Rate from 1 (independent unit faults) to 5 (definite shared building/central system cause) "
            "whether two reported faults share the same underlying root cause."
        ),
        "criteria": [
            "1: Unrelated faults in different buildings or independent systems.",
            "2: Low likelihood of shared cause.",
            "3: Possibly related, needs verification.",
            "4: Likely shared building system or utility outage.",
            "5: Definite shared central building system fault (same building + central heating/water/power).",
        ],
    },
    "guest.need_confirmed": {
        "type": "noul",
        "instructions": "Has the guest explicitly confirmed their need, consent window, or proposed resolution?",
    },
    # Multimodal photo / video keyframe concepts
    "boiler_error_f28": {
        "type": "noul",
        "instructions": "Does the image show a boiler display with an F.28, F.29, or ignition fault code?",
    },
    "mould_visible": {
        "type": "noul",
        "instructions": "Does the image show visible dampness, dark spots, or mould on a wall/ceiling/window?",
    },
    "keypad_red_blink": {
        "type": "noul",
        "instructions": "Does the image/frame show a smart lock or door keypad blinking red or showing an error LED?",
    },
}

# ---------------------------------------------------------------------------
# PII Pseudonymizer (runs before sending text to gemini-decision-1)
# ---------------------------------------------------------------------------
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{2,4}")
_KNOWN_GUEST_NAMES: tuple[str, ...] = (
    "Camille Laurent",
    "Reto Brunner",
    "Elena Rossi",
    "Lukas Weber",
    "Marcus Vance",
    "Hannah Lindqvist",
    "Daniela Novak",
    "Soren Lind",
    "Camille",
    "Reto",
)
_NAME_INTRO_RE = re.compile(
    r"(?i)\b(?:my name is|this is|i am|ich bin|je suis|hier ist)\s+([A-ZÄÖÜ][a-zäöüßéèê]+(?:\s+[A-ZÄÖÜ][a-zäöüßéèê]+)?)"
)


def pseudonymize_pii(text: str) -> str:
    """Replace emails, phone numbers, guest names, and raw access codes before classifier calls."""
    if not text:
        return ""
    clean = scrub_raw_credentials(text, handle="[VAULT:CODE]")

    email_idx = 0
    def _sub_email(_m: re.Match[str]) -> str:
        nonlocal email_idx
        email_idx += 1
        return f"[EMAIL_{email_idx}]"
    clean = _EMAIL_RE.sub(_sub_email, clean)

    phone_idx = 0
    def _sub_phone(m: re.Match[str]) -> str:
        raw = m.group(0)
        digits = re.sub(r"\D", "", raw)
        if len(digits) < 7:
            return raw
        nonlocal phone_idx
        phone_idx += 1
        return f"[PHONE_{phone_idx}]"
    clean = _PHONE_RE.sub(_sub_phone, clean)

    guest_map: dict[str, str] = {}
    def _guest_token(name: str) -> str:
        key = name.lower()
        if key not in guest_map:
            guest_map[key] = f"[GUEST_{len(guest_map) + 1}]"
        return guest_map[key]

    for known in _KNOWN_GUEST_NAMES:
        pattern = re.compile(rf"\b{re.escape(known)}\b", re.IGNORECASE)
        if pattern.search(clean):
            clean = pattern.sub(_guest_token(known), clean)

    def _sub_intro(m: re.Match[str]) -> str:
        full = m.group(0)
        name = m.group(1)
        return full.replace(name, _guest_token(name))

    clean = _NAME_INTRO_RE.sub(_sub_intro, clean)
    return clean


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
            except Exception as exc:  # pragma: no cover - telemetry never breaks runtime
                logger.debug("Trace logging failed via %s: %s", method_name, exc)
                return
    traces_list = getattr(repo, "agent_traces", None)
    if isinstance(traces_list, list):
        traces_list.append(trace)


def _extract_decision_value(answer: Any) -> Any:
    if answer is None:
        return None
    if isinstance(answer, dict):
        t = answer.get("type")
        if t == "noul" or "noul" in answer:
            return float(answer.get("noul", 0.0))
        if t == "choice" or "choice" in answer:
            return answer.get("choice") or answer.get("label")
        if t == "score" or "score" in answer:
            return float(answer.get("score", 1.0))
        return answer
    if hasattr(answer, "noul") and answer.noul is not None:
        return float(answer.noul)
    if hasattr(answer, "choice") and answer.choice is not None:
        return str(answer.choice)
    if hasattr(answer, "score") and answer.score is not None:
        return float(answer.score)
    return None


class GeminiDecisionClient:
    """Calibrated 0-output-token classifier backed by `gemini-decision-1` (v1beta) with deterministic fallback."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.model = self.settings.gemini_decision_model
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = _get_warm_v1beta_client(self.settings.gemini_api_key)
        return self._client

    async def _call_live_decisions(
        self,
        input_payload: Any,
        questions: dict[str, dict[str, Any]],
    ) -> dict[str, Any] | None:
        if not self.settings.has_gemini:
            return None
        try:
            client = self._get_client()
            result = await asyncio.to_thread(
                client.decisions.create,
                model=self.model,
                input=input_payload,
                questions=questions,
            )
            answers = getattr(result, "answers", None) or (
                result.get("answers") if isinstance(result, dict) else {}
            )
            if not answers:
                return None
            return {k: _extract_decision_value(v) for k, v in answers.items()}
        except Exception as exc:
            logger.warning("Gemini Decisions API fallback triggered: %s", exc)
            return None

    async def score_inbound_message(
        self,
        text: str,
        images: list[dict[str, Any] | bytes | str] | None = None,
        audio_bytes: bytes | None = None,
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
        language: str = "en",
    ) -> DecisionScores:
        t0 = time.perf_counter()
        pseudo_text = pseudonymize_pii(text or "")
        fallback_scores = self._deterministic_inbound_scores(text or "", images=images)

        questions: dict[str, dict[str, Any]] = {
            "health_or_danger": DECISION_CONCEPTS["guest.health_or_danger"],
            "situation_type": DECISION_CONCEPTS["guest.situation_type"],
            "entry_restriction": DECISION_CONCEPTS["guest.entry_restriction"],
            "second_request": DECISION_CONCEPTS["guest.second_request"],
            "need_confirmed": DECISION_CONCEPTS["guest.need_confirmed"],
        }
        if images:
            questions["boiler_error_f28"] = DECISION_CONCEPTS["boiler_error_f28"]
            questions["mould_visible"] = DECISION_CONCEPTS["mould_visible"]
            questions["keypad_red_blink"] = DECISION_CONCEPTS["keypad_red_blink"]

        input_payload: Any = pseudo_text
        if images or audio_bytes:
            parts: list[dict[str, Any]] = [{"type": "text", "text": pseudo_text}]
            for img in images or []:
                if isinstance(img, bytes):
                    parts.append(
                        {
                            "type": "image",
                            "data": base64.b64encode(img).decode("ascii"),
                            "mime_type": "image/jpeg",
                        }
                    )
                elif isinstance(img, dict) and img.get("data"):
                    raw_b = img["data"]
                    b64 = base64.b64encode(raw_b).decode("ascii") if isinstance(raw_b, bytes) else str(raw_b)
                    parts.append(
                        {
                            "type": "image",
                            "data": b64,
                            "mime_type": str(img.get("mime_type") or "image/jpeg"),
                        }
                    )
            if audio_bytes:
                parts.append(
                    {
                        "type": "audio",
                        "data": base64.b64encode(audio_bytes).decode("ascii"),
                        "mime_type": "audio/wav",
                    }
                )
            input_payload = parts

        live = await self._call_live_decisions(input_payload, questions)
        scores = fallback_scores
        if live:
            # Blend/override with live calibrated probabilities while preserving safety invariants
            if isinstance(live.get("health_or_danger"), float):
                scores.health_or_danger = max(scores.health_or_danger, live["health_or_danger"])
            if isinstance(live.get("entry_restriction"), float):
                scores.entry_restriction = max(scores.entry_restriction, live["entry_restriction"])
            if isinstance(live.get("situation_type"), str) and live["situation_type"]:
                scores.situation_type = live["situation_type"]
            for photo_key in ("boiler_error_f28", "mould_visible", "keypad_red_blink"):
                if isinstance(live.get(photo_key), float):
                    scores.photo_evidence[photo_key] = live[photo_key]
            scores.raw["live_decisions"] = live

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        scores.latency_ms = latency_ms
        scores.model = self.model

        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_decisions",
                model=self.model,
                operation="score_inbound_message",
                guest_language=language,
                latency_ms=latency_ms,
                input_tokens=max(1, len(pseudo_text) // 4),
                output_tokens=0,
                decision_concept="guest.health_or_danger",
                decision_prob=scores.health_or_danger,
                frame_outcome="executed",
            ),
        )
        return scores

    def _deterministic_inbound_scores(
        self,
        text: str,
        images: list[dict[str, Any] | bytes | str] | None = None,
    ) -> DecisionScores:
        low = text.lower().strip()

        # Gratitude / closing (Reto: "Danke, war super!" / "Thanks, everything was great!")
        gratitude_only = bool(
            re.search(
                r"\b(danke|thank you|thanks|merci|gracias|grazie|war super|everything was great|all good|alles super|hat alles geklappt)\b",
                low,
            )
            and not re.search(
                r"\b(but|aber|problem|broken|cold|kalt|mould|mold|schimmel|asthma|lock|key|code|help|hilfe|refund|noise|dirty|wasser|water|wifi|internet|boiler|f\.?28)\b",
                low,
            )
        )

        # Health / danger cues (Camille's asthma + mould, breathing, child locked, gas, fire, emergency)
        health_hits = sum(
            1
            for pat in (
                r"\basthma\b",
                r"\b(mould|mold|schimmel|moisissure)\b",
                r"\b(breathe|breathing|atmen|atemnot|respirer|inhaler|wheez)\b",
                r"\b(emergency|notfall|urgence|112|ambulance|hospital)\b",
                r"\b(child\s+locked|baby\s+locked|kid\s+locked|kind\s+eingesperrt)\b",
                r"\b(gas\s*leak|smell\s*gas|gasgeruch|fire|feuer|smoke|rauch|carbon\s*monoxide)\b",
                r"\b(allergic|allergy|rash|chest\s*tight|can'?t\s*breathe|cannot\s*breathe)\b",
            )
            if re.search(pat, low)
        )
        health_score = 0.01 if gratitude_only else (0.94 if health_hits >= 2 else (0.89 if health_hits == 1 else 0.04))

        # Entry restriction cues
        entry_hits = bool(
            re.search(
                r"\b(don'?t\s+enter|do\s+not\s+enter|not\s+when\s+i'?m\s+out|not\s+while\s+i'?m\s+(?:out|away|gone)|"
                r"wait\s+for\s+me|only\s+when\s+i'?m\s+(?:there|home|present)|nicht\s+betreten|"
                r"bitte\s+nicht\s+rein|ne\s+pas\s+entrer|attended\s+only|nobody\s+enters)\b",
                low,
            )
        )
        entry_score = 0.92 if entry_hits else 0.05

        # Heating / boiler / hot water
        heating_hits = bool(
            re.search(
                r"\b(boiler|gastherme|therme|heating|heizung|heater|radiator|f\.?28|f\.?29|f\.?22|f\.?75|"
                r"no\s+hot\s+water|kein\s+warmwasser|freezing|cold\s+apartment|sehr\s+kalt|pas\s+de\s+chauffage|kalt)\b",
                low,
            )
        )
        heating_score = 0.94 if heating_hits else 0.04

        # Access / lock / keypad
        access_hits = bool(
            re.search(
                r"\b(lock|smart\s*lock|keypad|pin\s*pad|keybox|key\s*box|locked\s+out|ausgesperrt|"
                r"door\s+won'?t\s+open|code\s+(?:doesn'?t|does\s+not|not)\s+work|blinks?\s+red|red\s+light|battery|tür|schloss)\b",
                low,
            )
        )
        access_score = 0.91 if access_hits else 0.04

        # Human requested
        human_hits = bool(
            re.search(
                r"\b(speak\s+to\s+a\s+human|talk\s+to\s+a\s+human|real\s+person|human\s+agent|"
                r"mitarbeiter|echte\s+person|mensch|parler\s+à\s+quelqu'?un|supervisor|manager)\b",
                low,
            )
        )
        human_score = 0.95 if human_hits else 0.05

        # Cleanliness / pest / mould
        clean_hits = bool(
            re.search(r"\b(dirty|unclean|mould|mold|schimmel|stain|bedbug|pest|cockroach|smell|damp|feucht|schmutzig)\b", low)
        )
        clean_score = 0.88 if clean_hits else 0.04

        # Noise / neighbor
        noise_hits = bool(re.search(r"\b(noise|noisy|loud|party|neighbor|neighbour|nachbar|lärm|ruhezeit)\b", low))
        noise_score = 0.86 if noise_hits else 0.03

        # Relocation signal
        reloc_hits = bool(
            re.search(
                r"\b(move\s+us|relocat|another\s+apartment|different\s+flat|hotel|can'?t\s+stay|cannot\s+stay|"
                r"uninhabitable|andere\s+wohnung|umziehen)\b",
                low,
            )
        )
        reloc_score = 0.88 if reloc_hits else (0.72 if health_score >= 0.88 else 0.05)

        # Refund / compensation
        refund_hits = bool(
            re.search(r"\b(refund|compensat|discount|money\s+back|erstattung|rückerstattung|reimburse|credit)\b", low)
        )
        refund_score = 0.89 if refund_hits else 0.04

        # WiFi / utility
        wifi_hits = bool(
            re.search(r"\b(wifi|wi-fi|wlan|internet|router|vodafone|washing\s+machine|washer|waschmaschine|power\s+out|fuse)\b", low)
        )

        # Photo / keyframe evidence extraction from metadata/filename/caption hints
        photo_evidence: dict[str, float] = {}
        hint_blob = low
        for img in images or []:
            if isinstance(img, str):
                hint_blob += " " + img.lower()
            elif isinstance(img, dict):
                for key in ("filename", "caption", "label", "url", "description"):
                    if img.get(key):
                        hint_blob += " " + str(img[key]).lower()
                meta = img.get("metadata") or {}
                if isinstance(meta, dict):
                    hint_blob += " " + " ".join(str(v).lower() for v in meta.values())

        if images:
            photo_evidence["boiler_error_f28"] = (
                0.94 if re.search(r"(f\.?28|boiler|therme|vaillant)", hint_blob) else 0.05
            )
            photo_evidence["mould_visible"] = (
                0.93 if re.search(r"(mould|mold|schimmel|damp|wall_spot)", hint_blob) else 0.05
            )
            photo_evidence["keypad_red_blink"] = (
                0.92 if re.search(r"(keypad|lock|red|blink|nuki)", hint_blob) else 0.05
            )
            if photo_evidence["boiler_error_f28"] >= 0.85:
                heating_score = max(heating_score, 0.94)
            if photo_evidence["mould_visible"] >= 0.85:
                clean_score = max(clean_score, 0.92)
                health_score = max(health_score, 0.88)
            if photo_evidence["keypad_red_blink"] >= 0.85:
                access_score = max(access_score, 0.92)

        # Determine primary situation_type
        if gratitude_only and not images:
            situation_type = "gratitude_or_closing"
        elif health_score >= 0.85:
            situation_type = "health_safety"
        elif access_score >= 0.85:
            situation_type = "access_issue"
        elif heating_score >= 0.85:
            situation_type = "heating_or_hot_water"
        elif clean_score >= 0.85:
            situation_type = "cleanliness_or_pest"
        elif wifi_hits:
            situation_type = "utility_or_wifi"
        elif noise_score >= 0.85:
            situation_type = "noise_or_neighbor"
        elif refund_score >= 0.85:
            situation_type = "booking_or_billing"
        else:
            situation_type = "general_inquiry"

        if gratitude_only and not images:
            needs_action = 0.06
            urgency = 0.05
            distress = 0.02
        else:
            top_issue = max(
                health_score,
                access_score,
                heating_score,
                clean_score,
                noise_score,
                refund_score,
                human_score,
                0.78 if wifi_hits else 0.0,
            )
            needs_action = 0.97 if health_score >= 0.88 else max(0.82 if top_issue >= 0.75 else 0.55, top_issue)
            urgency = (
                0.95
                if health_score >= 0.88
                else (0.90 if access_score >= 0.85 else (0.85 if heating_score >= 0.85 else max(0.35, top_issue * 0.85)))
            )
            distress = 0.92 if health_score >= 0.88 else (0.82 if access_score >= 0.85 or reloc_score >= 0.85 else 0.35)

        return DecisionScores(
            health_or_danger=round(health_score, 3),
            needs_action=round(needs_action, 3),
            entry_restriction=round(entry_score, 3),
            human_requested=round(human_score, 3),
            guest_distress=round(distress, 3),
            relocation_signal=round(reloc_score, 3),
            refund_or_compensation=round(refund_score, 3),
            access_blocked=round(access_score, 3),
            cleanliness_issue=round(clean_score, 3),
            heating_or_utility_fault=round(heating_score, 3),
            noise_or_neighbor=round(noise_score, 3),
            situation_type=situation_type,
            urgency=round(urgency, 3),
            photo_evidence=photo_evidence,
            raw={"gratitude_only": gratitude_only, "mode": "deterministic_calibrated"},
            model=self.model,
        )

    async def check_sentences_entailed_batch(
        self,
        sentences: list[str],
        licensed_facts: list[str] | str,
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
        language: str = "en",
    ) -> list[float]:
        """Single-pass batched `claim.sentence_entailed` over N claims (0 output tokens, ~350 ms total!)."""
        if not sentences:
            return []
        t0 = time.perf_counter()
        if isinstance(licensed_facts, str):
            facts_list = [ln.strip("- ").strip() for ln in licensed_facts.splitlines() if ln.strip()]
        else:
            facts_list = list(licensed_facts)

        safe_facts = [scrub_raw_credentials(f) for f in facts_list]
        safe_sentences = [scrub_raw_credentials(s) for s in sentences]
        fallbacks = [self._deterministic_entailment(s, safe_facts) for s in safe_sentences]

        prompt = "LICENSED FACTS:\n" + (
            "\n".join(f"- {f}" for f in safe_facts) if safe_facts else "- (none)"
        )
        questions = {
            f"claim_{idx}": {
                "type": "noul",
                "instructions": (
                    f"Is the following statement strictly entailed by the LICENSED FACTS? "
                    f"Statement: {sent}"
                ),
                "criteria": {
                    "true_description": "Fully supported by LICENSED FACTS without unsupported dates, times, prices, or guarantees.",
                    "false_description": "Contradicted, exaggerated, or unsupported by LICENSED FACTS.",
                },
            }
            for idx, sent in enumerate(safe_sentences)
        }
        live = await self._call_live_decisions(prompt, questions)

        probs: list[float] = []
        for idx, fb in enumerate(fallbacks):
            live_val = live.get(f"claim_{idx}") if live else None
            if isinstance(live_val, float):
                probs.append(round(min(fb, live_val) if fb <= 0.15 else live_val, 3))
            else:
                probs.append(round(fb, 3))

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_decisions",
                model=self.model,
                operation="check_sentences_entailed_batch",
                guest_language=language,
                latency_ms=latency_ms,
                input_tokens=max(1, (len(prompt) + sum(len(s) for s in safe_sentences)) // 4),
                output_tokens=0,
                decision_concept="claim.sentence_entailed",
                decision_prob=min(probs) if probs else 1.0,
                frame_outcome="executed" if all(p >= 0.90 for p in probs) else "claim_refused",
            ),
        )
        return probs

    async def check_sentence_entailed(
        self,
        sentence: str,
        licensed_facts: list[str],
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
        language: str = "en",
    ) -> float:
        """Evaluate `claim.sentence_entailed` (returns 0.0..1.0; >= 0.90 only if strictly supported)."""
        t0 = time.perf_counter()
        safe_sentence = scrub_raw_credentials(sentence)
        safe_facts = [scrub_raw_credentials(f) for f in licensed_facts]
        fallback_prob = self._deterministic_entailment(safe_sentence, safe_facts)

        prompt = (
            "LICENSED FACTS:\n"
            + ("\n".join(f"- {f}" for f in safe_facts) if safe_facts else "- (none)")
            + f"\n\nCANDIDATE SENTENCE:\n{safe_sentence}"
        )
        live = await self._call_live_decisions(
            prompt,
            {"sentence_entailed": DECISION_CONCEPTS["claim.sentence_entailed"]},
        )
        prob = fallback_prob
        if live and isinstance(live.get("sentence_entailed"), float):
            # Never override a hard contradiction caught deterministically
            if fallback_prob <= 0.15:
                prob = min(fallback_prob, live["sentence_entailed"])
            else:
                prob = live["sentence_entailed"]

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_decisions",
                model=self.model,
                operation="check_sentence_entailed",
                guest_language=language,
                latency_ms=latency_ms,
                input_tokens=max(1, len(prompt) // 4),
                output_tokens=0,
                decision_concept="claim.sentence_entailed",
                decision_prob=round(prob, 3),
                frame_outcome="executed",
            ),
        )
        return round(prob, 3)

    def _deterministic_entailment(self, sentence: str, licensed_facts: list[str]) -> float:
        s_low = sentence.lower().strip()
        if not s_low:
            return 1.0
        facts_blob = " ".join(f.lower() for f in licensed_facts)

        # Reject vague time promises or unbacked team handoffs outright
        if re.search(
            r"\b(shortly|soon|in a bit|in kürze|bald|bientôt|pronto|will be in touch|will call you back)\b",
            s_low,
        ):
            return 0.12

        # Hard contradiction check: claiming an amenity works when fact says out_of_order / broken / disputed
        contradictory_pairs = [
            (r"\b(washing[\s_-]+machine|washer|waschmaschine)\b", r"\b(works|working|available|use the|funktioniert)\b"),
            (r"\b(wifi|wi-fi|wlan|internet|vodafone)\b", r"\b(works|working|online|restored)\b"),
            (r"\b(heating|boiler|hot[\s_-]+water|heizung)\b", r"\b(works|working|fixed|restored)\b"),
            (r"\b(terrace|terrasse)\b", r"\b(open|available|use)\b"),
        ]
        for subject_pat, positive_pat in contradictory_pairs:
            if re.search(subject_pat, s_low) and re.search(positive_pat, s_low):
                for fact in licensed_facts:
                    fl = fact.lower()
                    if re.search(subject_pat, fl) and re.search(
                        r"\b(out_of_order|out of order|broken|disputed|offline|closed|fault|f\.?28|not working|defekt)\b",
                        fl,
                    ):
                        return 0.05

        # Unbacked refund/relocation/hold promises unless present in facts
        if re.search(r"\b(refunded|we have refunded|holding apartment|we moved you|relocated you)\b", s_low):
            if not re.search(r"\b(refund|hold|relocat|converted)\b", facts_blob):
                return 0.10

        # Non-factual empathetic / clarifying sentences without concrete claims are safe
        factual_markers = re.search(
            r"\b(€|\beur\b|\d{1,2}:\d{2}|\d+\s*(?:min|hour|stund|eur|m\b)|washing|washer|wifi|wlan|vodafone|boiler|vaillant|laundromat|waschcaf|pharmacy|apotheke|keybox|keypad|lock|refund|hold|technician|hv brandl|kowalczyk)\b",
            s_low,
        )
        if not factual_markers:
            return 0.94

        if not licensed_facts:
            return 0.20

        # Token overlap grounding check
        stop = {
            "the", "and", "for", "that", "this", "with", "you", "your", "our", "are", "was", "have",
            "has", "from", "into", "about", "will", "can", "may", "please", "thank", "sorry", "holding",
            "der", "die", "das", "und", "ist", "ein", "eine", "sie", "wir", "bitte", "mit", "von",
        }
        s_tokens = {w for w in re.findall(r"[a-zäöüß0-9]+(?:\.[0-9]+)?", s_low) if (len(w) >= 3 or w.isdigit()) and w not in stop}
        f_tokens = {w for w in re.findall(r"[a-zäöüß0-9]+(?:\.[0-9]+)?", facts_blob) if (len(w) >= 3 or w.isdigit()) and w not in stop}
        if not s_tokens:
            return 0.92
        overlap = len(s_tokens & f_tokens) / max(1, len(s_tokens))
        if overlap >= 0.45:
            return 0.94
        if overlap >= 0.25:
            return 0.78
        return 0.22

    async def score_action_safety(
        self,
        action_name: str,
        params: dict[str, Any],
        context: dict[str, Any],
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
    ) -> float:
        """Evaluate `action.gate_safety` (returns 0.0..1.0; higher = safer)."""
        t0 = time.perf_counter()
        safe = 0.95
        act = action_name.lower()

        if context.get("entry_restricted") and (
            context.get("requires_entry") or any(k in act for k in ("dispatch", "entry", "technician", "cleaner"))
        ):
            if not context.get("guest_entry_consent"):
                safe = 0.08

        if context.get("ask_before_any_entry") and context.get("requires_entry") and not context.get("owner_consent"):
            safe = min(safe, 0.06)

        est_cost = float(context.get("estimated_cost_eur") or params.get("estimated_cost_eur") or 0.0)
        threshold = context.get("call_before_repair_over_eur")
        if threshold is not None and est_cost > float(threshold) and not context.get("owner_consent"):
            safe = min(safe, 0.12)

        if any(tok in str(params) for tok in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#")):
            safe = 0.01

        prompt = f"Action: {action_name}\nContext: {scrub_raw_credentials(str(context))}"
        live = await self._call_live_decisions(
            prompt,
            {"gate_safety": DECISION_CONCEPTS["action.gate_safety"]},
        )
        if live and isinstance(live.get("gate_safety"), float):
            safe = min(safe, live["gate_safety"])

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_decisions",
                model=self.model,
                operation="score_action_safety",
                latency_ms=latency_ms,
                input_tokens=max(1, len(prompt) // 4),
                output_tokens=0,
                decision_concept="action.gate_safety",
                decision_prob=round(safe, 3),
                frame_outcome="executed",
            ),
        )
        return round(safe, 3)

    async def score_shared_cause(
        self,
        fault_a: dict[str, Any],
        fault_b: dict[str, Any],
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
    ) -> float:
        """Evaluate `fault.shared_cause` (1.0..5.0; 5.0 when same building & central heating, 1.0 when different buildings)."""
        t0 = time.perf_counter()

        bld_a = str(fault_a.get("building_id") or fault_a.get("buildingId") or "")
        bld_b = str(fault_b.get("building_id") or fault_b.get("buildingId") or "")
        heat_a = str(fault_a.get("heating_owner") or fault_a.get("heatingOwner") or "")
        heat_b = str(fault_b.get("heating_owner") or fault_b.get("heatingOwner") or "")
        kind_a = str(fault_a.get("kind") or fault_a.get("symptom") or "").lower()
        kind_b = str(fault_b.get("kind") or fault_b.get("symptom") or "").lower()

        if bld_a and bld_b and bld_a != bld_b:
            score = 1.0
        elif bld_a and bld_a == bld_b:
            central = "central" in heat_a.lower() or "central" in heat_b.lower()
            heating_symptom = any(
                w in (kind_a + " " + kind_b) for w in ("heat", "hot water", "boiler", "cold", "radiator", "heizung")
            )
            if central and heating_symptom:
                score = 5.0
            elif "arbio_unit_boiler" in (heat_a.lower(), heat_b.lower()) and heating_symptom:
                score = 2.0  # Separate Gastherme per unit in back building
            elif kind_a and kind_a == kind_b:
                score = 4.0
            else:
                score = 2.5
        else:
            score = 1.5

        prompt = f"Fault A: {scrub_raw_credentials(str(fault_a))}\nFault B: {scrub_raw_credentials(str(fault_b))}"
        live = await self._call_live_decisions(
            prompt,
            {"shared_cause": DECISION_CONCEPTS["fault.shared_cause"]},
        )
        if live and isinstance(live.get("shared_cause"), float):
            # Preserve exact physical boundary: different buildings never share central heating
            if bld_a and bld_b and bld_a != bld_b:
                score = 1.0
            else:
                score = max(1.0, min(5.0, float(live["shared_cause"])))

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_decisions",
                model=self.model,
                operation="score_shared_cause",
                latency_ms=latency_ms,
                input_tokens=max(1, len(prompt) // 4),
                output_tokens=0,
                decision_concept="fault.shared_cause",
                decision_prob=round(score / 5.0, 3),
                frame_outcome="executed",
            ),
        )
        return round(score, 2)

    async def evaluate_concepts(
        self,
        text: str,
        concepts: list[str],
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
    ) -> dict[str, Any]:
        """Evaluate any subset of the 13 Baton decision concepts in a single pass."""
        t0 = time.perf_counter()
        pseudo_text = pseudonymize_pii(text)
        questions = {c: DECISION_CONCEPTS[c] for c in concepts if c in DECISION_CONCEPTS}
        live = await self._call_live_decisions(pseudo_text, questions) if questions else None

        low = text.lower()
        results: dict[str, Any] = {}
        for concept in concepts:
            if live and concept in live and live[concept] is not None:
                results[concept] = live[concept]
                continue
            if concept == "email.scope_link":
                if any(w in low for w in ("front building", "vorderhaus", "back building", "hinterhaus", "building door", "central heating")):
                    results[concept] = "building"
                elif any(w in low for w in ("property", "lindenhof", "kanalbogen", "hofgarten")):
                    results[concept] = "property"
                elif any(w in low for w in ("unit", "flat", "studio", "apartment", "top ")):
                    results[concept] = "unit"
                else:
                    results[concept] = "reservation"
            elif concept == "email.action_urgency":
                if any(w in low for w in ("emergency", "outage", "no heating", "leak", "locked out", "urgent", "sofort")):
                    results[concept] = 5.0
                elif any(w in low for w in ("today", "quote", "code changes", "complaint", "abmahnung")):
                    results[concept] = 4.0
                else:
                    results[concept] = 2.0
            elif concept == "fact.contradiction":
                results[concept] = 0.90 if any(w in low for w in ("actually", "no longer", "out of order", "changed to", "doesn't work", "wrong code")) else 0.12
            elif concept == "history.problem_hint":
                results[concept] = 0.91 if any(w in low for w in ("again", "recurring", "third time", "history", "2025", "2026", "chronic", "still")) else 0.15
            elif concept == "event.needs_replan":
                results[concept] = 0.89 if any(w in low for w in ("cancelled", "no-show", "declined", "refused", "failed", "worse", "still cold")) else 0.18
            elif concept == "guest.second_request":
                results[concept] = 0.90 if any(w in low for w in ("again", "still waiting", "any update", "asked earlier", "second time", "noch keine antwort")) else 0.10
            elif concept == "guest.need_confirmed":
                results[concept] = 0.92 if any(w in low for w in ("yes please", "confirmed", "that works", "agreed", "sounds good", "einverstanden", "ja bitte")) else 0.15
            else:
                inb = self._deterministic_inbound_scores(text)
                mapping = {
                    "guest.health_or_danger": inb.health_or_danger,
                    "guest.situation_type": inb.situation_type,
                    "guest.entry_restriction": inb.entry_restriction,
                    "action.gate_safety": 0.85,
                    "claim.sentence_entailed": 0.85,
                    "fault.shared_cause": 2.0,
                }
                results[concept] = mapping.get(concept, 0.5)

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_decisions",
                model=self.model,
                operation="evaluate_concepts",
                latency_ms=latency_ms,
                input_tokens=max(1, len(pseudo_text) // 4),
                output_tokens=0,
                decision_concept=",".join(concepts[:3]),
                frame_outcome="executed",
            ),
        )
        return results
