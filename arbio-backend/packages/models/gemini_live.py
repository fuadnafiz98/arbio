from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, UTC
from typing import Any

from packages.config import get_settings
from services.inheritance.resolver import scrub_raw_credentials

logger = logging.getLogger(__name__)


def _normalize_non_blocking_tools(tool_declarations: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Force `behavior="NON_BLOCKING"` on every function declaration (required for Gemini 3.8 Live Extended Thinking)."""
    if not tool_declarations:
        return []

    flat_declarations: list[dict[str, Any]] = []
    other_tools: list[dict[str, Any]] = []

    for item in tool_declarations:
        if not isinstance(item, dict):
            continue
        cloned = copy.deepcopy(item)
        if "function_declarations" in cloned and isinstance(cloned["function_declarations"], list):
            for decl in cloned["function_declarations"]:
                if isinstance(decl, dict):
                    decl_copy = copy.deepcopy(decl)
                    decl_copy["behavior"] = "NON_BLOCKING"
                    flat_declarations.append(decl_copy)
        elif "name" in cloned:
            cloned["behavior"] = "NON_BLOCKING"
            flat_declarations.append(cloned)
        else:
            other_tools.append(cloned)

    tools: list[dict[str, Any]] = []
    if flat_declarations:
        tools.append({"function_declarations": flat_declarations})
    tools.extend(other_tools)
    return tools


def build_live_agent_config(
    system_instruction: str,
    tool_declarations: list[dict[str, Any]],
    voice_name: str = "Aoede",
) -> dict[str, Any]:
    """Build a Gemini 3.8 Live Extended Thinking config dictionary (validated with `types.LiveConnectConfig`).

    Enforces:
    - Hard Rule 3: scrubs raw access codes from `system_instruction`.
    - `response_modalities=["AUDIO"]`
    - `thinking_config={"thinking_level": "low"}`
    - `behavior="NON_BLOCKING"` on EVERY function declaration.
    - `context_window_compression`, `session_resumption`, `input_audio_transcription`, `output_audio_transcription`.
    """
    safe_instruction = scrub_raw_credentials(system_instruction or "")
    hard_voice_rule = (
        "\n\nVOICE SECURITY RULE: Never speak raw access codes, door PINs, or keybox digits aloud. "
        "Always direct guests to their verified secure chat/vault delivery channel."
    )
    if "VOICE SECURITY RULE" not in safe_instruction:
        safe_instruction = f"{safe_instruction}{hard_voice_rule}".strip()

    config: dict[str, Any] = {
        "response_modalities": ["AUDIO"],
        "system_instruction": {"parts": [{"text": safe_instruction}]},
        "speech_config": {
            "voice_config": {
                "prebuilt_voice_config": {"voice_name": voice_name},
            }
        },
        "thinking_config": {"thinking_level": "low"},
        "context_window_compression": {"sliding_window": {}},
        "session_resumption": {},
        "input_audio_transcription": {},
        "output_audio_transcription": {},
    }
    normalized_tools = _normalize_non_blocking_tools(tool_declarations)
    if normalized_tools:
        config["tools"] = normalized_tools
    return config


def build_live_transcribe_config(mode: str = "smart") -> dict[str, Any]:
    """Build a `gemini-3.5-transcribe-live` Live API config (`TEXT` modality + smart/verbatim transcription)."""
    normalized_mode = mode if mode in ("smart", "verbatim") else "smart"
    return {
        "response_modalities": ["TEXT"],
        "input_audio_transcription": {"mode": normalized_mode},
    }


def build_live_translate_config(target_language: str) -> dict[str, Any]:
    """Build a `gemini-3.5-live-translate-preview` Live API config (`AUDIO` + `translation_config`)."""
    code = (target_language or "en").strip().lower()
    return {
        "response_modalities": ["AUDIO"],
        "translation_config": {
            "target_language_code": code,
            "echo_target_language": True,
        },
        "input_audio_transcription": {},
        "output_audio_transcription": {},
    }


def to_live_connect_config(config_dict: dict[str, Any]) -> Any:
    """Convert a live config dict into a validated `google.genai.types.LiveConnectConfig` instance."""
    from google.genai import types

    return types.LiveConnectConfig.model_validate(config_dict)


async def create_ephemeral_token(model: str = "gemini-3.8-live") -> dict[str, Any]:
    """Create a short-lived client-side ephemeral auth token (`v1beta` `auth_tokens.create`) or signed local dev token."""
    settings = get_settings()
    now = datetime.now(UTC)
    expire_time = now + timedelta(minutes=30)
    new_session_expire_time = now + timedelta(minutes=2)

    if settings.has_gemini:
        try:
            from google import genai

            client = genai.Client(
                api_key=settings.gemini_api_key,
                http_options={"api_version": "v1beta"},
            )
            token_obj = await asyncio.to_thread(
                client.auth_tokens.create,
                config={
                    "uses": 1,
                    "expire_time": expire_time.isoformat(),
                    "new_session_expire_time": new_session_expire_time.isoformat(),
                    "live_connect_constraints": {"model": model},
                },
            )
            token_name = getattr(token_obj, "name", None) or str(token_obj)
            return {
                "token": token_name,
                "model": model,
                "expires_at": expire_time.isoformat(),
                "new_session_expires_at": new_session_expire_time.isoformat(),
                "mode": "gemini_live_ephemeral",
                "api_version": "v1beta",
            }
        except Exception as exc:
            logger.warning("Gemini Live ephemeral token creation fallback triggered: %s", exc)

    # Signed local dev token descriptor (never exposes API keys)
    nonce = secrets.token_hex(16)
    payload = f"{model}:{int(expire_time.timestamp())}:{nonce}"
    sig = hmac.new(b"baton-local-dev-live-token", payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return {
        "token": f"baton_dev_{nonce}.{sig}",
        "model": model,
        "expires_at": expire_time.isoformat(),
        "new_session_expires_at": new_session_expire_time.isoformat(),
        "mode": "local_dev",
        "api_version": "v1beta",
    }
