"""
Phase 2b: Fetch transcripts for pending videos.

A video ends as `success` (captions stored) or `no_captions` (YouTube has none to give).
Anything that goes wrong for another reason, above all YouTube blocking this network, says
nothing about the video, so the video is left `pending` and the run says why.
"""

import argparse
import asyncio
import logging
import sys
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from youtube_transcript_api import (
    AgeRestricted,
    InvalidVideoId,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
    YouTubeTranscriptApi,
)

from app.agent_ai.client import AgentAIClient
from app.config import get_settings
from app.db.models import TranscriptSegment, TranscriptStatus, Video
from app.db.session import async_session_factory
from discovery.channel_parser import extract_transcript_segments

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BATCH_SIZE = 25

# YouTube says there are no captions to get for this video. Only these mean `no_captions`.
NO_CAPTIONS_ERRORS = (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
    VideoUnplayable,
    AgeRestricted,
    InvalidVideoId,
)
# YouTube is refusing this network. Common on cloud hosts, and after many requests from one IP.
BLOCKED_ERRORS = (RequestBlocked, PoTokenRequired)

BLOCKED_ADVICE = (
    "YouTube is blocking caption requests from this network. The videos it affected were left "
    "pending, not marked as having no captions. Wait and run this again, try a different "
    "network, or skip captions and transcribe the audio locally with "
    "`python -m workers.transcribe_whisper_cpp --include-pending` (see docs/configuration.md)."
)


class CaptionFetchFailed(Exception):
    """A caption request failed for a reason that says nothing about the video itself."""

    def __init__(self, reason: str, *, blocked: bool) -> None:
        super().__init__(reason)
        self.blocked = blocked


def fetch_transcript_fallback(video_url: str) -> list[dict]:
    """Captions through youtube-transcript-api, as timed segments.

    Returns [] when the video has no captions. Raises CaptionFetchFailed when the request
    failed for any other reason (`blocked=True` for a block), so the caller can leave the
    video pending instead of recording a false `no_captions`.
    """
    video_id = video_url.split("v=")[-1].split("&")[0]
    if "youtu.be/" in video_url:
        video_id = video_url.split("youtu.be/")[-1].split("?")[0]

    try:
        fetched = YouTubeTranscriptApi().fetch(video_id)
        return [
            {
                "start_sec": float(item.start),
                "end_sec": float(item.start) + float(item.duration),
                "text": item.text,
            }
            for item in fetched
        ]
    except NO_CAPTIONS_ERRORS as exc:
        logger.debug("No captions for %s: %s", video_url, type(exc).__name__)
        return []
    except BLOCKED_ERRORS as exc:
        raise CaptionFetchFailed(type(exc).__name__, blocked=True) from exc
    except Exception as exc:  # noqa: BLE001 — a network or parsing failure: not the video's fault
        raise CaptionFetchFailed(type(exc).__name__, blocked=False) from exc


async def fetch_transcript_for_video(client: AgentAIClient | None, video: Video) -> TranscriptStatus:
    settings = get_settings()
    segments: list[dict] = []

    if settings.use_agent_ai_for_transcripts and client:
        try:
            data = await client.get_youtube_transcript(video.url)
            segments = extract_transcript_segments(data)
        except Exception as e:
            logger.warning("Agent.ai transcript failed for %s: %s", video.url, e)

    if not segments:
        segments = fetch_transcript_fallback(video.url)

    async with async_session_factory() as session:
        video = await session.merge(video)

        if not segments:
            video.transcript_status = TranscriptStatus.no_captions
            video.has_transcript = False
            await session.commit()
            return TranscriptStatus.no_captions

        for seg in segments:
            await session.execute(
                insert(TranscriptSegment).values(
                    id=uuid.uuid4(),
                    video_id=video.id,
                    start_sec=seg["start_sec"],
                    end_sec=seg.get("end_sec"),
                    text=seg["text"],
                )
            )

        video.transcript_status = TranscriptStatus.success
        video.has_transcript = True
        await session.commit()
        return TranscriptStatus.success


async def run(batch_size: int = BATCH_SIZE, limit: int | None = None) -> None:
    settings = get_settings()
    client = AgentAIClient() if settings.use_agent_ai_for_transcripts else None
    if not settings.use_agent_ai_for_transcripts:
        logger.info("Using youtube-transcript-api for transcripts (Agent.ai disabled)")
    processed = 0
    # Videos whose request failed stay pending, so they must be left out of the next batch or
    # the loop would fetch them again forever.
    left_pending: set[uuid.UUID] = set()

    while True:
        async with async_session_factory() as session:
            stmt = select(Video).where(Video.transcript_status == TranscriptStatus.pending)
            if left_pending:
                stmt = stmt.where(Video.id.not_in(left_pending))
            result = await session.execute(stmt.limit(batch_size))
            videos = list(result.scalars().all())

        if not videos:
            logger.info("No pending videos.")
            break

        for video in videos:
            try:
                status = await fetch_transcript_for_video(client, video)
            except CaptionFetchFailed as exc:
                left_pending.add(video.id)
                if exc.blocked:
                    logger.error("%s (%s)", BLOCKED_ADVICE, exc)
                    raise
                logger.warning("Caption request failed for %s (%s); left pending", video.url, exc)
                continue
            logger.info("Video %s: %s", video.title[:60], status.value)
            processed += 1
            if limit and processed >= limit:
                logger.info("Reached --limit; processed %d videos.", processed)
                return

    logger.info(
        "Processed %d videos%s.",
        processed,
        f"; {len(left_pending)} left pending after a failed request" if left_pending else "",
    )


def _positive_int(value: str) -> int:
    """argparse type: a whole number of at least 1. `--limit 0` must not mean "no limit"."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1 (leave --limit out to fetch every pending video)")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch captions for pending videos")
    parser.add_argument(
        "--limit",
        type=_positive_int,
        help="Stop after this many videos (default: every pending video). "
        "Use a small number for a first run.",
    )
    args = parser.parse_args()
    try:
        asyncio.run(run(limit=args.limit))
    except CaptionFetchFailed:
        sys.exit(1)  # the reason has already been logged


if __name__ == "__main__":
    main()
