from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from apps.api.deps import get_app_settings, get_calls, get_repo, maybe_await
from apps.api.security import detect_path_traversal, is_safe_upload_filename
from packages.domain.models import BootstrapPayload, utc_now_iso
from services.inheritance.resolver import scrub_raw_credentials

router = APIRouter(tags=["bootstrap"])

_ALLOWED_UPLOAD_SUBDIRS = frozenset({"audio", "images", "documents", "keyframes"})


def _scrub_bootstrap_conversations(dumped: dict[str, Any]) -> dict[str, Any]:
    """Enforce HR3 on seeded/historical conversation messages returned in bootstrap."""
    convs = dumped.get("conversations")
    if not isinstance(convs, list):
        return dumped
    for conv in convs:
        if not isinstance(conv, dict):
            continue
        msgs = conv.get("messages")
        if not isinstance(msgs, list):
            continue
        for msg in msgs:
            if isinstance(msg, dict) and isinstance(msg.get("body"), str):
                msg["body"] = scrub_raw_credentials(msg["body"])
    return dumped


@router.get("/bootstrap")
async def get_bootstrap() -> dict[str, Any]:
    repo = get_repo()
    calls = get_calls()

    payload = await maybe_await(repo.get_bootstrap_payload())
    if isinstance(payload, BootstrapPayload):
        live_calls = calls.list_sessions(active_only=True)
        if live_calls:
            existing_ids = {c.id for c in payload.active_calls}
            for lc in live_calls:
                if lc.id not in existing_ids:
                    payload.active_calls.append(lc)
        return _scrub_bootstrap_conversations(payload.model_dump(by_alias=True))
    if isinstance(payload, dict):
        return _scrub_bootstrap_conversations(payload)

    return BootstrapPayload(
        snapshot_at=utc_now_iso(),
        units=[],
        smart_locks=[],
        access_codes=[],
        reservations=[],
        conversations=[],
        jobs=[],
        knowledge=[],
        people=[],
        emails=[],
        situations=[],
        cases=[],
        owner_approvals=[],
        owner_messages=[],
        active_calls=calls.list_sessions(active_only=True),
    ).model_dump(by_alias=True)


@router.get("/uploads/{filepath:path}")
async def get_uploaded_file(filepath: str) -> FileResponse:
    """Safe file download from upload_dir — rejects traversal, absolute paths,
    and disallowed subdirectories.
    """
    if not filepath or filepath.startswith("/") or "\\" in filepath or detect_path_traversal(filepath):
        raise HTTPException(
            status_code=403,
            detail={"error": "blocked_by_security_firewall", "rule": "path_traversal"},
        )

    parts = filepath.split("/")
    if len(parts) == 1:
        if not is_safe_upload_filename(parts[0]):
            raise HTTPException(
                status_code=403,
                detail={"error": "blocked_by_security_firewall", "rule": "path_traversal"},
            )
    elif len(parts) == 2:
        subdir, fname = parts
        if subdir not in _ALLOWED_UPLOAD_SUBDIRS or not is_safe_upload_filename(fname):
            raise HTTPException(
                status_code=403,
                detail={"error": "blocked_by_security_firewall", "rule": "path_traversal"},
            )
    else:
        raise HTTPException(
            status_code=403,
            detail={"error": "blocked_by_security_firewall", "rule": "path_traversal"},
        )

    settings = get_app_settings()
    upload_root = settings.resolved_upload_dir.resolve()
    target = (upload_root / filepath).resolve()

    if not target.is_relative_to(upload_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="Upload not found")

    return FileResponse(path=str(target), filename=Path(target).name)
