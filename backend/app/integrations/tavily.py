"""Tavily web search for ``look_up_outside`` (plan section 27).

Results are claimed facts with their URL; they inform a plan and are never policy.
Without TAVILY_API_KEY nothing is searched and the tool says so.
"""

import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)
URL = "https://api.tavily.com/search"


async def lookup(
    services: Any, query: str, *, near: str | None = None, max_results: int = 3
) -> list[dict[str, Any]]:
    key = services.settings.tavily_api_key
    if not key:
        return []
    q = f"{query} near {near}" if near else query
    try:
        r = await services.http.post(
            URL,
            json={
                "query": q,
                "max_results": max_results,
                "search_depth": "basic",
                "include_answer": False,
            },
            headers={"Authorization": f"Bearer {key.get_secret_value()}"},
            timeout=10,
        )
        r.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("Tavily search failed: %s", type(exc).__name__)
        return []
    return [
        {
            "title": i.get("title"),
            "url": i.get("url"),
            "content": (i.get("content") or "")[:400],
            "score": i.get("score"),
        }
        for i in r.json().get("results", [])[:max_results]
    ]
