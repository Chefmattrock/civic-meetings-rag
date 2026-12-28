"""
Coverage report: how much of a database's scope has been ingested, transcribed and indexed.

Run from `backend/` with the virtualenv active:

    python -m scripts.coverage_report                # the TARGET_STATE scope (default MA)
    python -m scripts.coverage_report --state RI
    python -m scripts.coverage_report --all-states

It prints Markdown and reads only the database named by DATABASE_URL: counts, no content.
"place" below means a row of `jurisdictions`.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import async_session_factory, engine

TOP_PLACES = 10

# Every query starts from the same three sets: the places in scope, the channels linked to
# them, and those channels' videos. A video whose channel serves several places counts once.
_SCOPE = """
WITH places AS (
    SELECT id, name FROM jurisdictions
    WHERE CAST(:state AS text) IS NULL OR state = CAST(:state AS text)
),
chans AS (
    SELECT DISTINCT jc.channel_id FROM jurisdiction_channels jc JOIN places p ON p.id = jc.jurisdiction_id
),
vids AS (
    SELECT v.id, v.transcript_status, v.duration_sec
    FROM videos v WHERE v.channel_id IN (SELECT channel_id FROM chans)
)
"""

_FUNNEL = (
    _SCOPE
    + """
SELECT
    (SELECT count(*) FROM places) AS places,
    (SELECT count(DISTINCT p.id) FROM places p
        JOIN jurisdiction_channels jc ON jc.jurisdiction_id = p.id) AS with_channel,
    (SELECT count(DISTINCT p.id) FROM places p
        JOIN jurisdiction_channels jc ON jc.jurisdiction_id = p.id
        JOIN videos v ON v.channel_id = jc.channel_id) AS with_video,
    (SELECT count(DISTINCT p.id) FROM places p
        JOIN jurisdiction_channels jc ON jc.jurisdiction_id = p.id
        JOIN videos v ON v.channel_id = jc.channel_id
        WHERE v.transcript_status = 'success') AS with_transcript,
    (SELECT count(DISTINCT p.id) FROM places p
        JOIN jurisdiction_channels jc ON jc.jurisdiction_id = p.id
        JOIN videos v ON v.channel_id = jc.channel_id
        JOIN transcript_chunks c ON c.video_id = v.id) AS searchable
"""
)

_VIDEO_STATUS = _SCOPE + "SELECT transcript_status::text AS status, count(*) AS n FROM vids GROUP BY 1"

_CHANNEL_STATUS = (
    _SCOPE
    + """
SELECT verification_status::text AS status, count(*) AS n
FROM youtube_channels WHERE id IN (SELECT channel_id FROM chans) GROUP BY 1
"""
)

_AUDIO = (
    _SCOPE
    + """
SELECT
    count(*) FILTER (WHERE transcript_status = 'success') AS transcribed,
    count(*) FILTER (WHERE transcript_status = 'success' AND duration_sec IS NOT NULL) AS with_duration,
    coalesce(sum(duration_sec) FILTER (WHERE transcript_status = 'success'), 0) AS seconds
FROM vids
"""
)

_INDEX = (
    _SCOPE
    + """
SELECT
    (SELECT count(*) FROM transcript_chunks c JOIN vids v ON v.id = c.video_id) AS chunks,
    (SELECT count(c.embedding) FROM transcript_chunks c JOIN vids v ON v.id = c.video_id) AS embedded,
    (SELECT coalesce(sum(length(c.text)), 0) FROM transcript_chunks c JOIN vids v ON v.id = c.video_id) AS chars,
    (SELECT count(*) FROM transcript_segments s JOIN vids v ON v.id = s.video_id) AS segments
"""
)

_TOP_PLACES = (
    _SCOPE
    + f"""
SELECT p.name,
    count(DISTINCT v.id) FILTER (WHERE v.transcript_status = 'success') AS transcribed,
    count(DISTINCT v.id) AS total
FROM places p
JOIN jurisdiction_channels jc ON jc.jurisdiction_id = p.id
JOIN videos v ON v.channel_id = jc.channel_id
GROUP BY p.id, p.name
ORDER BY transcribed DESC, total DESC, p.name
LIMIT {TOP_PLACES}
"""
)


async def collect(session: AsyncSession, state: str | None) -> dict[str, Any]:
    """Run every query for one scope (a two-letter state, or None for all states)."""
    params = {"state": state}

    async def one(sql: str) -> dict[str, Any]:
        return dict((await session.execute(text(sql), params)).mappings().one())

    async def many(sql: str) -> list[dict[str, Any]]:
        return [dict(r) for r in (await session.execute(text(sql), params)).mappings().all()]

    return {
        "funnel": await one(_FUNNEL),
        "video_status": {r["status"]: r["n"] for r in await many(_VIDEO_STATUS)},
        "channel_status": {r["status"]: r["n"] for r in await many(_CHANNEL_STATUS)},
        "audio": await one(_AUDIO),
        "index": await one(_INDEX),
        "top_places": await many(_TOP_PLACES),
    }


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "--"


def render(stats: dict[str, Any], *, scope: str, today: date) -> str:
    """Format `collect`'s result as Markdown."""
    f = stats["funnel"]
    status = stats["video_status"]
    videos = sum(status.values())
    transcribed = status.get("success", 0)
    channels = sum(stats["channel_status"].values())
    audio = stats["audio"]
    index = stats["index"]

    lines = [
        "# Coverage report",
        "",
        f"Generated {today.isoformat()} (UTC). Scope: {scope}.",
        "",
        "## Coverage funnel",
        "",
        "| Stage | Places | % of places |",
        "|---|---:|---:|",
        f"| Places in the database | {f['places']:,} | {_pct(f['places'], f['places'])} |",
        f"| With a YouTube channel | {f['with_channel']:,} | {_pct(f['with_channel'], f['places'])} |",
        f"| With at least one video | {f['with_video']:,} | {_pct(f['with_video'], f['places'])} |",
        f"| With at least one transcribed video | {f['with_transcript']:,} | {_pct(f['with_transcript'], f['places'])} |",
        f"| With searchable text (indexed chunks) | {f['searchable']:,} | {_pct(f['searchable'], f['places'])} |",
        "",
        "## Videos",
        "",
        "| Transcript status | Videos | % of videos |",
        "|---|---:|---:|",
    ]
    for name in ("success", "pending", "no_captions", "failed"):
        n = status.get(name, 0)
        lines.append(f"| {name} | {n:,} | {_pct(n, videos)} |")
    lines.append(f"| **Total** | **{videos:,}** | |")

    if channels:
        by_status = ", ".join(f"{n:,} {name}" for name, n in sorted(stats["channel_status"].items()))
        channel_line = f"Channels: {channels:,} ({by_status}). Videos per channel: {videos / channels:.1f}."
    else:
        channel_line = "Channels: 0."

    lines += [
        "",
        channel_line,
        "",
        "## Search index",
        "",
        f"- Transcribed videos: {transcribed:,} ({_pct(transcribed, videos)} of videos)",
        f"- Chunks: {index['chunks']:,}, of which {index['embedded']:,} have an embedding vector "
        "(the rest are keyword-searchable only)",
        f"- Transcript segments: {index['segments']:,}",
        f"- Searchable text: {index['chars']:,} characters",
    ]
    if audio["with_duration"]:
        note = (
            ""
            if audio["with_duration"] == audio["transcribed"]
            else f" (duration known for {audio['with_duration']:,} of {audio['transcribed']:,} transcribed videos)"
        )
        lines.append(f"- Audio transcribed: about {audio['seconds'] / 3600:,.0f} hours{note}")

    if stats["top_places"]:
        lines += [
            "",
            f"## Transcription depth by place (top {TOP_PLACES})",
            "",
            "| Place | Transcribed | Videos | % |",
            "|---|---:|---:|---:|",
        ]
        for row in stats["top_places"]:
            lines.append(
                f"| {row['name']} | {row['transcribed']:,} | {row['total']:,} | "
                f"{_pct(row['transcribed'], row['total'])} |"
            )
    return "\n".join(lines) + "\n"


async def main() -> None:
    parser = argparse.ArgumentParser(description="Report ingestion, transcription and index coverage")
    parser.add_argument("--state", help="Override TARGET_STATE with a two-letter state code")
    parser.add_argument("--all-states", action="store_true", help="Report on every state")
    args = parser.parse_args()

    if args.all_states:
        state = None
    elif args.state:
        state = args.state.strip().upper()
    else:
        state = get_settings().target_state.strip().upper() or None

    async with async_session_factory() as session:
        stats = await collect(session, state)
    await engine.dispose()

    print(render(stats, scope=state or "all states", today=datetime.now(UTC).date()), end="")


if __name__ == "__main__":
    asyncio.run(main())
