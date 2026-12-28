import logging
from dataclasses import dataclass
from typing import Any

from openai import AsyncOpenAI, OpenAIError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    score: float
    metadata: dict[str, Any]


async def _embed_query(client: AsyncOpenAI, query: str) -> list[float] | None:
    settings = get_settings()
    try:
        response = await client.embeddings.create(input=[query], model=settings.embedding_model)
        return response.data[0].embedding
    except OpenAIError as exc:
        # A rate limit, a rejected key, a network failure: whatever the cause, the answer is to
        # search by keyword. Log the class only; the message can quote part of the key.
        logger.warning("Query embedding failed (%s); using keyword search only", type(exc).__name__)
        return None


_KEYWORD_SQL = text(
    """
    SELECT
        tc.id::text AS chunk_id,
        tc.text,
        tc.metadata,
        ts_rank(tc.search_vector, websearch_to_tsquery('english', :query)) AS score
    FROM transcript_chunks tc
    WHERE tc.search_vector @@ websearch_to_tsquery('english', :query)
    ORDER BY score DESC
    LIMIT :limit
    """
)

# The same terms, joined by OR. They arrive already stemmed by the 'english' configuration
# (they come from websearch_to_tsquery, as the stored vectors do), so they are read back with a
# plain tsquery cast, which applies no configuration and keeps every lexeme exactly as written.
_ANY_TERM_SQL = text(
    """
    SELECT
        tc.id::text AS chunk_id,
        tc.text,
        tc.metadata,
        ts_rank(tc.search_vector, CAST(CAST(:tsquery AS text) AS tsquery)) AS score
    FROM transcript_chunks tc
    WHERE tc.search_vector @@ CAST(CAST(:tsquery AS text) AS tsquery)
    ORDER BY score DESC
    LIMIT :limit
    """
)


def _to_chunks(result) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(
            chunk_id=row["chunk_id"],
            text=row["text"],
            score=float(row["score"] or 0),
            metadata=row["metadata"] or {},
        )
        for row in result.mappings().all()
    ]


async def _any_term_query(session: AsyncSession, query: str) -> str | None:
    """`query` as a tsquery whose terms are joined by OR, or None when there is nothing to relax."""
    parsed = (
        await session.execute(
            text("SELECT websearch_to_tsquery('english', :query)::text"), {"query": query}
        )
    ).scalar_one()
    # Nothing to relax when at most one term survives. And never relax a query that excludes
    # a term ("-word"): joining by OR would match every chunk that lacks that word.
    if " & " not in parsed or "!" in parsed:
        return None
    return parsed.replace(" & ", " | ")


async def keyword_retrieve(
    session: AsyncSession,
    query: str,
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Full-text search via Postgres tsvector — no OpenAI required.

    Chunks that contain every word of the query come first. A question in plain language
    ("What was said about the loan?") rarely has all its words in one chunk, so when nothing
    does, the search relaxes to chunks that contain any of the words, best match first,
    instead of answering that nothing was found.
    """
    strict = _to_chunks(await session.execute(_KEYWORD_SQL, {"query": query, "limit": limit}))
    if strict:
        return strict
    relaxed = await _any_term_query(session, query)
    if relaxed is None:
        return []
    return _to_chunks(await session.execute(_ANY_TERM_SQL, {"tsquery": relaxed, "limit": limit}))


async def hybrid_retrieve(
    session: AsyncSession,
    query: str,
    limit: int = 20,
) -> list[RetrievedChunk]:
    settings = get_settings()

    if not settings.embeddings_enabled:
        return await keyword_retrieve(session, query, limit)

    openai = AsyncOpenAI(api_key=settings.openai_api_key)
    embedding = await _embed_query(openai, query)
    if embedding is None:
        return await keyword_retrieve(session, query, limit)

    embedding_str = "[" + ",".join(str(v) for v in embedding) + "]"

    sql = text(
        """
        WITH vector_hits AS (
            SELECT
                tc.id::text AS chunk_id,
                tc.text,
                tc.metadata,
                (1 - (tc.embedding <=> CAST(:embedding AS vector))) AS vector_score
            FROM transcript_chunks tc
            WHERE tc.embedding IS NOT NULL
            ORDER BY tc.embedding <=> CAST(:embedding AS vector)
            LIMIT :vec_limit
        ),
        keyword_hits AS (
            SELECT
                tc.id::text AS chunk_id,
                tc.text,
                tc.metadata,
                ts_rank(tc.search_vector, websearch_to_tsquery('english', :query)) AS keyword_score
            FROM transcript_chunks tc
            WHERE tc.search_vector @@ websearch_to_tsquery('english', :query)
            ORDER BY keyword_score DESC
            LIMIT :kw_limit
        ),
        combined AS (
            SELECT chunk_id, text, metadata, vector_score AS score FROM vector_hits
            UNION ALL
            SELECT chunk_id, text, metadata, keyword_score AS score FROM keyword_hits
        )
        SELECT chunk_id, text, metadata, MAX(score) AS score
        FROM combined
        GROUP BY chunk_id, text, metadata
        ORDER BY score DESC
        LIMIT :limit
        """
    )

    result = await session.execute(
        sql,
        {
            "embedding": embedding_str,
            "query": query,
            "vec_limit": limit,
            "kw_limit": limit,
            "limit": limit,
        },
    )

    return [
        RetrievedChunk(
            chunk_id=row["chunk_id"],
            text=row["text"],
            score=float(row["score"] or 0),
            metadata=row["metadata"] or {},
        )
        for row in result.mappings().all()
    ]
