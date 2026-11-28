from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
import uuid
from typing import Any

from packages.actions.catalogue import list_actions
from packages.domain.models import (
    ActionProposal,
    CaseRecord,
    CaseTimelineItem,
    ChatMessage,
    ClaimCheckResult,
    Conversation,
    CopilotCard,
    DecisionScores,
    FrameDecision,
    OcelEvent,
    Reservation,
    utc_now_iso,
)
from packages.models.gemini_interactions import GeminiInteractionsClient
from packages.storage.event_bus import SSEEventBus, get_event_bus
from services.inheritance.resolver import InheritanceResolver, scrub_raw_credentials
from services.runtime.case_file import CaseFileBuilder, ImmutableCaseFile
from services.runtime.queue_lock import CaseQueueLock, get_case_queue_lock

logger = logging.getLogger(__name__)


def _scrub_text(text: str) -> str:
    if not text:
        return text
    try:
        from services.interceptor.vault_guard import scrub_secrets_for_prompt

        cleaned = scrub_secrets_for_prompt(text)
    except Exception:
        cleaned = text
    return scrub_raw_credentials(cleaned)


def _scrub_obj(obj: Any) -> Any:
    try:
        from services.interceptor.vault_guard import scrub_object_for_log

        return scrub_object_for_log(obj)
    except Exception:
        if isinstance(obj, str):
            return scrub_raw_credentials(obj)
        if isinstance(obj, dict):
            return {k: _scrub_obj(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_scrub_obj(v) for v in obj]
        return obj

# Patterns indicating live external web grounding via Tavily is warranted
_WEB_GROUND_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b(laundromat|laundry|waschsalon|waschcaf|washing\s+machine|washer|waschmaschine)\b", re.I),
        "Sunday open laundromat Waschsalon near {city} {area}",
    ),
    (
        re.compile(r"\b(vodafone|isp|internet\s+outage|outage|störung|cowork|wi-?fi\s+caf[eé]|work\s+caf[eé])\b", re.I),
        "Neukölln 12047 ISP internet outage and open WiFi cafe near {city} {area}",
    ),
    (
        re.compile(r"\b(pharmacy|apotheke|notdienst|medicine|inhaler|drugstore)\b", re.I),
        "Sunday emergency pharmacy Notdienst Apotheke open near {city} {area}",
    ),
    (
        re.compile(r"\b(vaillant|f\.?28|f\.?29|boiler\s+manual|gastherme\s+reset)\b", re.I),
        "Vaillant ecoTEC F.28 ignition fault official reset procedure",
    ),
    (
        re.compile(r"\b(backup\s+hotel|nearby\s+hotel|hotel\s+tonight|relocat|another\s+place\s+to\s+stay)\b", re.I),
        "available hotel near {city} {area} tonight",
    ),
    (
        re.compile(r"\b(parking|parkhaus|parkgarage|garage|parken|kurzparkzone)\b", re.I),
        "public parking garage Parkgarage near {city} {area}",
    ),
)

_LOCK_TRIGGER_RE = re.compile(
    r"\b(lock|smart\s*lock|keypad|pin\s*pad|keybox|locked\s+out|ausgesperrt|blink|red\s+light|door\s+code|tür)\b",
    re.I,
)


async def _maybe_await(val: Any) -> Any:
    if inspect.isawaitable(val):
        return await val
    return val


async def _repo_call(repo: Any, method_names: tuple[str, ...], *args: Any, **kwargs: Any) -> Any:
    for name in method_names:
        fn = getattr(repo, name, None)
        if callable(fn):
            return await _maybe_await(fn(*args, **kwargs))
    return None


async def _repo_list(repo: Any, method_names: tuple[str, ...], attr_name: str) -> list[Any]:
    for name in method_names:
        fn = getattr(repo, name, None)
        if callable(fn):
            res = await _maybe_await(fn())
            if isinstance(res, dict):
                return list(res.values())
            if isinstance(res, (list, tuple)):
                return list(res)
    raw = getattr(repo, attr_name, None)
    if isinstance(raw, dict):
        return list(raw.values())
    if isinstance(raw, (list, tuple)):
        return list(raw)
    return []


def _agent_tool_declarations() -> list[dict[str, Any]]:
    """Build Gemini Interactions tool declarations from the closed Baton Action Catalogue."""
    declarations: list[dict[str, Any]] = []
    for spec in list_actions():
        if spec.owner_facing:
            continue  # Guest agent never receives owner-only tools (Hard Rule 8)
        declarations.append(
            {
                "type": "function",
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.json_schema,
            }
        )
    return declarations


def _safe_holding_template(language: str, unit_name: str, behind_person: str) -> str:
    lang = (language or "en").lower()
    if lang.startswith("de"):
        return (
            f"Vielen Dank für Ihre Nachricht zu {unit_name}. Unser Team ({behind_person}) prüft die "
            "genauen Details jetzt direkt für Sie und meldet sich mit einer verifizierten Rückmeldung "
            "spätestens innerhalb von 30 Minuten."
        )
    if lang.startswith("fr"):
        return (
            f"Merci pour votre message concernant {unit_name}. Notre équipe ({behind_person}) vérifie "
            "les détails exacts dès maintenant et vous répondra avec des informations confirmées "
            "dans un délai maximum de 30 minutes."
        )
    if lang.startswith("it"):
        return (
            f"Grazie per il messaggio relativo a {unit_name}. Il nostro team ({behind_person}) sta "
            "verificando i dettagli esatti in questo momento e ti aggiornerà con informazioni "
            "confermate entro massimo 30 minuti."
        )
    return (
        f"Thank you for reaching out about {unit_name}. Our operations team ({behind_person}) is "
        "verifying the exact details right now and will follow up with a confirmed update within "
        "30 minutes."
    )


_TOOL_LABELS: dict[str, tuple[str, str]] = {
    "web_ground_local_fact": ("Searching verified local info", "Searched local info"),
    "check_lock_health": ("Checking smart lock health", "Checked smart lock"),
    "send_vault_credential": ("Preparing secure access instructions", "Prepared access instructions"),
    "trigger_remote_unlock": ("Checking remote door unlock", "Checked remote unlock"),
    "create_field_job": ("Coordinating local technician visit", "Logged technician request"),
    "check_cleaning_schedule": ("Checking cleaning schedule", "Checked cleaning schedule"),
    "request_guest_consent": ("Preparing entry consent card", "Prepared consent card"),
    "report_visual_finding": ("Logging apartment finding", "Logged apartment finding"),
    "escalate_to_human": ("Notifying Arbio operations team", "Notified operations team"),
}


def _tool_label(action_name: str, done: bool = False) -> str:
    pair = _TOOL_LABELS.get(action_name)
    if pair:
        return pair[1] if done else pair[0]
    pretty = action_name.replace("_", " ").strip()
    return f"Ran {pretty}" if done else f"Running {pretty}"


async def _emit_activity(
    bus: SSEEventBus,
    *,
    reservation_id: str,
    conversation_id: str,
    step_id: str,
    phase: str,
    label: str,
    status: str,
    detail: str | None = None,
    duration_ms: int | None = None,
) -> None:
    payload: dict[str, Any] = {
        "reservationId": reservation_id,
        "conversationId": conversation_id,
        "stepId": step_id,
        "phase": phase,
        "label": _scrub_text(label),
        "status": status,
    }
    if detail:
        payload["detail"] = _scrub_text(detail)
    if duration_ms is not None:
        payload["durationMs"] = max(1, int(duration_ms))
    await bus.publish("agent.activity", payload)


async def _stream_verified_reply(
    bus: SSEEventBus,
    *,
    reservation_id: str,
    conversation_id: str,
    message_id: str,
    text: str,
) -> None:
    """Stream an already Claim-Checked & HR3-scrubbed reply smoothly over SSE."""
    if not text:
        return
    # Split into natural 2-3 word chunks so streaming feels smooth without delaying HTTP > 450ms
    tokens = re.findall(r"\S+\s*", text)
    if not tokens:
        return
    chunk_words = max(2, len(tokens) // 18)
    accumulated = ""
    for i in range(0, len(tokens), chunk_words):
        delta = "".join(tokens[i : i + chunk_words])
        accumulated += delta
        is_last = i + chunk_words >= len(tokens)
        await bus.publish(
            "agent.stream",
            {
                "reservationId": reservation_id,
                "conversationId": conversation_id,
                "messageId": message_id,
                "delta": delta,
                "text": accumulated,
                "done": is_last,
            },
        )
        if not is_last:
            await asyncio.sleep(0.02)


def _detect_proactive_web_query(body: str, city: str, address: str) -> str | None:
    if not body:
        return None
    area = address.split(",")[0].strip() if address else ""
    for pattern, template in _WEB_GROUND_PATTERNS:
        if pattern.search(body):
            return template.format(city=city or "Berlin", area=area).strip()[:380]
    return None


class RuntimeAgentLoop:
    """Serial per-case Baton runtime agent loop.

    Enforces:
      - Serial per-reservation execution via ``CaseQueueLock``
      - Immutable, HR3-scrubbed, HR8-isolated Case File via ``CaseFileBuilder``
      - Every tool proposal routed strictly through ``FrameGate.execute(...)``
      - Stateful ``GeminiInteractionsClient`` chaining via ``conversation.latest_interaction_id``
      - Every guest-bound candidate reply verified through ``OutboundInterceptor``
      - 1 grounded rewrite retry on Claim Check block + safe holding fallback & Copilot warning card
      - Anti-spinning escalation to ``behind_person`` after 2 consecutive identical refusals
    """

    def __init__(
        self,
        *,
        repo: Any | None = None,
        event_bus: SSEEventBus | None = None,
        inheritance: InheritanceResolver | None = None,
        frame_gate: Any | None = None,
        interceptor: Any | None = None,
        interactions: GeminiInteractionsClient | None = None,
        queue_lock: CaseQueueLock | None = None,
        case_file_builder: CaseFileBuilder | None = None,
    ) -> None:
        self._repo = repo
        self._event_bus = event_bus
        self._inheritance = inheritance or InheritanceResolver()
        self._frame_gate = frame_gate
        self._interceptor = interceptor
        self._interactions = interactions or GeminiInteractionsClient()
        self._queue_lock = queue_lock or get_case_queue_lock()
        self._case_file_builder = case_file_builder or CaseFileBuilder()
        # key -> (refusal_signature, consecutive_count)
        self._refusal_streaks: dict[str, tuple[str, int]] = {}

    def _get_repo(self) -> Any:
        if self._repo is None:
            from packages.storage.repository import get_repository

            self._repo = get_repository()
        return self._repo

    def _get_event_bus(self) -> SSEEventBus:
        if self._event_bus is None:
            self._event_bus = get_event_bus()
        return self._event_bus

    def _get_frame_gate(self) -> Any:
        if self._frame_gate is None:
            from services.frame.gate import FrameGate

            try:
                self._frame_gate = FrameGate(repo=self._get_repo())
            except TypeError:
                self._frame_gate = FrameGate()
        return self._frame_gate

    def _get_interceptor(self) -> Any:
        if self._interceptor is None:
            from services.interceptor.outbound import OutboundInterceptor

            try:
                self._interceptor = OutboundInterceptor(repo=self._get_repo())
            except TypeError:
                self._interceptor = OutboundInterceptor()
        return self._interceptor

    async def _execute_through_frame(
        self,
        proposal: ActionProposal,
        decision_scores: DecisionScores | None = None,
    ) -> FrameDecision:
        gate = self._get_frame_gate()
        try:
            sig = inspect.signature(gate.execute)
            if "decision_scores" in sig.parameters:
                res = gate.execute(proposal, decision_scores=decision_scores)
            else:
                res = gate.execute(proposal)
            return await _maybe_await(res)
        except Exception as exc:
            logger.warning("FrameGate execution error for %s: %s", proposal.action_name, exc)
            return FrameDecision(
                allowed=False,
                outcome="rule_blocked",
                action_name=proposal.action_name,
                reason=f"Frame execution error: {exc}",
            )

    async def _run_interceptor(
        self,
        *,
        candidate_text: str,
        reservation: Reservation,
        case_file: ImmutableCaseFile,
        case: CaseRecord | None,
        extra_licensed_facts: list[str] | None = None,
    ) -> tuple[str, ClaimCheckResult]:
        interceptor = self._get_interceptor()
        licensed_strings = [
            f"{f['attribute']}: {f['value']} ({f['sourceKind']}:{f['sourceRef']})"
            for f in case_file.licensed_facts
        ]
        # Add unit amenities & check-in facts so entailment sees verified operational records
        for am in case_file.structured.get("unit", {}).get("amenities", []):
            licensed_strings.append(
                f"amenity {am.get('name')}: {am.get('status')} {am.get('notes') or ''}".strip()
            )
        for lk in case_file.structured.get("smartLocks", []):
            licensed_strings.append(
                f"smart lock {lk.get('name')}: status={lk.get('status')}, battery={lk.get('batteryLevel')}%"
            )
        if extra_licensed_facts:
            licensed_strings.extend(_scrub_text(str(x)) for x in extra_licensed_facts if x)

        sig = inspect.signature(interceptor.check_and_prepare)
        params = sig.parameters
        kwargs: dict[str, Any] = {}
        if "mode" in params:
            kwargs["mode"] = "agent"
        if "body" in params:
            kwargs["body"] = candidate_text
        elif "text" in params:
            kwargs["text"] = candidate_text
        elif "draft_text" in params:
            kwargs["draft_text"] = candidate_text
        if "reservation_id" in params:
            kwargs["reservation_id"] = reservation.resource_id
        if "reservation" in params:
            kwargs["reservation"] = reservation
        if "unit_id" in params:
            kwargs["unit_id"] = reservation.unit_resource_id
        if "case_id" in params:
            kwargs["case_id"] = case.id if case else None
        if "case" in params:
            kwargs["case"] = case
        if "licensed_facts" in params:
            kwargs["licensed_facts"] = licensed_strings
        if "disputed_facts" in params:
            kwargs["disputed_facts"] = case_file.disputed_facts
        if "language" in params:
            kwargs["language"] = reservation.guest.preferred_language
        if "audience" in params:
            kwargs["audience"] = "guest"
        if "repo" in params:
            kwargs["repo"] = self._get_repo()
        if "decision_client" in params:
            from packages.models.gemini_decisions import GeminiDecisionClient

            kwargs["decision_client"] = GeminiDecisionClient()

        raw_result = await _maybe_await(interceptor.check_and_prepare(**kwargs))
        return self._unpack_interceptor_result(candidate_text, raw_result)

    @staticmethod
    def _unpack_interceptor_result(
        fallback_text: str, raw_result: Any
    ) -> tuple[str, ClaimCheckResult]:
        if isinstance(raw_result, tuple) and len(raw_result) == 2:
            text_out, check = raw_result
            if isinstance(check, ClaimCheckResult):
                return str(text_out), check
        if isinstance(raw_result, dict):
            text_out = str(
                raw_result.get("final_text")
                or raw_result.get("finalText")
                or raw_result.get("text")
                or raw_result.get("body")
                or fallback_text
            )
            check = raw_result.get("claim_check") or raw_result.get("claimCheck")
            if isinstance(check, dict):
                check = ClaimCheckResult.model_validate(check)
            elif not isinstance(check, ClaimCheckResult):
                check = ClaimCheckResult(
                    passed=bool(raw_result.get("passed", True)),
                    blocked=bool(raw_result.get("blocked", False)),
                    warnings=list(raw_result.get("warnings") or []),
                    refused_reasons=list(raw_result.get("refused_reasons") or raw_result.get("refusedReasons") or []),
                )
            return text_out, check
        if isinstance(raw_result, ClaimCheckResult):
            return fallback_text, raw_result
        text_attr = getattr(raw_result, "final_text", None) or getattr(raw_result, "text", None)
        check_attr = getattr(raw_result, "claim_check", None)
        if isinstance(check_attr, ClaimCheckResult):
            return str(text_attr or fallback_text), check_attr
        return fallback_text, ClaimCheckResult(passed=True)

    async def _build_case_file_from_repo(
        self,
        *,
        reservation: Reservation,
        conversation: Conversation,
        case: CaseRecord | None,
    ) -> tuple[Any, ImmutableCaseFile]:
        import asyncio as _asyncio

        repo = self._get_repo()

        async def _get_subj_facts() -> list[Any]:
            if not hasattr(repo, "get_facts_for_subject"):
                return []
            try:
                return list(
                    await _maybe_await(
                        repo.get_facts_for_subject(reservation.unit_resource_id, include_disputed=True)
                    )
                    or []
                )
            except Exception:
                return []

        (
            resolved,
            smart_locks,
            field_jobs,
            owed_items,
            guest_consents,
            facts,
            subj_facts,
        ) = await _asyncio.gather(
            self._inheritance.resolve_from_repo(
                repo=repo,
                unit_id=reservation.unit_resource_id,
                audience="guest",
            ),
            _repo_list(repo, ("list_smart_locks", "get_smart_locks"), "smart_locks"),
            _repo_list(repo, ("list_jobs", "list_field_jobs", "get_jobs"), "jobs"),
            _repo_list(repo, ("list_owed_items", "get_owed_items"), "owed_items"),
            _repo_list(repo, ("list_guest_consents", "get_guest_consents"), "guest_consents"),
            _repo_list(repo, ("list_all_facts", "list_facts", "get_facts"), "facts"),
            _get_subj_facts(),
        )

        if subj_facts:
            seen_ids = {f.fact_id for f in facts}
            for sf in subj_facts:
                if sf.fact_id not in seen_ids:
                    facts.append(sf)
                    seen_ids.add(sf.fact_id)

        case_file = self._case_file_builder.build(
            resolved_context=resolved,
            reservation=reservation,
            audience="guest",
            case=case,
            conversation=conversation,
            smart_locks=smart_locks,
            field_jobs=field_jobs,
            owed_items=owed_items,
            guest_consents=guest_consents,
            facts=facts,
        )
        return resolved, case_file

    def _record_refusal_streak(self, lock_key: str, reasons: list[str]) -> int:
        signature = "|".join(sorted(r.strip().lower() for r in reasons if r.strip())) or "unspecified_refusal"
        prev_sig, prev_count = self._refusal_streaks.get(lock_key, ("", 0))
        if signature == prev_sig:
            count = prev_count + 1
        else:
            count = 1
        self._refusal_streaks[lock_key] = (signature, count)
        return count

    def _reset_refusal_streak(self, lock_key: str) -> None:
        self._refusal_streaks.pop(lock_key, None)

    async def _find_or_create_case(
        self,
        *,
        reservation: Reservation,
        city: str,
        incoming_msg: ChatMessage,
        decision_scores: DecisionScores,
        existing_case: CaseRecord | None,
    ) -> CaseRecord | None:
        if existing_case is not None:
            return existing_case

        repo = self._get_repo()
        all_cases = await _repo_list(repo, ("list_cases", "get_cases"), "cases")
        for c in all_cases:
            if reservation.resource_id in (c.reservation_resource_ids or []) and c.status not in (
                "resolved",
                "closed_unresolved",
            ):
                return c

        if decision_scores.urgency < 0.45 and decision_scores.needs_action < 0.5:
            return None

        priority = "high" if decision_scores.urgency >= 0.75 else "medium"
        behind = "Marek Nowak" if "wien" in city.lower() or "vienna" in city.lower() else "Lena Hartmann"
        new_case = CaseRecord(
            id=f"case-{uuid.uuid4().hex[:8]}",
            title=f"{reservation.listing_name or reservation.unit_resource_id}: {decision_scores.situation_type.replace('_', ' ').title()}",
            summary=_scrub_text(incoming_msg.body[:240]),
            scope="reservation",
            priority=priority,
            status="open",
            city=city or "Berlin",
            unit_resource_ids=[reservation.unit_resource_id],
            reservation_resource_ids=[reservation.resource_id],
            owner_team="Guest Communication",
            accountable_lead="Lena Hartmann" if behind != "Lena Hartmann" else "Marek Nowak",
            behind_person=behind,
            sla_label="High · Within 1h" if priority == "high" else "Standard · Within 2h",
            guest_facing_status="Being handled by Arbio AI Concierge",
            timeline=[
                CaseTimelineItem(
                    id=f"tl-{uuid.uuid4().hex[:8]}",
                    at=utc_now_iso(),
                    actor=reservation.guest.full_name,
                    kind="guest",
                    text=_scrub_text(incoming_msg.body[:200]),
                )
            ],
        )
        await _repo_call(repo, ("upsert_case", "save_case", "add_case"), new_case)
        return new_case

    async def run_guest_turn(
        self,
        reservation_id: str,
        conversation: Conversation,
        incoming_msg: ChatMessage,
        decision_scores: DecisionScores,
        case: CaseRecord | None = None,
    ) -> dict[str, Any]:
        """Execute a single serial AI guest turn guarded by FrameGate & OutboundInterceptor."""
        repo = self._get_repo()
        bus = self._get_event_bus()

        async with self._queue_lock.acquire(reservation_id):
            reservation = await _repo_call(repo, ("get_reservation",), reservation_id)
            if reservation is None:
                raise KeyError(f"Reservation not found: {reservation_id}")

            # 1. Resolve unit context + locate/open CaseRecord + build immutable Case File
            resolved, case_file = await self._build_case_file_from_repo(
                reservation=reservation,
                conversation=conversation,
                case=case,
            )
            found_case = await self._find_or_create_case(
                reservation=reservation,
                city=resolved.city_name,
                incoming_msg=incoming_msg,
                decision_scores=decision_scores,
                existing_case=case,
            )
            if found_case is not None and found_case is not case:
                case = found_case
                resolved, case_file = await self._build_case_file_from_repo(
                    reservation=reservation,
                    conversation=conversation,
                    case=case,
                )
            else:
                case = found_case

            tool_decisions: list[FrameDecision] = []
            tool_notes: list[str] = []

            # 2. Proactive gated tool execution (Web grounding & Lock health in parallel!)
            web_query = _detect_proactive_web_query(
                incoming_msg.body, resolved.city_name, resolved.address
            )
            proactive_coros: list[tuple[str, Any]] = []
            if web_query:
                proactive_coros.append(
                    (
                        "web_ground_local_fact",
                        self._execute_through_frame(
                            ActionProposal(
                                action_name="web_ground_local_fact",
                                params={"query": web_query, "city": resolved.city_name, "max_results": 3},
                                case_id=case.id if case else None,
                                reservation_id=reservation_id,
                                unit_id=reservation.unit_resource_id,
                                caller_role="agent",
                                audience="guest",
                            ),
                            decision_scores=decision_scores,
                        ),
                    )
                )
            if decision_scores.access_blocked >= 0.50 or _LOCK_TRIGGER_RE.search(incoming_msg.body or ""):
                proactive_coros.append(
                    (
                        "check_lock_health",
                        self._execute_through_frame(
                            ActionProposal(
                                action_name="check_lock_health",
                                params={"unit_id": reservation.unit_resource_id},
                                case_id=case.id if case else None,
                                reservation_id=reservation_id,
                                unit_id=reservation.unit_resource_id,
                                caller_role="agent",
                                audience="guest",
                            ),
                            decision_scores=decision_scores,
                        ),
                    )
                )
            proactive_names: set[str] = set()
            if proactive_coros:
                t_proactive = time.perf_counter()
                for pname, _ in proactive_coros:
                    await _emit_activity(
                        bus,
                        reservation_id=reservation_id,
                        conversation_id=conversation.id,
                        step_id=f"tool:{pname}",
                        phase="tool",
                        label=_tool_label(pname, done=False),
                        status="running",
                    )

                proactive_results = await asyncio.gather(*(c for _, c in proactive_coros))
                proactive_ms = max(1, int((time.perf_counter() - t_proactive) * 1000))
                for (pname, _), pdec in zip(proactive_coros, proactive_results):
                    proactive_names.add(pname)
                    tool_decisions.append(pdec)
                    if pdec.allowed and pdec.result:
                        tool_notes.append(f"[{pname}] {pdec.result}")
                    await _emit_activity(
                        bus,
                        reservation_id=reservation_id,
                        conversation_id=conversation.id,
                        step_id=f"tool:{pname}",
                        phase="tool",
                        label=_tool_label(pname, done=True),
                        status="done" if pdec.allowed else "error",
                        duration_ms=proactive_ms,
                    )

            # Rebuild Case File if proactive tools added fresh facts (e.g. tavily_web facts)
            if tool_notes:
                resolved, case_file = await self._build_case_file_from_repo(
                    reservation=reservation,
                    conversation=conversation,
                    case=case,
                )

            # 3. Call Gemini Interactions API with previous_interaction_id
            # Strip tools we ALREADY proactively executed AND `send_guest_message` (this loop
            # delivers the returned text after OutboundInterceptor verification, so exposing
            # `send_guest_message` as a tool causes a redundant ~5s tool-call roundtrip!).
            excluded_tools = proactive_names | {"send_guest_message"}
            tools = [t for t in _agent_tool_declarations() if t.get("name") not in excluded_tools]
            user_prompt = incoming_msg.body
            if tool_notes:
                user_prompt = (
                    f"{incoming_msg.body}\n\n"
                    f"[VERIFIED TOOL OBSERVATIONS — ALREADY FETCHED FOR YOU]\n"
                    + "\n".join(_scrub_text(n) for n in tool_notes)
                    + "\n\nReply directly to the guest in plain text using ONLY the verified Case File "
                    "and tool observations above. Do not guess opening hours, distances, prices, or ETAs "
                    "that are not explicitly stated."
                )

            t_draft = time.perf_counter()
            await _emit_activity(
                bus,
                reservation_id=reservation_id,
                conversation_id=conversation.id,
                step_id="draft_reply",
                phase="reasoning",
                label="Drafting grounded response",
                status="running",
            )
            llm_res = await self._interactions.generate_case_response(
                case_file_prompt=case_file.rendered_prompt,
                user_message=user_prompt,
                tools=tools,
                previous_interaction_id=conversation.latest_interaction_id,
                complex_reasoning=decision_scores.urgency >= 0.85,
                repo=repo,
                case_id=case.id if case else "",
                reservation_id=reservation_id,
                language=reservation.guest.preferred_language,
            )
            await _emit_activity(
                bus,
                reservation_id=reservation_id,
                conversation_id=conversation.id,
                step_id="draft_reply",
                phase="reasoning",
                label="Drafted response",
                status="done",
                duration_ms=max(1, int((time.perf_counter() - t_draft) * 1000)),
            )
            if llm_res.get("interaction_id"):
                conversation.latest_interaction_id = str(llm_res["interaction_id"])
                if case is not None:
                    case.latest_interaction_id = conversation.latest_interaction_id

            # 4. Execute any model-proposed tool calls strictly through FrameGate
            proposed_calls = llm_res.get("tool_calls") or []
            followup_observations: list[str] = []
            for call in proposed_calls:
                action_name = str(call.get("name") or "").strip()
                if not action_name:
                    continue
                args = dict(call.get("arguments") or {})
                args.setdefault("unit_id", reservation.unit_resource_id)
                args.setdefault("reservation_id", reservation_id)
                # Reuse verified proactive result instead of duplicating external API calls,
                # while still feeding the result back to the follow-up synthesis turn!
                existing_match = next(
                    (d for d in tool_decisions if d.action_name == action_name),
                    None,
                )
                if action_name in ("web_ground_local_fact", "check_lock_health") and existing_match is not None:
                    followup_observations.append(
                        f"[{action_name}] outcome={existing_match.outcome} allowed={existing_match.allowed} "
                        f"reason={existing_match.reason} result={_scrub_obj(existing_match.result)}"
                    )
                    continue
                t_tool = time.perf_counter()
                await _emit_activity(
                    bus,
                    reservation_id=reservation_id,
                    conversation_id=conversation.id,
                    step_id=f"tool:{action_name}",
                    phase="tool",
                    label=_tool_label(action_name, done=False),
                    status="running",
                )
                decision = await self._execute_through_frame(
                    ActionProposal(
                        action_name=action_name,
                        params=args,
                        case_id=case.id if case else None,
                        reservation_id=reservation_id,
                        unit_id=reservation.unit_resource_id,
                        caller_role="agent",
                        audience="guest",
                        requires_entry=bool(args.get("requires_entry", False)),
                    ),
                    decision_scores=decision_scores,
                )
                await _emit_activity(
                    bus,
                    reservation_id=reservation_id,
                    conversation_id=conversation.id,
                    step_id=f"tool:{action_name}",
                    phase="tool",
                    label=_tool_label(action_name, done=True),
                    status="done" if decision.allowed else "error",
                    duration_ms=max(1, int((time.perf_counter() - t_tool) * 1000)),
                )
                tool_decisions.append(decision)
                followup_observations.append(
                    f"[{action_name}] outcome={decision.outcome} allowed={decision.allowed} "
                    f"reason={decision.reason} result={_scrub_obj(decision.result)}"
                )

            candidate_text = str(llm_res.get("text") or "").strip()
            if followup_observations or not candidate_text:
                resolved, case_file = await self._build_case_file_from_repo(
                    reservation=reservation,
                    conversation=conversation,
                    case=case,
                )
                all_obs = followup_observations or tool_notes
                obs_block = "\n".join(_scrub_text(o) for o in all_obs) if all_obs else "(no external tools required)"
                followup_res = await self._interactions.generate_case_response(
                    case_file_prompt=case_file.rendered_prompt,
                    user_message=(
                        f"Guest message: {incoming_msg.body}\n\n"
                        f"Verified Frame tool results:\n{obs_block}\n\n"
                        "Write the final helpful, concise, grounded guest reply in the guest's language. "
                        "Cite verified sources/options accurately, never promise out-of-order amenities, "
                        "never output raw access codes, and never use vague ETAs like 'shortly' or 'soon'."
                    ),
                    tools=None,
                    previous_interaction_id=None,
                    repo=repo,
                    case_id=case.id if case else "",
                    reservation_id=reservation_id,
                    language=reservation.guest.preferred_language,
                )
                if followup_res.get("interaction_id"):
                    conversation.latest_interaction_id = str(followup_res["interaction_id"])
                    if case is not None:
                        case.latest_interaction_id = conversation.latest_interaction_id
                if str(followup_res.get("text") or "").strip():
                    candidate_text = str(followup_res["text"]).strip()

            if not candidate_text:
                candidate_text = _safe_holding_template(
                    reservation.guest.preferred_language,
                    resolved.unit_name,
                    case.behind_person if case else "Miriam Koch",
                )

            # 5. Route candidate reply through OutboundInterceptor (mode="agent")
            t_verify = time.perf_counter()
            await _emit_activity(
                bus,
                reservation_id=reservation_id,
                conversation_id=conversation.id,
                step_id="claim_check",
                phase="verify",
                label="Verifying facts & access guardrails",
                status="running",
            )
            final_text, claim_check = await self._run_interceptor(
                candidate_text=candidate_text,
                reservation=reservation,
                case_file=case_file,
                case=case,
                extra_licensed_facts=[*tool_notes, *followup_observations],
            )
            await _emit_activity(
                bus,
                reservation_id=reservation_id,
                conversation_id=conversation.id,
                step_id="claim_check",
                phase="verify",
                label="Verified facts & safety" if not claim_check.blocked else "Refining reply against verified facts",
                status="done",
                duration_ms=max(1, int((time.perf_counter() - t_verify) * 1000)),
            )

            copilot_card: CopilotCard | None = None
            escalated_by_antispin = False

            # 6. Grounded rewrite retry on Claim Check block + safe holding fallback + anti-spinning
            if claim_check.blocked:
                streak = self._record_refusal_streak(reservation_id, claim_check.refused_reasons)
                t_rewrite = time.perf_counter()
                await _emit_activity(
                    bus,
                    reservation_id=reservation_id,
                    conversation_id=conversation.id,
                    step_id="claim_rewrite",
                    phase="verify",
                    label="Rewriting strictly from verified stay records",
                    status="running",
                )
                rewrite_prompt = (
                    "Your previous draft was REFUSED by Baton Claim Check for these reasons:\n"
                    + "\n".join(f"- {r}" for r in claim_check.refused_reasons)
                    + "\nRewrite the reply strictly using ONLY licensed facts in the Case File. "
                    "Do NOT include raw access digits, do NOT assert disputed or out-of-order amenities as working, "
                    "and do NOT use vague timing phrases like 'shortly' or 'soon'."
                )
                retry_res = await self._interactions.generate_case_response(
                    case_file_prompt=case_file.rendered_prompt,
                    user_message=rewrite_prompt,
                    previous_interaction_id=conversation.latest_interaction_id,
                    repo=repo,
                    case_id=case.id if case else "",
                    reservation_id=reservation_id,
                    language=reservation.guest.preferred_language,
                )
                if retry_res.get("interaction_id"):
                    conversation.latest_interaction_id = str(retry_res["interaction_id"])
                    if case is not None:
                        case.latest_interaction_id = conversation.latest_interaction_id

                retry_text = str(retry_res.get("text") or "").strip()
                final_text, claim_check = await self._run_interceptor(
                    candidate_text=retry_text,
                    reservation=reservation,
                    case_file=case_file,
                    case=case,
                    extra_licensed_facts=[*tool_notes, *followup_observations],
                )
                await _emit_activity(
                    bus,
                    reservation_id=reservation_id,
                    conversation_id=conversation.id,
                    step_id="claim_rewrite",
                    phase="verify",
                    label="Verified rewritten response" if not claim_check.blocked else "Switched to verified holding update",
                    status="done",
                    duration_ms=max(1, int((time.perf_counter() - t_rewrite) * 1000)),
                )

                if claim_check.blocked:
                    streak = self._record_refusal_streak(reservation_id, claim_check.refused_reasons)
                    behind = case.behind_person if case else "Lena Hartmann"
                    final_text = _safe_holding_template(
                        language=reservation.guest.preferred_language,
                        unit_name=resolved.unit_name,
                        behind_person=behind,
                    )
                    # Anti-spinning: 2 identical refusals -> escalate speaker lock to behind_person
                    if streak >= 2:
                        escalated_by_antispin = True
                        conversation.speaker = behind
                        if case is not None:
                            case.status = "waiting_team"
                            case.priority = "high" if case.priority in ("low", "medium") else case.priority
                            case.timeline.append(
                                CaseTimelineItem(
                                    id=f"tl-{uuid.uuid4().hex[:8]}",
                                    at=utc_now_iso(),
                                    actor="Baton Runtime",
                                    kind="system",
                                    text=(
                                        f"Anti-spinning guard triggered ({streak} identical Claim Check refusals); "
                                        f"escalated speaker lock to {behind}."
                                    ),
                                )
                            )
                        await _repo_call(
                            repo,
                            ("log_ocel", "log_ocel_event", "add_ocel_event", "append_ocel_event"),
                            OcelEvent(
                                event_type="AgentEscalatedAntiSpin",
                                actor="agent",
                                modality=incoming_msg.modality,
                                case_id=case.id if case else "",
                                reservation_id=reservation_id,
                                unit_id=reservation.unit_resource_id,
                                object_types=["reservation", "conversation"],
                                object_ids=[reservation_id, conversation.id],
                                data=_scrub_obj(
                                    {
                                        "streak": streak,
                                        "behindPerson": behind,
                                        "refusedReasons": list(claim_check.refused_reasons),
                                    }
                                ),
                            ),
                        )

                    copilot_card = CopilotCard(
                        conversation_id=conversation.id,
                        case_id=case.id if case else None,
                        owed=[f"Verified human follow-up owed to {reservation.guest.full_name} within 30 minutes."],
                        do_next=[
                            f"Review blocked AI claims and send a verified reply ({behind} notified).",
                        ],
                        dont=[
                            "Do not assert unverified claims, disputed facts, or out-of-order amenities.",
                            "Never paste raw door or keybox codes directly into messages (Hard Rule 3).",
                        ],
                        draft_reply=final_text,
                        warnings=[
                            f"AI draft blocked by Claim Check after retry: {'; '.join(claim_check.refused_reasons)}"
                        ],
                        language=reservation.guest.preferred_language,
                    )
                    await bus.publish("copilot.updated", copilot_card.model_dump(by_alias=True))
                    await bus.publish(
                        "claim.warning",
                        {
                            "conversationId": conversation.id,
                            "caseId": case.id if case else None,
                            "refusedReasons": list(claim_check.refused_reasons),
                            "escalatedToHuman": escalated_by_antispin,
                        },
                    )
                else:
                    self._reset_refusal_streak(reservation_id)
            else:
                self._reset_refusal_streak(reservation_id)

            # 7. Persist outgoing ChatMessage, stream verified reply over SSE, log OCEL & Case updates
            outgoing_msg = ChatMessage(
                id=f"msg-{uuid.uuid4().hex[:10]}",
                conversation_id=conversation.id,
                reservation_resource_id=reservation_id,
                body=final_text,
                is_incoming=False,
                direction="outgoing",
                modality="text",
                author_kind="agent",
                sent_by="Arbio AI Concierge",
                language=reservation.guest.preferred_language,
                claim_check=claim_check,
                delivery_status="delivered",
                sent_at=utc_now_iso(),
                delivered_at=utc_now_iso(),
            )
            await _stream_verified_reply(
                bus,
                reservation_id=reservation_id,
                conversation_id=conversation.id,
                message_id=outgoing_msg.id,
                text=final_text,
            )

            await _repo_call(
                repo,
                ("add_message", "append_message", "save_message"),
                outgoing_msg,
            )
            if not any(m.id == outgoing_msg.id for m in conversation.messages):
                conversation.messages.append(outgoing_msg)
            conversation.has_unread_messages = False
            conversation.latest_activity_at = outgoing_msg.sent_at
            await _repo_call(repo, ("upsert_conversation", "save_conversation"), conversation)

            # Log HR3-scrubbed OCEL event
            await _repo_call(
                repo,
                ("log_ocel", "log_ocel_event", "add_ocel_event", "append_ocel_event"),
                OcelEvent(
                    event_type="AgentReplySent",
                    actor="agent",
                    modality=incoming_msg.modality,
                    case_id=case.id if case else "",
                    reservation_id=reservation_id,
                    unit_id=reservation.unit_resource_id,
                    object_types=["reservation", "conversation", "message"],
                    object_ids=[reservation_id, conversation.id, outgoing_msg.id],
                    data=_scrub_obj(
                        {
                            "messageId": outgoing_msg.id,
                            "claimPassed": claim_check.passed,
                            "claimBlocked": claim_check.blocked,
                            "warnings": list(claim_check.warnings),
                            "vaultHandlesSwapped": list(claim_check.vault_handles_swapped),
                            "toolOutcomes": [
                                {"action": d.action_name, "outcome": d.outcome, "allowed": d.allowed}
                                for d in tool_decisions
                            ],
                            "interactionId": conversation.latest_interaction_id,
                        }
                    ),
                ),
            )

            if case is not None:
                case.ai_draft_reply = _scrub_text(final_text)
                case.updated_at = utc_now_iso()
                case.file_version += 1
                case.timeline.append(
                    CaseTimelineItem(
                        id=f"tl-{uuid.uuid4().hex[:8]}",
                        at=outgoing_msg.sent_at,
                        actor="Arbio AI Concierge",
                        kind="system",
                        text=f"Sent verified guest reply ({'fallback holding' if claim_check.blocked else 'claim-checked'}).",
                    )
                )
                await _repo_call(repo, ("upsert_case", "save_case"), case)

            # 8. Fan-out SSE updates
            await bus.publish(
                "message.created",
                {
                    "conversationId": conversation.id,
                    "reservationId": reservation_id,
                    "message": outgoing_msg.model_dump(by_alias=True),
                },
            )
            await _emit_activity(
                bus,
                reservation_id=reservation_id,
                conversation_id=conversation.id,
                step_id="complete",
                phase="complete",
                label="Reply delivered",
                status="done",
            )
            await bus.publish(
                "conversation.updated",
                conversation.model_dump(by_alias=True),
            )
            if case is not None:
                await bus.publish("case.updated", case.model_dump(by_alias=True))

            return {
                "aiReply": outgoing_msg,
                "case": case,
                "claimCheck": claim_check,
                "toolDecisions": tool_decisions,
                "copilotCard": copilot_card,
                "escalatedToHuman": escalated_by_antispin,
                "interactionId": conversation.latest_interaction_id,
            }


__all__ = ["RuntimeAgentLoop"]
