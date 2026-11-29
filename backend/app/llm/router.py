"""One call signature for every model call.

``await router.ask(tier, prompt, tools=None, schema=None)``. Model ids come only from
``LLM_TIER{1,2,3}_MODEL``. Responses are cached in ``llm_cache`` so replays are cheap
and repeatable, and every call is logged to ClickHouse ``llm_calls``.

When no model is configured for a tier (no key, or ``LLM_ENABLED=false``), the caller's
``offline`` function answers instead: a deterministic policy that follows the playbook
steps in code. It is logged as tier 0 with model ``offline-policy``.

Design note: with one entry point every model call is cached, logged and swappable by
tier, and the offline policy lets tests, replays and a provider timeout go through the
same harness. The offline policy is hand-written per playbook, so it covers only the
playbooks it has handlers for.
"""

import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from pydantic import BaseModel
from sqlalchemy.dialects.postgresql import insert

from app.db.models import llm_cache
from app.llm import gemini
from app.llm.types import ModelOutput, ModelUnavailable, Prompt, ToolCall
from app.tracing import output_view, prompt_view, trace_generation

OfflineFn = Callable[[], Awaitable[ModelOutput]]
# asyncio.timeout raises TimeoutError; the HTTP client has its own timeout errors.
TIMEOUTS = (TimeoutError, httpx.TimeoutException)


class CacheMissError(ModelUnavailable):
    """Raised in ``LLM_CACHE_MODE=replay`` when a recorded response is missing."""


class Router:
    def __init__(self, services: Any):
        self.services = services

    @property
    def settings(self):
        return self.services.settings

    def model_for(self, tier: int) -> str | None:
        if not self.settings.llm_enabled or not self.settings.gemini_api_key:
            return None
        return self.settings.model_ids.get(tier)

    def available(self, tier: int) -> bool:
        return self.model_for(tier) is not None

    def tiers_from(self, tier: int) -> list[int]:
        return [t for t in (1, 2, 3) if t >= tier and self.available(t)]

    async def ask(
        self,
        tier: int,
        prompt: Prompt,
        *,
        tools: list[Any] | None = None,
        schema: type[BaseModel] | None = None,
        force_tool: bool = False,
        offline: OfflineFn | None = None,
        session_id: int = 0,
        case_id: int = 0,
        purpose: str = "turn",
        lane: str = "",
        use_cache: bool = True,
        code_only: bool = False,
        capture_content: bool = True,
        deadline: float | None = None,
        step_down: bool = False,
    ) -> ModelOutput:
        """``code_only`` skips the model: the caller's ``offline`` function answers (tier 0).

        ``deadline`` (``time.monotonic()``) shortens each call to the time left, with a floor
        of ``llm_min_call_seconds``. A timed-out call is not retried with the same prompt; with
        ``step_down``, a timeout on the top tier gets one try on tier 1 before going offline.
        """
        cache_mode = getattr(self.settings, "llm_cache_mode", "record")
        tried: list[str] = []

        async def attempt_call(t: int, attempt: int) -> tuple[ModelOutput | None, bool]:
            """One provider call: (output, False) or (None, whether it timed out)."""
            model = self.model_for(t)
            assert model is not None
            try:
                out = await self._call(
                    t,
                    model,
                    prompt,
                    tools,
                    schema,
                    force_tool,
                    use_cache,
                    cache_mode,
                    purpose=purpose,
                    capture_content=capture_content,
                    metadata={
                        "tier": t,
                        "attempt": attempt + 1,
                        "case_id": case_id,
                        "session_id": session_id,
                        "lane": lane,
                    },
                    max_seconds=self._seconds_left(deadline),
                )
            except CacheMissError:
                raise  # in replay mode, a cache miss fails the run immediately
            except Exception as exc:  # provider errors vary; the harness falls back
                tried.append(f"{model}:{type(exc).__name__}")
                return None, isinstance(exc, TIMEOUTS)
            self._log(out, session_id, case_id, purpose, attempt, lane=lane)
            return out, False

        plan = [] if code_only and offline is not None else self.tiers_from(tier)
        timed_out = False
        for t in plan:
            for attempt in range(2):  # one retry, then one tier up
                out, timed_out = await attempt_call(t, attempt)
                if out is not None:
                    return out
                if timed_out:
                    break  # the same prompt would only time out again: go a tier up
        # The top tier timed out: the small, fast tier answers once before the offline policy.
        if step_down and timed_out and 1 not in plan and self.available(1):
            out, _ = await attempt_call(1, 0)
            if out is not None:
                return out
        if offline is not None:
            started = time.monotonic()
            out = await offline()
            out.offline = True
            self._log(out, session_id, case_id, purpose, 0, started, lane=lane)
            return out
        raise ModelUnavailable(", ".join(tried) or "no model configured")

    async def _call(
        self,
        tier: int,
        model: str,
        prompt: Prompt,
        tools: list[Any] | None,
        schema: type[BaseModel] | None,
        force_tool: bool,
        use_cache: bool,
        cache_mode: str,
        *,
        purpose: str,
        capture_content: bool,
        metadata: dict[str, Any],
        max_seconds: float | None = None,
    ) -> ModelOutput:
        seed = getattr(self.settings, "llm_seed", 42)
        thinking = (getattr(self.settings, "thinking_levels", None) or {}).get(tier)
        key = hashlib.sha256(
            json.dumps(
                {
                    "model": model,
                    **({"thinking": thinking} if thinking else {}),
                    "prompt": prompt.key_material(),
                    "tools": [t.name for t in tools or []],
                    "schema": schema.__name__ if schema else None,
                    "force_tool": force_tool,
                    "seed": seed,
                    "temperature": 0.0,
                },
                sort_keys=True,
                default=str,
            ).encode()
        ).hexdigest()
        db = self.services.db
        if use_cache and cache_mode in ("record", "replay"):
            async with db.tx() as tx:
                hit = await tx.get(llm_cache, key)
            if hit:
                return _from_cache(hit["response"], tier, schema)
            if cache_mode == "replay":
                raise CacheMissError(f"LLM cache miss in replay mode for {model} ({key[:12]})")
        api_key = self.settings.gemini_api_key.get_secret_value()
        tracer = getattr(self.services, "langfuse", None)
        capture = capture_content and getattr(self.settings, "langfuse_capture_content", True)
        with trace_generation(
            tracer,
            f"llm.{purpose}",
            model,
            metadata=metadata,
            input=prompt_view(prompt) if capture else None,
        ) as generation:
            started = time.monotonic()
            out = await gemini.generate(
                api_key,
                model,
                tier,
                prompt,
                tools,
                schema,
                force_tool=force_tool,
                seed=seed,
                thinking_level=thinking,
                max_seconds=max_seconds or getattr(self.settings, "llm_timeout_seconds", None),
            )
            if generation is not None:
                generation.update(
                    output=output_view(out) if capture else None,
                    usage_details={"input": out.tokens_in, "output": out.tokens_out},
                )
        out.raw["_latency_ms"] = int((time.monotonic() - started) * 1000)
        if use_cache and cache_mode == "record":
            async with db.tx() as tx:
                await tx.execute(
                    insert(llm_cache)
                    .values(organisation_id=tx.org, key=key, response=_to_cache(out))
                    .on_conflict_do_nothing()
                )
        return out

    def _seconds_left(self, deadline: float | None) -> float | None:
        """A call may use the time left before the deadline, but never less than the floor."""
        limit = getattr(self.settings, "llm_timeout_seconds", None)
        if deadline is None:
            return limit
        floor = getattr(self.settings, "llm_min_call_seconds", 8.0)
        left = max(floor, deadline - time.monotonic())
        return min(limit, left) if limit else left

    def _log(
        self,
        out: ModelOutput,
        session_id: int,
        case_id: int,
        purpose: str,
        retries: int,
        started: float | None = None,
        *,
        lane: str = "",
    ) -> None:
        latency = out.raw.get("_latency_ms") or (
            int((time.monotonic() - started) * 1000) if started else 0
        )
        analytics = self.services.analytics
        if analytics is None:
            return
        analytics.log(
            "llm_calls",
            {
                "session_id": session_id,
                "case_id": case_id,
                "at": self.services.now(),
                "tier": 0 if out.offline else out.tier,
                "model": out.model,
                "seed": getattr(self.settings, "llm_seed", 42),
                "lane": lane,
                "purpose": purpose,
                "tokens_in": out.tokens_in,
                "tokens_out": out.tokens_out,
                "latency_ms": latency,
                "cache_hit": int(out.cached),
                "retries": retries,
            },
        )


def _to_cache(out: ModelOutput) -> dict[str, Any]:
    return {
        "text": out.text,
        "tool_calls": [{"name": c.name, "args": c.args, "id": c.id} for c in out.tool_calls],
        "model": out.model,
        "tokens_in": out.tokens_in,
        "tokens_out": out.tokens_out,
        "raw": out.raw,
    }


def _from_cache(body: dict[str, Any], tier: int, schema: type[BaseModel] | None) -> ModelOutput:
    data = None
    if schema and body.get("text"):
        data = schema.model_validate(json.loads(body["text"]))
    return ModelOutput(
        text=body.get("text"),
        tool_calls=[ToolCall(**c) for c in body.get("tool_calls", [])],
        model=body["model"],
        tier=tier,
        tokens_in=body.get("tokens_in", 0),
        tokens_out=body.get("tokens_out", 0),
        raw=body.get("raw", {}),
        cached=True,
        data=data,
    )


__all__ = ["Router", "ModelOutput", "ModelUnavailable", "Prompt", "ToolCall"]
