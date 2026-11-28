"""Live checks against the real sponsor services. Each runs only when its key is set.

GEMINI_API_KEY=... LLM_TIER1_MODEL=... uv run pytest tests/test_live_integrations.py
"""

import os

import httpx
import pytest
from pydantic import BaseModel

from app.llm import gemini
from app.llm.types import Prompt, Turn
from app.settings import Settings

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


needs_gemini = pytest.mark.skipif(
    not (os.environ.get("GEMINI_API_KEY") and os.environ.get("LLM_TIER1_MODEL")),
    reason="GEMINI_API_KEY and LLM_TIER1_MODEL not set",
)


class Split(BaseModel):
    language: str
    needs: list[str]


@needs_gemini
async def test_gemini_structured_output_and_function_calling():
    from app.tools.registry import load_all

    registry = load_all()
    key, model = os.environ["GEMINI_API_KEY"], os.environ["LLM_TIER1_MODEL"]
    out = await gemini.generate(
        key,
        model,
        1,
        Prompt(
            system="Return JSON.",
            turns=[Turn(role="user", text="Die Dusche ist kalt und das WLAN geht nicht.")],
        ),
        None,
        Split,
    )
    assert out.data is not None and out.data.language.startswith("de") and out.tokens_in > 0
    tools = [registry.get("get_stay"), registry.get("message_guest")]
    out = await gemini.generate(
        key,
        model,
        1,
        Prompt(
            system="You are an operations agent. First read the stay with get_stay.",
            turns=[Turn(role="user", text="The guest asks: when is check-out?")],
        ),
        tools,
        None,
    )
    assert out.tool_calls and out.tool_calls[0].name == "get_stay"


@pytest.mark.skipif(not os.environ.get("TAVILY_API_KEY"), reason="TAVILY_API_KEY not set")
async def test_tavily_search():
    from app.integrations.tavily import lookup

    class S:
        settings = Settings()

    async with httpx.AsyncClient() as http:
        S.http = http
        results = await lookup(S, "laundromat open on Sunday", near="Am Kanalbogen 7, 12047 Berlin")
    assert results and results[0]["url"].startswith("http")


@pytest.mark.skipif(not os.environ.get("GRADIUM_API_KEY"), reason="GRADIUM_API_KEY not set")
async def test_gradium_text_to_speech():
    from app.integrations.gradium import Gradium

    frames = [f async for f in Gradium(Settings()).synthesize("Hello, this is Arbio.")]
    assert frames and sum(len(f) for f in frames) > 1000
