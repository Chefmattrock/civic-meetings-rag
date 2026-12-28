import re
from datetime import UTC, datetime
from typing import Any

# Local-government meeting titles conventionally carry the meeting date,
# e.g. "Melrose City Council Meeting 5-16-19", "... 05-21-2026", or
# "Regular City Council Meeting - June 11, 2026" — far more reliable than
# yt-dlp's flat-playlist approximate_date, which is only accurate to within
# a day for brand-new uploads and degrades to coarse "N months/years ago"
# buckets (all sharing one fabricated day-of-month) for anything older.
TITLE_DATE_PATTERN = re.compile(r"(\d{1,2})[-/](\d{1,2})[-/](\d{2}|\d{4})\s*$")

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)
TITLE_MONTH_NAME_PATTERN = re.compile(
    rf"\b({_MONTHS})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I
)


def parse_date_from_title(title: str) -> datetime | None:
    title = title.strip()

    match = TITLE_DATE_PATTERN.search(title)
    if match:
        month, day, year = (int(g) for g in match.groups())
        if year < 100:
            year += 2000
        try:
            return datetime(year, month, day, tzinfo=UTC)
        except ValueError:
            pass

    match = TITLE_MONTH_NAME_PATTERN.search(title)
    if match:
        month_name, day, year = match.groups()
        try:
            month = datetime.strptime(month_name[:3], "%b").month
            return datetime(int(year), month, int(day), tzinfo=UTC)
        except ValueError:
            pass

    return None


def parse_published_at(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value)
    for fmt in (
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%b %d, %Y",
    ):
        try:
            return datetime.strptime(text.replace("+00:00", "Z"), fmt.replace("%z", "Z"))
        except ValueError:
            continue
    return None


def parse_video_id(url: str, data: dict[str, Any]) -> str:
    if data.get("video_id"):
        return str(data["video_id"])
    if data.get("id") and len(str(data["id"])) == 11:
        return str(data["id"])
    match = re.search(r"(?:v=|/shorts/|youtu\.be/)([A-Za-z0-9_-]{11})", url)
    if match:
        return match.group(1)
    return url.rstrip("/").split("/")[-1][:32]


MEETING_TITLE_PATTERN = re.compile(
    r"\b(council|commission|meeting|session|board|agenda|hearing|workshop|committee|supervisors|aldermen|select board|town hall)\b",
    re.I,
)


def is_meeting_video(title: str) -> bool:
    return bool(MEETING_TITLE_PATTERN.search(title))


def extract_video_items(channel_data: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("videos", "items", "recent_videos"):
        items = channel_data.get(key)
        if isinstance(items, list):
            return [i for i in items if isinstance(i, dict)]

    sections = channel_data.get("videos_sections")
    if isinstance(sections, list):
        videos: list[dict[str, Any]] = []
        for section in sections:
            if not isinstance(section, dict):
                continue
            section_videos = section.get("videos")
            if isinstance(section_videos, list):
                videos.extend(v for v in section_videos if isinstance(v, dict))
        if videos:
            return videos

    return []


def normalize_youtube_channel_response(data: dict[str, Any]) -> dict[str, Any]:
    """Flatten SearchAPI-style youtube_channel payloads for scoring and storage."""
    if not isinstance(data, dict):
        return {}

    channel = data.get("channel") if isinstance(data.get("channel"), dict) else {}
    about = data.get("about") if isinstance(data.get("about"), dict) else {}
    normalized = dict(data)

    normalized["title"] = (
        channel.get("title") or data.get("title") or data.get("name") or about.get("title")
    )
    normalized["name"] = normalized["title"]
    normalized["description"] = (
        channel.get("description") or about.get("description") or data.get("description")
    )
    normalized["channel_id"] = channel.get("id") or data.get("channel_id") or data.get("id")
    normalized["subscriber_count"] = (
        channel.get("subscribers") or about.get("subscribers") or data.get("subscriber_count")
    )
    normalized["video_count"] = (
        channel.get("videos") or about.get("videos") or data.get("video_count")
    )

    videos = extract_video_items(data)
    if videos:
        normalized["videos"] = videos

    return normalized


def extract_transcript_segments(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize transcript payloads from Agent.ai or youtube-transcript-api."""
    segments: list[dict[str, Any]] = []

    raw = data.get("transcript") or data.get("segments") or data.get("items") or data
    if isinstance(raw, str):
        return [{"start_sec": 0.0, "end_sec": None, "text": raw.strip()}]

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                segments.append({"start_sec": 0.0, "end_sec": None, "text": item})
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content") or ""
                start = item.get("start") or item.get("start_sec") or item.get("offset") or 0.0
                duration = item.get("duration") or item.get("dur") or 0.0
                end = item.get("end") or item.get("end_sec")
                if end is None and duration:
                    end = float(start) + float(duration)
                if text:
                    segments.append(
                        {"start_sec": float(start), "end_sec": float(end) if end else None, "text": text}
                    )
    elif isinstance(raw, dict) and raw.get("text"):
        segments.append({"start_sec": 0.0, "end_sec": None, "text": raw["text"]})

    return segments
