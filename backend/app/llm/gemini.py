"""Gemini through the google-genai SDK: function calling, structured output, images."""

import json
from typing import Any

from pydantic import BaseModel

from app.llm.types import ModelOutput, Prompt, ToolCall


def _contents(prompt: Prompt) -> list[Any]:
    from google.genai import types

    contents = []
    for t in prompt.turns:
        if t.role == "user":
            parts = [types.Part(text=t.text or "")]
            parts += [
                types.Part(inline_data=types.Blob(data=data, mime_type=mime))
                for data, mime in t.images
            ]
            contents.append(types.Content(role="user", parts=parts))
        elif t.role == "model":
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
            contents.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            function_response=types.FunctionResponse(
                                name=t.tool_name or "tool", response=result
                            )
                        )
                    ],
                )
            )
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
) -> ModelOutput:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=prompt.system,
        temperature=0.2,
        tools=_declarations(tools) if tools else None,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)
        if tools
        else None,
        response_mime_type="application/json" if schema else None,
        response_json_schema=schema.model_json_schema() if schema else None,
    )
    response = await client.aio.models.generate_content(
        model=model, contents=_contents(prompt), config=config
    )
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
        tokens_out=(usage.candidates_token_count or 0) if usage else 0,
        raw=response.model_dump(mode="json", exclude_none=True),
        data=data,
    )
