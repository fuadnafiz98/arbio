"""Gemini through the google-genai SDK: function calling, structured output, images."""

import asyncio
import json
import logging
from typing import Any

from pydantic import BaseModel

from app.llm.types import ModelOutput, Prompt, ToolCall, Turn

log = logging.getLogger(__name__)

# Models that refused a thinking level once; later calls leave the level to the model.
_NO_THINKING_LEVEL: set[str] = set()


def model_turn(out: ModelOutput) -> Turn:
    # Replay Gemini's original parts so signatures stay attached to the right tool calls.
    candidates = out.raw.get("candidates") or []
    content = candidates[0].get("content") if candidates else None
    return Turn(role="model", text=out.text, tool_calls=out.tool_calls, provider_content=content)


def _contents(prompt: Prompt) -> list[Any]:
    from google.genai import types

    contents = []
    for index, t in enumerate(prompt.turns):
        if t.role == "user":
            parts = [types.Part(text=t.text or "")]
            parts += [
                types.Part(inline_data=types.Blob(data=data, mime_type=mime))
                for data, mime in t.images
            ]
            contents.append(types.Content(role="user", parts=parts))
        elif t.role == "model":
            if t.provider_content:
                contents.append(types.Content.model_validate(t.provider_content))
                continue
            parts = []
            if t.text:
                parts.append(types.Part(text=t.text))
            parts += [
                types.Part(function_call=types.FunctionCall(name=c.name, args=c.args))
                for c in t.tool_calls
            ]
            contents.append(types.Content(role="model", parts=parts or [types.Part(text="")]))
        elif t.role == "tool":
            result = t.tool_result if isinstance(t.tool_result, dict) else {"result": t.tool_result}
            response = types.Part(
                function_response=types.FunctionResponse(
                    id=t.tool_call_id, name=t.tool_name or "tool", response=result
                )
            )
            if index and prompt.turns[index - 1].role == "tool":
                contents[-1].parts.append(response)
            else:
                contents.append(types.Content(role="user", parts=[response]))
    return contents


def _declarations(tools: list[Any]) -> list[Any]:
    from google.genai import types

    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name=t.name,
                    description=t.description,
                    parameters_json_schema=t.args.model_json_schema(),
                )
                for t in tools
            ]
        )
    ]


async def generate(
    api_key: str,
    model: str,
    tier: int,
    prompt: Prompt,
    tools: list[Any] | None,
    schema: type[BaseModel] | None,
    *,
    force_tool: bool = False,
    seed: int = 42,
    thinking_level: str | None = None,
    max_seconds: float | None = None,
) -> ModelOutput:
    from google import genai
    from google.genai import errors, types

    tool_config = (
        types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY"))
        if tools and force_tool
        else None
    )

    def config(level: str | None) -> Any:
        return types.GenerateContentConfig(
            system_instruction=prompt.system,
            temperature=0.0,
            seed=seed,
            tools=_declarations(tools) if tools else None,
            tool_config=tool_config,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)
            if tools
            else None,
            response_mime_type="application/json" if schema else None,
            response_json_schema=schema.model_json_schema() if schema else None,
            thinking_config=types.ThinkingConfig(thinking_level=level.upper()) if level else None,
        )

    level = None if model in _NO_THINKING_LEVEL else thinking_level
    contents = _contents(prompt)
    async with genai.Client(api_key=api_key).aio as client:

        async def call(lvl: str | None) -> Any:
            async with asyncio.timeout(max_seconds):  # None waits without a limit
                return await client.models.generate_content(
                    model=model, contents=contents, config=config(lvl)
                )

        try:
            response = await call(level)
        except errors.ClientError as exc:
            # Not every model knows every level; answer at the model's own default instead.
            if not level or "thinking level" not in str(exc).lower():
                raise
            log.warning("%s does not support thinking level %s; using its default", model, level)
            _NO_THINKING_LEVEL.add(model)
            response = await call(None)
    calls: list[ToolCall] = []
    texts: list[str] = []
    for cand in (response.candidates or [])[:1]:
        for part in (cand.content.parts if cand.content else None) or []:
            if part.function_call:
                calls.append(
                    ToolCall(
                        name=part.function_call.name or "",
                        args=dict(part.function_call.args or {}),
                        id=part.function_call.id or "",
                    )
                )
            elif part.text and not part.thought:
                texts.append(part.text)
    usage = response.usage_metadata
    text = "".join(texts) or None
    data = None
    if schema and text:
        data = schema.model_validate(json.loads(text))
    return ModelOutput(
        text=text,
        tool_calls=calls,
        model=model,
        tier=tier,
        tokens_in=(usage.prompt_token_count or 0) if usage else 0,
        # Thinking tokens are generated and billed like visible ones; count both.
        tokens_out=((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
        if usage
        else 0,
        raw=response.model_dump(mode="json", exclude_none=True),
        data=data,
    )
