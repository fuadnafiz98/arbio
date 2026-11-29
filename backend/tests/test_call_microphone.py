"""A call resolves each bounded speech segment at most once."""

import asyncio
import io
import wave
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from google.genai import types

from app.voice import live_bridge, models, socket

pytestmark = pytest.mark.anyio
VOICE = b"\x00\x10" * 1365
QUIET = bytes(len(VOICE))


def connection():
    session = SimpleNamespace(status="active_ai", language="en")
    services = SimpleNamespace()
    calls = SimpleNamespace(
        get=AsyncMock(return_value=session),
        transcript=AsyncMock(),
        broadcast=AsyncMock(),
        services=services,
    )
    websocket = SimpleNamespace(send_json=AsyncMock())
    return socket.Connection(calls, websocket, "call-test", "guest")


async def test_live_input_completion_is_independent_of_the_model_turn():
    input_ended = asyncio.Event()

    def fragment(text, *, model_finished=False):
        return types.LiveServerMessage(
            server_content=types.LiveServerContent(
                input_transcription=types.Transcription(text=text),
                turn_complete=model_finished,
            )
        )

    class Session:
        def __init__(self):
            self.iterations = 0

        async def receive(self):
            self.iterations += 1
            if self.iterations == 1:
                yield fragment("There is a", model_finished=True)
                return
            input_ended.set()
            yield fragment(" snake in my room.")
            yield types.LiveServerMessage(
                voice_activity=types.VoiceActivity(
                    voice_activity_type=types.VoiceActivityType.ACTIVITY_END
                )
            )
            pytest.fail("The bridge waited for the model to finish generating")

    assert await live_bridge._receive(Session(), input_ended) == "There is a snake in my room."


async def test_silence_uses_buffered_audio_after_a_live_timeout_once(monkeypatch):
    call = connection()
    monkeypatch.setattr(socket, "SPEECH_PAUSE", 0.025)
    monkeypatch.setattr(socket, "LIVE_FINISH_TIMEOUT", 0.025)
    live_frames = []
    input_ended = asyncio.Event()

    async def stalled_provider(services, frames):
        while (pcm := await frames.get()) is not None:
            live_frames.append(pcm)
        input_ended.set()
        await asyncio.Event().wait()

    recovered = AsyncMock(return_value="There is a snake in my room.")
    monkeypatch.setattr(socket, "transcribe_live", stalled_provider)
    monkeypatch.setattr(socket, "transcribe_call", recovered)
    call.handle_turn = AsyncMock()
    await call.audio(QUIET)
    await call.audio(VOICE)
    await call.audio(VOICE)
    await call.audio(QUIET)
    async with asyncio.timeout(1):
        await input_ended.wait()
        await asyncio.gather(*call.pending_turns)
    await call.control({"type": "audio_stream_end"})
    assert live_frames == [QUIET, VOICE, VOICE, QUIET]
    recovered.assert_awaited_once_with(call.services, b"".join(live_frames))
    call.handle_turn.assert_awaited_once_with("There is a snake in my room.")


async def test_failed_speech_turn_gets_an_audible_retry_and_ignores_playback(monkeypatch):
    call = connection()
    monkeypatch.setattr(socket, "transcribe_live", AsyncMock(return_value=""))
    fallback = AsyncMock(return_value="")
    monkeypatch.setattr(socket, "transcribe_call", fallback)
    monkeypatch.setattr(socket, "speakable", lambda services, text: text)
    monkeypatch.setattr(socket, "synthesize", AsyncMock(return_value=VOICE))
    call.handle_turn = AsyncMock()

    await call.audio(QUIET)
    await call.control({"type": "audio_stream_end"})
    fallback.assert_not_awaited()
    await call.audio(VOICE)
    await call.audio(VOICE)
    await call.control({"type": "audio_stream_end"})
    await asyncio.gather(*call.pending_turns)
    prompt = "I didn't catch that. Please say it again or type your message in the chat."
    call.socket.send_json.assert_awaited_once_with(
        {"type": "tool_activity", "tool": "transcription", "status": "error", "summary": prompt}
    )
    call.calls.transcript.assert_awaited_once_with(call.sid, "ai", prompt)
    call.calls.broadcast.assert_awaited_once_with(call.sid, b"\x02" + VOICE, role="guest")

    # The microphone briefly captures its own speaker on some devices.
    await call.audio(VOICE)
    await call.audio(VOICE)
    await call.control({"type": "audio_stream_end"})
    fallback.assert_awaited_once()
    call.handle_turn.assert_not_awaited()


async def test_retry_uses_browser_speech_when_synthesis_is_unavailable(monkeypatch):
    call = connection()
    monkeypatch.setattr(socket, "speakable", lambda services, text: text)
    monkeypatch.setattr(socket, "synthesize", AsyncMock(return_value=None))

    await call.ask_to_repeat()

    _, _, text = call.calls.transcript.await_args.args
    call.calls.broadcast.assert_awaited_once_with(
        call.sid, {"type": "speech_fallback", "text": text, "language": "en"}, role="guest"
    )


async def test_next_audio_recovers_while_previous_turn_is_waiting_for_a_reply(monkeypatch):
    call = connection()
    first_turn_started = asyncio.Event()
    first_turn_finished = asyncio.Event()
    second_turn_recovered = asyncio.Event()
    handled = []
    monkeypatch.setattr(socket, "transcribe_live", AsyncMock(return_value=""))

    async def recover(services, pcm):
        if pcm.startswith(VOICE):
            return "First turn"
        second_turn_recovered.set()
        return "Second turn"

    async def handle(text):
        handled.append(text)
        if text == "First turn":
            first_turn_started.set()
            await first_turn_finished.wait()

    monkeypatch.setattr(socket, "transcribe_call", recover)
    call.handle_turn = handle
    async with asyncio.timeout(1):
        await call.audio(VOICE)
        await call.audio(VOICE)
        await call.control({"type": "audio_stream_end"})
        await first_turn_started.wait()
        next_voice = b"\x00\x08" * 1365
        await call.audio(next_voice)
        await call.audio(next_voice)
        await call.control({"type": "audio_stream_end"})
        await second_turn_recovered.wait()
        assert handled == ["First turn"]
        first_turn_finished.set()
        await asyncio.gather(*call.pending_turns)
    assert handled == ["First turn", "Second turn"]


async def test_batch_transcription_sends_16khz_wav_and_rejects_no_speech(monkeypatch):
    services = SimpleNamespace(
        settings=SimpleNamespace(gemini_transcribe_model="batch-transcriber", gemini_api_key=True)
    )
    calls = []

    async def generate(services, model, purpose, contents, **options):
        calls.append(contents)
        return SimpleNamespace(
            parts=[
                types.Part(
                    audio_transcription=types.Transcription(
                        text="Please help." if len(calls) == 1 else "[NO_SPEECH]"
                    )
                )
            ]
        )

    monkeypatch.setattr(models, "_generate", generate)
    assert await models.transcribe_call(services, VOICE) == "Please help."
    assert await models.transcribe_call(services, QUIET) == ""
    part = calls[0][1]
    assert part.inline_data.mime_type == "audio/wav"
    with wave.open(io.BytesIO(part.inline_data.data)) as recording:
        assert (recording.getnchannels(), recording.getsampwidth(), recording.getframerate()) == (
            1,
            2,
            16000,
        )
        assert recording.readframes(recording.getnframes()) == VOICE
