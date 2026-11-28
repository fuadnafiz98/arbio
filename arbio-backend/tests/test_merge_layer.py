from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.clock import advance, clock, freeze, now_iso, reset
from backend.app.identity.claims import ActorClaims
from backend.app.identity.scope import can_message_owner
from backend.app.ports.stubs.permission_stub import PermissionStub


def test_clock_freeze_advance_and_reset():
    reset()
    freeze("2026-11-28T10:00:00+01:00")
    assert now_iso().startswith("2026-11-28T09:00:00") or "2026-11-28" in now_iso()
    advance(minutes=45)
    st = clock.status()
    assert st["mode"] in ("frozen", "simulated")
    reset()
    assert clock.status()["mode"] in ("real", "realtime")


@pytest.mark.asyncio
async def test_policy_and_vendor_seed_configs_and_permission_stub():
    policy_path = Path("backend/config/policy.stub.json")
    vendors_path = Path("backend/config/vendors.seed.json")
    assert policy_path.exists() and vendors_path.exists()

    policy = json.loads(policy_path.read_text())
    vendors_blob = vendors_path.read_text()
    # Hard Rule 3: zero raw vault secrets in vendor seed
    for secret in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#"):
        assert secret not in vendors_blob
    assert "property_management_de" in policy["pmOnlyOwnerTeams"]

    perm = PermissionStub()
    gc = ActorClaims(actor_id="u1", role="admin", name="Lena", team="guest_comm_de_at")
    pm = ActorClaims(actor_id="u2", role="admin", name="Jonas", team="property_management_de")
    # Forbidden action blocked
    assert (await perm.can_execute_action(gc, "book_hotel")).allowed is False
    # PM-only owner channel enforced (T22)
    assert can_message_owner(gc) is False
    assert can_message_owner(pm) is True
    assert (await perm.can_message_owner(gc)).allowed is False
    assert (await perm.can_message_owner(pm)).allowed is True


def test_merged_backend_main_dashboards_and_sim_clock(env_clean):
    from backend.app.main import create_merged_app

    app = create_merged_app()
    with TestClient(app) as client:
        # Existing core routes still work seamlessly on backend.app.main:app
        assert client.get("/api/v1/health").status_code == 200
        assert len(client.get("/api/v1/bootstrap").json()["units"]) == 10

        # Guest dashboard (HR8 isolation: guest header for another rsv gets 403!)
        r_guest_ok = client.get(
            "/api/v1/dashboards/guest/rsv-3eeb36b503f1",
            headers={"X-Actor-Role": "guest", "X-Reservation-Id": "rsv-3eeb36b503f1"},
        )
        assert r_guest_ok.status_code == 200
        guest_blob = json.dumps(r_guest_ok.json())
        assert "kne-8cce5f74aeba" not in guest_blob
        for secret in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#"):
            assert secret not in guest_blob

        r_guest_deny = client.get(
            "/api/v1/dashboards/guest/rsv-3eeb36b503f1",
            headers={"X-Actor-Role": "guest", "X-Reservation-Id": "rsv-02979f46a940"},
        )
        assert r_guest_deny.status_code == 403

        # Admin dashboard
        r_admin = client.get("/api/v1/dashboards/admin")
        assert r_admin.status_code == 200

        # Vendor dashboard
        r_vendor = client.get("/api/v1/dashboards/vendor")
        assert r_vendor.status_code == 200

        # Property / Owner dashboard (PM allowed; guest_comm blocked per HR8/T22)
        r_prop_deny = client.get(
            "/api/v1/dashboards/property/7744564f62565b04b93a2314",
            headers={"X-Actor-Role": "admin", "X-Actor-Team": "guest_comm_de_at"},
        )
        assert r_prop_deny.status_code == 403

        r_prop_ok = client.get(
            "/api/v1/dashboards/property/7744564f62565b04b93a2314",
            headers={"X-Actor-Role": "admin", "X-Actor-Team": "property_management_de"},
        )
        assert r_prop_ok.status_code == 200

        # Simulated clock endpoints & metrics
        assert client.post("/api/v1/sim/clock/freeze", json={"at": "2026-11-28T10:00:00+01:00"}).status_code == 200
        assert client.post("/api/v1/sim/clock/advance", json={"minutes": 30}).status_code == 200
        assert client.post("/api/v1/sim/clock/reset").status_code == 200
        assert client.get("/api/v1/sim/situations").status_code == 200
        assert client.get("/api/v1/metrics").status_code == 200
