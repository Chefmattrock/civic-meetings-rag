from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from app.config import get_settings
from app.rag.retriever import RetrievedChunk


def _fmt_ts(seconds: float | int | None) -> str:
    if seconds is None:
        return ""
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m}:{sec:02d}"


def _video_key(chunk: RetrievedChunk) -> str:
    """The source-video identity used to group chunks into one citation —
    shared by build_citations and _context_blocks so their numbering agrees."""
    meta = chunk.metadata
    return meta.get("video_url") or meta.get("channel_url") or f"chunk-{chunk.chunk_id}"


def build_citations(chunks: list[RetrievedChunk]) -> list[dict[str, Any]]:
    """One citation per source video, anchored to its best-matching moment."""
    by_video: dict[str, dict[str, Any]] = {}

    for rank, chunk in enumerate(chunks):
        meta = chunk.metadata
        video_url = _video_key(chunk)
        existing = by_video.get(video_url)

        # Keep the highest-scoring (earliest in the ranked list) chunk as the anchor.
        if existing is None:
            by_video[video_url] = {
                "city": meta.get("city") or "Unknown",
                "state": meta.get("state") or "",
                "government_body": meta.get("government_body"),
                "video_title": meta.get("video_title"),
                "channel_url": meta.get("channel_url"),
                "video_url": video_url,
                "video_url_ts": meta.get("video_url_ts") or video_url,
                "start_sec": meta.get("start_sec"),
                "timestamp": _fmt_ts(meta.get("start_sec")),
                "excerpt": chunk.text[:320].strip(),
                "score": chunk.score,
                "_rank": rank,
            }

    citations = sorted(by_video.values(), key=lambda c: c["_rank"])
    for c in citations:
        c.pop("_rank", None)
        c["summary"] = c["excerpt"]
    return citations


def _context_blocks(chunks: list[RetrievedChunk], limit: int = 16) -> str:
    """Label each chunk's block with its citation number from build_citations
    (1-based position in the deduplicated-per-video list), not its raw position
    in `chunks` — so chunks from the same source video share one number, and
    that number matches the card the frontend renders for that source."""
    citation_number_by_video = {
        c["video_url"]: n for n, c in enumerate(build_citations(chunks), 1)
    }

    blocks = []
    for chunk in chunks[:limit]:
        meta = chunk.metadata
        ts = _fmt_ts(meta.get("start_sec"))
        n = citation_number_by_video[_video_key(chunk)]
        blocks.append(
            f"[{n}] {meta.get('city', 'Unknown')}, {meta.get('state', '')} — "
            f"{meta.get('video_title', 'Meeting')} (at {ts})\n{chunk.text[:900]}"
        )
    return "\n\n".join(blocks)


def _extractive_answer(query: str, chunks: list[RetrievedChunk]) -> str:
    citations = build_citations(chunks)
    if not citations:
        return (
            "No matching transcript excerpts were found yet. Try different keywords "
            "(e.g. 'trees', 'arborist', 'zoning', 'budget'), or check back as more "
            "meetings finish transcribing."
        )

    seen_cities: list[str] = []
    for c in citations:
        label = f"{c['city']}, {c['state']}".strip(", ")
        if label not in seen_cities:
            seen_cities.append(label)

    lines = [
        f"Found relevant discussion in {len(seen_cities)} "
        f"{'jurisdiction' if len(seen_cities) == 1 else 'jurisdictions'}:\n"
    ]
    for c in citations[:8]:
        label = f"{c['city']}, {c['state']}".strip(", ")
        ts = f" (at {c['timestamp']})" if c.get("timestamp") else ""
        title = c.get("video_title") or "meeting"
        lines.append(f"**{label}** — {title}{ts}\n> {c['excerpt']}\n")
    return "\n".join(lines)


SYSTEM_PROMPT = (
    "You are a civic intelligence analyst. You answer questions about what was "
    "discussed in local government meetings using ONLY the provided transcript "
    "excerpts. Be specific and factual. When evidence is thin, say so plainly."
)


def _build_prompt(query: str, chunks: list[RetrievedChunk]) -> str:
    return f"""Answer the user's question using ONLY the meeting transcript excerpts below.

User question: {query}

Transcript excerpts (each tagged with its city and timestamp):
{_context_blocks(chunks)}

Instructions:
- Organize the answer by city/jurisdiction.
- For each relevant city, briefly describe what was actually said or decided.
- Cite the source inline using the bracket numbers, e.g. [2].
- If multiple cities discussed the topic, summarize across them.
- Do not invent facts that are not in the excerpts."""


async def stream_answer(query: str, chunks: list[RetrievedChunk]) -> AsyncIterator[str]:
    """Yield the answer incrementally. Falls back to an extractive answer if the
    LLM is disabled or unavailable."""
    settings = get_settings()

    if not chunks:
        yield (
            "I couldn't find relevant meeting transcript data for that topic yet. "
            "More meetings are still being transcribed and indexed — try again later "
            "or rephrase with different keywords."
        )
        return

    if not settings.use_openai_chat or not settings.openai_api_key:
        yield _extractive_answer(query, chunks)
        return

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    try:
        stream = await client.chat.completions.create(
            model=settings.chat_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": _build_prompt(query, chunks)},
            ],
            stream=True,
        )
        emitted = False
        async for event in stream:
            delta = event.choices[0].delta.content if event.choices else None
            if delta:
                emitted = True
                yield delta
        if not emitted:
            yield _extractive_answer(query, chunks)
    except Exception:  # noqa: BLE001 — any LLM failure degrades gracefully
        yield _extractive_answer(query, chunks)


async def synthesize_answer(
    query: str, chunks: list[RetrievedChunk]
) -> tuple[str, list[dict[str, Any]]]:
    """Non-streaming convenience wrapper (kept for the legacy /chat endpoint)."""
    parts = [part async for part in stream_answer(query, chunks)]
    return "".join(parts), build_citations(chunks)
