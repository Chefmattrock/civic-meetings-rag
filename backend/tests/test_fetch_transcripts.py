"""fetch_transcripts: only "YouTube has no captions" may be recorded as `no_captions`.

A block or a network failure says nothing about the video. Recording it as `no_captions`
would be permanent (the video leaves `pending`) and would send the whole backlog to the slow
speech-to-text path, so those cases leave the video pending and say why.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from youtube_transcript_api import (
    AgeRestricted,
    InvalidVideoId,
    IpBlocked,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
    YouTubeRequestFailed,
)

from app.db.models import (
    TranscriptSegment,
    TranscriptStatus,
    VerificationStatus,
    Video,
    YoutubeChannel,
)
from app.db.session import async_session_factory, engine
from workers import fetch_transcripts as ft


def _raise(exc_class):
    """An instance of the library's exception without its (version-specific) constructor."""
    exc = exc_class.__new__(exc_class)

    def fetch(self, video_id):
        raise exc

    return fetch


def _api_raising(monkeypatch, exc_class):
    monkeypatch.setattr(ft.YouTubeTranscriptApi, "fetch", _raise(exc_class))


@pytest.mark.parametrize(
    "exc_class",
    [TranscriptsDisabled, NoTranscriptFound, VideoUnavailable, VideoUnplayable, AgeRestricted, InvalidVideoId],
)
def test_a_video_with_no_captions_returns_an_empty_list(monkeypatch, exc_class):
    _api_raising(monkeypatch, exc_class)
    assert ft.fetch_transcript_fallback("https://www.youtube.com/watch?v=abcdefghijk") == []


@pytest.mark.parametrize("exc_class", [IpBlocked, RequestBlocked, PoTokenRequired])
def test_a_block_is_reported_as_a_block(monkeypatch, exc_class):
    _api_raising(monkeypatch, exc_class)
    with pytest.raises(ft.CaptionFetchFailed) as err:
        ft.fetch_transcript_fallback("https://www.youtube.com/watch?v=abcdefghijk")
    assert err.value.blocked is True


@pytest.mark.parametrize("exc_class", [YouTubeRequestFailed, ConnectionError, ValueError])
def test_other_failures_are_transient_not_blocks(monkeypatch, exc_class):
    _api_raising(monkeypatch, exc_class)
    with pytest.raises(ft.CaptionFetchFailed) as err:
        ft.fetch_transcript_fallback("https://www.youtube.com/watch?v=abcdefghijk")
    assert err.value.blocked is False


def test_success_returns_timed_segments(monkeypatch):
    class Item:
        def __init__(self, start, duration, text):
            self.start, self.duration, self.text = start, duration, text

    monkeypatch.setattr(
        ft.YouTubeTranscriptApi, "fetch", lambda self, video_id: [Item(1.0, 2.5, "hello"), Item(3.5, 1.0, "world")]
    )
    assert ft.fetch_transcript_fallback("https://youtu.be/abcdefghijk?t=3") == [
        {"start_sec": 1.0, "end_sec": 3.5, "text": "hello"},
        {"start_sec": 3.5, "end_sec": 4.5, "text": "world"},
    ]


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "1.5"])
def test_limit_must_be_a_positive_whole_number(monkeypatch, capsys, bad):
    """`--limit 0` used to mean "no limit" (the loop tested `if limit`) and so fetched everything."""
    called = []

    async def fake_run(**kwargs):
        called.append(kwargs)

    monkeypatch.setattr(ft, "run", fake_run)
    monkeypatch.setattr("sys.argv", ["fetch_transcripts", "--limit", bad])
    with pytest.raises(SystemExit) as err:
        ft.main()
    assert err.value.code == 2
    assert called == []  # rejected before any work
    assert "--limit" in capsys.readouterr().err


def test_a_positive_limit_is_passed_through(monkeypatch):
    seen = []

    async def fake_run(**kwargs):
        seen.append(kwargs)

    monkeypatch.setattr(ft, "run", fake_run)
    monkeypatch.setattr("sys.argv", ["fetch_transcripts", "--limit", "3"])
    ft.main()
    assert seen == [{"limit": 3}]


def test_the_advice_names_the_way_out():
    assert "left pending" in ft.BLOCKED_ADVICE
    assert "transcribe_whisper_cpp --include-pending" in ft.BLOCKED_ADVICE


# --- the run loop, against Postgres -------------------------------------------------------


async def _seed_videos(count: int) -> list[str]:
    channel = YoutubeChannel(
        id=uuid.uuid4(),
        channel_id="chan1",
        title="chan1",
        url="https://www.youtube.com/channel/chan1",
        verification_status=VerificationStatus.verified,
    )
    ids = [f"vid{i:08d}" for i in range(count)]
    async with async_session_factory() as session:
        session.add(channel)
        await session.flush()
        session.add_all(
            Video(
                id=uuid.uuid4(),
                video_id=vid,
                channel_id=channel.id,
                title=f"Council meeting {vid}",
                url=f"https://www.youtube.com/watch?v={vid}",
            )
            for vid in ids
        )
        await session.commit()
    return ids


async def _statuses() -> dict[str, TranscriptStatus]:
    async with async_session_factory() as session:
        rows = (await session.execute(select(Video.video_id, Video.transcript_status))).all()
    return {video_id: status for video_id, status in rows}


def _plan(monkeypatch, outcomes: dict[str, object]):
    """Decide per video what the caption request does: segments, [], or an exception."""

    def fake(video_url: str):
        outcome = outcomes[video_url.split("v=")[-1]]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(ft, "fetch_transcript_fallback", fake)


SEGMENTS = [{"start_sec": 0.0, "end_sec": 2.0, "text": "hello"}]


@pytest.mark.db
async def test_run_records_success_and_no_captions(monkeypatch):
    ids = await _seed_videos(2)
    _plan(monkeypatch, {ids[0]: SEGMENTS, ids[1]: []})
    try:
        await ft.run()
        assert await _statuses() == {
            ids[0]: TranscriptStatus.success,
            ids[1]: TranscriptStatus.no_captions,
        }
        async with async_session_factory() as session:
            stored = (await session.execute(select(TranscriptSegment.text))).scalars().all()
        assert stored == ["hello"]
    finally:
        await engine.dispose()


@pytest.mark.db
async def test_a_block_stops_the_run_and_leaves_the_rest_pending(monkeypatch, caplog):
    ids = await _seed_videos(3)
    block = ft.CaptionFetchFailed("IpBlocked", blocked=True)
    _plan(monkeypatch, {ids[0]: SEGMENTS, ids[1]: block, ids[2]: SEGMENTS})
    try:
        with caplog.at_level("ERROR", logger=ft.logger.name), pytest.raises(ft.CaptionFetchFailed):
            await ft.run(batch_size=1)
        statuses = await _statuses()
    finally:
        await engine.dispose()

    # Videos are taken in batches of one, in no fixed order: whichever hit the block stays
    # pending, and nothing is marked no_captions because of it.
    assert TranscriptStatus.no_captions not in statuses.values()
    assert TranscriptStatus.pending in statuses.values()
    assert "blocking caption requests" in caplog.text


@pytest.mark.db
async def test_a_transient_failure_leaves_the_video_pending_and_the_loop_ends(monkeypatch):
    ids = await _seed_videos(3)
    transient = ft.CaptionFetchFailed("ConnectionError", blocked=False)
    _plan(monkeypatch, {ids[0]: transient, ids[1]: SEGMENTS, ids[2]: transient})
    try:
        await ft.run(batch_size=1)  # must return: a failed video is not fetched again forever
        statuses = await _statuses()
    finally:
        await engine.dispose()

    assert statuses[ids[1]] == TranscriptStatus.success
    assert statuses[ids[0]] == TranscriptStatus.pending
    assert statuses[ids[2]] == TranscriptStatus.pending


@pytest.mark.db
async def test_limit_counts_only_recorded_videos(monkeypatch):
    ids = await _seed_videos(3)
    transient = ft.CaptionFetchFailed("ConnectionError", blocked=False)
    _plan(monkeypatch, {ids[0]: transient, ids[1]: SEGMENTS, ids[2]: SEGMENTS})
    try:
        await ft.run(batch_size=1, limit=1)
        recorded = [s for s in (await _statuses()).values() if s == TranscriptStatus.success]
    finally:
        await engine.dispose()
    assert len(recorded) == 1
