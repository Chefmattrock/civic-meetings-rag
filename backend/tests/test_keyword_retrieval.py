"""Keyword search, the path every install without an OpenAI key uses.

A chunk that has every word of the query comes first. When no chunk has them all, which is
the normal case for a question written in plain language, the search relaxes to chunks that
have any of the words rather than finding nothing. Runs against the compose Postgres.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func

from app.db.models import TranscriptChunk, VerificationStatus, Video, YoutubeChannel
from app.db.session import async_session_factory, engine
from app.rag.retriever import keyword_retrieve

pytestmark = pytest.mark.db

LOAN_RATE = "The USDA loan rate would be about three percent for the new fire station."
PARKING = "Several residents said the parking garage on Main Street needs repairs."
BUDGET = "The budget report also covered the loan program and the school roof."


async def _seed(*texts: str) -> None:
    channel = YoutubeChannel(
        id=uuid.uuid4(),
        channel_id="chan1",
        title="chan1",
        url="https://www.youtube.com/channel/chan1",
        verification_status=VerificationStatus.verified,
    )
    video = Video(
        id=uuid.uuid4(),
        video_id="vid00000001",
        channel_id=channel.id,
        title="Council meeting",
        url="https://www.youtube.com/watch?v=vid00000001",
    )
    async with async_session_factory() as session:
        session.add(channel)
        await session.flush()
        session.add(video)
        await session.flush()
        session.add_all(
            TranscriptChunk(
                id=uuid.uuid4(),
                video_id=video.id,
                chunk_index=i,
                text=text,
                search_vector=func.to_tsvector("english", text),
                metadata_={"video_title": "Council meeting"},
            )
            for i, text in enumerate(texts)
        )
        await session.commit()


async def _search(query: str) -> list[str]:
    try:
        async with async_session_factory() as session:
            return [c.text for c in await keyword_retrieve(session, query)]
    finally:
        await engine.dispose()


async def test_every_word_matching_still_comes_back_alone():
    await _seed(LOAN_RATE, PARKING, BUDGET)
    # "loan" is in two chunks, so the strict search finds them and the relaxed one never runs:
    # the parking chunk, which has no "loan", is not mixed in.
    assert sorted(await _search("loan")) == sorted([LOAN_RATE, BUDGET])


async def test_a_plain_language_question_falls_back_to_any_word_best_match_first():
    await _seed(PARKING, BUDGET, LOAN_RATE)
    # "said", "usda" and "loan" are never all in one chunk, so nothing matches strictly.
    results = await _search("What was said about the USDA loan?")
    assert results[0] == LOAN_RATE  # has two of the words
    assert set(results) == {LOAN_RATE, PARKING, BUDGET}  # each has at least one


async def test_relaxed_search_matches_inflected_words_through_their_stems():
    await _seed(PARKING, LOAN_RATE)
    # "residents" and "repairs" are stored as the stems 'resid' and 'repair'. The strict search
    # fails ("say" is not "said"), so this goes through the relaxed query, which must read the
    # stems back unchanged.
    results = await _search("What did residents say about repairs?")
    assert results == [PARKING]


async def test_one_shared_common_word_is_enough_to_come_back():
    """The relaxed search cannot tell a generic word from the topic. This pins that known limit,
    which the documentation states: excerpts that share only "board" come back for a question
    about something nobody said."""
    await _seed("The board approved the minutes of the last meeting.", PARKING)
    results = await _search("What did the board say about unicorn permits?")
    assert results == ["The board approved the minutes of the last meeting."]


async def test_a_question_with_no_matching_word_finds_nothing():
    await _seed(LOAN_RATE, PARKING)
    assert await _search("What about the library schedule?") == []


async def test_an_excluded_word_is_never_relaxed_away():
    await _seed(LOAN_RATE, PARKING, BUDGET)
    # Strictly this is "usda and not loan", which nothing satisfies. Relaxing it to
    # "usda or not loan" would match every chunk without "loan", so it is left alone.
    assert await _search("USDA -loan") == []


async def test_a_query_of_only_common_words_finds_nothing():
    await _seed(LOAN_RATE, PARKING, BUDGET)
    assert await _search("what was the") == []


async def test_an_empty_database_finds_nothing():
    assert await _search("What was said about the USDA loan?") == []
