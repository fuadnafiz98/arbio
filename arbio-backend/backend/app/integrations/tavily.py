from __future__ import annotations

from typing import Any

from packages.models.tavily_client import TavilyGroundingClient, validate_url_ssrf

# Teammate compatibility alias
TavilyClient = TavilyGroundingClient

_default_client: TavilyGroundingClient | None = None


def get_tavily_client() -> TavilyGroundingClient:
    """Return a shared ``TavilyGroundingClient`` instance."""
    global _default_client
    if _default_client is None:
        _default_client = TavilyGroundingClient()
    return _default_client


async def tavily_search(
    query: str,
    *,
    topic: str = "general",
    max_results: int = 5,
    subject_id: str = "cty-a263a36bd223",
    repo: Any = None,
    case_id: str = "",
    reservation_id: str = "",
) -> dict[str, Any]:
    """Run a grounded Tavily web search with SSRF validation and BatonFact recording."""
    return await get_tavily_client().search(
        query=query,
        topic=topic,
        max_results=max_results,
        subject_id=subject_id,
        repo=repo,
        case_id=case_id,
        reservation_id=reservation_id,
    )


async def tavily_extract(
    urls: list[str],
    *,
    subject_id: str = "",
    repo: Any = None,
    case_id: str = "",
    reservation_id: str = "",
) -> dict[str, Any]:
    """Extract content from external URLs after strict SSRF validation."""
    return await get_tavily_client().extract(
        urls=urls,
        subject_id=subject_id,
        repo=repo,
        case_id=case_id,
        reservation_id=reservation_id,
    )


__all__ = [
    "TavilyClient",
    "TavilyGroundingClient",
    "get_tavily_client",
    "tavily_extract",
    "tavily_search",
    "validate_url_ssrf",
]
