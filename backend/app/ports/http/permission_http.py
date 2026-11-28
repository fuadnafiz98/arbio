"""HTTP client for the permission service (plan section 25.3). Fails closed."""

from typing import Any

from app.ports.http.base import ServiceClient, ServiceUnavailable
from app.ports.permission import (
    DeciderAnswer,
    OnShift,
    PermissionAnswer,
    PermissionUnavailable,
    PropertyRules,
)


class PermissionHttp:
    mode = "http"

    def __init__(self, client: ServiceClient):
        self.client = client
        self._cache: dict[str, PermissionAnswer] = {}

    def drop_cache(self) -> None:
        """Called on the ``policy.changed`` webhook."""
        self._cache.clear()

    async def check(
        self, actor: dict[str, Any], action: str, resource: dict[str, Any], context: dict[str, Any]
    ) -> PermissionAnswer:
        try:
            body = await self.client.request(
                "POST",
                "/check",
                json={"actor": actor, "action": action, "resource": resource, "context": context},
            )
        except ServiceUnavailable as exc:
            raise PermissionUnavailable(str(exc)) from exc
        return PermissionAnswer(**body)

    async def check_decider(
        self,
        decider: dict[str, Any],
        action: str,
        context: dict[str, Any],
        granted: dict[str, Any],
        step_up: bool,
    ) -> DeciderAnswer:
        try:
            body = await self.client.request(
                "POST",
                "/check-decider",
                json={
                    "decider_sub": decider.get("sub"),
                    "action": action,
                    "context": context,
                    "granted": granted,
                    "step_up": step_up,
                },
            )
        except ServiceUnavailable as exc:
            raise PermissionUnavailable(str(exc)) from exc
        return DeciderAnswer(**body)

    async def property_rules(self, property_id: str) -> PropertyRules:
        try:
            return PropertyRules(
                **await self.client.request("GET", f"/properties/{property_id}/rules")
            )
        except ServiceUnavailable as exc:
            raise PermissionUnavailable(str(exc)) from exc

    async def propose_adjustment(self, body: dict[str, Any], idem_key: str) -> None:
        await self.client.request("POST", "/adjustments", json=body, idem_key=idem_key)

    async def on_shift(self, team: str) -> tuple[list[OnShift], str | None]:
        answer = await self.check({"type": "agent"}, "shift:lookup", {"team": team}, {})
        return answer.on_shift, answer.next_available_at
