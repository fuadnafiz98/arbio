from __future__ import annotations

import hashlib
import inspect
import ipaddress
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from packages.actions.catalogue import (
    FORBIDDEN_ACTIONS,
    get_action_spec,
    is_forbidden_action,
    is_known_action,
)
from packages.actions.schemas import validate_action_params
from packages.domain.models import (
    ActionProposal,
    AgentTrace,
    BatonFact,
    CalendarHold,
    CaseTimelineItem,
    FieldJob,
    FrameDecision,
    Hypothesis,
    OcelEvent,
    OwedItem,
    utc_now_iso,
)
from packages.planner.ripple import (
    check_unit_availability,
    find_replacement_units,
    simulate_schedule_ripple,
)
from services.frame.hard_rules import (
    check_hr1_safety,
    check_hr2_entry,
    check_hr3_secrets,
    check_hr4_spend_grant,
    check_hr5_owner_gate,
    check_hr6_move_cancel,
    check_hr8_owner_and_ai_eligibility,
    check_hr9_partner_scope,
    check_hr10_case_close,
)
from services.frame.step_up_auth import StepUpAuthPort, get_step_up_auth
from services.frame.voi import evaluate_voi
from services.interceptor.outbound import OutboundInterceptor
from services.interceptor.vault_guard import (
    collect_repo_secrets,
    scrub_object_for_log,
    scrub_secrets_for_prompt,
)

STEP_UP_PROTECTED_ACTIONS: frozenset[str] = frozenset(
    {
        "propose_move",
        "propose_compensation",
        "send_vault_credential",
        "dispatch_backup_keybox",
    }
)


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def validate_public_url(url: str) -> tuple[bool, str]:
    """Validate an external URL against SSRF (blocks localhost, private, link-local, metadata IPs)."""
    try:
        parsed = urlparse(url.strip())
    except Exception as exc:
        return False, f"Malformed URL: {exc}"

    if parsed.scheme not in ("http", "https"):
        return False, f"Blocked non-HTTP(S) scheme '{parsed.scheme}'."

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "URL missing hostname."

    blocked_hosts = {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
    }
    if host in blocked_hosts or host.endswith(".local") or host.endswith(".internal"):
        return False, f"SSRF blocked internal hostname '{host}'."

    try:
        ip = ipaddress.ip_address(host)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False, f"SSRF blocked non-public IP address '{host}'."
    except ValueError:
        # Domain name (not an IP literal)
        pass

    return True, ""


class FrameGate:
    """11-Step Baton Frame Execution Gate enforcing Closed Actions, VoI, HR1-HR10, Interceptor, and Scrubbed OCEL."""

    def __init__(
        self,
        repo: Any = None,
        *,
        outbound_interceptor: OutboundInterceptor | None = None,
        decision_client: Any = None,
        extractor: Any = None,
        tavily_client: Any = None,
        step_up_auth: StepUpAuthPort | None = None,
    ) -> None:
        self.repo = repo
        self.outbound_interceptor = outbound_interceptor or OutboundInterceptor()
        self.decision_client = decision_client
        self.extractor = extractor
        self.tavily_client = tavily_client
        self.step_up_auth = step_up_auth or get_step_up_auth()
        self._idempotency_cache: dict[str, FrameDecision] = {}

    async def execute(
        self,
        proposal: ActionProposal,
        *,
        decision_scores: Any = None,
        trace_id: str | None = None,
    ) -> FrameDecision:
        started_ms = int(time.monotonic() * 1000)
        trace_id = trace_id or f"tr-{uuid.uuid4().hex[:12]}"
        secrets = await collect_repo_secrets(self.repo)
        warnings: list[str] = []

        # ------------------------------------------------------------------
        # Step 1: Closed Action Catalogue & Forbidden Action Check
        # ------------------------------------------------------------------
        if is_forbidden_action(proposal.action_name):
            decision = FrameDecision(
                allowed=False,
                outcome="rule_blocked",
                action_name=proposal.action_name,
                step_failed=1,
                hard_rule="HR4" if proposal.action_name == "execute_refund" else "HR8" if proposal.action_name == "message_owner_directly" else "HR6",
                reason=(
                    f"Action '{proposal.action_name}' is explicitly FORBIDDEN in the Baton Closed Action Catalogue "
                    f"(forbidden={sorted(FORBIDDEN_ACTIONS)})."
                ),
            )
            await self._log_telemetry(proposal, decision, trace_id, started_ms, secrets)
            return decision

        if not is_known_action(proposal.action_name):
            decision = FrameDecision(
                allowed=False,
                outcome="rule_blocked",
                action_name=proposal.action_name,
                step_failed=1,
                reason=f"Unknown action '{proposal.action_name}' is not in the Closed Action Catalogue.",
            )
            await self._log_telemetry(proposal, decision, trace_id, started_ms, secrets)
            return decision

        # ------------------------------------------------------------------
        # Step 2: Typed Schema / Parameter Validation
        # ------------------------------------------------------------------
        params_ok, validated_params, param_err = validate_action_params(
            proposal.action_name,
            proposal.params,
            fallback_unit_id=proposal.unit_id,
            fallback_reservation_id=proposal.reservation_id,
            fallback_case_id=proposal.case_id,
        )
        if not params_ok:
            decision = FrameDecision(
                allowed=False,
                outcome="rule_blocked",
                action_name=proposal.action_name,
                step_failed=2,
                reason=param_err,
            )
            await self._log_telemetry(proposal, decision, trace_id, started_ms, secrets)
            return decision

        # Merge validated defaults back while keeping extra keys for rule inspection
        merged_params = {**proposal.params, **validated_params}
        working_proposal = proposal.model_copy(update={"params": merged_params})

        # ------------------------------------------------------------------
        # Step 3: Idempotency Check
        # ------------------------------------------------------------------
        if working_proposal.idempotency_key and working_proposal.idempotency_key in self._idempotency_cache:
            cached = self._idempotency_cache[working_proposal.idempotency_key]
            replayed = cached.model_copy(
                update={"warnings": [*cached.warnings, "idempotent_replay"]}
            )
            return replayed

        # ------------------------------------------------------------------
        # Step 4: Hard Rule 3 — Zero Raw Secrets in Action Params
        # ------------------------------------------------------------------
        hr3 = check_hr3_secrets(working_proposal, secrets)
        if not hr3.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr3.outcome,
                action_name=working_proposal.action_name,
                step_failed=4,
                hard_rule="HR3",
                reason=hr3.reason,
                result=hr3.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        # ------------------------------------------------------------------
        # Step 5: Safety, Audience, Partner Scope & Closure Rules (HR1, HR8, HR9, HR10)
        # ------------------------------------------------------------------
        unit_city = await self._resolve_unit_city(working_proposal)
        hr1 = check_hr1_safety(working_proposal, decision_scores=decision_scores, city=unit_city)
        if not hr1.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr1.outcome,
                action_name=working_proposal.action_name,
                step_failed=5,
                hard_rule="HR1",
                reason=hr1.reason,
                result=hr1.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision
        if hr1.details.get("lock_human"):
            warnings.append(f"HR1 active: human lock enforced (emergency={hr1.details.get('emergency_numbers')}).")

        hr8 = check_hr8_owner_and_ai_eligibility(working_proposal)
        if not hr8.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr8.outcome,
                action_name=working_proposal.action_name,
                step_failed=5,
                hard_rule="HR8",
                reason=hr8.reason,
                result=hr8.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        # ------------------------------------------------------------------
        # Step 5b: Value of Information (VoI) Redundancy Gate (before HR9 so redundant S04 inspection visits cite HV email)
        # ------------------------------------------------------------------
        voi = await evaluate_voi(working_proposal, self.repo)
        if voi.suppress:
            decision = FrameDecision(
                allowed=False,
                outcome="voi_suppressed",
                action_name=working_proposal.action_name,
                step_failed=3,
                reason=voi.reason,
                result={
                    "evidence_refs": voi.evidence_refs,
                    "recommended_action": voi.recommended_action,
                },
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        hr9 = await check_hr9_partner_scope(working_proposal, self.repo)
        if not hr9.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr9.outcome,
                action_name=working_proposal.action_name,
                step_failed=5,
                hard_rule="HR9",
                reason=hr9.reason,
                result=hr9.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        hr10 = await check_hr10_case_close(working_proposal, self.repo)
        if not hr10.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr10.outcome,
                action_name=working_proposal.action_name,
                step_failed=5,
                hard_rule="HR10",
                reason=hr10.reason,
                result=hr10.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        # ------------------------------------------------------------------
        # Step 7: Entry Consent, Owner Repair Cap, Relocation & Spend Grants (HR2, HR5, HR6, HR4)
        # ------------------------------------------------------------------
        hr2 = await check_hr2_entry(working_proposal, self.repo)
        if not hr2.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr2.outcome,
                action_name=working_proposal.action_name,
                step_failed=7,
                hard_rule="HR2",
                reason=hr2.reason,
                result=hr2.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        # Check HR5 before HR4 on repair jobs so T20 owner spend/unbounded cap fires cleanly
        hr5 = await check_hr5_owner_gate(working_proposal, self.repo)
        if not hr5.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr5.outcome,
                action_name=working_proposal.action_name,
                step_failed=7,
                hard_rule="HR5",
                reason=hr5.reason,
                result=hr5.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        hr6 = await check_hr6_move_cancel(working_proposal, self.repo)
        if not hr6.allowed:
            decision = FrameDecision(
                allowed=False,
                outcome=hr6.outcome,
                action_name=working_proposal.action_name,
                step_failed=7,
                hard_rule="HR6",
                reason=hr6.reason,
                result=hr6.details,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        # HR4: enforce Grants on compensation, refunds, or explicit spend jobs
        # (skip when HR5 explicitly authorized an under-threshold routine vendor repair without grant requirement)
        is_routine_repair_under_owner_cap = (
            working_proposal.action_name in ("create_job", "open_outside_request")
            and "estimate_max" in working_proposal.params
            and not working_proposal.params.get("require_grant", False)
            and float(working_proposal.params.get("refund_eur") or 0.0) == 0.0
            and float(working_proposal.params.get("compensation_eur") or 0.0) == 0.0
        )
        if not is_routine_repair_under_owner_cap:
            hr4 = await check_hr4_spend_grant(working_proposal, self.repo)
            if not hr4.allowed:
                decision = FrameDecision(
                    allowed=False,
                    outcome=hr4.outcome,
                    action_name=working_proposal.action_name,
                    step_failed=7,
                    hard_rule="HR4",
                    reason=hr4.reason,
                    result=hr4.details,
                )
                await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
                return decision

        # ------------------------------------------------------------------
        # Step 8: Pluggable Step-Up Auth & AI Action Safety Calibrated Check
        # ------------------------------------------------------------------
        if working_proposal.action_name in STEP_UP_PROTECTED_ACTIONS:
            step_up_token = working_proposal.params.get("step_up_code")
            challenge_id = working_proposal.params.get("step_up_challenge_id")
            if self.step_up_auth.provider_name != "none":
                if not step_up_token or not challenge_id:
                    challenge = await self.step_up_auth.request_challenge(
                        subject_id=working_proposal.reservation_id or working_proposal.case_id or "unknown",
                        action_name=working_proposal.action_name,
                    )
                    if challenge.required:
                        decision = FrameDecision(
                            allowed=False,
                            outcome="consent_required",
                            action_name=working_proposal.action_name,
                            step_failed=8,
                            reason="Step-up authentication challenge required before executing protected action.",
                            result={"step_up_challenge": challenge.model_dump(by_alias=False)},
                        )
                        await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
                        return decision
                else:
                    ver = await self.step_up_auth.verify_challenge(str(challenge_id), str(step_up_token))
                    if not ver.verified:
                        decision = FrameDecision(
                            allowed=False,
                            outcome="rule_blocked",
                            action_name=working_proposal.action_name,
                            step_failed=8,
                            reason=f"Step-up auth verification failed: {ver.reason}",
                        )
                        await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
                        return decision

        if self.decision_client is not None and hasattr(self.decision_client, "score_action_safety"):
            spec = get_action_spec(working_proposal.action_name)
            if spec and spec.side_effect:
                try:
                    scrubbed_params = scrub_object_for_log(working_proposal.params, secrets)
                    safety = await _maybe_await(
                        self.decision_client.score_action_safety(
                            working_proposal.action_name,
                            scrubbed_params,
                        )
                    )
                    unsafe_prob = 0.0
                    if isinstance(safety, dict):
                        unsafe_prob = float(safety.get("unsafe_prob", safety.get("risk", 0.0)) or 0.0)
                    elif safety is not None:
                        unsafe_prob = float(getattr(safety, "unsafe_prob", getattr(safety, "risk", 0.0)) or 0.0)
                    if unsafe_prob >= 0.85:
                        decision = FrameDecision(
                            allowed=False,
                            outcome="card_raised",
                            action_name=working_proposal.action_name,
                            step_failed=8,
                            reason=f"Gemini decision safety gate flagged high risk ({unsafe_prob:.2f} >= 0.85).",
                            result={"unsafe_prob": unsafe_prob},
                        )
                        await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
                        return decision
                except Exception:
                    pass

        # ------------------------------------------------------------------
        # Step 9: Outbound Interceptor (HR7) for Guest-Facing Messages
        # ------------------------------------------------------------------
        interceptor_egress_body: str | None = None
        interceptor_claim_check: dict[str, Any] | None = None

        if working_proposal.action_name in ("send_guest_message", "ask_guest_buttons"):
            draft_body = str(
                working_proposal.params.get("body")
                or working_proposal.params.get("prompt")
                or ""
            )
            mode = working_proposal.params.get("mode", "agent")
            if mode not in ("agent", "human", "voice"):
                mode = "agent"
            res_id = str(working_proposal.reservation_id or working_proposal.params.get("reservation_id") or "")
            unit_id = working_proposal.unit_id or working_proposal.params.get("unit_id")
            auth_handles = working_proposal.params.get("authorized_vault_handles") or {}
            extract_promises = bool(working_proposal.params.get("extract_promises", True))

            final_body, claim_check = await self.outbound_interceptor.check_and_prepare(
                body=draft_body,
                reservation_id=res_id,
                case_id=working_proposal.case_id,
                mode=mode,
                repo=self.repo,
                unit_id=unit_id,
                authorized_vault_handles=auth_handles,
                extract_promises=extract_promises,
                decision_client=self.decision_client,
                extractor=self.extractor,
            )
            interceptor_egress_body = final_body
            interceptor_claim_check = claim_check.model_dump(by_alias=False)
            warnings.extend(claim_check.warnings)

            if claim_check.blocked:
                hard_rule = "HR7"
                outcome: Any = "claim_refused"
                joined = " ".join(claim_check.refused_reasons)
                if "HR3:" in joined:
                    hard_rule = "HR3"
                    outcome = "rule_blocked"
                elif "HR8:" in joined:
                    hard_rule = "HR8"
                    outcome = "rule_blocked"
                decision = FrameDecision(
                    allowed=False,
                    outcome=outcome,
                    action_name=working_proposal.action_name,
                    step_failed=9,
                    hard_rule=hard_rule,
                    reason="; ".join(claim_check.refused_reasons),
                    result={"claim_check": interceptor_claim_check},
                    warnings=warnings,
                )
                await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
                return decision

        # ------------------------------------------------------------------
        # Step 10: Action Execution
        # ------------------------------------------------------------------
        try:
            exec_result = await self._execute_action(
                working_proposal,
                secrets=secrets,
                egress_body=interceptor_egress_body,
                claim_check=interceptor_claim_check,
            )
        except ValueError as ssrf_or_val_err:
            decision = FrameDecision(
                allowed=False,
                outcome="rule_blocked",
                action_name=working_proposal.action_name,
                step_failed=10,
                reason=str(ssrf_or_val_err),
                warnings=warnings,
            )
            await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
            return decision

        decision = FrameDecision(
            allowed=True,
            outcome="executed",
            action_name=working_proposal.action_name,
            reason="Executed cleanly through 11-step Baton FrameGate.",
            result=exec_result,
            warnings=warnings,
        )

        if working_proposal.idempotency_key:
            self._idempotency_cache[working_proposal.idempotency_key] = decision

        # ------------------------------------------------------------------
        # Step 11: Scrubbed Telemetry & OCEL Audit Logging (guarantees T08!)
        # ------------------------------------------------------------------
        await self._log_telemetry(working_proposal, decision, trace_id, started_ms, secrets)
        return decision

    async def _resolve_unit_city(self, proposal: ActionProposal) -> str:
        unit_id = proposal.unit_id or proposal.params.get("unit_id")
        if self.repo is not None and unit_id and hasattr(self.repo, "get_unit"):
            unit = await _maybe_await(self.repo.get_unit(unit_id))
            if unit is not None and getattr(unit, "city", None):
                return str(unit.city)
        return str(proposal.params.get("city") or "Berlin")

    async def _execute_action(
        self,
        proposal: ActionProposal,
        *,
        secrets: set[str],
        egress_body: str | None = None,
        claim_check: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        name = proposal.action_name
        p = proposal.params
        repo = self.repo
        unit_id = proposal.unit_id or p.get("unit_id")
        reservation_id = proposal.reservation_id or p.get("reservation_id")
        case_id = proposal.case_id or p.get("case_id")

        # --- Group 1: Read Actions ---
        if name == "get_resolved_unit":
            audience = p.get("audience") or proposal.audience or "guest"
            try:
                from services.inheritance.resolver import InheritanceResolver

                resolved = await _maybe_await(
                    InheritanceResolver.resolve_from_repo(repo, str(unit_id), audience)
                )
                return scrub_object_for_log(
                    resolved.model_dump(by_alias=False) if hasattr(resolved, "model_dump") else resolved,
                    secrets,
                )
            except Exception:
                unit = await _maybe_await(repo.get_unit(unit_id)) if repo and hasattr(repo, "get_unit") else None
                if unit is None:
                    return {"found": False, "unit_id": unit_id}
                return scrub_object_for_log(unit.model_dump(by_alias=False), secrets)

        if name == "get_stay":
            res = (
                await _maybe_await(repo.get_reservation(reservation_id))
                if repo and hasattr(repo, "get_reservation")
                else None
            )
            return res.model_dump(by_alias=False) if res is not None else {"found": False, "reservation_id": reservation_id}

        if name == "get_jobs":
            jobs = await _maybe_await(repo.list_jobs()) if repo and hasattr(repo, "list_jobs") else []
            filtered = []
            for j in jobs or []:
                if unit_id and j.unit_resource_id != unit_id:
                    continue
                if reservation_id and j.reservation_resource_id != reservation_id:
                    continue
                if p.get("status") and (j.status or "").lower() != str(p["status"]).lower():
                    continue
                filtered.append(j.model_dump(by_alias=False))
            return {"jobs": filtered, "count": len(filtered)}

        if name in ("get_lock_state", "check_lock_health"):
            lock_id = p.get("lock_id")
            locks: list[Any] = []
            if repo is not None:
                if lock_id and hasattr(repo, "get_smart_lock"):
                    lk = await _maybe_await(repo.get_smart_lock(lock_id))
                    if lk is not None:
                        locks.append(lk)
                elif unit_id and hasattr(repo, "get_unit"):
                    unit = await _maybe_await(repo.get_unit(unit_id))
                    if unit is not None and hasattr(repo, "get_smart_lock"):
                        for lid in unit.lock_ids:
                            lk = await _maybe_await(repo.get_smart_lock(lid))
                            if lk is not None:
                                locks.append(lk)
            summaries = []
            healthy = True
            for lk in locks:
                is_ok = (lk.status or "").lower() == "online" and (
                    lk.battery_level is None or lk.battery_level > 15
                )
                if not is_ok:
                    healthy = False
                summaries.append(
                    {
                        "lock_id": lk.resource_id,
                        "name": lk.name,
                        "status": lk.status,
                        "battery_level": lk.battery_level,
                        "lock_state": lk.lock_state,
                        "healthy": is_ok,
                        "last_seen_at": lk.last_seen_at,
                    }
                )
            return {
                "unit_id": unit_id,
                "healthy": healthy and bool(summaries),
                "locks": summaries,
                "recommend_backup_keybox": not healthy,
            }

        if name == "get_live_roster":
            people = await _maybe_await(repo.list_people()) if repo and hasattr(repo, "list_people") else []
            city_filter = str(p.get("city") or "").strip().lower()
            team_filter = str(p.get("team") or "").strip().lower()
            roster = []
            for person in people or []:
                p_city = str((person.attributes or {}).get("city") or "").lower()
                if city_filter and city_filter not in p_city and p_city:
                    continue
                if team_filter and team_filter not in (person.name or "").lower() and team_filter not in (person.description or "").lower():
                    continue
                roster.append(person.model_dump(by_alias=False))
            return {"roster": roster, "count": len(roster)}

        if name == "search_knowledge":
            audience = str(p.get("audience") or proposal.audience or "guest").lower()
            query = str(p.get("query") or "").strip().lower()
            entries = await _maybe_await(repo.list_knowledge()) if repo and hasattr(repo, "list_knowledge") else []
            matches = []
            for entry in entries or []:
                # HR8 / T07: Strictly exclude ai_eligible=False for guest audience!
                if audience == "guest" and not getattr(entry, "ai_eligible", True):
                    continue
                if query:
                    haystack = f"{entry.title} {' '.join(entry.tags)} {entry.body_markdown}".lower()
                    if query not in haystack:
                        continue
                clean_body = scrub_secrets_for_prompt(entry.body_markdown, secrets)
                matches.append(
                    {
                        "resource_id": entry.resource_id,
                        "title": entry.title,
                        "ai_eligible": entry.ai_eligible,
                        "tags": entry.tags,
                        "body_markdown": clean_body,
                    }
                )
            return {"results": matches, "count": len(matches), "audience": audience}

        if name == "get_related_cases":
            cases = []
            if repo is not None:
                if hasattr(repo, "list_cases"):
                    all_cases = await _maybe_await(repo.list_cases())
                elif case_id and hasattr(repo, "get_case"):
                    c = await _maybe_await(repo.get_case(case_id))
                    all_cases = [c] if c else []
                else:
                    all_cases = []
                for c in all_cases or []:
                    if unit_id and unit_id not in (c.unit_resource_ids or []):
                        continue
                    if reservation_id and reservation_id not in (c.reservation_resource_ids or []):
                        continue
                    cases.append(c.model_dump(by_alias=False))
            return {"cases": cases, "count": len(cases)}

        if name == "find_replacement_units":
            candidates = await find_replacement_units(
                repo,
                str(p["start_date"]),
                str(p["end_date"]),
                city=p.get("city"),
                number_of_guests=int(p.get("number_of_guests", 1)),
                infants=int(p.get("infants", 0)),
                pets=int(p.get("pets", 0)),
                exclude_unit_id=p.get("exclude_unit_id") or unit_id,
                exclude_reservation_id=p.get("exclude_reservation_id") or reservation_id,
                exclude_case_id=case_id,
            )
            return {"candidates": candidates, "count": len(candidates)}

        if name == "simulate_schedule_ripple":
            return await simulate_schedule_ripple(
                repo,
                str(p.get("unit_id") or unit_id),
                str(p["target_date"]),
                new_checkout_time=p.get("new_checkout_time"),
                new_checkin_time=p.get("new_checkin_time"),
                travel_buffer_minutes=int(p.get("travel_buffer_minutes", 30)),
                cleaning_duration_minutes=int(p.get("cleaning_duration_minutes", 120)),
            )

        if name == "web_ground_local_fact":
            url = p.get("url")
            if url:
                ok, err = validate_public_url(str(url))
                if not ok:
                    raise ValueError(err)

            client = self.tavily_client
            if client is None:
                try:
                    from packages.models.tavily_client import TavilyGroundingClient

                    client = TavilyGroundingClient()
                except Exception:
                    client = None

            query = str(p["query"])
            city = p.get("city")
            full_query = f"{city} {query}".strip() if city and city.lower() not in query.lower() else query
            if client is not None:
                try:
                    if url and hasattr(client, "extract"):
                        res = await _maybe_await(client.extract([str(url)]))
                        return {"query": full_query, "source": "tavily_extract", "results": res}
                    if hasattr(client, "search"):
                        res = await _maybe_await(
                            client.search(full_query, max_results=int(p.get("max_results", 3)))
                        )
                        return {"query": full_query, "source": "tavily_search", "results": res}
                except Exception as exc:
                    return {
                        "query": full_query,
                        "source": "fallback",
                        "results": [],
                        "warning": f"Tavily unavailable: {exc}",
                    }
            return {
                "query": full_query,
                "source": "offline_fallback",
                "results": [
                    {
                        "title": f"Local operational reference for {full_query}",
                        "snippet": "Live web grounding disabled (no TAVILY_API_KEY configured); verify locally.",
                    }
                ],
            }

        # --- Group 2: Communicate ---
        if name == "send_guest_message":
            return {
                "delivered": True,
                "reservation_id": reservation_id,
                "body": egress_body or p.get("body", ""),
                "claim_check": claim_check,
                "sent_at": utc_now_iso(),
            }

        if name == "ask_guest_buttons":
            return {
                "delivered": True,
                "reservation_id": reservation_id,
                "prompt": egress_body or p.get("prompt", ""),
                "options": list(p.get("options") or []),
                "consent_kind": p.get("consent_kind"),
                "claim_check": claim_check,
            }

        if name == "ask_partner":
            return {
                "dispatched": True,
                "partner": p.get("partner") or p.get("partner_id"),
                "message": scrub_secrets_for_prompt(str(p.get("message", "")), secrets),
                "sent_at": utc_now_iso(),
            }

        if name == "place_bounded_call":
            return {
                "queued": True,
                "target": p.get("target_name") or p.get("target_id"),
                "purpose": p.get("purpose"),
                "max_duration_sec": int(p.get("max_duration_sec", 180)),
            }

        if name == "draft_owner_dossier":
            send_flag = bool(p.get("send", False))
            return {
                "owner_id": p.get("owner_id"),
                "unit_id": unit_id,
                "sent": send_flag,
                "status": "sent_by_pm" if send_flag else "draft_ready_for_pm",
                "summary": scrub_secrets_for_prompt(str(p.get("summary", "")), secrets),
                "amount_eur": p.get("amount_eur"),
            }

        # --- Group 3: Work & Diagnosis ---
        if name == "create_job":
            existing_jobs = await _maybe_await(repo.list_jobs()) if repo and hasattr(repo, "list_jobs") else []
            next_id = max((j.job_id for j in (existing_jobs or [])), default=9000) + 1
            job = FieldJob(
                job_id=next_id,
                purpose_key=p.get("purpose_key"),
                unit_resource_id=str(unit_id),
                reservation_resource_id=reservation_id,
                name=str(p["name"]),
                department=str(p.get("department", "maintenance")),
                status="scheduled",
                status_name="Scheduled",
                scheduled_date=p.get("scheduled_date"),
                scheduled_time=p.get("scheduled_time"),
                assignees=list(p.get("assignees") or []),
                notes=scrub_secrets_for_prompt(str(p.get("notes") or ""), secrets) or None,
            )
            if repo is not None and hasattr(repo, "upsert_job"):
                await _maybe_await(repo.upsert_job(job))
            return {"job": job.model_dump(by_alias=False)}

        if name in ("update_job", "hold_job", "transfer_job"):
            job_id = int(p["job_id"])
            jobs = await _maybe_await(repo.list_jobs()) if repo and hasattr(repo, "list_jobs") else []
            target = next((j for j in (jobs or []) if j.job_id == job_id), None)
            if target is None:
                return {"updated": False, "job_id": job_id, "error": "job_not_found"}
            updates: dict[str, Any] = {}
            if name == "hold_job":
                updates["status"] = "on_hold"
                updates["status_name"] = "On Hold"
                updates["blocker"] = p.get("blocker") or "Held by FrameGate"
            if p.get("status"):
                updates["status"] = p["status"]
            if p.get("status_name"):
                updates["status_name"] = p["status_name"]
            if p.get("assignees") is not None:
                updates["assignees"] = list(p["assignees"])
            if p.get("notes"):
                updates["notes"] = scrub_secrets_for_prompt(str(p["notes"]), secrets)
            if p.get("department"):
                updates["department"] = p["department"]
            updated = target.model_copy(update=updates)
            if repo is not None and hasattr(repo, "upsert_job"):
                await _maybe_await(repo.upsert_job(updated))
            return {"updated": True, "job": updated.model_dump(by_alias=False)}

        if name == "hand_over_to_team":
            now = datetime.now(UTC)
            due_at = str(p.get("due_at") or (now + timedelta(hours=2)).isoformat())
            team = str(p["team"])
            summary = scrub_secrets_for_prompt(str(p["summary"]), secrets)
            dedupe = f"handover:{case_id or reservation_id}:{team.lower()}"
            owed = OwedItem(
                id=f"owd-{hashlib.sha1(dedupe.encode('utf-8')).hexdigest()[:10]}",
                dedupe_key=dedupe,
                case_id=case_id or f"case-{reservation_id or 'general'}",
                kind="handover",
                owner=team,
                owed_to=f"guest:{reservation_id}" if reservation_id else "operations",
                summary=summary,
                check_at=(now + timedelta(minutes=30)).isoformat(),
                due_at=due_at,
                released_by="team_response_logged",
                status="open",
            )
            if repo is not None and hasattr(repo, "upsert_owed_item"):
                await _maybe_await(repo.upsert_owed_item(owed))
            return {"handed_over": True, "owed_item": owed.model_dump(by_alias=False)}

        if name == "open_outside_request":
            return {
                "opened": True,
                "target": p.get("target"),
                "unit_id": unit_id,
                "summary": scrub_secrets_for_prompt(str(p.get("summary", "")), secrets),
                "opened_at": utc_now_iso(),
            }

        if name in ("update_hypothesis", "report_visual_finding"):
            statement = str(p.get("statement") or p.get("finding") or "")
            hyp = Hypothesis(
                id=f"hyp-{uuid.uuid4().hex[:8]}",
                statement=scrub_secrets_for_prompt(statement, secrets),
                confidence=float(p.get("confidence", 0.8)),
                evidence_refs=list(p.get("evidence_refs") or ([p["media_url"]] if p.get("media_url") else [])),
                status=p.get("status", "active"),
            )
            if repo is not None and case_id and hasattr(repo, "get_case") and hasattr(repo, "upsert_case"):
                case = await _maybe_await(repo.get_case(case_id))
                if case is not None:
                    case.hypotheses.append(hyp)
                    case.timeline.append(
                        CaseTimelineItem(
                            id=f"tl-{uuid.uuid4().hex[:8]}",
                            at=utc_now_iso(),
                            actor=proposal.caller_role,
                            kind="device" if name == "report_visual_finding" else "system",
                            text=hyp.statement,
                        )
                    )
                    case.updated_at = utc_now_iso()
                    await _maybe_await(repo.upsert_case(case))
            return {
                "recorded": True,
                "kind": name,
                "hypothesis": hyp.model_dump(by_alias=False),
                "severity": p.get("severity"),
                "device_or_area": p.get("device_or_area"),
            }

        # --- Group 4: Access & Calendar ---
        if name == "change_code_validity":
            return {
                "updated": True,
                "reservation_id": reservation_id,
                "valid_from": p.get("valid_from"),
                "valid_until": p.get("valid_until"),
            }

        if name == "send_vault_credential":
            handle = str(p["vault_handle"])
            channel = str(p.get("channel", "chat"))
            cred = (
                await _maybe_await(repo.get_vault_credential(handle))
                if repo is not None and hasattr(repo, "get_vault_credential")
                else None
            )
            # NEVER return raw secret_value into LLM/OCEL result payload!
            return {
                "dispatched": True,
                "channel": channel,
                "vault_handle": handle,
                "reservation_id": reservation_id,
                "credential_found": cred is not None,
                "spoken_aloud": False,
            }

        if name == "dispatch_backup_keybox":
            keybox_handle = f"vault:keybox:{unit_id}"
            return {
                "dispatched": True,
                "unit_id": unit_id,
                "reservation_id": reservation_id,
                "channel": str(p.get("channel", "chat")),
                "vault_handle": keybox_handle,
                "reason": str(p.get("reason", "")),
                "spoken_aloud": False,
            }

        if name == "hold_unit_nights":
            avail = await check_unit_availability(
                repo,
                str(unit_id),
                str(p["start_date"]),
                str(p["end_date"]),
                exclude_case_id=case_id,
            )
            if not avail["available"]:
                raise ValueError(
                    f"Cannot place CalendarHold on {unit_id} [{p['start_date']}, {p['end_date']}): unit unavailable."
                )
            hold = CalendarHold(
                id=f"hld-{uuid.uuid4().hex[:10]}",
                unit_resource_id=str(unit_id),
                case_id=case_id or f"case-{reservation_id or 'relocation'}",
                start_date=str(p["start_date"]),
                end_date=str(p["end_date"]),
                status="active",
            )
            if repo is not None and hasattr(repo, "add_calendar_hold"):
                await _maybe_await(repo.add_calendar_hold(hold))
            return {"hold": hold.model_dump(by_alias=False)}

        if name == "release_hold":
            hold_id = str(p["hold_id"])
            if repo is not None and hasattr(repo, "release_calendar_hold"):
                await _maybe_await(repo.release_calendar_hold(hold_id))
            return {"released": True, "hold_id": hold_id}

        if name == "hold_or_supersede_checkin_guide":
            return {
                "superseded": True,
                "reservation_id": reservation_id,
                "reason": scrub_secrets_for_prompt(str(p.get("reason", "")), secrets),
                "updated_at": utc_now_iso(),
            }

        # --- Group 5: Governance & Knowledge ---
        if name == "make_promise":
            now = datetime.now(UTC)
            dedupe = f"promise:{case_id}:{hashlib.sha1(str(p['summary']).encode('utf-8')).hexdigest()[:10]}"
            owed = OwedItem(
                id=f"owd-{hashlib.sha1(dedupe.encode('utf-8')).hexdigest()[:10]}",
                dedupe_key=dedupe,
                case_id=case_id or f"case-{reservation_id or 'general'}",
                kind=str(p.get("kind", "promise")),
                owner=str(p["owner"]),
                owed_to=str(p["owed_to"]),
                summary=scrub_secrets_for_prompt(str(p["summary"]), secrets),
                check_at=str(p.get("check_at") or (now + timedelta(minutes=30)).isoformat()),
                due_at=str(p["due_at"]),
                released_by=str(p.get("released_by", "confirmation")),
                status="open",
            )
            if repo is not None and hasattr(repo, "upsert_owed_item"):
                await _maybe_await(repo.upsert_owed_item(owed))
            return {"owed_item": owed.model_dump(by_alias=False)}

        if name == "request_owner_consent":
            now = datetime.now(UTC)
            owner_id = str(p["owner_id"])
            dedupe = f"owner_consent:{case_id}:{owner_id}:{p.get('how', 'call')}"
            owed = OwedItem(
                id=f"owd-{hashlib.sha1(dedupe.encode('utf-8')).hexdigest()[:10]}",
                dedupe_key=dedupe,
                case_id=case_id or f"case-{unit_id or 'owner'}",
                kind="owner_consent_request",
                owner="property_management_de",
                owed_to=f"owner:{owner_id}",
                summary=f"Obtain {p.get('how', 'call')} consent from owner {owner_id}: {p.get('covers_scope')}",
                check_at=(now + timedelta(minutes=30)).isoformat(),
                due_at=(now + timedelta(hours=2)).isoformat(),
                released_by="owner_consent_given",
                status="open",
            )
            if repo is not None and hasattr(repo, "upsert_owed_item"):
                await _maybe_await(repo.upsert_owed_item(owed))
            return {"requested": True, "owed_item": owed.model_dump(by_alias=False)}

        if name == "dispute_fact":
            fact = BatonFact(
                fact_id=str(p.get("fact_id") or f"fct-{uuid.uuid4().hex[:10]}"),
                subject_id=str(p["subject_id"]),
                attribute=str(p["attribute"]),
                value=str(p.get("value") or p["reason"]),
                source_kind="dispute",
                source_ref=case_id or "",
                status="disputed",
            )
            if repo is not None and hasattr(repo, "upsert_fact"):
                await _maybe_await(repo.upsert_fact(fact))
            return {"disputed": True, "fact": fact.model_dump(by_alias=False)}

        if name == "write_belief":
            target_status = p.get("status")
            if repo is not None and case_id and hasattr(repo, "get_case") and hasattr(repo, "upsert_case"):
                case = await _maybe_await(repo.get_case(case_id))
                if case is not None:
                    if target_status:
                        case.status = target_status
                    case.updated_at = utc_now_iso()
                    await _maybe_await(repo.upsert_case(case))
            return {
                "recorded": True,
                "summary": scrub_secrets_for_prompt(str(p.get("summary", "")), secrets),
                "status": target_status,
            }

        # Default clean handler for remaining governance actions
        # (request_grant, propose_move, propose_compensation, propose_knowledge_diff,
        #  capture_precedent, set_next_check, report_stuck)
        return scrub_object_for_log(
            {
                "executed": True,
                "action_name": name,
                "case_id": case_id,
                "reservation_id": reservation_id,
                "unit_id": unit_id,
                "params": p,
                "at": utc_now_iso(),
            },
            secrets,
        )

    async def _log_telemetry(
        self,
        proposal: ActionProposal,
        decision: FrameDecision,
        trace_id: str,
        started_ms: int,
        secrets: set[str],
    ) -> None:
        """Step 11: Scrub all secrets (HR3/T08) and emit OCEL event + AgentTrace."""
        if self.repo is None:
            return

        latency_ms = max(0, int(time.monotonic() * 1000) - started_ms)
        scrubbed_data = scrub_object_for_log(
            {
                "action_name": proposal.action_name,
                "outcome": decision.outcome,
                "allowed": decision.allowed,
                "step_failed": decision.step_failed,
                "hard_rule": decision.hard_rule,
                "reason": decision.reason,
                "params": proposal.params,
                "result": decision.result,
            },
            secrets,
        )

        if hasattr(self.repo, "log_ocel"):
            object_types = []
            object_ids = []
            if proposal.case_id:
                object_types.append("case")
                object_ids.append(proposal.case_id)
            if proposal.reservation_id:
                object_types.append("reservation")
                object_ids.append(proposal.reservation_id)
            if proposal.unit_id:
                object_types.append("unit")
                object_ids.append(proposal.unit_id)

            event = OcelEvent(
                event_type=f"frame.{decision.outcome}.{proposal.action_name}",
                actor=proposal.caller_team or proposal.caller_role,
                modality="frame_gate",
                trace_id=trace_id,
                case_id=proposal.case_id or "",
                reservation_id=proposal.reservation_id or "",
                unit_id=proposal.unit_id or "",
                object_types=object_types,
                object_ids=object_ids,
                data=scrubbed_data,
            )
            try:
                await _maybe_await(self.repo.log_ocel(event))
            except Exception:
                pass

        if hasattr(self.repo, "log_trace"):
            trace = AgentTrace(
                case_id=proposal.case_id or "",
                reservation_id=proposal.reservation_id or "",
                provider="baton_frame",
                model="frame_gate_v1",
                operation=proposal.action_name,
                latency_ms=latency_ms,
                decision_concept=decision.hard_rule or "",
                frame_outcome=decision.outcome,
            )
            try:
                await _maybe_await(self.repo.log_trace(trace))
            except Exception:
                pass
