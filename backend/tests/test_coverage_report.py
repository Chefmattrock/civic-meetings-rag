"""scripts.coverage_report: counts come from the database, scoped by state.

Runs against the compose Postgres (see conftest.py). The corpus is tiny and every expected
number is worked out by hand in `_seed`'s comments.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.db.models import (
    Jurisdiction,
    JurisdictionChannel,
    JurisdictionType,
    TranscriptChunk,
    TranscriptSegment,
    TranscriptStatus,
    VerificationStatus,
    Video,
    YoutubeChannel,
)
from app.db.session import async_session_factory, engine
from scripts import coverage_report

pytestmark = pytest.mark.db


def _place(name: str, state: str) -> Jurisdiction:
    return Jurisdiction(id=uuid.uuid4(), name=name, state=state, jurisdiction_type=JurisdictionType.city)


def _channel(channel_id: str) -> YoutubeChannel:
    return YoutubeChannel(
        id=uuid.uuid4(),
        channel_id=channel_id,
        title=channel_id,
        url=f"https://www.youtube.com/channel/{channel_id}",
        verification_status=VerificationStatus.verified,
    )


def _video(channel: YoutubeChannel, video_id: str, status: TranscriptStatus, duration: int | None) -> Video:
    return Video(
        id=uuid.uuid4(),
        video_id=video_id,
        channel_id=channel.id,
        title=f"Council meeting {video_id}",
        url=f"https://www.youtube.com/watch?v={video_id}",
        transcript_status=status,
        duration_sec=duration,
    )


async def _seed() -> None:
    """Rhode Island: places A and B share channel ch1. Massachusetts: place C has ch2.

    - ch1 has v1 (transcribed, one hour, 2 chunks, 3 segments) and v2 (pending).
    - ch2 has v3 (transcribed, no duration recorded).
    A and B each see both of ch1's videos; the shared channel's videos are counted once.
    """
    a, b, c = _place("Alpha", "RI"), _place("Bravo", "RI"), _place("Charlie", "MA")
    ch1, ch2 = _channel("chan1"), _channel("chan2")
    v1 = _video(ch1, "vid00000001", TranscriptStatus.success, 3600)
    v2 = _video(ch1, "vid00000002", TranscriptStatus.pending, None)
    v3 = _video(ch2, "vid00000003", TranscriptStatus.success, None)
    async with async_session_factory() as session:
        session.add_all([a, b, c, ch1, ch2])
        await session.flush()
        session.add_all(
            [
                JurisdictionChannel(id=uuid.uuid4(), jurisdiction_id=a.id, channel_id=ch1.id),
                JurisdictionChannel(id=uuid.uuid4(), jurisdiction_id=b.id, channel_id=ch1.id),
                JurisdictionChannel(id=uuid.uuid4(), jurisdiction_id=c.id, channel_id=ch2.id),
                v1,
                v2,
                v3,
            ]
        )
        await session.flush()
        session.add_all(
            [TranscriptChunk(id=uuid.uuid4(), video_id=v1.id, chunk_index=i, text="x" * 10) for i in range(2)]
            + [
                TranscriptSegment(id=uuid.uuid4(), video_id=v1.id, start_sec=float(i), text="hello")
                for i in range(3)
            ]
        )
        await session.commit()


async def _collect(state: str | None) -> dict:
    async with async_session_factory() as session:
        return await coverage_report.collect(session, state)


async def test_scope_is_one_state_and_a_shared_channel_counts_once():
    await _seed()
    try:
        stats = await _collect("RI")
    finally:
        await engine.dispose()

    assert stats["funnel"] == {
        "places": 2,
        "with_channel": 2,
        "with_video": 2,
        "with_transcript": 2,
        "searchable": 2,
    }
    assert stats["video_status"] == {"success": 1, "pending": 1}
    assert stats["channel_status"] == {"verified": 1}
    assert stats["audio"] == {"transcribed": 1, "with_duration": 1, "seconds": 3600}
    assert stats["index"] == {"chunks": 2, "embedded": 0, "chars": 20, "segments": 3}
    assert [(r["name"], r["transcribed"], r["total"]) for r in stats["top_places"]] == [
        ("Alpha", 1, 2),
        ("Bravo", 1, 2),
    ]


async def test_state_filter_excludes_the_other_state_and_none_means_every_state():
    await _seed()
    try:
        ma = await _collect("MA")
        everything = await _collect(None)
    finally:
        await engine.dispose()

    assert ma["funnel"]["places"] == 1
    assert ma["video_status"] == {"success": 1}
    assert ma["index"]["chunks"] == 0  # v3 has no chunks; v1's belong to Rhode Island
    assert ma["audio"] == {"transcribed": 1, "with_duration": 0, "seconds": 0}
    assert everything["funnel"]["places"] == 3
    assert everything["video_status"] == {"success": 2, "pending": 1}


async def test_an_empty_database_renders_without_dividing_by_zero():
    try:
        stats = await _collect("MA")
    finally:
        await engine.dispose()
    text = coverage_report.render(stats, scope="MA", today=date(2026, 12, 16))
    assert "Generated 2026-12-16 (UTC). Scope: MA." in text
    assert "| Places in the database | 0 | -- |" in text
    assert "Channels: 0." in text


async def test_render_reports_the_numbers_and_notes_missing_durations():
    await _seed()
    try:
        stats = await _collect(None)
    finally:
        await engine.dispose()
    text = coverage_report.render(stats, scope="all states", today=date(2026, 12, 16))
    assert "| With a YouTube channel | 3 | 100.0% |" in text
    assert "| success | 2 | 66.7% |" in text
    assert "| **Total** | **3** | |" in text
    assert "Chunks: 2, of which 0 have an embedding vector" in text
    # v3 is transcribed but has no duration, so the hours figure says it is partial.
    assert "Audio transcribed: about 1 hours (duration known for 1 of 2 transcribed videos)" in text
