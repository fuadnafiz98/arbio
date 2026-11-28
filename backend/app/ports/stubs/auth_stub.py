"""Identity from the ``X-Dev-Actor`` header; verifications pass at once (section 25.6)."""

import json
from pathlib import Path

from app.ports.auth import User, Verification


class AuthStub:
    mode = "stub"

    def __init__(self, pack_path: Path):
        self._pack_path = pack_path
        self._verifications: dict[str, Verification] = {}
        self._people: dict[str, dict] | None = None

    async def claims_from_token(self, token: str) -> dict:
        raise PermissionError("Tokens are not accepted in AUTH_MODE=dev")

    async def start_verification(
        self, reservation_id: str, reason: str, idem_key: str
    ) -> Verification:
        if idem_key in self._verifications:
            return self._verifications[idem_key]
        # The guest pressing "verify" passes at once; a request started by the agent waits
        # until the guest verifies on their page (section 25.6).
        v = Verification(
            id=f"ver-{len(self._verifications) + 1}",
            status="pending" if reason == "agent_request" else "passed",
            channel="stub",
            masked_destination="your Arbio page (stub)",
            reservation_id=reservation_id,
        )
        self._verifications[idem_key] = v
        return v

    async def get_verification(self, verification_id: str) -> Verification:
        for v in self._verifications.values():
            if v.id == verification_id:
                return v
        return Verification(id=verification_id, status="expired")

    async def get_user(self, sub: str) -> User | None:
        if self._people is None:
            try:
                rows = json.loads((self._pack_path / "people.json").read_text())
            except OSError:
                rows = []
            self._people = {p["_id"]: p for p in rows}
        p = self._people.get(sub)
        if not p:
            return None
        return User(sub=sub, name=p["name"], role="admin" if p["type"] == "Employee" else "other")
