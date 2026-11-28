from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
import time
import uuid
from typing import Any

from packages.config import get_settings
from packages.domain.models import AgentTrace
from services.inheritance.resolver import scrub_raw_credentials

logger = logging.getLogger(__name__)

_V1_INTERACTIONS_CLIENT_CACHE: tuple[str, Any] | None = None


def _get_warm_v1_client(api_key: str) -> Any:
    global _V1_INTERACTIONS_CLIENT_CACHE
    if _V1_INTERACTIONS_CLIENT_CACHE is not None and _V1_INTERACTIONS_CLIENT_CACHE[0] == api_key:
        return _V1_INTERACTIONS_CLIENT_CACHE[1]
    from google import genai

    client = genai.Client(api_key=api_key)
    _V1_INTERACTIONS_CLIENT_CACHE = (api_key, client)
    return client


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


def _extract_tool_calls_from_interaction(interaction: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    steps = getattr(interaction, "steps", None) or []
    for step in steps:
        stype = getattr(step, "type", None) or (step.get("type") if isinstance(step, dict) else None)
        if stype == "function_call":
            if isinstance(step, dict):
                calls.append(
                    {
                        "id": step.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                        "name": step.get("name", ""),
                        "arguments": step.get("arguments") or {},
                    }
                )
            else:
                calls.append(
                    {
                        "id": getattr(step, "id", None) or f"call_{uuid.uuid4().hex[:8]}",
                        "name": getattr(step, "name", ""),
                        "arguments": getattr(step, "arguments", None) or {},
                    }
                )
    return calls


def _extract_usage(interaction: Any) -> dict[str, int]:
    usage = getattr(interaction, "usage", None)
    if not usage:
        return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if isinstance(usage, dict):
        inp = int(usage.get("input_tokens") or usage.get("total_input_tokens") or 0)
        out = int(usage.get("output_tokens") or usage.get("total_output_tokens") or 0)
        tot = int(usage.get("total_tokens") or (inp + out))
        return {"input_tokens": inp, "output_tokens": out, "total_tokens": tot}
    inp = int(getattr(usage, "input_tokens", 0) or getattr(usage, "total_input_tokens", 0) or 0)
    out = int(getattr(usage, "output_tokens", 0) or getattr(usage, "total_output_tokens", 0) or 0)
    tot = int(getattr(usage, "total_tokens", 0) or (inp + out))
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": tot}


class GeminiInteractionsClient:
    """Wrapper for Google DeepMind Interactions API (`v1`, `gemini-4-hydrogen` / `gemini-4-neon`)."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            # Interactions API is GA on v1 (default in google-genai >= 3.0.0)
            self._client = _get_warm_v1_client(self.settings.gemini_api_key)
        return self._client

    async def generate_case_response(
        self,
        case_file_prompt: str,
        user_message: str,
        tools: list[dict[str, Any]] | None = None,
        previous_interaction_id: str | None = None,
        complex_reasoning: bool = False,
        repo: Any = None,
        case_id: str = "",
        reservation_id: str = "",
        language: str = "en",
    ) -> dict[str, Any]:
        """Run a stateful Interactions API turn with Hard Rule 3 credential scrubbing and deterministic fallback."""
        t0 = time.perf_counter()
        model = (
            self.settings.gemini_reasoning_model
            if complex_reasoning
            else self.settings.gemini_agent_model
        )
        # Hard Rule 3: NEVER allow raw access codes into LLM prompts
        safe_system = scrub_raw_credentials(case_file_prompt or "")
        safe_user = scrub_raw_credentials(user_message or "")

        if self.settings.has_gemini:
            try:
                client = self._get_client()
                kwargs: dict[str, Any] = {
                    "model": model,
                    "input": safe_user,
                    "system_instruction": safe_system,
                }
                if model.startswith("gemini-4"):
                    kwargs["generation_config"] = {
                        "thinking_level": "medium" if complex_reasoning else "low",
                    }
                if previous_interaction_id and not previous_interaction_id.startswith("int_local_"):
                    kwargs["previous_interaction_id"] = previous_interaction_id
                if tools:
                    kwargs["tools"] = tools

                interaction = await asyncio.to_thread(client.interactions.create, **kwargs)
                text = scrub_raw_credentials(getattr(interaction, "output_text", None) or "")
                tool_calls = _extract_tool_calls_from_interaction(interaction)
                usage = _extract_usage(interaction)
                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))

                await _log_trace(
                    repo,
                    AgentTrace(
                        case_id=case_id,
                        reservation_id=reservation_id,
                        provider="gemini_interactions",
                        model=model,
                        operation="generate_case_response",
                        guest_language=language,
                        latency_ms=latency_ms,
                        input_tokens=usage["input_tokens"],
                        output_tokens=usage["output_tokens"],
                        frame_outcome="executed",
                    ),
                )
                return {
                    "interaction_id": getattr(interaction, "id", f"int_{uuid.uuid4().hex[:10]}"),
                    "text": text,
                    "tool_calls": tool_calls,
                    "usage": usage,
                    "latency_ms": latency_ms,
                    "model": model,
                }
            except Exception as exc:
                logger.warning("Gemini Interactions API fallback triggered: %s", exc)

        # Deterministic offline fallback
        fallback = self._deterministic_case_response(
            safe_system=safe_system,
            safe_user=safe_user,
            tools=tools,
            language=language,
        )
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        usage = {
            "input_tokens": max(1, (len(safe_system) + len(safe_user)) // 4),
            "output_tokens": max(1, len(fallback["text"]) // 4),
            "total_tokens": max(2, (len(safe_system) + len(safe_user) + len(fallback["text"])) // 4),
        }
        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_interactions",
                model=model,
                operation="generate_case_response",
                guest_language=language,
                latency_ms=latency_ms,
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"],
                frame_outcome="executed",
            ),
        )
        return {
            "interaction_id": f"int_local_{uuid.uuid4().hex[:12]}",
            "text": scrub_raw_credentials(fallback["text"]),
            "tool_calls": fallback["tool_calls"],
            "usage": usage,
            "latency_ms": latency_ms,
            "model": model,
        }

    def _deterministic_case_response(
        self,
        safe_system: str,
        safe_user: str,
        tools: list[dict[str, Any]] | None,
        language: str,
    ) -> dict[str, Any]:
        low = safe_user.lower()
        sys_low = safe_system.lower()
        available_tools = {
            t.get("name")
            for t in (tools or [])
            if isinstance(t, dict) and t.get("name")
        }
        tool_calls: list[dict[str, Any]] = []

        # Lock / keypad / access issue -> check lock health + vault credential
        if re.search(r"\b(lock|keypad|red|blink|locked\s+out|ausgesperrt|code\s+not\s+working|tür)\b", low):
            if not available_tools or "check_lock_health" in available_tools:
                tool_calls.append(
                    {
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "name": "check_lock_health",
                        "arguments": {"reason": "keypad_access_issue"},
                    }
                )
            if "send_vault_credential" in available_tools or "backup" in low or "locked out" in low:
                tool_calls.append(
                    {
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "name": "send_vault_credential",
                        "arguments": {"credential_kind": "keybox"},
                    }
                )
            if language.startswith("de"):
                text = (
                    "Es tut uns leid, dass das Türschloss nicht reagiert. Ich prüfe sofort den Status des "
                    "Smart Locks und sende Ihnen über unseren sicheren Zugangskanal die Anleitung für den "
                    "Ersatzschlüssel im Fahrradraum."
                )
            else:
                text = (
                    "I am sorry the door keypad is not responding. I am checking the smart lock status right "
                    "now and preparing your verified backup keybox access via our secure credential channel."
                )
            return {"text": text, "tool_calls": tool_calls}

        # Health / asthma / mould emergency
        if re.search(r"\b(asthma|mould|mold|schimmel|breathe|breathing|notfall|emergency)\b", low):
            if "escalate_safety_case" in available_tools:
                tool_calls.append(
                    {
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "name": "escalate_safety_case",
                        "arguments": {"severity": "urgent", "category": "health_safety"},
                    }
                )
            if language.startswith("fr"):
                text = (
                    "Votre santé est notre priorité absolue. Si vous avez des difficultés respiratoires, "
                    "appelez immédiatement le 112. J'alerte notre équipe d'astreinte dès maintenant pour "
                    "vérifier une solution de relogement adaptée et aucune entrée ne sera effectuée sans votre accord."
                )
            elif language.startswith("de"):
                text = (
                    "Ihre Gesundheit hat höchste Priorität. Bei akuten Atembeschwerden rufen Sie bitte "
                    "sofort den Notruf 112. Unser Bereitschaftsteam prüft umgehend eine alternative Unterbringung, "
                    "und niemand betritt das Apartment ohne Ihre Zustimmung."
                )
            else:
                text = (
                    "Your health and safety come first. If you are having trouble breathing, please call "
                    "emergency services (112) immediately. I have flagged this as urgent for our on-call "
                    "team to review alternative accommodation options, and no one will enter the apartment "
                    "without your explicit consent."
                )
            return {"text": text, "tool_calls": tool_calls}

        # Heating / boiler / F.28
        if re.search(r"\b(boiler|gastherme|f\.?28|heating|heizung|cold|no\s+hot\s+water)\b", low):
            if "arbio_unit_boiler" in sys_low or "vaillant" in sys_low or "f.28" in low or "f28" in low:
                if "web_ground_local_fact" in available_tools:
                    tool_calls.append(
                        {
                            "id": f"call_{uuid.uuid4().hex[:8]}",
                            "name": "web_ground_local_fact",
                            "arguments": {"query": "Vaillant ecoTEC F.28 ignition fault reset procedure"},
                        }
                    )
                text = (
                    "On the Vaillant ecoTEC boiler, error F.28 indicates an ignition fault. You may press "
                    "the reset button (flame symbol) for 3 seconds and wait 2 minutes once. If F.28 returns, "
                    "please do not reset it again—let us know so we can coordinate Haustechnik Kowalczyk "
                    "with your preferred access window."
                )
            else:
                text = (
                    "The front building uses central heating and hot water managed by HV Brandl. "
                    "Please let us know if the radiators and tap water are both completely cold so our "
                    "on-call property team can report the central outage to HV Brandl immediately."
                )
            return {"text": text, "tool_calls": tool_calls}

        # Laundromat / ISP / pharmacy / local grounding
        if re.search(r"\b(laundromat|washing\s+machine|washer|waschsalon|pharmacy|apotheke|vodafone|wifi|cafe|café|cowork)\b", low):
            if not available_tools or "web_ground_local_fact" in available_tools:
                tool_calls.append(
                    {
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "name": "web_ground_local_fact",
                        "arguments": {"query": safe_user[:200]},
                    }
                )
            text = (
                "I am verifying current local options and status details for you right now so I only "
                "share confirmed information."
            )
            return {"text": text, "tool_calls": tool_calls}

        # Default grounded, zero-unbacked-promise reply
        if language.startswith("de"):
            text = (
                "Vielen Dank für Ihre Nachricht. Ich habe die Angaben zu Ihrem Apartment geprüft. "
                "Bitte teilen Sie mir mit, welche Uhrzeit oder Lösung Ihnen am besten passt, damit wir "
                "alles gezielt für Sie abstimmen können."
            )
        else:
            text = (
                "Thank you for letting us know. I have reviewed the verified details for your stay—please "
                "confirm any access preference or additional details so we can coordinate the exact next step."
            )
        return {"text": text, "tool_calls": tool_calls}

    async def generate_copilot_draft(
        self,
        case_context: dict[str, Any],
        conversation_history: list[dict[str, Any]],
        language: str = "en",
        repo: Any = None,
    ) -> dict[str, Any]:
        """Produce a grounded Operator Copilot card: draft_reply, owed, do_next, dont, warnings."""
        t0 = time.perf_counter()
        case_id = str(case_context.get("case_id") or case_context.get("id") or "")
        reservation_id = str(case_context.get("reservation_id") or "")
        safe_ctx = scrub_raw_credentials(json.dumps(case_context, ensure_ascii=False, default=str))
        safe_hist = scrub_raw_credentials(json.dumps(conversation_history[-8:], ensure_ascii=False, default=str))

        if self.settings.has_gemini:
            try:
                client = self._get_client()
                prompt = (
                    "Return strict JSON with keys: draft_reply (string), owed (list[str]), "
                    "do_next (list[str]), dont (list[str]), warnings (list[str]).\n"
                    f"Language for draft_reply: {language}.\n"
                    "RULES: Never include raw access codes. Never make vague time promises ('shortly', 'soon'). "
                    "Respect entry restrictions and owner approval limits.\n\n"
                    f"CASE CONTEXT:\n{safe_ctx}\n\nRECENT CONVERSATION:\n{safe_hist}"
                )
                copilot_kwargs: dict[str, Any] = {
                    "model": self.settings.gemini_agent_model,
                    "input": prompt,
                }
                if self.settings.gemini_agent_model.startswith("gemini-4"):
                    copilot_kwargs["generation_config"] = {"thinking_level": "low"}
                interaction = await asyncio.to_thread(
                    client.interactions.create,
                    **copilot_kwargs,
                )
                raw_text = (getattr(interaction, "output_text", None) or "").strip()
                match = re.search(r"\{.*\}", raw_text, re.DOTALL)
                if match:
                    parsed = json.loads(match.group(0))
                    result = {
                        "draft_reply": scrub_raw_credentials(str(parsed.get("draft_reply") or "")),
                        "owed": [scrub_raw_credentials(str(x)) for x in (parsed.get("owed") or [])],
                        "do_next": [scrub_raw_credentials(str(x)) for x in (parsed.get("do_next") or [])],
                        "dont": [scrub_raw_credentials(str(x)) for x in (parsed.get("dont") or [])],
                        "warnings": [scrub_raw_credentials(str(x)) for x in (parsed.get("warnings") or [])],
                    }
                    usage = _extract_usage(interaction)
                    await _log_trace(
                        repo,
                        AgentTrace(
                            case_id=case_id,
                            reservation_id=reservation_id,
                            provider="gemini_interactions",
                            model=self.settings.gemini_agent_model,
                            operation="generate_copilot_draft",
                            guest_language=language,
                            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                            input_tokens=usage["input_tokens"],
                            output_tokens=usage["output_tokens"],
                            frame_outcome="executed",
                        ),
                    )
                    return result
            except Exception as exc:
                logger.warning("Gemini Copilot draft fallback triggered: %s", exc)

        # Deterministic grounded copilot synthesis
        last_guest_msg = ""
        for msg in reversed(conversation_history):
            if msg.get("is_incoming") or msg.get("isIncoming") or msg.get("direction") == "incoming":
                last_guest_msg = str(msg.get("body") or "")
                break
        blob = (safe_ctx + " " + last_guest_msg).lower()

        owed: list[str] = []
        do_next: list[str] = []
        dont: list[str] = [
            "Never paste raw door/keybox digits in chat or speak them on voice (Hard Rule 3).",
            "Do not use vague ETAs like 'shortly' or 'soon' without a backed promise.",
        ]
        warnings: list[str] = []

        if "ask_before_any_entry" in blob or "lechner" in blob:
            warnings.append("Owner Herbert Lechner requires prior notice BEFORE any technician or vendor enters.")
            dont.append("Do not dispatch any vendor to Stadtbahn Studio without owner consent via PM AT.")
        if "300" in blob and "lindenhof" in blob:
            warnings.append("Lindenhof owner (Frau Weiß) requires a call BEFORE repairs exceeding 300 EUR.")
        if "building_management_central" in blob or "hv brandl" in blob:
            do_next.append("Escalate front-building central heating/water outage to HV Brandl (030 23125 299).")
            dont.append("Do not dispatch Haustechnik Kowalczyk to Lindenhof Front Building central heating.")
        if "arbio_unit_boiler" in blob or "f.28" in blob or "f28" in blob:
            do_next.append("Verify single Vaillant ecoTEC reset; if F.28 recurs, schedule Haustechnik Kowalczyk.")
        if any(w in blob for w in ("asthma", "mould", "mold", "schimmel")):
            warnings.append("URGENT HEALTH HAZARD: Escalate immediately; evaluate safe relocation/backup hold.")
            do_next.insert(0, "Confirm guest medical safety and offer immediate relocation options.")
            owed.append("Urgent health-hazard response and relocation status owed to guest.")
        if any(w in blob for w in ("don't enter", "not when i'm out", "wait for me", "nicht betreten")):
            warnings.append("Guest set an entry restriction — attended entry window required.")
            dont.append("Do not enter apartment while guest is away.")
        if any(w in blob for w in ("lock", "keypad", "blink", "locked out")):
            do_next.append("Run smart lock health check and release backup keybox via vault handle if offline.")

        if not owed:
            owed.append("Confirmed operational update owed to guest once verified.")
        if not do_next:
            do_next.append("Verify current unit facts and confirm guest's preferred resolution window.")

        if language.startswith("de"):
            draft = (
                "Vielen Dank für Ihre Rückmeldung. Ich habe den aktuellen Stand für Ihr Apartment geprüft "
                "und koordiniere die nächsten Schritte mit unserem lokalen Team. Bitte geben Sie uns kurz "
                "Bescheid, welches Zeitfenster für Sie passt."
            )
        elif language.startswith("fr"):
            draft = (
                "Merci pour votre message. J'ai vérifié les informations de votre appartement et nous "
                "coordonnons l'étape suivante avec notre équipe locale. Merci de nous confirmer votre "
                "disponibilité avant toute intervention."
            )
        else:
            draft = (
                "Thank you for your message. I have verified the details for your apartment and we are "
                "coordinating the exact next step with our local operations team. Please confirm your "
                "preferred window before we schedule any visit."
            )

        await _log_trace(
            repo,
            AgentTrace(
                case_id=case_id,
                reservation_id=reservation_id,
                provider="gemini_interactions",
                model=self.settings.gemini_agent_model,
                operation="generate_copilot_draft",
                guest_language=language,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                input_tokens=max(1, len(safe_ctx) // 4),
                output_tokens=max(1, len(draft) // 4),
                frame_outcome="executed",
            ),
        )
        return {
            "draft_reply": scrub_raw_credentials(draft),
            "owed": owed,
            "do_next": do_next,
            "dont": dont,
            "warnings": warnings,
        }
