from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langfuse import Langfuse, LangfuseGeneration

from app.llm.types import ModelOutput, Prompt, ToolCall
from app.settings import Settings


@contextmanager
def langfuse_client(settings: Settings) -> Iterator[Langfuse | None]:
    if not (
        settings.langfuse_tracing_enabled
        and settings.langfuse_public_key
        and settings.langfuse_secret_key
    ):
        yield None
        return
    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=str(settings.langfuse_base_url).rstrip("/"),
    )
    try:
        yield client
    finally:
        client.shutdown()


@contextmanager
def trace_operation(client: Langfuse | None, name: str) -> Iterator[dict[str, str | int | None]]:
    output: dict[str, str | int | None] = {}
    if client is None:
        yield output
        return
    span = client.start_observation(name=name)
    try:
        yield output
    except Exception as exc:
        # Validation and database exceptions can contain raw input or connection details.
        span.update(level="ERROR", status_message=type(exc).__name__)
        raise
    else:
        span.update(output=output)
    finally:
        span.end()


@contextmanager
def trace_generation(
    client: Langfuse | None,
    name: str,
    model: str,
    *,
    metadata: dict[str, Any] | None = None,
    input: Any = None,
) -> Iterator[LangfuseGeneration | None]:
    if client is None:
        yield None
        return
    generation = client.start_observation(
        name=name, as_type="generation", model=model, metadata=metadata, input=input
    )
    try:
        yield generation
    except Exception as exc:
        # Provider errors may include prompt or request data.
        generation.update(level="ERROR", status_message=type(exc).__name__)
        raise
    finally:
        generation.end()


# Views of model input and output for Langfuse. They use the OpenAI chat message shape,
# which Langfuse renders as a conversation. Images and audio are replaced by a short
# placeholder so guest photos and recordings are never uploaded to the tracing backend.


def media_placeholder(data: bytes | None, mime: str | None) -> str:
    size = len(data or b"")
    return f"[{mime or 'binary'}, {size / 1024:.1f} KB]"


def _tool_calls_view(calls: list[ToolCall]) -> list[dict[str, Any]]:
    return [
        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.args}}
        for c in calls
    ]


def prompt_view(prompt: Prompt) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": prompt.system}]
    for turn in prompt.turns:
        role = "assistant" if turn.role == "model" else turn.role
        message: dict[str, Any] = {"role": role}
        if turn.role == "tool":
            message["name"] = turn.tool_name
            message["tool_call_id"] = turn.tool_call_id
            message["content"] = turn.tool_result
        else:
            parts = [turn.text] if turn.text else []
            parts += [media_placeholder(data, mime) for data, mime in turn.images]
            message["content"] = "\n".join(parts) if parts else None
        if turn.tool_calls:
            message["tool_calls"] = _tool_calls_view(turn.tool_calls)
        messages.append(message)
    return messages


def output_view(out: ModelOutput) -> Any:
    if out.tool_calls:
        return {
            "role": "assistant",
            "content": out.text,
            "tool_calls": _tool_calls_view(out.tool_calls),
        }
    if out.data is not None and hasattr(out.data, "model_dump"):
        return out.data.model_dump(mode="json")
    return out.text


def genai_contents_view(contents: Any) -> Any:
    """Input of a raw google-genai ``generate_content`` call (str, Part, or a list of them)."""
    if isinstance(contents, list):
        return [genai_contents_view(c) for c in contents]
    inline = getattr(contents, "inline_data", None)
    if inline is not None:
        return media_placeholder(inline.data, inline.mime_type)
    text = getattr(contents, "text", None)
    if text is not None:
        return text
    return contents if isinstance(contents, str) else repr(contents)


def genai_response_view(result: Any) -> Any:
    parts = []
    for part in getattr(result, "parts", None) or []:
        if part.inline_data is not None:
            parts.append(media_placeholder(part.inline_data.data, part.inline_data.mime_type))
        elif part.text:
            parts.append(part.text)
    if len(parts) == 1:
        return parts[0]
    return parts or None
