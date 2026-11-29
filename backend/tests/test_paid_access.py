"""Garage access is told only to a guest who paid the garage extra."""

import pytest

from app.retrieval import context_pack
from app.tools.guest import send_brief
from tests.test_engine import ctx_for

pytestmark = pytest.mark.anyio

TIM = "rsv-92fda622ad05"  # Kanalblick Loft, no extras
CARLOS = "rsv-7d4f21c4d58c"  # paid a "Garage space" extra
ACCESS = ("garage_entry", "garage_remote_location")


async def _pack(services, rid):
    ctx = await ctx_for(services, rid)
    async with services.db.tx() as tx:
        pack = await context_pack.build(
            services,
            tx,
            case=ctx.case,
            fault=None,
            query="garage parking remote",
            session_id=ctx.session_id,
            situation_type="guest_question",
        )
    return ctx, pack


async def test_unpaid_stay_sees_garage_access_withheld(app_client):
    _, services = app_client
    _, pack = await _pack(services, TIM)
    access = [f for f in pack["facts"] if f["attribute"] in ACCESS]
    assert {f["attribute"] for f in access} == set(ACCESS)
    assert all(f["status"] == "withheld" and f["value"] is None for f in access)
    assert pack["stay"]["garage_paid"] is False
    assert not any("Kanalgasse" in (k.get("text") or "") for k in pack.get("knowledge", []))


async def test_paid_stay_sees_garage_access(app_client):
    _, services = app_client
    _, pack = await _pack(services, CARLOS)
    assert pack["stay"]["garage_paid"] is True
    assert pack["stay"]["extras"][0]["name"] == "Garage space"
    access = {f["attribute"]: f for f in pack["facts"] if f["attribute"] in ACCESS}
    assert access["garage_entry"]["value"] == "Kanalgasse"
    assert access["garage_remote_location"]["status"] == "confirmed"


async def test_unpaid_brief_with_garage_access_is_blocked(app_client, monkeypatch):
    from app.replies import draft as draft_mod
    from app.replies.brief import Brief, Point

    _, services = app_client

    async def model_writes(tx, services, brief, **kw):  # a model that ignores must_not_say
        text = "Hallo Tim, die Garageneinfahrt ist über die Kanalgasse."
        return draft_mod.Draft(text=text, translation_en=text, offline=False)

    monkeypatch.setattr(draft_mod, "write", model_writes)
    ctx = await ctx_for(services, TIM)
    brief = Brief(
        reservation_id=TIM,
        points=[Point(key="custom", params={"text": "The garage entry is from Kanalgasse."})],
    )
    async with services.db.tx() as tx:
        result = await send_brief(ctx, tx, brief, idem_key="paid:unpaid")
    assert result["status"] == "blocked", (result["text"], result["checks"])
    assert result.get("message_id") is None
