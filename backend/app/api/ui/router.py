from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_services
from app.api.ui import conversations, locks, read, schema, stream, voice
from app.api.ui.identity import require_dev, staff_claims
from app.services import Services

router = APIRouter(tags=["demo UI"], dependencies=[Depends(require_dev)])
Svc = Annotated[Services, Depends(get_services)]
router.include_router(conversations.router)
router.include_router(stream.router)
router.include_router(locks.router)
router.include_router(voice.router)


@router.get("/bootstrap", response_model=schema.BootstrapPayload)
async def bootstrap(services: Svc) -> dict:
    async with services.db.tx() as tx:
        await staff_claims(tx, services)
    return read.public_payload(services, await read.bootstrap(services))


@router.get("/ui/media/{token}", include_in_schema=False)
async def media(token: str, services: Svc):
    from app.api.uploads import get_upload

    async with services.db.tx() as tx:
        claims = await staff_claims(tx, services)
    return await get_upload(token, services, claims)
