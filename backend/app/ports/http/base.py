"""Shared behaviour for every call to an out-of-scope service (plan section 25.1).

A 5 second time-out; 3 tries with back-off on time-outs and 5xx, never on 4xx; the
backend's own service token; ``Idempotency-Key`` on every change; ``X-Correlation-Id``
and ``X-On-Behalf-Of`` when given.
"""

import asyncio
import time
from typing import Any

import httpx


class ServiceError(Exception):
    def __init__(self, status: int, body: Any):
        super().__init__(f"service answered {status}")
        self.status = status
        self.body = body


class ServiceUnavailable(Exception):
    pass


class ServiceClient:
    def __init__(
        self,
        base_url: str,
        http: httpx.AsyncClient,
        *,
        token_url: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        tries: int = 3,
        timeout: float = 5.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.http = http
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.tries = tries
        self.timeout = timeout
        self._token: str | None = None
        self._token_until = 0.0

    async def _service_token(self) -> str | None:
        if not (self.token_url and self.client_id and self.client_secret):
            return None
        if self._token and time.monotonic() < self._token_until:
            return self._token
        r = await self.http.post(
            self.token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            timeout=self.timeout,
        )
        r.raise_for_status()
        body = r.json()
        self._token = body["access_token"]
        self._token_until = time.monotonic() + max(30, int(body.get("expires_in", 300)) - 30)
        return self._token

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        idem_key: str | None = None,
        correlation_id: str | None = None,
        on_behalf_of: str | None = None,
    ) -> Any:
        headers: dict[str, str] = {}
        if idem_key:
            headers["Idempotency-Key"] = idem_key
        if correlation_id:
            headers["X-Correlation-Id"] = correlation_id
        if on_behalf_of:
            headers["X-On-Behalf-Of"] = on_behalf_of
        last: Exception | None = None
        for attempt in range(self.tries):
            try:
                token = await self._service_token()
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                r = await self.http.request(
                    method,
                    self.base_url + path,
                    json=json,
                    params=params,
                    headers=headers,
                    timeout=self.timeout,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = exc
            else:
                if r.status_code >= 500:
                    last = ServiceError(r.status_code, _body(r))
                elif r.status_code >= 400:
                    raise ServiceError(r.status_code, _body(r))
                else:
                    return _body(r)
            if attempt + 1 < self.tries:
                await asyncio.sleep(0.2 * 2**attempt)
        raise ServiceUnavailable(str(last))


def _body(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return r.text
