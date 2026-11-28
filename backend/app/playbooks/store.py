"""Playbook rows and versions.

A running need keeps the version it started with. Each version counts uses, needs
met and corrections. Allowed status moves: draft -> trial, trial -> active, any ->
retired. Activating retires the previous active version.
"""

import json
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from app.db.models import playbook_versions, playbooks
from app.db.session import Row, Tx
from app.playbooks.schema import PlaybookBody, validate_body

SEED_DIR = Path(__file__).parent / "seed"
# Plan section 15: draft -> active -> retired (the earlier trial stage is replaced by shadow rules).
MOVES = {("draft", "active")}


class PlaybookError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


async def seed_playbooks(tx: Tx) -> int:
    n = 0
    for path in sorted(SEED_DIR.glob("*.json")):
        if path.name == "rules.seed.json":
            continue
        body = json.loads(path.read_text())
        pb, errors = validate_body(body)
        if pb is None:
            raise PlaybookError([f"{path.name}: {e}" for e in errors])
        await tx.insert(
            playbooks,
            {
                "id": pb.id,
                "title": pb.title,
                "scope": pb.scope,
                "owner_team": pb.owner_team,
                "situation_types": pb.effective_situation_types(),
            },
        )
        version = await tx.insert(
            playbook_versions,
            {
                "playbook_id": pb.id,
                "version": 1,
                "body": pb.model_dump(),
                "status": "active",
                "created_by": "seed",
                "change_reason": "Seed library",
            },
        )
        await tx.execute(
            tx.update(playbooks, playbooks.c.id == pb.id).values(active_version_id=version["id"])
        )
        n += 1
    from app.rules import store as rule_store

    await rule_store.seed_rules(tx)
    return n


async def all_playbooks(tx: Tx) -> list[Row]:
    return await tx.all(tx.select(playbooks).order_by(playbooks.c.id))


async def active(tx: Tx, playbook_or_situation: str) -> tuple[Row, PlaybookBody] | None:
    pb = await tx.first(tx.select(playbooks, playbooks.c.id == playbook_or_situation))
    if pb is None:
        pb = await tx.first(
            tx.select(playbooks, playbooks.c.situation_types.any(playbook_or_situation))
        )
    if not pb or not pb["active_version_id"]:
        return None
    row = await tx.get(playbook_versions, pb["active_version_id"])
    assert row is not None
    return row, PlaybookBody.model_validate(row["body"])


async def active_situation_types(tx: Tx) -> list[str]:
    """Union of situation_types across all active playbooks (plan section 15)."""
    rows = await tx.all(tx.select(playbooks, playbooks.c.active_version_id.isnot(None)))
    out: list[str] = []
    for r in rows:
        for st in r["situation_types"] or [r["id"]]:
            if st not in out:
                out.append(st)
    return out


async def version(tx: Tx, version_id: int) -> tuple[Row, PlaybookBody] | None:
    row = await tx.get(playbook_versions, version_id)
    return (row, PlaybookBody.model_validate(row["body"])) if row else None


async def bodies(tx: Tx) -> list[PlaybookBody]:
    out = []
    for pb in await all_playbooks(tx):
        got = await active(tx, pb["id"])
        if got:
            out.append(got[1])
    return out


async def create_playbook(tx: Tx, body: dict[str, Any], *, created_by: str) -> Row:
    pb, errors = validate_body(body)
    if pb is None:
        raise PlaybookError(errors)
    if await tx.first(tx.select(playbooks, playbooks.c.id == pb.id)):
        raise PlaybookError([f"playbook {pb.id} exists"])
    await tx.insert(
        playbooks,
        {
            "id": pb.id,
            "title": pb.title,
            "scope": pb.scope,
            "owner_team": pb.owner_team,
            "situation_types": pb.effective_situation_types(),
        },
    )
    return await tx.insert(
        playbook_versions,
        {
            "playbook_id": pb.id,
            "version": 1,
            "body": pb.model_dump(),
            "status": "draft",
            "created_by": created_by,
        },
    )


async def add_version(
    tx: Tx,
    playbook_id: str,
    body: dict[str, Any],
    *,
    based_on: int | None,
    change_reason: str,
    created_by: str,
    evidence: list[int] | None = None,
) -> Row:
    pb, errors = validate_body(body)
    if pb is None:
        raise PlaybookError(errors)
    if pb.id != playbook_id:
        raise PlaybookError(["body.id must match the playbook"])
    latest = await tx.scalar(
        sa.select(sa.func.max(playbook_versions.c.version)).where(
            playbook_versions.c.organisation_id == tx.org,
            playbook_versions.c.playbook_id == playbook_id,
        )
    )
    return await tx.insert(
        playbook_versions,
        {
            "playbook_id": playbook_id,
            "version": (latest or 0) + 1,
            "body": pb.model_dump(),
            "status": "draft",
            "created_by": created_by,
            "based_on": based_on,
            "change_reason": change_reason,
            "evidence": evidence or [],
        },
    )


async def set_status(tx: Tx, version_id: int, status: str, *, by: str) -> Row:
    row = await tx.get(playbook_versions, version_id)
    if row is None:
        raise LookupError("version")
    if status != "retired" and (row["status"], status) not in MOVES:
        raise PlaybookError([f"cannot move {row['status']} -> {status}"])
    if status == "active":
        await tx.execute(
            tx.update(
                playbook_versions,
                playbook_versions.c.playbook_id == row["playbook_id"],
                playbook_versions.c.status == "active",
            ).values(status="retired")
        )
        pb_body = PlaybookBody.model_validate(row["body"])
        await tx.execute(
            tx.update(playbooks, playbooks.c.id == row["playbook_id"]).values(
                active_version_id=version_id,
                title=pb_body.title,
                owner_team=pb_body.owner_team,
                situation_types=pb_body.effective_situation_types(),
            )
        )
    elif status == "retired":
        await tx.execute(
            tx.update(
                playbooks,
                playbooks.c.id == row["playbook_id"],
                playbooks.c.active_version_id == version_id,
            ).values(active_version_id=None)
        )
    updated = await tx.set(
        playbook_versions,
        version_id,
        status=status,
        approved_by=by if status == "active" else row["approved_by"],
    )
    assert updated is not None
    return updated


async def count(tx: Tx, version_id: int | None, field: str) -> None:
    if version_id:
        await tx.execute(
            tx.update(playbook_versions, playbook_versions.c.id == version_id).values(
                {field: playbook_versions.c[field] + 1}
            )
        )


def diff(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """A flat diff of two playbook bodies, field by field and step by step."""
    out: list[dict[str, Any]] = []
    for key in sorted(set(old) | set(new)):
        if key == "steps":
            a, b = old.get("steps", []), new.get("steps", [])
            for i in range(max(len(a), len(b))):
                sa_, sb = (a[i] if i < len(a) else None), (b[i] if i < len(b) else None)
                if sa_ != sb:
                    out.append({"path": f"steps[{i}]", "old": sa_, "new": sb})
        elif old.get(key) != new.get(key):
            out.append({"path": key, "old": old.get(key), "new": new.get(key)})
    return out
