import re
from typing import Any

MEETING_KEYWORDS = re.compile(
    r"\b(council|commission|meeting|session|board|agenda|hearing|supervisors|aldermen|select board)\b",
    re.I,
)
NEGATIVE_KEYWORDS = re.compile(
    r"\b(news|tv|podcast|activist|campaign|parody|fan|highlights|sports)\b",
    re.I,
)
GOVERNMENT_ACCESS_MARKERS = re.compile(
    r"\b(public access|community television|community media|government meeting|"
    r"government video|municipal meeting|city meeting|town meeting)\b",
    re.I,
)
DATE_PATTERN = re.compile(r"\b(20\d{2}|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", re.I)


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def score_channel_candidate(
    jurisdiction_name: str,
    state: str,
    channel_title: str,
    channel_description: str | None,
    video_titles: list[str],
) -> float:
    """Score 0-1 how likely a channel is an official government meeting channel."""
    score = 0.0
    name_norm = _normalize(jurisdiction_name)
    title_norm = _normalize(channel_title)
    desc_norm = _normalize(channel_description or "")

    if name_norm in title_norm or name_norm in desc_norm:
        score += 0.35
    elif any(part in title_norm for part in name_norm.split() if len(part) > 3):
        score += 0.2

    state_lower = state.lower()
    if f" {state_lower} " in f" {title_norm} " or state_lower in desc_norm:
        score += 0.1

    gov_markers = ("city of", "town of", "village of", "county of", "borough of", "government", "official")
    if any(m in title_norm for m in gov_markers):
        score += 0.15

    combined_videos = " ".join(video_titles[:20])
    if MEETING_KEYWORDS.search(channel_title + " " + combined_videos):
        score += 0.2

    meeting_like = sum(1 for t in video_titles[:20] if MEETING_KEYWORDS.search(t))
    if meeting_like >= 3:
        score += 0.15
    elif meeting_like >= 1:
        score += 0.05

    if DATE_PATTERN.search(combined_videos):
        score += 0.05

    combined_profile = f"{channel_title} {channel_description or ''}"
    if NEGATIVE_KEYWORDS.search(channel_title) and not GOVERNMENT_ACCESS_MARKERS.search(
        combined_profile
    ):
        score -= 0.3
    if re.search(r"\bmedia\b", channel_title, re.I) and not GOVERNMENT_ACCESS_MARKERS.search(
        combined_profile
    ):
        score -= 0.2

    return max(0.0, min(1.0, score))


def extract_channel_urls_from_search(results: dict[str, Any]) -> list[str]:
    """Extract YouTube channel URLs from Agent.ai search responses."""
    urls: list[str] = []
    seen: set[str] = set()

    def add(url: str | None) -> None:
        if not url or "youtube.com" not in url:
            return
        if "/watch" in url or "/shorts/" in url:
            return
        if url not in seen:
            seen.add(url)
            urls.append(url)

    for key in ("channels", "channel_results", "results"):
        items = results.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    add(item.get("link") or item.get("url") or item.get("channel_url"))

    for key in ("videos", "items"):
        items = results.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    add(item.get("channel_url") or item.get("channel_link"))
                    channel = item.get("channel")
                    if isinstance(channel, dict):
                        add(channel.get("link") or channel.get("url"))

    organic = results.get("organic_results") or results.get("search_results")
    if isinstance(organic, list):
        for item in organic:
            if isinstance(item, dict):
                add(item.get("link") or item.get("url"))

    return urls


def parse_channel_id(url: str, data: dict[str, Any]) -> str:
    if data.get("channel_id"):
        return str(data["channel_id"])
    if data.get("id"):
        return str(data["id"])
    match = re.search(r"youtube\.com/channel/([^/?]+)", url)
    if match:
        return match.group(1)
    handle = re.search(r"youtube\.com/@([^/?]+)", url)
    if handle:
        return f"@{handle.group(1)}"
    return url.rstrip("/").split("/")[-1]
