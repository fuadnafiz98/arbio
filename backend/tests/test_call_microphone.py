"""A call resolves each bounded speech segment at most once."""

import asyncio
import io
import wave
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from google.genai import types

from app.voice import live_bridge, models, socket

pytestmark = pytest.mark.anyio
VOICE = b"\x00\x10" * 1365
QUIET = bytes(len(VOICE))


def connection(*, gemini_speech=False):
    session = SimpleNamespace(status="active_ai", language="en")
    services = SimpleNamespace(
        settings=SimpleNamespace(gemini_api_key=gemini_speech, gemini_live_tts_model="tts")
    )
    calls = SimpleNamespace(
        get=AsyncMock(return_value=session),
        transcript=AsyncMock(),
        broadcast=AsyncMock(),
        services=services,
        room_sessions={},
        prompt_audio={},
    )
    websocket = SimpleNamespace(send_json=AsyncMock())
    call = socket.Connection(calls, websocket, "call-test", "guest")
    call.transcriber = SimpleNamespace(transcribe=AsyncMock(return_value=""))
    return call


async def streamed_voice(services, text):
    yield VOICE


async def unavailable_voice(services, text):
    for chunk in ():
        yield chunk


async def test_one_live_session_serves_multiple_utterances(monkeypatch):
    replies = asyncio.Queue()

    class Session:
        turns = 0

        async def send_realtime_input(self, **payload):
            if "activity_end" in payload:
                self.turns += 1
                replies.put_nowait(f"Spoken turn {self.turns}")

        async def receive(self):
            yield types.LiveServerMessage(
                server_content=types.LiveServerContent(
                    input_transcription=types.Transcription(text=await replies.get(), finished=True)
                )
            )

    session = Session()
    connections = []

    @asynccontextmanager
    async def connect(*, model, config):
        connections.append(model)
        assert config.response_modalities == ["TEXT"]
        yield session

    @asynccontextmanager
    async def client(services):
        yield SimpleNamespace(live=SimpleNamespace(connect=connect))

    monkeypatch.setattr(live_bridge, "client", client)
    services = SimpleNamespace(
        settings=SimpleNamespace(gemini_live_transcribe_model="live-asr", gemini_api_key=True)
    )
    live = live_bridge.LiveTranscriber(services)
    live.warm()
    try:
        async with asyncio.timeout(2):
            for number in (1, 2):
                frames = asyncio.Queue()
                frames.put_nowait(VOICE)
                frames.put_nowait(None)
                assert await live.transcribe(frames) == f"Spoken turn {number}"
    finally:
        await live.close()
    assert connections == ["live-asr"]


async def test_live_input_completion_is_independent_of_the_model_turn():
    input_ended = asyncio.Event()

    def fragment(text, *, model_finished=False, final=False):
        return types.LiveServerMessage(
            server_content=types.LiveServerContent(
                input_transcription=types.Transcription(text=text, finished=final),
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
            yield fragment(" snake in my room.", final=True)
            pytest.fail("The bridge waited for the model to finish generating")

    assert (
        await live_bridge.receive_transcript(Session(), input_ended)
        == "There is a snake in my room."
    )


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
    call.transcriber.transcribe = lambda frames: stalled_provider(call.services, frames)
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


async def test_failed_speech_turn_gets_an_audible_retry_and_ignores_low_energy_echo(monkeypatch):
    call = connection()
    fallback = AsyncMock(return_value="")
    monkeypatch.setattr(socket, "transcribe_call", fallback)
    monkeypatch.setattr(socket, "speakable", lambda services, text: text)
    monkeypatch.setattr(socket, "stream_speech", streamed_voice)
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

    echo = b"\x00\x01" * 1365
    await call.audio(echo)
    await call.audio(echo)
    await call.control({"type": "audio_stream_end"})
    fallback.assert_awaited_once()
    call.handle_turn.assert_not_awaited()


async def test_barge_in_stops_output_and_retains_caller_audio(monkeypatch):
    call = connection()
    resumed = asyncio.Event()
    interrupted = asyncio.Event()
    playing = asyncio.Event()

    async def on_broadcast(sid, payload, *, role=None):
        if isinstance(payload, bytes):
            playing.set()

    async def streaming(services, text):
        yield VOICE
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    async def transcribe(frames):
        pcm = []
        while (chunk := await frames.get()) is not None:
            pcm.append(chunk)
        assert b"".join(pcm) == VOICE + VOICE
        resumed.set()
        return "I need to ask another question."

    call.transcriber.transcribe = transcribe
    call.calls.broadcast.side_effect = on_broadcast
    call.handle_turn = AsyncMock()
    monkeypatch.setattr(socket, "speakable", lambda services, text: text)
    monkeypatch.setattr(socket, "stream_speech", streaming)
    output = asyncio.create_task(call.say("A longer answer."))
    async with asyncio.timeout(1):
        await playing.wait()
        for _ in range(2):
            await call.audio(VOICE)
        await call.control({"type": "audio_stream_end"})
        await resumed.wait()
        await output
        await asyncio.gather(*call.pending_turns)
    assert interrupted.is_set()
    call.calls.broadcast.assert_any_await(call.sid, {"type": "interrupt"}, role="guest")
    call.handle_turn.assert_awaited_once_with("I need to ask another question.")


async def test_retry_uses_browser_speech_when_synthesis_is_unavailable(monkeypatch):
    call = connection()
    monkeypatch.setattr(socket, "speakable", lambda services, text: text)
    monkeypatch.setattr(socket, "stream_speech", unavailable_voice)

    await call.ask_to_repeat()

    _, _, text = call.calls.transcript.await_args.args
    call.calls.broadcast.assert_awaited_once_with(
        call.sid, {"type": "speech_fallback", "text": text, "language": "en"}, role="guest"
    )


async def test_announcement_variants_use_the_gemini_stream_when_the_cache_is_empty(monkeypatch):
    call = connection(gemini_speech=True)
    calls = []

    async def voice(services, text):
        calls.append(text)
        yield VOICE

    monkeypatch.setattr(socket, "speakable", lambda services, text: text)
    monkeypatch.setattr(socket, "stream_speech", voice)
    for _ in socket.ACKNOWLEDGMENT["en"]:
        await call.announce(socket.ACKNOWLEDGMENT, "en-US")
    assert calls == list(socket.ACKNOWLEDGMENT["en"])
    output = [event.args[1] for event in call.calls.broadcast.await_args_list]
    assert [event for event in output if isinstance(event, bytes)] == [b"\x02" + VOICE] * len(calls)

    monkeypatch.setattr(socket, "stream_speech", unavailable_voice)
    await call.say("Checkout is at eleven.", fallback_language="en")
    assert not any(
        isinstance(event.args[1], dict) and event.args[1]["type"] == "speech_fallback"
        for event in call.calls.broadcast.await_args_list
    )
    call.calls.transcript.assert_awaited_once_with(call.sid, "ai", "Checkout is at eleven.")
    assert call.socket.send_json.await_args.args[0]["tool"] == "speech"


async def test_fast_engine_reply_skips_the_acknowledgment(monkeypatch):
    call = connection()
    session = await call.calls.get(call.sid)
    session.reservation_resource_id = "stay"
    session.camera_enabled = False
    result = SimpleNamespace()
    call.announce = AsyncMock()
    monkeypatch.setattr(socket, "stay_for", AsyncMock(return_value={}))
    monkeypatch.setattr(socket, "submit", AsyncMock(return_value=result))

    assert await call.check_request("What time is checkout?", None, session) is result
    call.announce.assert_not_awaited()


async def test_next_audio_recovers_while_previous_turn_is_waiting_for_a_reply(monkeypatch):
    call = connection()
    first_turn_started = asyncio.Event()
    first_turn_finished = asyncio.Event()
    second_turn_recovered = asyncio.Event()
    handled = []

    async def recover(services, pcm):
        if pcm.startswith(VOICE):
            return "First turn"
        second_turn_recovered.set()
        return "Second turn"

    async def resolve(text, evidence, session):
        handled.append(text)
        if text == "First turn":
            first_turn_started.set()
            await first_turn_finished.wait()

    monkeypatch.setattr(socket, "transcribe_call", recover)
    call.resolve_turn = resolve
    call.announce = AsyncMock()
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
        call.calls.transcript.assert_any_await(call.sid, "guest", "Second turn")
        first_turn_finished.set()
        await asyncio.gather(*call.pending_turns)
    assert handled == ["First turn", "Second turn"]


async def test_voice_progress_and_follow_up_continue_during_an_engine_turn(monkeypatch):
    call = connection()
    session = await call.calls.get(call.sid)
    session.reservation_resource_id = "stay"
    session.camera_enabled = False
    work_started = asyncio.Event()
    release_work = asyncio.Event()
    acknowledged = asyncio.Event()
    reassured = asyncio.Event()
    follow_up = asyncio.Event()
    requests = []

    async def submit(services, stay, request, *, modality):
        requests.append(request.text)
        if len(requests) == 1:
            work_started.set()
            await release_work.wait()
        return SimpleNamespace(
            ai_reply=SimpleNamespace(body=f"Answer to {request.text}"),
            emergency_reply=None,
            escalated_to_human=False,
        )

    async def on_broadcast(sid, payload, *, role=None):
        if not isinstance(payload, dict):
            return
        text = payload.get("text")
        if text in socket.ACKNOWLEDGMENT["en"]:
            assert work_started.is_set()
            acknowledged.set()
        elif text in socket.WAIT_UPDATE["en"]:
            reassured.set()
        elif text in socket.FOLLOW_UP["en"]:
            follow_up.set()

    call.calls.broadcast.side_effect = on_broadcast
    call.calls.prompt_audio = {
        text: VOICE
        for messages in (socket.ACKNOWLEDGMENT, socket.WAIT_UPDATE, socket.FOLLOW_UP)
        for text in messages["en"]
    }
    monkeypatch.setattr(socket, "stay_for", AsyncMock(return_value={}))
    monkeypatch.setattr(socket, "submit", submit)
    monkeypatch.setattr(socket, "speakable", lambda services, text: text)
    monkeypatch.setattr(socket, "stream_speech", streamed_voice)
    monkeypatch.setattr(socket, "ACKNOWLEDGMENT_DELAY", 0.01)
    monkeypatch.setattr(socket, "PROGRESS_INTERVAL", 0.025)
    async with asyncio.timeout(1):
        assert not await call.control({"type": "text_input", "text": "first question"})
        await acknowledged.wait()
        await reassured.wait()
        assert not await call.control({"type": "text_input", "text": "second question"})
        await follow_up.wait()
        assert requests == ["first question"]
        call.calls.transcript.assert_any_await(call.sid, "guest", "second question")
        release_work.set()
        await asyncio.gather(*call.pending_turns)

    assert requests == ["first question", "second question"]
    saved = [item.args[-1] for item in call.calls.transcript.await_args_list]
    assert saved == [
        "first question",
        "second question",
        "Answer to first question",
        "Answer to second question",
    ]
    broadcasts = call.calls.broadcast.await_args_list
    assert any(item.args[1] == b"\x02" + VOICE for item in broadcasts)
    await asyncio.sleep(0.06)
    assert call.calls.broadcast.await_args_list == broadcasts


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
