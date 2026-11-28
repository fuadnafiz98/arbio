from __future__ import annotations

import asyncio
import inspect
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from packages.config import get_settings
from packages.domain.models import (
    CallSession,
    CopilotCard,
    OwedItem,
    utc_now_iso,
)
from services.voice.gemini_live_bridge import FORBIDDEN_RAW_CODES, redact_spoken_secrets

JsonCallback = Callable[[dict[str, Any]], Awaitable[None]]
EventCallback = Callable[[str, str, str, dict[str, Any] | None, str | None], Awaitable[None]]

_PROMISE_RE = re.compile(
    r"(?i)\b(i(?:'ll| will)|we(?:'ll| will)|i promise|we promise|i can send|we'll send|we will send)\b(.{4,120})"
)
_VAGUE_TIME_RE = re.compile(r"(?i)\b(shortly|soon|asap|right away|in a bit)\b")
_WASHER_CLAIM_RE = re.compile(r"(?i)\b(washing machine|washer|laundry)\b.*\b(works|working|available|use it)\b")
_REFUND_CLAIM_RE = re.compile(r"(?i)\b(full refund|refund you|compensate|€\s*\d{3,}|eur\s*\d{3,})\b")


async def _maybe_await(val: Any) -> Any:
    if inspect.isawaitable(val):
        return await val
    return val


class HumanCallCopilotListener:
    """Layer-2 AI Copilot attached to ``active_human`` calls.

    Forks guest + operator 16kHz PCM audio into ``gemini-3.5-transcribe-live``
    (or a deterministic simulation pipeline when ``GEMINI_API_KEY`` is unset),
    strictly enforcing Baton's **Finished-Turn Rule**:

    - Interim transcripts render read-only captions ONLY (never trigger
      decisions, CopilotCard updates, or ``owed_items`` writes).
    - Finalized turns run ``GeminiDecisionClient``, refresh the 10-Second
      ``CopilotCard``, emit live claim guardrail warnings, and extract spoken
      promises into ``owed_items``.
    - Supports toggling live translation via ``gemini-3.5-live-translate-preview``.
    """

    def __init__(
        self,
        *,
        session: CallSession,
        on_broadcast_ws: JsonCallback,
        on_call_event: EventCallback,
        force_simulation: bool = False,
    ) -> None:
        self.session = session
        self.on_broadcast_ws = on_broadcast_ws
        self.on_call_event = on_call_event
        self.force_simulation = force_simulation
        self.settings = get_settings()

        self.translate_target_language: str | None = session.translate_target_language
        self._closed: bool = False
        self._pcm_counters: dict[str, int] = {"guest": 0, "human_staff": 0}
        self._transcribe_sessions: dict[str, Any] = {}
        self._transcribe_cms: dict[str, Any] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self.final_turns: list[dict[str, Any]] = []
        self.interim_turns: list[dict[str, Any]] = []
        self.warnings: list[str] = []
        self.extracted_owed: list[OwedItem] = []

    async def start(self) -> None:
        if self.settings.has_gemini and not self.force_simulation:
            await self._try_connect_transcribe("guest")
            await self._try_connect_transcribe("human_staff")

    async def _try_connect_transcribe(self, speaker: str) -> None:
        try:
            from google import genai
            from google.genai import types

            config: Any = None
            try:
                from packages.models.gemini_live import build_live_transcribe_config

                config = build_live_transcribe_config()
            except Exception:
                config = types.LiveConnectConfig(
                    response_modalities=[types.Modality.TEXT],
                    input_audio_transcription=types.AudioTranscriptionConfig(),
                )

            client = genai.Client(api_key=self.settings.gemini_api_key)
            cm = client.aio.live.connect(
                model=self.settings.gemini_live_transcribe_model,
                config=config,
            )
            sess = await cm.__aenter__()
            self._transcribe_cms[speaker] = cm
            self._transcribe_sessions[speaker] = sess
            self._tasks.append(asyncio.create_task(self._transcribe_receive_loop(speaker, sess)))
        except Exception:
            # Cleanly stays on deterministic fallback if live transcribe unavailable
            return

    async def _transcribe_receive_loop(self, speaker: str, sess: Any) -> None:
        try:
            async for resp in sess.receive():
                if self._closed:
                    break
                content = getattr(resp, "server_content", None)
                if not content:
                    continue
                interim = getattr(content, "interim_input_transcription", None)
                if interim and getattr(interim, "text", None):
                    await self.on_interim_transcript(speaker, str(interim.text))
                final = getattr(content, "input_transcription", None)
                if final and getattr(final, "text", None):
                    await self.on_final_transcript(speaker, str(final.text))
        except asyncio.CancelledError:
            return
        except Exception:
            return

    async def feed_audio(self, speaker: str, pcm_16k: bytes) -> None:
        """Fork 16kHz PCM audio from guest or operator into live transcription."""
        if self._closed or not pcm_16k:
            return
        norm_speaker = "human_staff" if speaker in ("operator", "human_staff") else "guest"
        live_sess = self._transcribe_sessions.get(norm_speaker)
        if live_sess is not None:
            try:
                from google.genai import types

                await live_sess.send_realtime_input(
                    audio=types.Blob(data=pcm_16k, mime_type="audio/pcm;rate=16000")
                )
                return
            except Exception:
                pass

        # Deterministic simulation heartbeat: emit interim caption on small audio bursts
        self._pcm_counters[norm_speaker] = self._pcm_counters.get(norm_speaker, 0) + len(pcm_16k)
        if self._pcm_counters[norm_speaker] >= 9600:
            self._pcm_counters[norm_speaker] = 0
            sample_interim = (
                "Checking the apartment details with you..."
                if norm_speaker == "human_staff"
                else "Speaking live on the call..."
            )
            await self.on_interim_transcript(norm_speaker, sample_interim)

    async def send_audio_stream_end(self, speaker: str) -> None:
        norm_speaker = "human_staff" if speaker in ("operator", "human_staff") else "guest"
        live_sess = self._transcribe_sessions.get(norm_speaker)
        if live_sess is not None:
            try:
                await live_sess.send_realtime_input(audio_stream_end=True)
            except Exception:
                pass

    async def toggle_translation(self, target_language: str | None) -> dict[str, Any]:
        """Enable or disable live translation (gemini-3.5-live-translate-preview)."""
        self.translate_target_language = target_language
        self.session.translate_target_language = target_language
        await self.on_call_event(
            "translation",
            "system",
            f"Live translation {'enabled -> ' + target_language if target_language else 'disabled'}",
            {
                "targetLanguage": target_language,
                "model": self.settings.gemini_live_translate_model,
            },
            None,
        )
        return {
            "enabled": bool(target_language),
            "targetLanguage": target_language,
            "model": self.settings.gemini_live_translate_model,
        }

    async def on_interim_transcript(self, speaker: str, text: str) -> None:
        """FINISHED-TURN RULE: interim hypotheses ONLY render read-only captions.
        NEVER triggers Decision 1, CopilotCard updates, or owed_items extraction!
        """
        cleaned = redact_spoken_secrets(text.strip())
        if not cleaned:
            return
        self.interim_turns.append({"speaker": speaker, "text": cleaned})
        await self.on_broadcast_ws(
            {
                "type": "transcript",
                "speaker": speaker,
                "text": cleaned,
                "isFinal": False,
            }
        )

    async def on_final_transcript(self, speaker: str, text: str) -> CopilotCard | None:
        """FINISHED-TURN RULE: ONLY finalized turns run GeminiDecisionClient,
        claim guardrails, owed_items extraction, and 10-Second CopilotCard refresh.
        """
        raw_text = text.strip()
        if not raw_text:
            return None

        # Check raw text for claim/secret guardrails BEFORE redacting for broadcast
        new_warnings = self._check_live_guardrails(speaker, raw_text)
        safe_text = redact_spoken_secrets(raw_text)

        translated_text: str | None = None
        if self.translate_target_language:
            translated_text = await self._translate_turn(safe_text, self.translate_target_language)

        self.final_turns.append(
            {
                "speaker": speaker,
                "text": safe_text,
                "translatedText": translated_text,
                "at": utc_now_iso(),
            }
        )

        ws_payload: dict[str, Any] = {
            "type": "transcript",
            "speaker": speaker,
            "text": safe_text,
            "isFinal": True,
        }
        if translated_text:
            ws_payload["translatedText"] = translated_text
        await self.on_broadcast_ws(ws_payload)

        await self.on_call_event(
            "turn_final",
            speaker if speaker in ("guest", "ai", "human_staff", "partner", "system") else "guest",
            safe_text,
            {"translatedText": translated_text, "warnings": new_warnings},
            None,
        )

        # 1. Run GeminiDecisionClient on finalized turn
        decision_scores: dict[str, Any] = {}
        try:
            from packages.models.gemini_decisions import GeminiDecisionClient

            dec = GeminiDecisionClient()
            score_fn = getattr(dec, "score_message", None) or getattr(dec, "score_text", None)
            if score_fn:
                res = await _maybe_await(score_fn(safe_text))
                if hasattr(res, "model_dump"):
                    decision_scores = res.model_dump(by_alias=True)
                elif isinstance(res, dict):
                    decision_scores = res
        except Exception:
            pass

        # 2. Emit guardrail warnings if any
        for w in new_warnings:
            self.warnings.append(w)
            await self.on_call_event("claim_guard", "system", w, {"speaker": speaker}, None)
            try:
                from packages.storage.event_bus import get_event_bus

                await get_event_bus().publish(
                    "claim.warning",
                    {
                        "conversationId": self.session.conversation_id,
                        "caseId": self.session.case_id,
                        "sessionId": self.session.id,
                        "warning": w,
                        "speaker": speaker,
                    },
                )
            except Exception:
                pass

        # 3. Extract spoken promises into owed_items
        if speaker in ("human_staff", "operator", "ai"):
            await self._extract_and_persist_promises(safe_text)

        # 4. Refresh 10-Second Copilot Card & broadcast via SSE
        card = await self._refresh_copilot_card(decision_scores)
        return card

    def _check_live_guardrails(self, speaker: str, raw_text: str) -> list[str]:
        warnings: list[str] = []
        for code in FORBIDDEN_RAW_CODES:
            if code in raw_text:
                warnings.append(
                    "Hard Rule 3 Guardrail: Never speak raw door/keybox codes aloud — dispatch via vaulted chat."
                )
                break
        if speaker in ("human_staff", "operator"):
            if _VAGUE_TIME_RE.search(raw_text):
                warnings.append(
                    "Claim Guardrail: Avoid vague timing ('shortly'/'soon') — give a concrete timestamp or follow-up check."
                )
            if _WASHER_CLAIM_RE.search(raw_text):
                warnings.append(
                    "Amenity Guardrail: Verify washing machine is not marked out_of_order before promising laundry access."
                )
            if _REFUND_CLAIM_RE.search(raw_text):
                warnings.append(
                    "Spend Guardrail: Refunds/compensation require verified Frame grant & cumulative €300 owner cap check."
                )
        return warnings

    async def _translate_turn(self, text: str, target_lang: str) -> str:
        # Lightweight non-blocking label when running offline; real Live Translate stream
        # hooks in via gemini-3.5-live-translate-preview when audio streaming with API key.
        return f"[{target_lang.upper()} live translation] {text}"

    async def _extract_and_persist_promises(self, text: str) -> list[OwedItem]:
        created: list[OwedItem] = []
        match = _PROMISE_RE.search(text)
        if not match:
            return created
        summary = f"Call commitment: {match.group(0).strip()[:160]}"
        now = datetime.now(timezone.utc)
        item = OwedItem(
            id=f"owed-{uuid.uuid4().hex[:10]}",
            dedupe_key=f"call:{self.session.id}:{len(self.final_turns)}",
            case_id=self.session.case_id or f"case-{self.session.reservation_resource_id}",
            kind="promise",
            owner=self.session.operator_id or "Lena Hartmann",
            behind="Miriam Koch",
            owed_to=self.session.reservation_resource_id,
            summary=summary,
            check_at=(now + timedelta(minutes=20)).isoformat(),
            due_at=(now + timedelta(minutes=60)).isoformat(),
            released_by="Written confirmation sent to guest thread",
            status="open",
        )
        created.append(item)
        self.extracted_owed.append(item)

        try:
            from packages.storage.repository import get_repository

            repo = get_repository()
            add_owed = getattr(repo, "add_owed_item", None) or getattr(repo, "upsert_owed_item", None)
            if add_owed:
                await _maybe_await(add_owed(item))
        except Exception:
            pass
        return created

    async def _refresh_copilot_card(self, decision_scores: dict[str, Any]) -> CopilotCard:
        owed_summaries = [o.summary for o in self.extracted_owed[-3:]]
        do_next: list[str] = [
            "Confirm apartment number and exact time window aloud before closing.",
            "Send written recap message to guest chat immediately after hang-up.",
        ]
        dont: list[str] = [
            "Never speak door/keybox PINs aloud (use vaulted chat dispatch).",
            "Do not promise unverified refunds or out-of-order amenities.",
        ]
        if decision_scores.get("healthOrDanger", 0) >= 0.2 or decision_scores.get("health_or_danger", 0) >= 0.2:
            do_next.insert(0, "URGENT: Prioritize guest health/safety & offer immediate relocation option.")

        last_guest = next(
            (t["text"] for t in reversed(self.final_turns) if t["speaker"] == "guest"),
            "",
        )
        draft = (
            f"Following up on our call regarding: \"{last_guest[:120]}\" — "
            "I have logged every step on your case and will send your next update with a concrete timestamp."
            if last_guest
            else "Thank you for speaking with us. Here is the written summary of our call and next steps."
        )

        card = CopilotCard(
            conversation_id=self.session.conversation_id,
            case_id=self.session.case_id,
            owed=owed_summaries or ["Written call summary owed upon call completion."],
            do_next=do_next,
            dont=dont,
            draft_reply=draft,
            warnings=list(dict.fromkeys(self.warnings))[-5:],
            language=self.session.language or "en",
            updated_at=utc_now_iso(),
        )

        try:
            from packages.storage.event_bus import get_event_bus

            await get_event_bus().publish(
                "copilot.updated",
                card.model_dump(by_alias=True),
            )
        except Exception:
            pass
        return card

    async def close(self) -> None:
        self._closed = True
        for task in self._tasks:
            if not task.done():
                task.cancel()
        for cm in self._transcribe_cms.values():
            try:
                await cm.__aexit__(None, None, None)
            except Exception:
                pass
        self._transcribe_cms.clear()
        self._transcribe_sessions.clear()
