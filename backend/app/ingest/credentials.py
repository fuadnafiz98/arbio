"""The credential vault in Postgres.

Real values live only in ``credentials.value_enc``. A handle is turned into its value
only by ``reveal`` at the last step: the guest's door-code screen, a vendor's
``how_to_get_in``, or outside this service when a message is delivered (section 25.4).
"""

from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa

from app.db.models import credentials, facts
from app.db.session import Row, Tx
from app.facts import store as fact_store
from app.ingest.redact import ATTRIBUTES, Found, Vault, normalise, parse_handle

SOURCE_TYPES = {
    "kne": "knowledge",
    "unt": "unit_note",
    "prp": "property_note",
    "slc": "lock_system",
    "msg": "message",
    "eml": "email",
}


async def register(
    tx: Tx,
    vault: Vault,
    found: Found,
    *,
    source_ref: str,
    source_at: datetime | None = None,
    valid_to: datetime | None = None,
    recompute: bool = True,
) -> None:
    parsed = parse_handle(found.handle)
    if not parsed:
        return
    scope_id, kind = parsed
    scope_type = found.scope_type or _scope_type(scope_id)
    stmt = (
        sa.dialects.postgresql.insert(credentials)
        .values(
            organisation_id=tx.org,
            handle=found.handle,
            kind=kind,
            scope_type=scope_type,
            scope_id=scope_id,
            value_enc=vault.encrypt(normalise(found.value)),
            fingerprint=vault.fingerprint(found.value),
            valid_from=found.valid_from,
            valid_to=valid_to,
            source_ref=source_ref,
            source_at=source_at,
        )
        .on_conflict_do_nothing(constraint="uq_credentials_handle_source")
    )
    await tx.execute(stmt)
    if found.valid_from:
        # A value that starts on a date ends the validity of older open-ended values.
        await tx.execute(
            tx.update(
                credentials,
                credentials.c.handle == found.handle,
                credentials.c.valid_to.is_(None),
                credentials.c.source_ref != source_ref,
                sa.or_(
                    credentials.c.valid_from.is_(None),
                    credentials.c.valid_from < found.valid_from,
                ),
            ).values(valid_to=found.valid_from)
        )
    if recompute:
        await recompute_handle(tx, found.handle)


def _scope_type(scope_id: str) -> str:
    return {"rsv": "reservation", "unt": "unit", "prp": "property", "bld": "building"}.get(
        scope_id[:3], "other"
    )


_MIN = datetime.min.replace(tzinfo=UTC)
_MAX = datetime.max.replace(tzinfo=UTC)


def _overlap(a: Row, b: Row) -> bool:
    """Validity windows overlap. timestamptz columns are always timezone-aware."""
    a_from, a_to = a["valid_from"] or _MIN, a["valid_to"] or _MAX
    b_from, b_to = b["valid_from"] or _MIN, b["valid_to"] or _MAX
    return a_from < b_to and b_from < a_to


async def recompute_handle(tx: Tx, handle: str) -> None:
    rows = await tx.all(tx.select(credentials, credentials.c.handle == handle))
    live = [r for r in rows if r["status"] != "superseded"]
    conflicting: set[int] = set()
    for i, a in enumerate(live):
        for b in live[i + 1 :]:
            if a["fingerprint"] != b["fingerprint"] and _overlap(a, b):
                conflicting.update({a["id"], b["id"]})
    for r in live:
        status = "conflicting" if r["id"] in conflicting else "confirmed"
        if r["status"] != status:
            await tx.set(credentials, r["id"], status=status)
    await _sync_fact(tx, handle, rows, conflicting)


async def _sync_fact(tx: Tx, handle: str, rows: list[Row], conflicting: set[int]) -> None:
    parsed = parse_handle(handle)
    if not parsed or not rows:
        return
    scope_id, kind = parsed
    attribute = ATTRIBUTES.get(kind, kind)
    fact = await fact_store.ensure_fact(
        tx, scope_id, attribute, visibility="verified_guest", is_credential=True
    )
    for r in rows:
        await fact_store.add_source(
            tx,
            subject=scope_id,
            attribute=attribute,
            value=r["fingerprint"],
            source_type=SOURCE_TYPES.get(r["source_ref"][:3], "record"),
            source_ref=r["source_ref"],
            source_at=r["source_at"],
            is_credential=True,
            recompute=False,
        )
    if fact["confirmed_how"] in ("resolved", "reading") and not conflicting:
        return
    status = "conflicting" if conflicting else "confirmed"
    await tx.execute(
        tx.update(facts, facts.c.id == fact["id"]).values(
            status=status, value=handle, updated_at=sa.func.now()
        )
    )


async def state(tx: Tx, handle: str, at: datetime) -> str:
    """confirmed, conflicting or missing for the value valid at ``at``."""
    rows = await _valid_rows(tx, handle, at)
    if not rows:
        return "missing"
    if any(r["status"] == "conflicting" for r in rows):
        return "conflicting"
    return "confirmed"


async def _valid_rows(tx: Tx, handle: str, at: datetime) -> list[Row]:
    return await tx.all(
        tx.select(
            credentials,
            credentials.c.handle == handle,
            credentials.c.status != "superseded",
            sa.or_(credentials.c.valid_from.is_(None), credentials.c.valid_from <= at),
            sa.or_(credentials.c.valid_to.is_(None), credentials.c.valid_to > at),
        )
    )


async def reveal(tx: Tx, vault: Vault, handle: str, at: datetime) -> str | None:
    """The real value, only when exactly one confirmed value is valid at ``at``."""
    rows = await _valid_rows(tx, handle, at)
    if not rows or any(r["status"] == "conflicting" for r in rows):
        return None
    values = {vault.decrypt(r["value_enc"]) for r in rows}
    return values.pop() if len(values) == 1 else None


async def confirm_by_reading(
    tx: Tx,
    vault: Vault,
    handle: str,
    reading: str,
    *,
    by: str,
    services: Any = None,
) -> str:
    """A value read on site settles a conflict: the matching rows win (section 12)."""
    fp = vault.fingerprint(reading)
    rows = await tx.all(tx.select(credentials, credentials.c.handle == handle))
    matching = [r for r in rows if r["fingerprint"] == fp]
    if not matching:
        return "no_match"
    losers: list[str] = []
    for r in rows:
        won = r["fingerprint"] == fp
        await tx.set(credentials, r["id"], status="confirmed" if won else "superseded")
        if not won and r["source_ref"]:
            losers.append(str(r["source_ref"]))
    parsed = parse_handle(handle)
    if parsed:
        fact = await fact_store.get_fact(tx, parsed[0], ATTRIBUTES.get(parsed[1], parsed[1]))
        if fact:
            at = services.now() if services else None
            await fact_store.resolve(tx, fact["id"], handle, by=by, how="reading", at=at)
            if losers:
                from app.db.models import knowledge_fixes

                for src_ref in dict.fromkeys(losers):
                    existing = await tx.first(
                        tx.select(
                            knowledge_fixes,
                            knowledge_fixes.c.fact_id == fact["id"],
                            knowledge_fixes.c.source_ref == src_ref,
                            knowledge_fixes.c.status == "pending",
                        )
                    )
                    if not existing:
                        await tx.insert(
                            knowledge_fixes,
                            {
                                "source_ref": src_ref,
                                "fact_id": fact["id"],
                                "current_text": f"Conflicting value for {fact['attribute']} in {src_ref}",
                                "proposed_text": f"Update {fact['attribute']} to confirmed on-site reading ({handle})",
                                "evidence": [{"confirmed_by": by, "how": "reading"}],
                                "status": "pending",
                            },
                        )
            if services is not None:
                from app.db.models import cases, needs
                from app.events.envelope import internal
                from app.events.queue import enqueue

                open_cases = await tx.all(
                    tx.select(cases, cases.c.unit_id == parsed[0], cases.c.status == "open")
                )
                for c in open_cases:
                    if await tx.count(needs, needs.c.case_id == c["id"], needs.c.status == "open"):
                        await enqueue(
                            tx,
                            services,
                            internal(
                                "timer",
                                services.now(),
                                {"case_id": c["id"], "fact_id": fact["id"]},
                                f"Fact {fact['attribute']} confirmed by on-site reading",
                                dedupe=f"fact_reading:{fact['id']}:c{c['id']}",
                            ),
                        )
    return "confirmed"


async def set_new_value(
    tx: Tx, vault: Vault, handle: str, value: str, *, by: str, source_ref: str, at: datetime
) -> None:
    """An admin supplies a new value; older values are superseded."""
    parsed = parse_handle(handle)
    if not parsed:
        raise ValueError("Not a credential handle")
    await tx.execute(
        tx.update(credentials, credentials.c.handle == handle).values(status="superseded")
    )
    found = Found(value, parsed[1], handle, _scope_type(parsed[0]), parsed[0])
    await register(tx, vault, found, source_ref=source_ref, source_at=at, recompute=False)
    await tx.execute(
        tx.update(
            credentials, credentials.c.handle == handle, credentials.c.source_ref == source_ref
        ).values(status="confirmed")
    )
    fact = await fact_store.get_fact(tx, parsed[0], ATTRIBUTES.get(parsed[1], parsed[1]))
    if fact:
        await fact_store.resolve(tx, fact["id"], handle, by=by, how="resolved")


async def handles_for_scope(tx: Tx, scope_ids: list[str]) -> list[Row]:
    return await tx.all(
        sa.select(
            credentials.c.handle,
            credentials.c.kind,
            credentials.c.scope_id,
            sa.func.min(credentials.c.status).label("status"),
        )
        .where(credentials.c.organisation_id == tx.org, credentials.c.scope_id.in_(scope_ids))
        .group_by(credentials.c.handle, credentials.c.kind, credentials.c.scope_id)
    )


async def known_values(tx: Tx, vault: Vault) -> set[str]:
    rows = await tx.all(tx.select(credentials))
    return {vault.decrypt(r["value_enc"]) for r in rows}
