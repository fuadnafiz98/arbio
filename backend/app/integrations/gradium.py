"""Gradium realtime speech-to-text and text-to-speech (plan sections 22 and 27).

The audio format and end-of-speech signal follow Gradium's realtime API; they are set
here as configuration, not assumed elsewhere. Without GRADIUM_API_KEY the voice socket
runs in text mode: the browser sends finished sentences as text and gets text back.
"""

import base64
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

log = logging.getLogger(__name__)


class GradiumUnavailable(Exception):
    pass


class Gradium:
    def __init__(self, settings: Any):
        self.key = settings.gradium_api_key.get_secret_value() if settings.gradium_api_key else None
        self.base = settings.gradium_base_url.rstrip("/")

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    async def synthesize(
        self, text: str, *, voice: str | None = None, language: str = "en"
    ) -> AsyncIterator[bytes]:
        """Stream audio frames for one sentence."""
        if not self.key:
            raise GradiumUnavailable("no GRADIUM_API_KEY")
        import websockets

        async with websockets.connect(
            f"{self.base}/tts", additional_headers={"x-api-key": self.key}
        ) as ws:
            await ws.send(
                json.dumps(
                    {
                        "type": "setup",
                        "voice_id": voice,
                        "language": language,
                        "output_format": "pcm",
                    }
                )
            )
            await ws.send(json.dumps({"type": "text", "text": text}))
            await ws.send(json.dumps({"type": "end_of_stream"}))
            async for msg in ws:
                if isinstance(msg, bytes):
                    yield msg
                    continue
                body = json.loads(msg)
                if body.get("type") == "audio" and body.get("audio"):
                    yield base64.b64decode(body["audio"])
                elif body.get("type") in ("end_of_stream", "done"):
                    break

    async def transcriber(self, language: str = "en") -> "Transcriber":
        if not self.key:
            raise GradiumUnavailable("no GRADIUM_API_KEY")
        import websockets

        ws = await websockets.connect(
            f"{self.base}/asr", additional_headers={"x-api-key": self.key}
        )
        await ws.send(json.dumps({"type": "setup", "language": language, "input_format": "pcm"}))
        return Transcriber(ws)


class Transcriber:
    """Audio in, transcript segments out; a segment with ``final`` ends a sentence."""

    def __init__(self, ws: Any):
        self.ws = ws

    async def send(self, frame: bytes) -> None:
        await self.ws.send(json.dumps({"type": "audio", "audio": base64.b64encode(frame).decode()}))

    async def results(self) -> AsyncIterator[dict[str, Any]]:
        async for msg in self.ws:
            if isinstance(msg, bytes):
                continue
            body = json.loads(msg)
            if body.get("type") in ("text", "transcript"):
                yield {
                    "text": body.get("text", ""),
                    "final": bool(body.get("final") or body.get("is_final")),
                }
            elif body.get("type") in ("end_of_turn", "end_text", "vad"):
                yield {"text": "", "final": True, "end_of_speech": True}

    async def close(self) -> None:
        await self.ws.close()
