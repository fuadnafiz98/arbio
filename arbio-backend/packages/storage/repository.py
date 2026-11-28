from __future__ import annotations

import json
import logging
import uuid
from datetime import date
from typing import Any

from packages.config import Settings, get_settings
from packages.domain.models import (
    AccessCode,
    AgentTrace,
    ArbioUnit,
    BatonFact,
    BootstrapPayload,
    CalendarHold,
    CallEvent,
    CallSession,
    CaseRecord,
    ChatMessage,
    Conversation,
    FieldJob,
    Grant,
    GuestConsent,
    KnowledgeEntry,
    OcelEvent,
    OpsEmail,
    OwedItem,
    OwnerApproval,
    OwnerConsent,
    OwnerMessage,
    PersonRecord,
    PropertyLayer,
    Reservation,
    SituationRecord,
    SmartLockDevice,
    VaultCredential,
    utc_now_iso,
)
from packages.storage.clickhouse.client import ClickHouseClient
from packages.storage.memory_store import MemoryStore
from packages.storage.postgres.client import PostgresClient

logger = logging.getLogger(__name__)

# Known static access/keybox/door/pickup secrets that must NEVER appear raw in OCEL/Facts (Hard Rule 3)
KNOWN_STATIC_SECRETS: frozenset[str] = frozenset(
    {"1937", "2580", "3307", "8852", "50011", "4471#", "8124#"}
)

ACTIVE_CALL_STATUSES: frozenset[str] = frozenset(
    {"ringing", "connecting", "active_ai", "handoff_ringing", "active_human"}
)


def _dates_overlap(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    """Half-open [start, end) date range overlap test."""
    try:
        da_start = date.fromisoformat(start_a[:10])
        da_end = date.fromisoformat(end_a[:10])
        db_start = date.fromisoformat(start_b[:10])
        db_end = date.fromisoformat(end_b[:10])
    except ValueError:
        return False
    return da_start < db_end and db_start < da_end


def _scrub_text(text: str, secrets: set[str]) -> str:
    if not text or not secrets:
        return text
    cleaned = text
    for secret in sorted(secrets, key=len, reverse=True):
        if len(secret) >= 4 and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED_CREDENTIAL]")
    return cleaned


def _scrub_value(value: Any, secrets: set[str]) -> Any:
    if isinstance(value, str):
        return _scrub_text(value, secrets)
    if isinstance(value, dict):
        return {k: _scrub_value(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_value(v, secrets) for v in value]
    return value


class BatonRepository:
    """Unified dual-engine repository over Managed Postgres (OLTP), ClickHouse (OLAP), and MemoryStore."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.store = MemoryStore()
        self.pg = PostgresClient(self.settings)
        self.ch = ClickHouseClient(self.settings)
        self._initialized: bool = False

    async def initialize(self, seed: bool = True) -> None:
        if self._initialized:
            return

        pg_ok = await self.pg.connect()
        if pg_ok:
            await self.pg.run_migrations()

        await self.ch.connect()

        if seed and not self.store.seeded:
            from packages.adapters.seed import seed_repository

            await seed_repository(self)
            self.store.seeded = True

        self._initialized = True

    async def close(self) -> None:
        await self.pg.close()
        await self.ch.close()
        self._initialized = False

    async def health(self) -> dict[str, Any]:
        pg_ok = await self.pg.ping() if self.pg.connected else False
        ch_ok = await self.ch.ping() if self.ch.connected else False
        return {
            "status": "ok",
            "initialized": self._initialized,
            "seeded": self.store.seeded,
            "postgres": {
                "configured": self.settings.has_postgres,
                "connected": pg_ok,
                "error": self.pg.last_error if not pg_ok else None,
            },
            "clickhouse": {
                "configured": self.settings.has_clickhouse,
                "connected": ch_ok,
                "url": self.settings.clickhouse_url,
                "error": self.ch.last_error if not ch_ok else None,
            },
            "counts": {
                "properties": len(self.store.properties),
                "units": len(self.store.units),
                "smartLocks": len(self.store.smart_locks),
                "accessCodes": len(self.store.access_codes),
                "vaultCredentials": len(self.store.vault_credentials),
                "reservations": len(self.store.reservations),
                "conversations": len(self.store.conversations),
                "cases": len(self.store.cases),
                "jobs": len(self.store.jobs),
                "knowledge": len(self.store.knowledge),
                "people": len(self.store.people),
                "emails": len(self.store.emails),
                "situations": len(self.store.situations),
                "facts": len(self.store.facts),
                "ocelEvents": len(self.store.ocel_events),
            },
        }

    # ------------------------------------------------------------------
    # Bootstrap Payload (Exact ArbioStoreValue shape for UI hydration)
    # ------------------------------------------------------------------
    async def get_bootstrap_payload(self) -> BootstrapPayload:
        return BootstrapPayload(
            snapshot_at=self.store.snapshot_at,
            units=await self.list_units(),
            smart_locks=await self.list_smart_locks(),
            access_codes=await self.list_access_codes(masked=True),
            reservations=await self.list_reservations(),
            conversations=await self.list_conversations(),
            jobs=await self.list_jobs(),
            knowledge=await self.list_knowledge(ai_eligible_only=False),
            people=await self.list_people(),
            emails=await self.list_emails(),
            situations=await self.list_situations(),
            cases=await self.list_cases(),
            owner_approvals=await self.list_owner_approvals(),
            owner_messages=await self.list_owner_messages(),
            active_calls=await self.list_call_sessions(active_only=True),
        )

    # ------------------------------------------------------------------
    # Properties & Units
    # ------------------------------------------------------------------
    async def list_properties(self) -> list[PropertyLayer]:
        return list(self.store.properties.values())

    async def get_property(self, resource_id: str) -> PropertyLayer | None:
        return self.store.properties.get(resource_id)

    async def list_units(self) -> list[ArbioUnit]:
        return list(self.store.units.values())

    async def get_unit(self, unit_id: str) -> ArbioUnit | None:
        return self.store.units.get(unit_id)

    # ------------------------------------------------------------------
    # Smart Locks, Access Codes & Vault Credentials (Hard Rule 3)
    # ------------------------------------------------------------------
    async def list_smart_locks(self) -> list[SmartLockDevice]:
        return list(self.store.smart_locks.values())

    async def get_smart_lock(self, lock_id: str) -> SmartLockDevice | None:
        return self.store.smart_locks.get(lock_id)

    async def update_smart_lock(self, lock: SmartLockDevice) -> SmartLockDevice:
        self.store.smart_locks[lock.resource_id] = lock
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO smart_locks (
                        resource_id, unit_resource_id, building_id, provider, name,
                        status, battery_level, lock_state, last_seen_at, raw_json
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (resource_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        battery_level = EXCLUDED.battery_level,
                        lock_state = EXCLUDED.lock_state,
                        last_seen_at = EXCLUDED.last_seen_at,
                        raw_json = EXCLUDED.raw_json
                    """,
                    (
                        lock.resource_id,
                        lock.unit_resource_id,
                        lock.building_id,
                        lock.provider,
                        lock.name,
                        lock.status,
                        lock.battery_level,
                        lock.lock_state,
                        lock.last_seen_at,
                        json.dumps(lock.model_dump(by_alias=True)),
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres update_smart_lock failed: %s", exc)
        return lock

    def _mask_or_resolve_access_code(self, ac: AccessCode, masked: bool) -> AccessCode:
        handle = f"vault:{ac.resource_id}"
        if masked:
            return ac.model_copy(update={"code": handle})
        cred = self.store.vault_credentials.get(handle)
        resolved = cred.secret_value if cred is not None else ac.code
        return ac.model_copy(update={"code": resolved})

    async def list_access_codes(self, masked: bool = True) -> list[AccessCode]:
        return [
            self._mask_or_resolve_access_code(ac, masked=masked)
            for ac in self.store.access_codes.values()
        ]

    async def get_access_codes_for_reservation(
        self, rsv_id: str, masked: bool = True
    ) -> list[AccessCode]:
        return [
            self._mask_or_resolve_access_code(ac, masked=masked)
            for ac in self.store.access_codes.values()
            if ac.reservation_resource_id == rsv_id
        ]

    async def get_vault_credential(self, vault_handle: str) -> VaultCredential | None:
        return self.store.vault_credentials.get(vault_handle)

    async def list_vault_credentials(self) -> list[VaultCredential]:
        return list(self.store.vault_credentials.values())

    async def find_vault_credentials_for_resource(
        self, resource_id: str, rsv_id: str | None = None
    ) -> list[VaultCredential]:
        matches = [
            c for c in self.store.vault_credentials.values() if c.resource_id == resource_id
        ]
        if rsv_id is not None:
            rsv_matches = [c for c in matches if c.reservation_resource_id == rsv_id]
            if rsv_matches:
                return rsv_matches
        return matches

    async def upsert_vault_credential(self, cred: VaultCredential) -> VaultCredential:
        self.store.vault_credentials[cred.vault_handle] = cred
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO vault_credentials (
                        vault_handle, kind, resource_id, reservation_resource_id,
                        secret_value, secret_hash, valid_from, valid_until, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (vault_handle) DO UPDATE SET
                        secret_value = EXCLUDED.secret_value,
                        secret_hash = EXCLUDED.secret_hash,
                        valid_from = EXCLUDED.valid_from,
                        valid_until = EXCLUDED.valid_until,
                        status = EXCLUDED.status
                    """,
                    (
                        cred.vault_handle,
                        cred.kind,
                        cred.resource_id,
                        cred.reservation_resource_id,
                        cred.secret_value,
                        cred.secret_hash,
                        cred.valid_from,
                        cred.valid_until,
                        cred.status,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres upsert_vault_credential failed: %s", exc)
        return cred

    async def get_all_secret_values(self) -> set[str]:
        secrets = set(KNOWN_STATIC_SECRETS)
        for cred in self.store.vault_credentials.values():
            if cred.secret_value and len(cred.secret_value.strip()) >= 4:
                secrets.add(cred.secret_value.strip())
        return secrets

    # ------------------------------------------------------------------
    # Reservations
    # ------------------------------------------------------------------
    async def list_reservations(self) -> list[Reservation]:
        return list(self.store.reservations.values())

    async def get_reservation(self, rsv_id: str) -> Reservation | None:
        return self.store.reservations.get(rsv_id)

    async def get_reservations_for_unit(self, unit_id: str) -> list[Reservation]:
        return [
            r for r in self.store.reservations.values() if r.unit_resource_id == unit_id
        ]

    # ------------------------------------------------------------------
    # Conversations & Messages
    # ------------------------------------------------------------------
    async def list_conversations(self) -> list[Conversation]:
        return sorted(
            self.store.conversations.values(),
            key=lambda c: c.latest_activity_at,
            reverse=True,
        )

    async def get_conversation(self, conv_id: str) -> Conversation | None:
        return self.store.conversations.get(conv_id)

    async def get_conversation_by_reservation(self, rsv_id: str) -> Conversation | None:
        for conv in self.store.conversations.values():
            if conv.reservation_resource_id == rsv_id:
                return conv
        return None

    async def upsert_conversation(self, conv: Conversation) -> Conversation:
        self.store.conversations[conv.id] = conv
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO conversations (
                        id, reservation_resource_id, channel, recipient_name,
                        has_unread_messages, speaker, speaker_locked_until,
                        speaker_pinned, latest_interaction_id, latest_activity_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        has_unread_messages = EXCLUDED.has_unread_messages,
                        speaker = EXCLUDED.speaker,
                        speaker_locked_until = EXCLUDED.speaker_locked_until,
                        speaker_pinned = EXCLUDED.speaker_pinned,
                        latest_interaction_id = EXCLUDED.latest_interaction_id,
                        latest_activity_at = EXCLUDED.latest_activity_at
                    """,
                    (
                        conv.id,
                        conv.reservation_resource_id,
                        conv.channel,
                        conv.recipient_name,
                        conv.has_unread_messages,
                        conv.speaker,
                        conv.speaker_locked_until,
                        conv.speaker_pinned,
                        conv.latest_interaction_id,
                        conv.latest_activity_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres upsert_conversation failed: %s", exc)
        return conv

    async def add_message(self, msg: ChatMessage) -> ChatMessage:
        conv: Conversation | None = None
        if msg.conversation_id:
            conv = self.store.conversations.get(msg.conversation_id)
        if conv is None and msg.reservation_resource_id:
            conv = await self.get_conversation_by_reservation(msg.reservation_resource_id)
        if conv is None and msg.reservation_resource_id:
            rsv = self.store.reservations.get(msg.reservation_resource_id)
            conv_id = msg.conversation_id or f"conv-{uuid.uuid4().hex[:12]}"
            conv = Conversation(
                id=conv_id,
                reservation_resource_id=msg.reservation_resource_id,
                channel=rsv.channel_name if rsv else "direct",
                recipient_name=rsv.guest.full_name if rsv else "Guest",
                has_unread_messages=msg.is_incoming,
                latest_activity_at=msg.sent_at,
                messages=[],
            )
            await self.upsert_conversation(conv)

        if conv is not None:
            if not msg.conversation_id:
                msg = msg.model_copy(update={"conversation_id": conv.id})
            if not msg.reservation_resource_id:
                msg = msg.model_copy(
                    update={"reservation_resource_id": conv.reservation_resource_id}
                )
            existing_idx = next(
                (idx for idx, m in enumerate(conv.messages) if m.id == msg.id), None
            )
            if existing_idx is not None:
                conv.messages[existing_idx] = msg
            else:
                conv.messages.append(msg)
            conv.latest_activity_at = msg.sent_at
            if msg.is_incoming:
                conv.has_unread_messages = True
            await self.upsert_conversation(conv)

        if self.pg.connected and msg.conversation_id and msg.reservation_resource_id:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO messages (
                        id, conversation_id, reservation_resource_id, direction, modality,
                        author_kind, sent_by, body, language, attachments, claim_check,
                        decision_scores, delivery_status, supersedes_msg_id, sent_at,
                        delivered_at, acknowledged_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb,
                        %s::jsonb, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        body = EXCLUDED.body,
                        delivery_status = EXCLUDED.delivery_status,
                        claim_check = EXCLUDED.claim_check,
                        decision_scores = EXCLUDED.decision_scores
                    """,
                    (
                        msg.id,
                        msg.conversation_id,
                        msg.reservation_resource_id,
                        msg.direction,
                        msg.modality,
                        msg.author_kind,
                        msg.sent_by,
                        msg.body,
                        msg.language,
                        json.dumps([a.model_dump(by_alias=True) for a in msg.attachments]),
                        json.dumps(msg.claim_check.model_dump(by_alias=True))
                        if msg.claim_check
                        else None,
                        json.dumps(msg.decision_scores.model_dump(by_alias=True))
                        if msg.decision_scores
                        else None,
                        msg.delivery_status,
                        msg.supersedes_msg_id,
                        msg.sent_at,
                        msg.delivered_at,
                        msg.acknowledged_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres add_message failed: %s", exc)
        return msg

    async def mark_conversation_read(self, conv_id: str) -> Conversation | None:
        conv = self.store.conversations.get(conv_id)
        if conv is None:
            return None
        conv.has_unread_messages = False
        return await self.upsert_conversation(conv)

    # ------------------------------------------------------------------
    # Cases, Ledger (Owed Items), Consents, Grants, Calendar Holds
    # ------------------------------------------------------------------
    async def list_cases(self) -> list[CaseRecord]:
        return list(self.store.cases.values())

    async def get_case(self, case_id: str) -> CaseRecord | None:
        return self.store.cases.get(case_id)

    async def get_case_by_reservation(self, rsv_id: str) -> CaseRecord | None:
        for case in self.store.cases.values():
            if rsv_id in case.reservation_resource_ids:
                return case
        return None

    async def upsert_case(self, case: CaseRecord) -> CaseRecord:
        updated = case.model_copy(update={"updated_at": utc_now_iso()})
        self.store.cases[updated.id] = updated
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO cases (
                        id, situation_id, title, summary, scope, priority, status, city,
                        unit_resource_ids, reservation_resource_ids, owner_team,
                        accountable_lead, behind_person, sla_label, guest_facing_status,
                        contradiction, ai_next_move, ai_draft_reply, safety_checks,
                        hypotheses, tasks, timeline, cumulative_spend_eur,
                        latest_interaction_id, file_version, replayed_count, opened_at, updated_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s,
                        %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        title = EXCLUDED.title,
                        summary = EXCLUDED.summary,
                        priority = EXCLUDED.priority,
                        status = EXCLUDED.status,
                        owner_team = EXCLUDED.owner_team,
                        accountable_lead = EXCLUDED.accountable_lead,
                        guest_facing_status = EXCLUDED.guest_facing_status,
                        contradiction = EXCLUDED.contradiction,
                        ai_next_move = EXCLUDED.ai_next_move,
                        ai_draft_reply = EXCLUDED.ai_draft_reply,
                        safety_checks = EXCLUDED.safety_checks,
                        hypotheses = EXCLUDED.hypotheses,
                        tasks = EXCLUDED.tasks,
                        timeline = EXCLUDED.timeline,
                        cumulative_spend_eur = EXCLUDED.cumulative_spend_eur,
                        latest_interaction_id = EXCLUDED.latest_interaction_id,
                        file_version = EXCLUDED.file_version,
                        replayed_count = EXCLUDED.replayed_count,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        updated.id,
                        updated.situation_id,
                        updated.title,
                        updated.summary,
                        updated.scope,
                        updated.priority,
                        updated.status,
                        updated.city,
                        updated.unit_resource_ids,
                        updated.reservation_resource_ids,
                        updated.owner_team,
                        updated.accountable_lead,
                        updated.behind_person,
                        updated.sla_label,
                        updated.guest_facing_status,
                        updated.contradiction,
                        updated.ai_next_move,
                        updated.ai_draft_reply,
                        json.dumps(updated.safety_checks),
                        json.dumps([h.model_dump(by_alias=True) for h in updated.hypotheses]),
                        json.dumps([t.model_dump(by_alias=True) for t in updated.tasks]),
                        json.dumps([tl.model_dump(by_alias=True) for tl in updated.timeline]),
                        updated.cumulative_spend_eur,
                        updated.latest_interaction_id,
                        updated.file_version,
                        updated.replayed_count,
                        updated.opened_at,
                        updated.updated_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres upsert_case failed: %s", exc)
        return updated

    async def list_owed_items(self, case_id: str | None = None) -> list[OwedItem]:
        items = list(self.store.owed_items.values())
        if case_id is not None:
            items = [i for i in items if i.case_id == case_id]
        return items

    async def upsert_owed_item(self, item: OwedItem) -> OwedItem:
        # Enforce dedupe_key uniqueness
        for existing_id, existing in list(self.store.owed_items.items()):
            if existing.dedupe_key == item.dedupe_key and existing_id != item.id:
                item = item.model_copy(update={"id": existing_id})
                break
        self.store.owed_items[item.id] = item
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO owed_items (
                        id, dedupe_key, case_id, kind, owner, behind, owed_to,
                        summary, check_at, due_at, released_by, status, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (dedupe_key) DO UPDATE SET
                        summary = EXCLUDED.summary,
                        check_at = EXCLUDED.check_at,
                        due_at = EXCLUDED.due_at,
                        released_by = EXCLUDED.released_by,
                        status = EXCLUDED.status
                    """,
                    (
                        item.id,
                        item.dedupe_key,
                        item.case_id,
                        item.kind,
                        item.owner,
                        item.behind,
                        item.owed_to,
                        item.summary,
                        item.check_at,
                        item.due_at,
                        item.released_by,
                        item.status,
                        item.created_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres upsert_owed_item failed: %s", exc)
        return item

    async def list_guest_consents(
        self, rsv_id: str | None = None, case_id: str | None = None
    ) -> list[GuestConsent]:
        items = list(self.store.guest_consents.values())
        if rsv_id is not None:
            items = [c for c in items if c.reservation_resource_id == rsv_id]
        if case_id is not None:
            items = [c for c in items if c.case_id == case_id]
        return items

    async def add_guest_consent(self, consent: GuestConsent) -> GuestConsent:
        self.store.guest_consents[consent.id] = consent
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO guest_consents (
                        id, reservation_resource_id, case_id, kind, window_from,
                        window_to, attended_only, terms_summary, source_kind,
                        source_message_id, status, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        terms_summary = EXCLUDED.terms_summary
                    """,
                    (
                        consent.id,
                        consent.reservation_resource_id,
                        consent.case_id,
                        consent.kind,
                        consent.window_from,
                        consent.window_to,
                        consent.attended_only,
                        consent.terms_summary,
                        consent.source_kind,
                        consent.source_message_id,
                        consent.status,
                        consent.created_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres add_guest_consent failed: %s", exc)
        return consent

    async def list_grants(self, case_id: str | None = None) -> list[Grant]:
        items = list(self.store.grants.values())
        if case_id is not None:
            items = [g for g in items if g.case_id == case_id]
        return items

    async def add_grant(self, grant: Grant) -> Grant:
        self.store.grants[grant.id] = grant
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO grants (
                        id, case_id, category, tier, params_hash, ceiling_eur,
                        spent_eur, approver, expires_at, status, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        spent_eur = EXCLUDED.spent_eur,
                        status = EXCLUDED.status
                    """,
                    (
                        grant.id,
                        grant.case_id,
                        grant.category,
                        grant.tier,
                        grant.params_hash,
                        grant.ceiling_eur,
                        grant.spent_eur,
                        grant.approver,
                        grant.expires_at,
                        grant.status,
                        grant.created_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres add_grant failed: %s", exc)
        return grant

    async def list_owner_consents(
        self, case_id: str | None = None, owner_id: str | None = None
    ) -> list[OwnerConsent]:
        items = list(self.store.owner_consents.values())
        if case_id is not None:
            items = [c for c in items if c.case_id == case_id]
        if owner_id is not None:
            items = [c for c in items if c.owner_id == owner_id]
        return items

    async def add_owner_consent(self, consent: OwnerConsent) -> OwnerConsent:
        self.store.owner_consents[consent.id] = consent
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO owner_consents (
                        id, owner_id, case_id, covers_scope, ceiling_eur,
                        how, obtained_by, status, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        ceiling_eur = EXCLUDED.ceiling_eur
                    """,
                    (
                        consent.id,
                        consent.owner_id,
                        consent.case_id,
                        consent.covers_scope,
                        consent.ceiling_eur,
                        consent.how,
                        consent.obtained_by,
                        consent.status,
                        consent.created_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres add_owner_consent failed: %s", exc)
        return consent

    async def list_calendar_holds(self, unit_id: str | None = None) -> list[CalendarHold]:
        items = list(self.store.calendar_holds.values())
        if unit_id is not None:
            items = [h for h in items if h.unit_resource_id == unit_id]
        return items

    async def add_calendar_hold(self, hold: CalendarHold) -> CalendarHold:
        if hold.status == "active":
            for existing in self.store.calendar_holds.values():
                if (
                    existing.id != hold.id
                    and existing.status == "active"
                    and existing.unit_resource_id == hold.unit_resource_id
                    and _dates_overlap(
                        existing.start_date, existing.end_date, hold.start_date, hold.end_date
                    )
                ):
                    raise ValueError(
                        f"Calendar hold conflict on unit {hold.unit_resource_id}: "
                        f"overlaps active hold {existing.id}"
                    )
        self.store.calendar_holds[hold.id] = hold
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO calendar_holds (
                        id, unit_resource_id, case_id, hold_range, status, created_at
                    ) VALUES (%s, %s, %s, daterange(%s::date, %s::date, '[)'), %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status
                    """,
                    (
                        hold.id,
                        hold.unit_resource_id,
                        hold.case_id,
                        hold.start_date[:10],
                        hold.end_date[:10],
                        hold.status,
                        hold.created_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres add_calendar_hold failed: %s", exc)
        return hold

    async def release_calendar_hold(self, hold_id: str) -> CalendarHold | None:
        hold = self.store.calendar_holds.get(hold_id)
        if hold is None:
            return None
        updated = hold.model_copy(update={"status": "released"})
        self.store.calendar_holds[hold_id] = updated
        if self.pg.connected:
            try:
                await self.pg.execute(
                    "UPDATE calendar_holds SET status = %s WHERE id = %s",
                    ("released", hold_id),
                )
            except Exception as exc:
                logger.warning("Postgres release_calendar_hold failed: %s", exc)
        return updated

    # ------------------------------------------------------------------
    # Field Jobs, Knowledge, People, Emails, Situations, Owner Portal
    # ------------------------------------------------------------------
    async def list_jobs(self, unit_id: str | None = None) -> list[FieldJob]:
        items = list(self.store.jobs.values())
        if unit_id is not None:
            items = [j for j in items if j.unit_resource_id == unit_id]
        return items

    async def get_job(self, job_id: int) -> FieldJob | None:
        return self.store.jobs.get(job_id)

    async def upsert_job(self, job: FieldJob) -> FieldJob:
        self.store.jobs[job.job_id] = job
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO field_jobs (
                        job_id, purpose_key, unit_resource_id, reservation_resource_id,
                        name, department, status, status_name, scheduled_date,
                        scheduled_time, finished_at, assignees, notes, checklist,
                        offer_generation, updated_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, now()
                    )
                    ON CONFLICT (job_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        status_name = EXCLUDED.status_name,
                        finished_at = EXCLUDED.finished_at,
                        assignees = EXCLUDED.assignees,
                        notes = EXCLUDED.notes,
                        checklist = EXCLUDED.checklist,
                        offer_generation = EXCLUDED.offer_generation,
                        updated_at = now()
                    """,
                    (
                        job.job_id,
                        job.purpose_key,
                        job.unit_resource_id,
                        job.reservation_resource_id,
                        job.name,
                        job.department,
                        job.status,
                        job.status_name,
                        job.scheduled_date,
                        job.scheduled_time,
                        job.finished_at,
                        job.assignees,
                        job.notes,
                        json.dumps(job.checklist),
                        job.offer_generation,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres upsert_job failed: %s", exc)
        if self.ch.connected:
            await self.ch.insert_jobs_analytics([job])
        return job

    async def list_knowledge(self, ai_eligible_only: bool = False) -> list[KnowledgeEntry]:
        entries = list(self.store.knowledge.values())
        if ai_eligible_only:
            # Hard Rule 8: strictly exclude ai_eligible=False (including kne-8cce5f74aeba)
            return [k for k in entries if k.ai_eligible]
        return entries

    async def list_people(self) -> list[PersonRecord]:
        return list(self.store.people.values())

    async def get_person(self, person_id: str) -> PersonRecord | None:
        return self.store.people.get(person_id)

    async def find_person_by_name(self, name: str) -> PersonRecord | None:
        needle = name.strip().lower()
        if not needle:
            return None
        for person in self.store.people.values():
            if person.name.lower() == needle:
                return person
        for person in self.store.people.values():
            if needle in person.name.lower():
                return person
        return None

    async def list_emails(self) -> list[OpsEmail]:
        return list(self.store.emails.values())

    async def list_situations(self) -> list[SituationRecord]:
        return list(self.store.situations.values())

    async def list_owner_approvals(self) -> list[OwnerApproval]:
        return list(self.store.owner_approvals.values())

    async def upsert_owner_approval(self, approval: OwnerApproval) -> OwnerApproval:
        self.store.owner_approvals[approval.id] = approval
        return approval

    async def list_owner_messages(self) -> list[OwnerMessage]:
        return list(self.store.owner_messages)

    async def add_owner_message(self, msg: OwnerMessage) -> OwnerMessage:
        self.store.owner_messages.append(msg)
        return msg

    # ------------------------------------------------------------------
    # Call Sessions & Call Events
    # ------------------------------------------------------------------
    async def create_call_session(self, session: CallSession) -> CallSession:
        self.store.call_sessions[session.id] = session
        self.store.call_events.setdefault(session.id, [])
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO call_sessions (
                        id, conversation_id, reservation_resource_id, case_id, call_kind,
                        initiated_by, transport, provider, model, status, camera_enabled,
                        language, translate_target_language, operator_id, external_call_uuid,
                        recording_disclosed, recording_url, keyframe_count, duration_sec,
                        summary, started_at, answered_at, ended_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        session.id,
                        session.conversation_id,
                        session.reservation_resource_id,
                        session.case_id,
                        session.call_kind,
                        session.initiated_by,
                        session.transport,
                        session.provider,
                        session.model,
                        session.status,
                        session.camera_enabled,
                        session.language,
                        session.translate_target_language,
                        session.operator_id,
                        session.external_call_uuid,
                        session.recording_disclosed,
                        session.recording_url,
                        session.keyframe_count,
                        session.duration_sec,
                        session.summary,
                        session.started_at,
                        session.answered_at,
                        session.ended_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres create_call_session failed: %s", exc)
        return session

    async def get_call_session(self, session_id: str) -> CallSession | None:
        return self.store.call_sessions.get(session_id)

    async def update_call_session(self, session: CallSession) -> CallSession:
        self.store.call_sessions[session.id] = session
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    UPDATE call_sessions SET
                        case_id = %s,
                        call_kind = %s,
                        status = %s,
                        camera_enabled = %s,
                        language = %s,
                        translate_target_language = %s,
                        operator_id = %s,
                        external_call_uuid = %s,
                        recording_url = %s,
                        keyframe_count = %s,
                        duration_sec = %s,
                        summary = %s,
                        answered_at = %s,
                        ended_at = %s
                    WHERE id = %s
                    """,
                    (
                        session.case_id,
                        session.call_kind,
                        session.status,
                        session.camera_enabled,
                        session.language,
                        session.translate_target_language,
                        session.operator_id,
                        session.external_call_uuid,
                        session.recording_url,
                        session.keyframe_count,
                        session.duration_sec,
                        session.summary,
                        session.answered_at,
                        session.ended_at,
                        session.id,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres update_call_session failed: %s", exc)
        return session

    async def list_call_sessions(self, active_only: bool = False) -> list[CallSession]:
        sessions = list(self.store.call_sessions.values())
        if active_only:
            sessions = [s for s in sessions if s.status in ACTIVE_CALL_STATUSES]
        return sorted(sessions, key=lambda s: s.started_at, reverse=True)

    async def add_call_event(self, event: CallEvent) -> CallEvent:
        self.store.call_event_seq += 1
        assigned_id = event.id if event.id is not None else self.store.call_event_seq
        stored = event.model_copy(update={"id": assigned_id})
        self.store.call_events.setdefault(stored.session_id, []).append(stored)
        if self.pg.connected:
            try:
                await self.pg.execute(
                    """
                    INSERT INTO call_events (
                        session_id, seq, kind, speaker, text, media_url, payload, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    """,
                    (
                        stored.session_id,
                        stored.seq,
                        stored.kind,
                        stored.speaker,
                        stored.text,
                        stored.media_url,
                        json.dumps(stored.payload),
                        stored.created_at,
                    ),
                )
            except Exception as exc:
                logger.warning("Postgres add_call_event failed: %s", exc)
        return stored

    async def list_call_events(self, session_id: str) -> list[CallEvent]:
        return list(self.store.call_events.get(session_id, []))

    # ------------------------------------------------------------------
    # ClickHouse OLAP: OCEL 2.0, Agent Traces, Bi-Temporal Facts
    # ------------------------------------------------------------------
    async def log_ocel(self, event: OcelEvent) -> None:
        self.store.ocel_seq += 1
        secrets = await self.get_all_secret_values()
        safe_data = _scrub_value(event.data, secrets)
        seq = event.seq if event.seq > 0 else self.store.ocel_seq
        safe_event = event.model_copy(update={"seq": seq, "data": safe_data})
        self.store.ocel_events.append(safe_event)
        if self.ch.connected:
            await self.ch.insert_ocel_event(safe_event)

    async def query_ocel(
        self, case_id: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        if self.ch.connected:
            rows = await self.ch.query_ocel_events(case_id=case_id, limit=limit)
            if rows:
                return rows
        events = self.store.ocel_events
        if case_id:
            events = [e for e in events if e.case_id == case_id]
        ordered = sorted(events, key=lambda e: (e.event_at, e.seq), reverse=True)[:limit]
        return [e.model_dump(by_alias=True) for e in ordered]

    async def log_trace(self, trace: AgentTrace) -> None:
        self.store.agent_traces.append(trace)
        if self.ch.connected:
            await self.ch.insert_agent_trace(trace)

    async def query_traces(self, limit: int = 100) -> dict[str, Any]:
        if self.ch.connected:
            res = await self.ch.query_agent_traces(limit=limit)
            if res.get("source") == "clickhouse":
                return res

        recent = sorted(self.store.agent_traces, key=lambda t: t.ts, reverse=True)[:limit]
        grouped: dict[tuple[str, str, str, str, str], list[AgentTrace]] = {}
        for t in self.store.agent_traces:
            key = (t.arm, t.provider, t.model, t.operation, t.frame_outcome)
            grouped.setdefault(key, []).append(t)

        rollups = []
        for (arm, provider, model, operation, outcome), items in grouped.items():
            latencies = sorted(i.latency_ms for i in items)
            p95_idx = max(0, int(len(latencies) * 0.95) - 1)
            rollups.append(
                {
                    "arm": arm,
                    "provider": provider,
                    "model": model,
                    "operation": operation,
                    "frameOutcome": outcome,
                    "calls": len(items),
                    "avgLatencyMs": round(sum(latencies) / len(latencies), 1),
                    "p95LatencyMs": float(latencies[p95_idx]),
                    "totalInputTokens": sum(i.input_tokens for i in items),
                    "totalOutputTokens": sum(i.output_tokens for i in items),
                }
            )
        return {
            "traces": [t.model_dump(by_alias=True) for t in recent],
            "rollups": rollups,
            "source": "memory",
        }

    async def upsert_fact(self, fact: BatonFact) -> None:
        secrets = await self.get_all_secret_values()
        safe_value = fact.value
        if fact.is_credential == 1:
            if not safe_value.startswith("vault:"):
                safe_value = f"vault:redacted:{fact.fact_id}"
            safe_value = _scrub_text(safe_value, secrets)
        else:
            safe_value = _scrub_text(safe_value, secrets)

        safe_fact = fact.model_copy(update={"value": safe_value})
        self.store.facts[safe_fact.fact_id] = safe_fact
        if self.ch.connected:
            await self.ch.insert_fact(safe_fact)

    async def get_facts_for_subject(
        self, subject_id: str, include_disputed: bool = False
    ) -> list[BatonFact]:
        if self.ch.connected:
            rows = await self.ch.query_facts_for_subject(
                subject_id=subject_id, include_disputed=include_disputed
            )
            if rows:
                return rows

        facts = [f for f in self.store.facts.values() if f.subject_id == subject_id]
        if not include_disputed:
            facts = [f for f in facts if f.status == "current"]
        return sorted(facts, key=lambda f: (f.attribute, f.valid_from), reverse=True)

    async def list_all_facts(self, limit: int = 200) -> list[BatonFact]:
        if self.ch.connected:
            rows = await self.ch.query_all_facts(limit=limit)
            if rows:
                return rows
        return sorted(
            self.store.facts.values(), key=lambda f: (f.learned_at, f.fact_id), reverse=True
        )[:limit]


_repository: BatonRepository | None = None


def get_repository() -> BatonRepository:
    global _repository
    if _repository is None:
        _repository = BatonRepository()
    return _repository


def reset_repository() -> None:
    global _repository
    _repository = BatonRepository()
