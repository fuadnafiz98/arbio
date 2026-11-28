from collections.abc import Iterator
from contextlib import contextmanager

from langfuse import Langfuse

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
