"""
Phase 2c: Chunk transcripts and build search indexes.

By default uses keyword search only (Postgres tsvector) — no OpenAI required.
Set USE_OPENAI_EMBEDDINGS=true to also store vector embeddings.

Usage:
  python -m workers.embed_chunks              # all videos
  python -m workers.embed_chunks --percent 10   # 10% sample for cost trial
"""

import argparse
import asyncio
import logging
import uuid

import tiktoken
from openai import AsyncOpenAI, OpenAIError
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.db.models import (
    Jurisdiction,
    JurisdictionChannel,
    TranscriptChunk,
    TranscriptSegment,
    TranscriptStatus,
    Video,
    YoutubeChannel,
)
from app.db.session import async_session_factory

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

CHUNK_SIZE = 600
CHUNK_OVERLAP = 100

# text-embedding-3-small pricing (USD per 1M input tokens, standard tier)
EMBEDDING_PRICE_PER_MTOK = 0.02

# Tracks OpenAI usage across a run for cost reporting
_run_stats = {"tokens": 0, "api_calls": 0, "chunks_embedded": 0, "chunks_failed": 0}


def chunk_text(text: str, encoding_name: str = "cl100k_base") -> list[str]:
    enc = tiktoken.get_encoding(encoding_name)
    tokens = enc.encode(text)
    chunks: list[str] = []
    start = 0
    while start < len(tokens):
        end = min(start + CHUNK_SIZE, len(tokens))
        chunks.append(enc.decode(tokens[start:end]))
        if end >= len(tokens):
            break
        start = end - CHUNK_OVERLAP
    return chunks


def chunk_segments(
    segments: list,
    encoding_name: str = "cl100k_base",
) -> list[dict]:
    """Token-window chunking that preserves the start/end timestamp of each chunk.

    Returns dicts: {text, start_sec, end_sec}. Timestamps map back to the source
    video so citations can deep-link to the moment a topic was discussed.
    """
    enc = tiktoken.get_encoding(encoding_name)
    # Pre-tokenize each segment once.
    seg_tokens = [(seg, enc.encode(seg.text)) for seg in segments if seg.text and seg.text.strip()]
    if not seg_tokens:
        return []

    chunks: list[dict] = []
    i = 0
    n = len(seg_tokens)
    while i < n:
        cur_tokens: list[int] = []
        cur_segs: list = []
        j = i
        while j < n and len(cur_tokens) < CHUNK_SIZE:
            seg, toks = seg_tokens[j]
            cur_tokens.extend(toks)
            cur_segs.append(seg)
            j += 1

        text = " ".join(s.text.strip() for s in cur_segs).strip()
        if text:
            chunks.append(
                {
                    "text": enc.decode(cur_tokens[:CHUNK_SIZE]),
                    "start_sec": float(cur_segs[0].start_sec),
                    "end_sec": float(cur_segs[-1].end_sec or cur_segs[-1].start_sec),
                }
            )

        if j >= n:
            break

        # Overlap: step back a few segments so we keep ~CHUNK_OVERLAP tokens of context.
        overlap_tokens = 0
        step_back = 0
        while step_back < len(cur_segs) - 1 and overlap_tokens < CHUNK_OVERLAP:
            overlap_tokens += len(seg_tokens[j - 1 - step_back][1])
            step_back += 1
        i = max(i + 1, j - step_back)
    return chunks


def _timestamped_url(video_url: str | None, start_sec: float) -> str | None:
    if not video_url:
        return None
    t = max(0, int(start_sec))
    sep = "&" if "?" in video_url else "?"
    return f"{video_url}{sep}t={t}s"


async def embed_texts(client: AsyncOpenAI, texts: list[str], model: str) -> list[list[float]] | None:
    if not texts:
        return []
    try:
        response = await client.embeddings.create(input=texts, model=model)
        usage = getattr(response, "usage", None)
        if usage:
            _run_stats["tokens"] += usage.total_tokens
        _run_stats["api_calls"] += 1
        return [item.embedding for item in response.data]
    except OpenAIError as e:
        # Rate limit, quota, a rejected key, a network failure: keep the keyword index and carry
        # on. Log the class only; the message can quote part of the key.
        logger.error(
            "OpenAI embedding failed (%s) — saving keyword index only. "
            "Check OPENAI_API_KEY and your OpenAI quota.",
            type(e).__name__,
        )
        return None


async def process_video(video_id: uuid.UUID) -> int:
    settings = get_settings()
    openai_client = AsyncOpenAI(api_key=settings.openai_api_key) if settings.embeddings_enabled else None

    async with async_session_factory() as session:
        video = await session.get(Video, video_id)
        if not video or video.transcript_status != TranscriptStatus.success:
            return 0

        result = await session.execute(
            select(TranscriptSegment)
            .where(TranscriptSegment.video_id == video.id)
            .order_by(TranscriptSegment.start_sec)
        )
        segments = list(result.scalars().all())
        if not segments:
            return 0

        chunks = chunk_segments(segments)
        if not chunks:
            return 0

        channel = await session.get(YoutubeChannel, video.channel_id)
        base_meta: dict = {
            "video_title": video.title,
            "video_url": video.url,
            "channel_url": channel.url if channel else None,
            "channel_title": channel.title if channel else None,
            "published_at": video.published_at.isoformat() if video.published_at else None,
        }

        link_result = await session.execute(
            select(JurisdictionChannel, Jurisdiction)
            .join(Jurisdiction, Jurisdiction.id == JurisdictionChannel.jurisdiction_id)
            .where(JurisdictionChannel.channel_id == video.channel_id)
            .limit(1)
        )
        row = link_result.first()
        if row:
            link, jurisdiction = row
            base_meta.update(
                {
                    "city": jurisdiction.name,
                    "state": jurisdiction.state,
                    "government_body": link.government_body_type.value if link.government_body_type else None,
                }
            )

        await session.execute(delete(TranscriptChunk).where(TranscriptChunk.video_id == video.id))

        texts = [c["text"] for c in chunks]
        embeddings: list[list[float]] | None = None
        if openai_client:
            embeddings = await embed_texts(openai_client, texts, settings.embedding_model)

        for idx, chunk in enumerate(chunks):
            embedding = embeddings[idx] if embeddings else None
            if embedding is not None:
                _run_stats["chunks_embedded"] += 1
            elif openai_client:
                _run_stats["chunks_failed"] += 1

            start_sec = chunk["start_sec"]
            meta = {
                **base_meta,
                "start_sec": start_sec,
                "end_sec": chunk["end_sec"],
                "video_url_ts": _timestamped_url(base_meta.get("video_url"), start_sec),
            }
            session.add(
                TranscriptChunk(
                    id=uuid.uuid4(),
                    video_id=video.id,
                    chunk_index=idx,
                    text=chunk["text"],
                    embedding=embedding,
                    search_vector=func.to_tsvector("english", chunk["text"]),
                    metadata_=meta,
                )
            )

        await session.commit()
        return len(chunks)


def _select_video_ids(all_ids: list[uuid.UUID], *, limit: int | None, percent: float | None) -> list[uuid.UUID]:
    ids = sorted(all_ids, key=str)
    if percent is not None:
        n = max(1, round(len(ids) * percent / 100))
        ids = ids[:n]
    if limit is not None:
        ids = ids[:limit]
    return ids


def _print_cost_summary(
    settings,
    video_count: int,
    total_chunks: int,
    corpus_videos: int,
    corpus_chunks: int,
) -> None:
    cost = _run_stats["tokens"] * EMBEDDING_PRICE_PER_MTOK / 1_000_000
    logger.info("--- Embedding cost summary ---")
    logger.info("Model: %s", settings.embedding_model)
    logger.info("Videos processed: %d", video_count)
    logger.info("Chunks written: %d", total_chunks)
    logger.info("Chunks with vectors: %d", _run_stats["chunks_embedded"])
    logger.info("OpenAI API calls: %d", _run_stats["api_calls"])
    logger.info("Tokens used: %s", f"{_run_stats['tokens']:,}")
    logger.info("Estimated cost this run: $%.6f", cost)
    if _run_stats["chunks_embedded"] and video_count:
        if corpus_videos > video_count:
            per_video = cost / video_count
            logger.info("Extrapolated full corpus (%d videos): $%.4f", corpus_videos, per_video * corpus_videos)
        if corpus_chunks > _run_stats["chunks_embedded"]:
            per_chunk = cost / _run_stats["chunks_embedded"]
            logger.info("Extrapolated all chunks (%d): $%.4f", corpus_chunks, per_chunk * corpus_chunks)


async def run(limit: int | None = None, percent: float | None = None) -> None:
    settings = get_settings()
    if settings.embeddings_enabled:
        logger.info("Indexing with OpenAI embeddings (%s) + keyword search", settings.embedding_model)
    elif settings.use_openai_embeddings:
        logger.warning(
            "USE_OPENAI_EMBEDDINGS is true but OPENAI_API_KEY is empty: indexing with keyword search only"
        )
    else:
        logger.info("Indexing with keyword search only (no OpenAI embeddings)")

    processed = 0
    total_chunks = 0

    async with async_session_factory() as session:
        result = await session.execute(
            select(Video.id).where(Video.transcript_status == TranscriptStatus.success).order_by(Video.id)
        )
        all_ids = [row[0] for row in result.all()]

    video_ids = _select_video_ids(all_ids, limit=limit, percent=percent)
    if percent is not None:
        logger.info(
            "Sample mode: %d of %d videos (%.0f%%)",
            len(video_ids),
            len(all_ids),
            percent,
        )

    for video_id in video_ids:
        try:
            count = await process_video(video_id)
            total_chunks += count
            processed += 1
            if count:
                logger.info("Indexed %d chunks for video %s", count, video_id)
        except Exception as e:
            logger.error("Indexing failed for %s: %s", video_id, e)

    logger.info("Done. %d videos, %d chunks.", processed, total_chunks)
    if settings.embeddings_enabled:
        async with async_session_factory() as session:
            chunk_count = await session.scalar(select(func.count()).select_from(TranscriptChunk))
        _print_cost_summary(
            settings,
            processed,
            total_chunks,
            len(all_ids),
            int(chunk_count or 0),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunk transcripts and build search indexes")
    parser.add_argument("--limit", type=int, help="Max videos to process")
    parser.add_argument("--percent", type=float, help="Process this %% of success videos (e.g. 10)")
    args = parser.parse_args()
    asyncio.run(run(limit=args.limit, percent=args.percent))


if __name__ == "__main__":
    main()
