"""List recent videos from a YouTube channel using yt-dlp (https://github.com/yt-dlp/yt-dlp)."""

import json
import logging
import shutil
import subprocess
from datetime import UTC, datetime, timedelta

from discovery.channel_parser import parse_date_from_title

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 365


def ytdlp_available() -> bool:
    return shutil.which("yt-dlp") is not None


def list_channel_videos(channel_url: str, lookback_days: int = LOOKBACK_DAYS) -> list[dict]:
    """
    Return video dicts: video_id, title, url, published_at (datetime|None).
    Uses --flat-playlist for speed; fetches metadata per video only when needed.
    """
    if not ytdlp_available():
        raise RuntimeError("yt-dlp not found — install it (https://github.com/yt-dlp/yt-dlp) and put it on PATH")

    cmd = [
        "yt-dlp",
        "--flat-playlist",
        "--dump-single-json",
        "--playlist-end",
        "100",
        # flat-playlist skips per-video metadata, so timestamp/upload_date are
        # normally absent; this arg backfills an approximate date (±1-2 days)
        # from the channel listing page itself, no extra requests needed.
        "--extractor-args",
        "youtubetab:approximate_date=true",
        f"{channel_url}/videos",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
    if result.returncode != 0:
        # Some /@handle URLs need the URL as-is
        cmd[-1] = channel_url
        result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)

    if result.returncode != 0:
        logger.error("yt-dlp failed for %s: %s", channel_url, result.stderr[:500])
        return []

    cutoff = datetime.now(UTC) - timedelta(days=lookback_days)
    videos: list[dict] = []

    for line in result.stdout.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue

        if entry.get("_type") == "playlist":
            for item in entry.get("entries") or []:
                if isinstance(item, dict):
                    parsed = _parse_entry(item, cutoff)
                    if parsed:
                        videos.append(parsed)
        else:
            parsed = _parse_entry(entry, cutoff)
            if parsed:
                videos.append(parsed)

    # approximate_date is flaky: identical requests sometimes come back with
    # every timestamp missing (YouTube continuation-page variance). Retry a
    # couple of times rather than silently losing published_at for the batch.
    if videos and not any(v["published_at"] for v in videos):
        for attempt in range(2):
            logger.warning(
                "yt-dlp returned no published_at for any video on %s, retrying (%d/2)",
                channel_url,
                attempt + 1,
            )
            retry = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
            if retry.returncode != 0:
                continue
            retry_videos: list[dict] = []
            for line in retry.stdout.strip().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("_type") == "playlist":
                    for item in entry.get("entries") or []:
                        if isinstance(item, dict):
                            parsed = _parse_entry(item, cutoff)
                            if parsed:
                                retry_videos.append(parsed)
                else:
                    parsed = _parse_entry(entry, cutoff)
                    if parsed:
                        retry_videos.append(parsed)
            if retry_videos and any(v["published_at"] for v in retry_videos):
                return retry_videos

    return videos


def _parse_entry(entry: dict, cutoff: datetime) -> dict | None:
    video_id = entry.get("id") or entry.get("url", "").split("v=")[-1][:11]
    title = entry.get("title") or ""
    if not video_id or not title or video_id.startswith("UC"):
        return None

    # Meeting titles carry the actual meeting date; yt-dlp's flat-playlist
    # timestamp is only an approximation (bucketed to "N months/years ago"
    # for anything not brand-new) so prefer the title when it parses.
    published = parse_date_from_title(title)
    if not published:
        ts = entry.get("timestamp") or entry.get("release_timestamp")
        if ts:
            published = datetime.fromtimestamp(ts, tz=UTC)
        elif entry.get("upload_date"):
            try:
                published = datetime.strptime(entry["upload_date"], "%Y%m%d").replace(tzinfo=UTC)
            except ValueError:
                pass

    if published and published < cutoff:
        return None

    return {
        "video_id": video_id,
        "title": title,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "published_at": published,
    }
