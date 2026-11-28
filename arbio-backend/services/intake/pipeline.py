from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from pathlib import Path
from typing import Any

from packages.config import get_settings
from packages.domain.models import (
    CaseRecord,
    CaseTimelineItem,
    ChatMessage,
    ClaimCheckResult,
    Conversation,
    CopilotCard,
    DecisionScores,
    MessageAttachment,
    OcelEvent,
    Reservation,
    utc_now_iso,
)
from packages.models.gemini_audio import GeminiAudioClient
from packages.models.gemini_decisions import GeminiDecisionClient
from packages.models.gemini_interactions import GeminiInteractionsClient
from packages.storage.event_bus import SSEEventBus, get_event_bus
from packages.storage.repository import BatonRepository, get_repository
from services.inheritance.resolver import InheritanceResolver, scrub_raw_credentials
from services.runtime.agent_loop import RuntimeAgentLoop
from services.runtime.case_file import CaseFileBuilder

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

# Strict extension allowlist to eliminate path traversal / arbitrary executable upload risks
_SAFE_IMAGE_EXTS: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
_SAFE_AUDIO_EXTS: dict[str, str] = {
    "audio/webm": ".webm",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
}
_ALLOWED_EXTS: frozenset[str] = frozenset(
    set(_SAFE_IMAGE_EXTS.values()) | set(_SAFE_AUDIO_EXTS.values()) | {".pdf", ".txt"}
)


def _safe_extension(filename: str | None, mime_type: str | None, default_ext: str) -> str:
    mt = (mime_type or "").split(";")[0].strip().lower()
    if mt in _SAFE_IMAGE_EXTS:
        return _SAFE_IMAGE_EXTS[mt]
    if mt in _SAFE_AUDIO_EXTS:
        return _SAFE_AUDIO_EXTS[mt]
    if filename:
        # Take only final suffix of basename; never trust directory segments
        ext = Path(Path(filename).name).suffix.lower()
        if ext in _ALLOWED_EXTS:
            return ext
    return default_ext


def _save_upload_bytes(
    data: bytes,
    *,
    filename: str | None,
    mime_type: str | None,
    subdir: str = "",
    file_stem: str | None = None,
    default_ext: str = ".bin",
) -> tuple[Path, str, str]:
    """Safely save upload bytes under settings.resolved_upload_dir using a UUID filename.

    Guarantees zero path traversal via strict allowlisted subdir/extension and
    ``Path.is_relative_to`` confinement check.
    """
    settings = get_settings()
    base_dir = settings.resolved_upload_dir.resolve()
    safe_subdir = ""
    if subdir:
        cleaned = subdir.strip("/\\")
        if cleaned in ("audio", "images", "documents", "keyframes"):
            safe_subdir = cleaned

    target_dir = (base_dir / safe_subdir).resolve() if safe_subdir else base_dir
    if not target_dir.is_relative_to(base_dir):
        raise ValueError("Invalid upload target directory")
    target_dir.mkdir(parents=True, exist_ok=True)

    ext = _safe_extension(filename, mime_type, default_ext)
    stem = (file_stem or uuid.uuid4().hex).replace("/", "").replace("\\", "").replace("..", "")
    safe_name = f"{stem}{ext}"
    full_path = (target_dir / safe_name).resolve()
    if not full_path.is_relative_to(base_dir):
        raise ValueError("Upload path escaped upload root")

    full_path.write_bytes(data)
    rel_posix = full_path.relative_to(base_dir).as_posix()
    return full_path, f"/api/v1/uploads/{rel_posix}", safe_name


def _choose_on_shift_human(city: str, current_speaker: str | None = None) -> str:
    if current_speaker and current_speaker != "agent":
        return current_speaker
    city_low = (city or "").lower()
    if "wien" in city_low or "vienna" in city_low:
        return "Marek Nowak"
    return "Lena Hartmann"


def _build_hr1_safety_notice(city: str, language: str, assigned_human: str) -> str:
    """Deterministic HR1 emergency holding notice with local emergency numbers (zero LLM drift)."""
    is_vienna = "wien" in (city or "").lower() or "vienna" in (city or "").lower()
    emergency_num = "122 / 144 / 112" if is_vienna else "112"
    lang = (language or "en").lower()

    if lang.startswith("de"):
        return (
            f"Ihre Sicherheit und Gesundheit haben sofort oberste Priorität. "
            f"Bei akuten Beschwerden, Atemnot, Gasgeruch oder Gefahr rufen Sie bitte umgehend "
            f"den lokalen Notruf {emergency_num} an. "
            f"{assigned_human} aus unserem Bereitschaftsteam übernimmt Ihren Fall ab sofort persönlich "
            f"und meldet sich direkt bei Ihnen. Niemand betritt das Apartment ohne Ihre ausdrückliche Zustimmung."
        )
    if lang.startswith("fr"):
        return (
            f"Votre santé et votre sécurité sont notre priorité absolue. "
            f"En cas d'urgence médicale, de difficultés respiratoires ou de danger, appelez immédiatement "
            f"le numéro d'urgence local {emergency_num}. "
            f"{assigned_human} de notre équipe humaine prend immédiatement le relais de votre dossier "
            f"et vous contacte directement. Personne n'entrera dans l'appartement sans votre accord."
        )
    if lang.startswith("it"):
        return (
            f"La tua salute e sicurezza hanno la massima priorità. "
            f"In caso di emergenza medica, difficoltà respiratorie o pericolo, chiama subito il numero "
            f"di emergenza locale {emergency_num}. "
            f"{assigned_human} del nostro team sta prendendo in carico personalmente il tuo caso adesso "
            f"e nessuno entrerà nell'appartamento senza il tuo consenso."
        )
    return (
        f"Your health and safety come first. If you are experiencing medical symptoms, trouble breathing, "
        f"or any immediate danger, please call local emergency services ({emergency_num}) right away. "
        f"{assigned_human} from our human operations team is taking over your conversation immediately "
        f"and will follow up directly. No one will enter the apartment without your explicit consent."
    )


class IntakePipeline:
    """Unified Baton Intake Pipeline for guest text, photos, voice notes, human replies, and Copilot drafts."""

    def __init__(
        self,
        *,
        repo: BatonRepository | None = None,
        event_bus: SSEEventBus | None = None,
        inheritance: InheritanceResolver | None = None,
        decisions: GeminiDecisionClient | None = None,
        interactions: GeminiInteractionsClient | None = None,
        audio: GeminiAudioClient | None = None,
        interceptor: Any | None = None,
        agent_loop: RuntimeAgentLoop | None = None,
        case_file_builder: CaseFileBuilder | None = None,
    ) -> None:
        self._repo = repo
        self._event_bus = event_bus
        self._inheritance = inheritance or InheritanceResolver()
        self._decisions = decisions or GeminiDecisionClient()
        self._interactions = interactions or GeminiInteractionsClient()
        self._audio = audio or GeminiAudioClient()
        self._interceptor = interceptor
        self._case_file_builder = case_file_builder or CaseFileBuilder()
        self._agent_loop = agent_loop

    def _get_repo(self) -> BatonRepository:
        if self._repo is None:
            self._repo = get_repository()
        return self._repo

    def _get_event_bus(self) -> SSEEventBus:
        if self._event_bus is None:
            self._event_bus = get_event_bus()
        return self._event_bus

    def _get_interceptor(self) -> Any:
        if self._interceptor is None:
            from services.interceptor.outbound import OutboundInterceptor

            self._interceptor = OutboundInterceptor()
        return self._interceptor

    def _get_agent_loop(self) -> RuntimeAgentLoop:
        if self._agent_loop is None:
            self._agent_loop = RuntimeAgentLoop(
                repo=self._get_repo(),
                event_bus=self._get_event_bus(),
                inheritance=self._inheritance,
                interceptor=self._get_interceptor(),
                interactions=self._interactions,
                case_file_builder=self._case_file_builder,
            )
        return self._agent_loop

    async def _find_or_create_conversation(
        self, repo: BatonRepository, reservation: Reservation
    ) -> Conversation:
        conv = await repo.get_conversation_by_reservation(reservation.resource_id)
        if conv is not None:
            return conv
        conv = Conversation(
            id=f"conv-{uuid.uuid4().hex[:10]}",
            reservation_resource_id=reservation.resource_id,
            channel=reservation.channel_name or "direct",
            recipient_name=reservation.guest.full_name,
            has_unread_messages=True,
            speaker="agent",
            latest_activity_at=utc_now_iso(),
            messages=[],
        )
        await repo.upsert_conversation(conv)
        return conv

    def _process_raw_attachments(
        self, attachments_raw: list[dict[str, Any]] | None
    ) -> tuple[list[MessageAttachment], list[dict[str, Any]], bytes | None]:
        saved_attachments: list[MessageAttachment] = []
        decision_images: list[dict[str, Any]] = []
        audio_bytes_first: bytes | None = None

        for raw in attachments_raw or []:
            if not isinstance(raw, dict):
                continue
            mime = str(raw.get("mimeType") or raw.get("mime_type") or "application/octet-stream")
            orig_name = raw.get("filename") or raw.get("name")
            kind = str(raw.get("kind") or ("audio" if mime.startswith("audio/") else "image"))
            if kind not in ("image", "audio", "video_keyframe", "document"):
                kind = "image" if mime.startswith("image/") else ("audio" if mime.startswith("audio/") else "document")

            url = raw.get("url")
            raw_bytes: bytes | None = None
            if isinstance(raw.get("bytes"), (bytes, bytearray)):
                raw_bytes = bytes(raw["bytes"])
            elif raw.get("dataBase64") or raw.get("data_base64") or raw.get("data"):
                b64_val = raw.get("dataBase64") or raw.get("data_base64") or raw.get("data")
                if isinstance(b64_val, (bytes, bytearray)):
                    raw_bytes = bytes(b64_val)
                elif isinstance(b64_val, str) and b64_val.strip():
                    payload = b64_val.split(",", 1)[1] if b64_val.startswith("data:") and "," in b64_val else b64_val
                    try:
                        raw_bytes = base64.b64decode(payload, validate=False)
                    except Exception:
                        raw_bytes = None

            safe_filename = str(orig_name) if orig_name else None
            if raw_bytes is not None and not url:
                subdir = "audio" if kind == "audio" else ("images" if kind in ("image", "video_keyframe") else "documents")
                default_ext = ".webm" if kind == "audio" else (".jpg" if kind in ("image", "video_keyframe") else ".txt")
                _, url, safe_filename = _save_upload_bytes(
                    raw_bytes,
                    filename=safe_filename,
                    mime_type=mime,
                    subdir=subdir,
                    default_ext=default_ext,
                )

            att_id = str(raw.get("id") or f"att-{uuid.uuid4().hex[:10]}")
            att = MessageAttachment(
                id=att_id,
                kind=kind,  # type: ignore[arg-type]
                url=str(url or ""),
                mime_type=mime,
                filename=safe_filename,
                duration_ms=raw.get("durationMs") or raw.get("duration_ms"),
                transcript=raw.get("transcript"),
                metadata=dict(raw.get("metadata") or {}),
            )
            saved_attachments.append(att)

            if kind in ("image", "video_keyframe"):
                img_entry: dict[str, Any] = {
                    "mime_type": mime,
                    "filename": safe_filename or "",
                    "url": att.url,
                    "metadata": att.metadata,
                }
                if raw_bytes is not None:
                    img_entry["data"] = raw_bytes
                decision_images.append(img_entry)
            elif kind == "audio" and raw_bytes is not None and audio_bytes_first is None:
                audio_bytes_first = raw_bytes

        return saved_attachments, decision_images, audio_bytes_first

    async def _open_or_escalate_case(
        self,
        *,
        repo: BatonRepository,
        reservation: Reservation,
        city: str,
        incoming_msg: ChatMessage,
        decision_scores: DecisionScores,
        assigned_human: str,
        urgent: bool,
    ) -> CaseRecord:
        existing = await repo.get_case_by_reservation(reservation.resource_id)
        now = utc_now_iso()
        if existing is not None:
            updates: dict[str, Any] = {
                "updated_at": now,
                "accountable_lead": assigned_human,
                "file_version": existing.file_version + 1,
            }
            if urgent:
                updates["priority"] = "urgent"
                updates["status"] = "open"
                updates["sla_label"] = "Urgent · Immediate"
            timeline = list(existing.timeline)
            timeline.append(
                CaseTimelineItem(
                    id=f"tl-{uuid.uuid4().hex[:8]}",
                    at=now,
                    actor="Baton Escalation Gate",
                    kind="system",
                    text=(
                        f"Escalated to {assigned_human} "
                        f"(health_or_danger={decision_scores.health_or_danger:.2f}, "
                        f"human_requested={decision_scores.human_requested:.2f})."
                    ),
                )
            )
            updates["timeline"] = timeline
            updated = existing.model_copy(update=updates)
            return await repo.upsert_case(updated)

        safety_checks: list[str] = []
        if decision_scores.health_or_danger >= 0.20:
            safety_checks.append("HR1: Emergency number provided; human takeover active")
        if decision_scores.entry_restriction >= 0.50:
            safety_checks.append("HR2: Guest entry restriction detected; attended consent required")

        behind = "Miriam Koch" if assigned_human != "Miriam Koch" else "Lena Hartmann"
        new_case = CaseRecord(
            id=f"case-{uuid.uuid4().hex[:8]}",
            title=(
                f"URGENT · {reservation.listing_name or reservation.unit_resource_id}: "
                f"{decision_scores.situation_type.replace('_', ' ').title()}"
                if urgent
                else f"{reservation.listing_name or reservation.unit_resource_id}: Guest escalation"
            ),
            summary=_scrub_text(incoming_msg.body[:260]),
            scope="reservation",
            priority="urgent" if urgent else "high",
            status="open",
            city=city or "Berlin",
            unit_resource_ids=[reservation.unit_resource_id],
            reservation_resource_ids=[reservation.resource_id],
            owner_team="Guest Communication",
            accountable_lead=assigned_human,
            behind_person=behind,
            sla_label="Urgent · Immediate" if urgent else "High · Within 1h",
            guest_facing_status=f"Escalated to {assigned_human} (human operations)",
            safety_checks=safety_checks,
            timeline=[
                CaseTimelineItem(
                    id=f"tl-{uuid.uuid4().hex[:8]}",
                    at=now,
                    actor=reservation.guest.full_name,
                    kind="guest",
                    text=_scrub_text(incoming_msg.body[:200]),
                ),
                CaseTimelineItem(
                    id=f"tl-{uuid.uuid4().hex[:8]}",
                    at=now,
                    actor="Baton Escalation Gate",
                    kind="system",
                    text=f"Speaker locked to {assigned_human}; Layer-2 Copilot card generated.",
                ),
            ],
        )
        return await repo.upsert_case(new_case)

    async def handle_guest_message(
        self,
        reservation_id: str,
        body: str,
        attachments_raw: list[dict[str, Any]] | None = None,
        modality: str = "text",
    ) -> dict[str, Any]:
        """Process an inbound guest message (text, photo, or voice-note transcript) end-to-end."""
        repo = self._get_repo()
        bus = self._get_event_bus()

        # 1. Validate reservation exists
        reservation = await repo.get_reservation(reservation_id)
        if reservation is None:
            raise KeyError(f"Reservation not found: {reservation_id}")

        # 2. Save any uploaded attachments safely with UUID filenames
        attachments, decision_images, audio_bytes = self._process_raw_attachments(attachments_raw)
        effective_modality = modality
        if effective_modality == "text" and any(a.kind == "image" for a in attachments):
            effective_modality = "photo"

        # 3. Find or create conversation and persist incoming message
        conversation = await self._find_or_create_conversation(repo, reservation)
        incoming_msg = ChatMessage(
            id=f"msg-{uuid.uuid4().hex[:10]}",
            conversation_id=conversation.id,
            reservation_resource_id=reservation_id,
            body=body,
            is_incoming=True,
            direction="incoming",
            modality=effective_modality,  # type: ignore[arg-type]
            author_kind="guest",
            sent_by=None,
            language=reservation.guest.preferred_language,
            attachments=attachments,
            delivery_status="delivered",
            sent_at=utc_now_iso(),
            delivered_at=utc_now_iso(),
        )
        incoming_msg = await repo.add_message(incoming_msg)
        # Refresh conversation handle after add_message
        conversation = await repo.get_conversation(conversation.id) or conversation

        # Log GuestMessage OCEL event (HR3 scrubbed inside repo.log_ocel + scrub_object_for_log)
        existing_case = await repo.get_case_by_reservation(reservation_id)
        await repo.log_ocel(
            OcelEvent(
                event_type="GuestMessage",
                actor="guest",
                modality=effective_modality,
                case_id=existing_case.id if existing_case else "",
                reservation_id=reservation_id,
                unit_id=reservation.unit_resource_id,
                object_types=["reservation", "conversation", "message"],
                object_ids=[reservation_id, conversation.id, incoming_msg.id],
                data=_scrub_obj(
                    {
                        "messageId": incoming_msg.id,
                        "modality": effective_modality,
                        "attachmentCount": len(attachments),
                        "language": reservation.guest.preferred_language,
                    }
                ),
            )
        )
        await bus.publish(
            "message.created",
            {
                "conversationId": conversation.id,
                "reservationId": reservation_id,
                "message": incoming_msg.model_dump(by_alias=True),
            },
        )
        t_intake = time.perf_counter()
        await bus.publish(
            "agent.activity",
            {
                "reservationId": reservation_id,
                "conversationId": conversation.id,
                "stepId": "intake_score",
                "phase": "intake",
                "label": "Reviewing stay details & intent",
                "status": "running",
            },
        )

        # 4. Run 4-layer InheritanceResolver + batched GeminiDecisionClient
        resolved = await self._inheritance.resolve_from_repo(
            repo=repo,
            unit_id=reservation.unit_resource_id,
            audience="guest",
        )
        decision_scores = await self._decisions.score_inbound_message(
            body,
            images=decision_images or None,
            audio_bytes=audio_bytes,
            repo=repo,
            case_id=existing_case.id if existing_case else "",
            reservation_id=reservation_id,
            language=reservation.guest.preferred_language,
        )
        await bus.publish(
            "agent.activity",
            {
                "reservationId": reservation_id,
                "conversationId": conversation.id,
                "stepId": "intake_score",
                "phase": "intake",
                "label": "Reviewed stay details & intent",
                "status": "done",
                "detail": resolved.unit_name,
                "durationMs": max(1, int((time.perf_counter() - t_intake) * 1000)),
            },
        )

        # Attach decision_scores to incoming message and persist
        incoming_msg = incoming_msg.model_copy(update={"decision_scores": decision_scores})
        incoming_msg = await repo.add_message(incoming_msg)

        # 5. Escalation Gate
        is_health_danger = decision_scores.health_or_danger >= 0.20
        is_human_req = decision_scores.human_requested >= 0.85
        human_holds_speaker = conversation.speaker != "agent"

        if is_health_danger or is_human_req or human_holds_speaker:
            assigned_human = _choose_on_shift_human(
                resolved.city_name,
                current_speaker=conversation.speaker if human_holds_speaker else None,
            )
            conversation.speaker = assigned_human
            conversation.latest_activity_at = utc_now_iso()
            await repo.upsert_conversation(conversation)

            case = await self._open_or_escalate_case(
                repo=repo,
                reservation=reservation,
                city=resolved.city_name,
                incoming_msg=incoming_msg,
                decision_scores=decision_scores,
                assigned_human=assigned_human,
                urgent=is_health_danger or is_human_req,
            )

            # HR1: Persist & broadcast deterministic safety holding notice IMMEDIATELY
            # BEFORE generating the LLM CopilotCard so guests see emergency numbers (<200ms).
            safety_msg: ChatMessage | None = None
            safety_claim_check = ClaimCheckResult(passed=True)
            if is_health_danger:
                safety_text = _build_hr1_safety_notice(
                    city=resolved.city_name,
                    language=reservation.guest.preferred_language,
                    assigned_human=assigned_human,
                )
                safety_msg = ChatMessage(
                    id=f"msg-{uuid.uuid4().hex[:10]}",
                    conversation_id=conversation.id,
                    reservation_resource_id=reservation_id,
                    body=safety_text,
                    is_incoming=False,
                    direction="outgoing",
                    modality="text",
                    author_kind="system",
                    sent_by="Arbio Safety Desk",
                    language=reservation.guest.preferred_language,
                    claim_check=safety_claim_check,
                    delivery_status="delivered",
                    sent_at=utc_now_iso(),
                    delivered_at=utc_now_iso(),
                )
                safety_msg = await repo.add_message(safety_msg)
                await repo.log_ocel(
                    OcelEvent(
                        event_type="SafetyHoldingNoticeSent",
                        actor="system",
                        modality=effective_modality,
                        case_id=case.id,
                        reservation_id=reservation_id,
                        unit_id=reservation.unit_resource_id,
                        object_types=["reservation", "conversation", "case", "message"],
                        object_ids=[reservation_id, conversation.id, case.id, safety_msg.id],
                        data={
                            "assignedHuman": assigned_human,
                            "healthOrDanger": decision_scores.health_or_danger,
                            "city": resolved.city_name,
                        },
                    )
                )
                await bus.publish(
                    "message.created",
                    {
                        "conversationId": conversation.id,
                        "reservationId": reservation_id,
                        "message": safety_msg.model_dump(by_alias=True),
                    },
                )
                await bus.publish(
                    "agent.activity",
                    {
                        "reservationId": reservation_id,
                        "conversationId": conversation.id,
                        "stepId": "complete",
                        "phase": "complete",
                        "label": f"Safety notice sent · Escalated to {assigned_human}",
                        "status": "done",
                    },
                )

            # Generate Layer-2 CopilotCard for human ops (DO NOT auto-send medical/unsafe advice)
            copilot_card = await self.generate_copilot_draft(conversation.id)

            conversation = await repo.get_conversation(conversation.id) or conversation
            if not is_health_danger:
                await bus.publish(
                    "agent.activity",
                    {
                        "reservationId": reservation_id,
                        "conversationId": conversation.id,
                        "stepId": "complete",
                        "phase": "complete",
                        "label": f"Handed over to {assigned_human}",
                        "status": "done",
                    },
                )
            await bus.publish("conversation.updated", conversation.model_dump(by_alias=True))
            await bus.publish("case.updated", case.model_dump(by_alias=True))
            return {
                "guestMessage": incoming_msg,
                "aiReply": safety_msg,
                "case": case,
                "decisionScores": decision_scores,
                "claimCheck": safety_claim_check,
                "copilotCard": copilot_card,
                "escalatedToHuman": True,
            }

        # 6. No-action-needed gate (e.g. Reto's "Danke, war super!")
        if decision_scores.needs_action < 0.20:
            await repo.log_ocel(
                OcelEvent(
                    event_type="GuestMessageNoActionNeeded",
                    actor="agent",
                    modality=effective_modality,
                    case_id=existing_case.id if existing_case else "",
                    reservation_id=reservation_id,
                    unit_id=reservation.unit_resource_id,
                    object_types=["reservation", "conversation", "message"],
                    object_ids=[reservation_id, conversation.id, incoming_msg.id],
                    data={
                        "needsAction": decision_scores.needs_action,
                        "situationType": decision_scores.situation_type,
                    },
                )
            )
            conversation.has_unread_messages = False
            conversation.latest_activity_at = utc_now_iso()
            await repo.upsert_conversation(conversation)
            await bus.publish(
                "agent.activity",
                {
                    "reservationId": reservation_id,
                    "conversationId": conversation.id,
                    "stepId": "complete",
                    "phase": "complete",
                    "label": "No reply needed",
                    "status": "done",
                },
            )
            await bus.publish("conversation.updated", conversation.model_dump(by_alias=True))
            return {
                "guestMessage": incoming_msg,
                "aiReply": None,
                "case": existing_case,
                "decisionScores": decision_scores,
                "claimCheck": ClaimCheckResult(passed=True),
                "escalatedToHuman": False,
            }

        # 7. Agent holds speaker lock -> run serial RuntimeAgentLoop
        loop_res = await self._get_agent_loop().run_guest_turn(
            reservation_id=reservation_id,
            conversation=conversation,
            incoming_msg=incoming_msg,
            decision_scores=decision_scores,
            case=existing_case,
        )
        return {
            "guestMessage": incoming_msg,
            "aiReply": loop_res["aiReply"],
            "case": loop_res["case"],
            "decisionScores": decision_scores,
            "claimCheck": loop_res["claimCheck"],
            "copilotCard": loop_res.get("copilotCard"),
            "escalatedToHuman": bool(loop_res.get("escalatedToHuman", False)),
        }

    async def handle_voice_note(
        self,
        reservation_id: str,
        audio_bytes: bytes,
        filename: str,
        mime_type: str = "audio/webm",
        want_audio_reply: bool = False,
        transcript_hint: str | None = None,
    ) -> dict[str, Any]:
        """Ingest an async guest voice note: save audio -> transcribe -> run intake pipeline -> optional TTS."""
        repo = self._get_repo()
        bus = self._get_event_bus()

        reservation = await repo.get_reservation(reservation_id)
        if reservation is None:
            raise KeyError(f"Reservation not found: {reservation_id}")

        # 1. Save raw audio file safely to upload_dir/audio/<uuid>.<ext>
        _, audio_url, safe_audio_name = _save_upload_bytes(
            audio_bytes,
            filename=filename,
            mime_type=mime_type,
            subdir="audio",
            default_ext=".webm",
        )

        # 2. Transcribe via GeminiAudioClient
        tx_res = await self._audio.transcribe_audio(
            audio_bytes,
            mime_type=mime_type,
            language_hints=[reservation.guest.preferred_language],
            fallback_hint=transcript_hint,
            repo=repo,
            reservation_id=reservation_id,
        )
        transcript = str(tx_res.get("transcript") or "").strip()

        # 3. Feed transcript + saved audio attachment into handle_guest_message
        attachment_raw = {
            "id": f"att-{uuid.uuid4().hex[:10]}",
            "kind": "audio",
            "url": audio_url,
            "mimeType": mime_type,
            "filename": safe_audio_name,
            "bytes": audio_bytes,
            "transcript": transcript,
        }
        result = await self.handle_guest_message(
            reservation_id=reservation_id,
            body=transcript,
            attachments_raw=[attachment_raw],
            modality="voice_note",
        )

        # 4. Optional TTS synthesis for Claim-Check-approved aiReply (HR3 scrubbed!)
        ai_audio_url: str | None = None
        ai_reply: ChatMessage | None = result.get("aiReply")
        if want_audio_reply and ai_reply is not None and ai_reply.body.strip():
            # Hard Rule 3: NEVER speak raw credentials in TTS output
            spoken_safe_text = _scrub_text(ai_reply.body)
            wav_bytes, tts_mime = await self._audio.synthesize_tts(
                spoken_safe_text,
                repo=repo,
                case_id=result["case"].id if result.get("case") else "",
                reservation_id=reservation_id,
            )
            _, ai_audio_url, wav_filename = _save_upload_bytes(
                wav_bytes,
                filename=f"{ai_reply.id}.wav",
                mime_type=tts_mime,
                subdir="audio",
                file_stem=ai_reply.id,
                default_ext=".wav",
            )
            tts_attachment = MessageAttachment(
                id=f"att-{uuid.uuid4().hex[:10]}",
                kind="audio",
                url=ai_audio_url,
                mime_type=tts_mime,
                filename=wav_filename,
                transcript=spoken_safe_text,
            )
            updated_attachments = [*ai_reply.attachments, tts_attachment]
            ai_reply = ai_reply.model_copy(update={"attachments": updated_attachments})
            ai_reply = await repo.add_message(ai_reply)
            result["aiReply"] = ai_reply

            await bus.publish(
                "message.created",
                {
                    "conversationId": ai_reply.conversation_id,
                    "reservationId": reservation_id,
                    "message": ai_reply.model_dump(by_alias=True),
                },
            )

        return {
            "guestMessage": result["guestMessage"],
            "transcript": transcript,
            "aiReply": result.get("aiReply"),
            "aiAudioUrl": ai_audio_url,
            "decisionScores": result["decisionScores"],
            "claimCheck": result["claimCheck"],
            "case": result.get("case"),
            "copilotCard": result.get("copilotCard"),
            "escalatedToHuman": result.get("escalatedToHuman", False),
        }

    async def handle_human_reply(
        self,
        conversation_id: str,
        body: str,
        sender_name: str = "Lena Hartmann",
    ) -> dict[str, Any]:
        """Process an outbound reply written by a human operator in /inbox.

        - Hard-blocks HR3 raw credential leaks & HR8 cross-guest/internal leaks.
        - Surfaces warnings[] on unbacked claims WITHOUT blocking human send.
        - Extracts human promises into Postgres/Memory owed_items.
        - Updates conversation.speaker = sender_name, persists message + OCEL + SSE.
        """
        repo = self._get_repo()
        bus = self._get_event_bus()

        conversation = await repo.get_conversation(conversation_id)
        if conversation is None:
            raise KeyError(f"Conversation not found: {conversation_id}")

        reservation = await repo.get_reservation(conversation.reservation_resource_id)
        case = await repo.get_case_by_reservation(conversation.reservation_resource_id)
        unit_id = reservation.unit_resource_id if reservation else None

        interceptor = self._get_interceptor()
        final_body, claim_check = await interceptor.check_and_prepare(
            body=body,
            reservation_id=conversation.reservation_resource_id,
            case_id=case.id if case else None,
            mode="human",
            repo=repo,
            unit_id=unit_id,
            extract_promises=True,
            decision_client=self._decisions,
        )

        # Hard-block only on HR3/HR8 violations
        if claim_check.blocked:
            await bus.publish(
                "claim.warning",
                {
                    "conversationId": conversation.id,
                    "caseId": case.id if case else None,
                    "blocked": True,
                    "senderName": sender_name,
                    "refusedReasons": list(claim_check.refused_reasons),
                    "warnings": list(claim_check.warnings),
                },
            )
            return {
                "blocked": True,
                "message": None,
                "conversation": conversation,
                "claimCheck": claim_check,
                "warnings": list(claim_check.warnings),
                "refusedReasons": list(claim_check.refused_reasons),
            }

        # If human reply had non-blocking warnings AND extracted promises, still record promises in ledger
        if not claim_check.passed and claim_check.extracted_promises and case is not None:
            if hasattr(interceptor, "_record_promises"):
                await interceptor._record_promises(
                    repo,
                    case.id,
                    conversation.reservation_resource_id,
                    claim_check.extracted_promises,
                )

        outgoing_msg = ChatMessage(
            id=f"msg-{uuid.uuid4().hex[:10]}",
            conversation_id=conversation.id,
            reservation_resource_id=conversation.reservation_resource_id,
            body=final_body,
            is_incoming=False,
            direction="outgoing",
            modality="text",
            author_kind="human_staff",
            sent_by=sender_name,
            language=reservation.guest.preferred_language if reservation else "en",
            claim_check=claim_check,
            delivery_status="delivered",
            sent_at=utc_now_iso(),
            delivered_at=utc_now_iso(),
        )
        outgoing_msg = await repo.add_message(outgoing_msg)

        conversation = await repo.get_conversation(conversation.id) or conversation
        conversation.speaker = sender_name
        conversation.has_unread_messages = False
        conversation.latest_activity_at = outgoing_msg.sent_at
        await repo.upsert_conversation(conversation)

        await repo.log_ocel(
            OcelEvent(
                event_type="HumanReplySent",
                actor=sender_name,
                modality="text",
                case_id=case.id if case else "",
                reservation_id=conversation.reservation_resource_id,
                unit_id=unit_id or "",
                object_types=["reservation", "conversation", "message"],
                object_ids=[conversation.reservation_resource_id, conversation.id, outgoing_msg.id],
                data=_scrub_obj(
                    {
                        "messageId": outgoing_msg.id,
                        "senderName": sender_name,
                        "claimPassed": claim_check.passed,
                        "warnings": list(claim_check.warnings),
                        "vaultHandlesSwapped": list(claim_check.vault_handles_swapped),
                        "promiseCount": len(claim_check.extracted_promises),
                    }
                ),
            )
        )

        await bus.publish(
            "message.created",
            {
                "conversationId": conversation.id,
                "reservationId": conversation.reservation_resource_id,
                "message": outgoing_msg.model_dump(by_alias=True),
            },
        )
        await bus.publish("conversation.updated", conversation.model_dump(by_alias=True))
        if claim_check.warnings:
            await bus.publish(
                "claim.warning",
                {
                    "conversationId": conversation.id,
                    "caseId": case.id if case else None,
                    "blocked": False,
                    "senderName": sender_name,
                    "warnings": list(claim_check.warnings),
                },
            )

        return {
            "blocked": False,
            "message": outgoing_msg,
            "conversation": conversation,
            "claimCheck": claim_check,
            "warnings": list(claim_check.warnings),
        }

    async def generate_copilot_draft(self, conversation_id: str) -> CopilotCard:
        """Generate a live Layer-2 Staff CopilotCard (Owed / Do next / Don't + draft reply)."""
        repo = self._get_repo()
        bus = self._get_event_bus()

        conversation = await repo.get_conversation(conversation_id)
        if conversation is None:
            raise KeyError(f"Conversation not found: {conversation_id}")

        reservation = await repo.get_reservation(conversation.reservation_resource_id)
        if reservation is None:
            raise KeyError(f"Reservation not found: {conversation.reservation_resource_id}")

        case = await repo.get_case_by_reservation(reservation.resource_id)
        resolved = await self._inheritance.resolve_from_repo(
            repo=repo,
            unit_id=reservation.unit_resource_id,
            audience="staff",
        )
        smart_locks = await repo.list_smart_locks()
        field_jobs = await repo.list_jobs(unit_id=reservation.unit_resource_id)
        owed_items = await repo.list_owed_items(case_id=case.id if case else None)
        guest_consents = await repo.list_guest_consents(rsv_id=reservation.resource_id)
        facts = await repo.get_facts_for_subject(reservation.unit_resource_id, include_disputed=True)

        staff_case_file = self._case_file_builder.build(
            resolved_context=resolved,
            reservation=reservation,
            audience="staff",
            case=case,
            conversation=conversation,
            smart_locks=smart_locks,
            field_jobs=field_jobs,
            owed_items=owed_items,
            guest_consents=guest_consents,
            facts=facts,
        )

        case_context = {
            "case_id": case.id if case else "",
            "reservation_id": reservation.resource_id,
            "unit_id": reservation.unit_resource_id,
            "unit_name": resolved.unit_name,
            "city": resolved.city_name,
            "building_systems": resolved.building_systems,
            "owner_rule": resolved.owner_rule.model_dump(by_alias=True) if resolved.owner_rule else None,
            "amenities": staff_case_file.structured.get("unit", {}).get("amenities", []),
            "smart_locks": staff_case_file.structured.get("smartLocks", []),
            "open_owed_items": staff_case_file.structured.get("openOwedItems", []),
            "disputed_attributes": staff_case_file.structured.get("disputedAttributes", []),
            "case_summary": staff_case_file.structured.get("case"),
        }
        history = [m.model_dump(by_alias=True) for m in conversation.messages[-10:]]
        draft_data = await self._interactions.generate_copilot_draft(
            case_context=case_context,
            conversation_history=history,
            language=reservation.guest.preferred_language,
            repo=repo,
        )

        # Merge live open OwedItems & disputed/out-of-order warnings cleanly
        owed_list = list(draft_data.get("owed") or [])
        for item in owed_items:
            if item.status in ("open", "at_risk"):
                line = f"{item.summary} (owner: {item.owner}, due: {item.due_at})"
                if line not in owed_list:
                    owed_list.insert(0, line)

        warnings_list = list(draft_data.get("warnings") or [])
        for d in staff_case_file.disputed_facts:
            w = f"DISPUTED FACT ({d['attribute']}): Do not assert until verified."
            if w not in warnings_list:
                warnings_list.append(w)
        for am in staff_case_file.structured.get("unit", {}).get("amenities", []):
            if str(am.get("status", "")).lower() in ("out_of_order", "broken", "unavailable"):
                w = f"Amenity '{am.get('name')}' is {am.get('status')} — do not tell guest it is working."
                if w not in warnings_list:
                    warnings_list.append(w)

        card = CopilotCard(
            conversation_id=conversation.id,
            case_id=case.id if case else None,
            owed=[_scrub_text(x) for x in owed_list],
            do_next=[_scrub_text(x) for x in (draft_data.get("do_next") or [])],
            dont=[_scrub_text(x) for x in (draft_data.get("dont") or [])],
            draft_reply=_scrub_text(str(draft_data.get("draft_reply") or "")),
            warnings=[_scrub_text(x) for x in warnings_list],
            language=reservation.guest.preferred_language,
            updated_at=utc_now_iso(),
        )

        if case is not None:
            updated_case = case.model_copy(
                update={
                    "ai_draft_reply": card.draft_reply,
                    "updated_at": utc_now_iso(),
                }
            )
            updated_case = await repo.upsert_case(updated_case)
            await bus.publish("case.updated", updated_case.model_dump(by_alias=True))

        await bus.publish("copilot.updated", card.model_dump(by_alias=True))
        return card


_DEFAULT_INTAKE_PIPELINE: IntakePipeline | None = None


def get_intake_pipeline() -> IntakePipeline:
    global _DEFAULT_INTAKE_PIPELINE
    if _DEFAULT_INTAKE_PIPELINE is None:
        _DEFAULT_INTAKE_PIPELINE = IntakePipeline()
    return _DEFAULT_INTAKE_PIPELINE


def reset_intake_pipeline() -> None:
    global _DEFAULT_INTAKE_PIPELINE
    _DEFAULT_INTAKE_PIPELINE = None


__all__ = [
    "IntakePipeline",
    "get_intake_pipeline",
    "reset_intake_pipeline",
]
