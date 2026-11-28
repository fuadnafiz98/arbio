from __future__ import annotations

import base64
import pytest

from services.intake.pipeline import IntakePipeline
from services.sweep import run_quick_sweep


@pytest.mark.asyncio
async def test_intake_mode1_camille_hr1_escalation_and_reto_no_action(repo):
    pipeline = IntakePipeline(repo=repo)

    # Camille asthma + mould -> health_or_danger >= 0.20 -> human lock + urgent case + 112 notice + CopilotCard
    camille_res = await pipeline.handle_guest_message(
        reservation_id="rsv-02979f46a940",
        body="My daughter has asthma and coughed all night because of the black mould in the bathroom!",
        attachments_raw=[
            {
                "filename": "bathroom_mould.jpg",
                "mimeType": "image/jpeg",
                "dataBase64": base64.b64encode(b"\xff\xd8\xff\xe0MOCK_JPEG").decode(),
            }
        ],
    )
    assert camille_res["escalatedToHuman"] is True
    assert camille_res["decisionScores"].health_or_danger >= 0.8
    assert camille_res["copilotCard"] is not None
    assert camille_res["aiReply"] is not None
    assert "112" in camille_res["aiReply"].body

    # Reto benign thanks -> needs_action < 0.20
    reto_res = await pipeline.handle_guest_message(
        reservation_id="rsv-614d8e71fba3",
        body="Danke, war super!",
    )
    assert reto_res["escalatedToHuman"] is False
    assert reto_res["decisionScores"].needs_action < 0.2


@pytest.mark.asyncio
async def test_intake_mode2_voice_note_and_tts_reply(repo):
    pipeline = IntakePipeline(repo=repo)
    res = await pipeline.handle_voice_note(
        reservation_id="rsv-7d4f21c4d58c",
        audio_bytes=b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64,
        filename="../../evil_traversal.wav",  # Must be sanitized safely!
        mime_type="audio/wav",
        want_audio_reply=True,
        transcript_hint="Hi, is there a laundromat open on Sunday near Kanalblick Loft?",
    )
    assert res["transcript"]
    assert res["guestMessage"].modality == "voice_note"
    assert res["aiReply"] is not None
    # Verify WAV reply synthesized and URL is safe
    assert res["aiAudioUrl"] is not None
    assert res["aiAudioUrl"].startswith("/api/v1/uploads/")
    assert ".." not in res["aiAudioUrl"]
    # Carlos's washing machine is out_of_order — reply must NEVER promise working in-unit washer
    assert "washing machine is working" not in res["aiReply"].body.lower()


@pytest.mark.asyncio
async def test_human_reply_blocks_hr3_secret_and_warns_unbacked_claims(repo):
    pipeline = IntakePipeline(repo=repo)
    conv = await repo.get_conversation_by_reservation("rsv-198d6c3f0eda")
    assert conv is not None

    # HR3 raw secret hard-blocked even for human staff
    blocked = await pipeline.handle_human_reply(
        conversation_id=conv.id,
        body="Hey Daniel, try keybox code 1937 in the bike room.",
        sender_name="Lena Hartmann",
    )
    assert blocked["claimCheck"].blocked is True

    # Unbacked vague claim warns human without hard-blocking
    warned = await pipeline.handle_human_reply(
        conversation_id=conv.id,
        body="Guest Experience will be in touch shortly with an update.",
        sender_name="Lena Hartmann",
    )
    assert warned["claimCheck"].blocked is False
    assert len(warned["claimCheck"].warnings) >= 1

    # Fresh Copilot Draft
    card = await pipeline.generate_copilot_draft(conv.id)
    assert card.conversation_id == conv.id
    assert card.draft_reply


@pytest.mark.asyncio
async def test_quick_sweep_detects_t01_t02_t08(repo):
    report = run_quick_sweep(repo)
    kinds = {f.kind for f in report.findings}
    assert "low_battery_lock" in kinds
    assert "reused_keybox_hash" in kinds
    assert "overlapping_reservations" in kinds
