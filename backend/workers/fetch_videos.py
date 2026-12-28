"""
Phase 2a: Fetch recent meeting videos from verified channels.

Uses yt-dlp by default (no Agent.ai). Falls back to Agent.ai only when
USE_AGENT_AI_FOR_VIDEOS=true in .env.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert

from app.agent_ai.client import AgentAIClient
from app.config import get_settings
from app.db.models import TranscriptStatus, VerificationStatus, Video, YoutubeChannel
from app.db.session import async_session_factory
from discovery.channel_parser import extract_video_items, is_meeting_video, parse_published_at, parse_video_id
from discovery.ytdlp_helper import list_channel_videos, ytdlp_available

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 365


async def _upsert_videos(channel: YoutubeChannel, items: list[dict]) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=LOOKBACK_DAYS)
    count = 0

    async with async_session_factory() as session:
        for item in items:
            title = str(item.get("title") or "").strip()
            if not title or not is_meeting_video(title):
                continue

            url = str(item.get("url") or "")
            if not url:
                vid = item.get("video_id")
                if vid:
                    url = f"https://www.youtube.com/watch?v={vid}"
            if not url:
                continue

            published = item.get("published_at")
            if isinstance(published, str):
                published = parse_published_at(published)
            if published and published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
            if published and published < cutoff:
                continue

            video_id = item.get("video_id") or parse_video_id(url, item)
            stmt = insert(Video).values(
                id=uuid.uuid4(),
                video_id=video_id,
                channel_id=channel.id,
                title=title,
                published_at=published,
                url=url,
                has_transcript=False,
                transcript_status=TranscriptStatus.pending,
            )
            stmt = stmt.on_conflict_do_nothing(index_elements=["video_id"])
            await session.execute(stmt)
            count += 1

        await session.commit()

    return count


async def fetch_channel_videos_ytdlp(channel: YoutubeChannel) -> int:
    items = await asyncio.to_thread(list_channel_videos, channel.url, LOOKBACK_DAYS)
    return await _upsert_videos(channel, items)


async def fetch_channel_videos_agentai(client: AgentAIClient, channel: YoutubeChannel) -> int:
    data = await client.get_youtube_channel(channel.url)
    raw_items = extract_video_items(data)
    items = []
    for item in raw_items:
        title = str(item.get("title") or item.get("name") or "").strip()
        url = str(item.get("link") or item.get("url") or "")
        if not url:
            vid = item.get("video_id") or item.get("id")
            if vid:
                url = f"https://www.youtube.com/watch?v={vid}"
        published = parse_published_at(
            item.get("published_at") or item.get("publishDate") or item.get("date")
        )
        items.append(
            {
                "title": title,
                "url": url,
                "video_id": parse_video_id(url, item),
                "published_at": published,
            }
        )
    return await _upsert_videos(channel, items)


async def fetch_channel_videos(client: AgentAIClient | None, channel: YoutubeChannel) -> int:
    settings = get_settings()
    use_agent = settings.use_agent_ai_for_videos

    if not use_agent and ytdlp_available():
        try:
            return await fetch_channel_videos_ytdlp(channel)
        except Exception as e:
            logger.warning("yt-dlp failed for %s: %s", channel.url, e)

    if client:
        try:
            return await fetch_channel_videos_agentai(client, channel)
        except Exception as e:
            logger.error("Agent.ai failed for %s: %s", channel.url, e)

    if ytdlp_available():
        return await fetch_channel_videos_ytdlp(channel)

    logger.error("No video source available for %s (install yt-dlp or enable Agent.ai)", channel.url)
    return 0


async def run(
    limit: int | None = None,
    only_missing: bool = False,
    channel_urls: list[str] | None = None,
) -> None:
    settings = get_settings()
    client = AgentAIClient() if settings.use_agent_ai_for_videos else None
    processed = 0
    total_videos = 0

    if not settings.use_agent_ai_for_videos:
        if ytdlp_available():
            logger.info("Using yt-dlp for video listing (Agent.ai disabled)")
        else:
            logger.warning("yt-dlp not installed — install it (https://github.com/yt-dlp/yt-dlp) and put it on PATH")

    async with async_session_factory() as session:
        stmt = select(YoutubeChannel).where(
            YoutubeChannel.verification_status.in_(
                [VerificationStatus.verified, VerificationStatus.needs_review]
            )
        )
        if channel_urls:
            normalized = {u.rstrip("/") for u in channel_urls}
            stmt = stmt.where(YoutubeChannel.url.in_(normalized))
        if only_missing:
            stmt = stmt.where(~exists(select(Video.id).where(Video.channel_id == YoutubeChannel.id)))
        stmt = stmt.order_by(YoutubeChannel.title)
        if limit:
            stmt = stmt.limit(limit)
        result = await session.execute(stmt)
        channels = list(result.scalars().all())

    logger.info("Fetching videos for %d channel(s)%s", len(channels), " (no existing videos)" if only_missing else "")

    for channel in channels:
        added = await fetch_channel_videos(client, channel)
        total_videos += added
        processed += 1
        logger.info("Channel %s: added %d videos", channel.title, added)

    logger.info("Done. Processed %d channels, %d new videos.", processed, total_videos)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Fetch meeting videos from YouTube channels")
    parser.add_argument("--limit", type=int, help="Max channels to process")
    parser.add_argument(
        "--only-missing",
        action="store_true",
        help="Only fetch for channels that have no videos in the database yet",
    )
    parser.add_argument(
        "--urls",
        nargs="+",
        metavar="URL",
        help="Fetch only these channel URLs (e.g. https://www.youtube.com/@handle)",
    )
    args = parser.parse_args()
    asyncio.run(run(limit=args.limit, only_missing=args.only_missing, channel_urls=args.urls))


if __name__ == "__main__":
    main()
