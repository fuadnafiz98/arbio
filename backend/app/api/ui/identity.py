"""Claims for the headerless local demo contract."""

from typing import Annotated

from fastapi import Depends

from app.api.deps import ApiError, get_services
from app.db.models import people
from app.db.session import Row, Tx
from app.identity.claims import Claims
from app.services import Services


def require_dev(services: Annotated[Services, Depends(get_services)]) -> None:
    if services.settings.auth_mode != "dev":
        raise ApiError(404, "not_found", "The demo interface requires dev authentication")


def guest_claims(reservation: Row) -> Claims:
    rid = reservation["resource_id"]
    return Claims(
        role="guest",
        sub=f"guest:{rid}",
        name=reservation["guest_first_name"],
        reservation_ids=[rid],
        language=reservation["language"],
    )


async def staff_claims(
    tx: Tx, services: Services, name: str | None = None, *, sub: str | None = None
) -> Claims:
    identity = people.c.id == (sub or services.settings.ui_staff_sub)
    if name and sub is None:
        identity = people.c.name == name
    person = await tx.first(tx.select(people, people.c.type == "Employee", identity))
    if person is None:
        raise ApiError(404, "not_found", "Demo staff persona is unavailable")
    return Claims(
        role="admin",
        sub=person["id"],
        name=person["name"],
        team=person["team"],
        step_up=True,
        language=(person["languages"] or ["en"])[0],
    )
