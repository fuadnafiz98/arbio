"""Uploads (plan 24.2): photos stored outside the web root, served by id, checked."""

import secrets
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import ApiError, get_services
from app.db.models import uploads
from app.identity.claims import Claims, current_claims
from app.services import Services

router = APIRouter(tags=["uploads"])
ALLOWED = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic"}
MAX_BYTES = 8 * 1024 * 1024
MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png"}


@router.post("/uploads", status_code=201)
async def upload(
    file: UploadFile,
    services: Annotated[Services, Depends(get_services)],
    claims: Annotated[Claims, Depends(current_claims)],
) -> dict[str, Any]:
    data = await file.read(MAX_BYTES + 1)
    return await store_photo(services, claims, data, file.content_type)


async def store_photo(
    services: Services, claims: Claims, data: bytes, content_type: str | None
) -> dict[str, Any]:
    if len(data) > MAX_BYTES:
        raise ApiError(413, "too_large", "At most 8 MB")
    mime = next((m for sig, m in MAGIC.items() if data.startswith(sig)), None)
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "image/webp"
    if mime is None and content_type == "image/heic":
        mime = "image/heic" if data[4:8] == b"ftyp" else None
    if mime not in ALLOWED:
        raise ApiError(415, "bad_type", "Only JPEG, PNG, WebP or HEIC photos")
    return await store_upload(services, claims, data, mime, ALLOWED[mime])


async def store_upload(
    services: Services, claims: Claims, data: bytes, mime: str, suffix: str
) -> dict[str, Any]:
    token = secrets.token_urlsafe(16)
    folder = services.settings.upload_dir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{token}{suffix}"
    path.write_bytes(data)
    async with services.db.tx() as tx:
        await tx.insert(
            uploads,
            {
                "token": token,
                "mime": mime,
                "size": len(data),
                "path": str(path),
                "created_by": claims.sub,
            },
        )
    return {"url": f"/api/v1/uploads/{token}", "mime": mime}


def load_attachment_images(
    services: Services, attachments: list[dict[str, Any]] | None
) -> list[tuple[bytes, str]]:
    """Read local uploaded image attachments into ``(bytes, mime)`` pairs for multimodal models."""
    if not attachments:
        return []
    out: list[tuple[bytes, str]] = []
    folder = services.settings.upload_dir.resolve()
    for att in attachments:
        if not isinstance(att, dict):
            continue
        mime = str(att.get("mime") or "")
        if not mime.startswith("image/"):
            continue
        url = str(att.get("url") or "")
        token = url.rstrip("/").rsplit("/", 1)[-1]
        if not token or "/" in token or "\\" in token or ".." in token:
            continue
        for candidate in folder.glob(f"{token}.*"):
            try:
                resolved = candidate.resolve()
                if resolved.is_relative_to(folder) and resolved.is_file():
                    data = resolved.read_bytes()
                    if data and len(data) <= MAX_BYTES:
                        out.append((data, mime))
                        break
            except OSError:
                continue
    return out


@router.get("/uploads/{token}")
async def get_upload(
    token: str,
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(current_claims)],
):
    async with services.db.tx() as tx:
        row = await tx.get(uploads, token, "token")
    if not row:
        raise ApiError(404, "not_found", "No such upload")
    if not await anyio.Path(row["path"]).is_file():
        raise ApiError(404, "not_found", "Upload file is no longer available")
    return FileResponse(row["path"], media_type=row["mime"])
