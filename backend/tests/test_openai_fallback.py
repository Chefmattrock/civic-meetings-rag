"""A paid service that is off, unconfigured or failing must never stop search or indexing.

The OpenAI client is replaced by stand-ins and the keyword search by a recorder, so nothing
here needs Postgres or the network.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import openai
import pytest

from app.config import Settings
from app.rag import retriever
from workers import embed_chunks

_REQUEST = httpx.Request("POST", "https://api.invalid/v1/embeddings")


def _auth_error() -> openai.AuthenticationError:
    response = httpx.Response(401, request=_REQUEST)
    return openai.AuthenticationError("Incorrect API key provided: sk-secret-1234", response=response, body=None)


def _connection_error() -> openai.APIConnectionError:
    return openai.APIConnectionError(request=_REQUEST)


class _FailingClient:
    """Stands in for AsyncOpenAI: every embeddings call raises `error`."""

    def __init__(self, error: Exception) -> None:
        async def create(**_kwargs):
            raise error

        self.embeddings = SimpleNamespace(create=create)


@pytest.mark.parametrize(
    ("flag", "key", "enabled"),
    [
        (False, "", False),
        (False, "sk-test", False),
        (True, "", False),  # the flag alone does nothing
        (True, "   ", False),
        (True, "sk-test", True),
    ],
)
def test_embeddings_need_both_the_flag_and_a_key(flag, key, enabled):
    settings = Settings(use_openai_embeddings=flag, openai_api_key=key)
    assert settings.embeddings_enabled is enabled


@pytest.fixture
def keyword_calls(monkeypatch):
    calls: list[str] = []

    async def fake_keyword_retrieve(session, query, limit=20):
        calls.append(query)
        return ["keyword-result"]

    monkeypatch.setattr(retriever, "keyword_retrieve", fake_keyword_retrieve)
    return calls


async def test_retrieval_without_a_key_never_builds_a_client(monkeypatch, keyword_calls):
    monkeypatch.setenv("USE_OPENAI_EMBEDDINGS", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "")

    def no_client(*_args, **_kwargs):
        raise AssertionError("an OpenAI client was built without a key")

    monkeypatch.setattr(retriever, "AsyncOpenAI", no_client)
    assert await retriever.hybrid_retrieve(None, "zoning") == ["keyword-result"]
    assert keyword_calls == ["zoning"]


@pytest.mark.parametrize("make_error", [_auth_error, _connection_error])
async def test_a_failing_embedding_call_falls_back_to_keyword_search(
    monkeypatch, keyword_calls, caplog, make_error
):
    monkeypatch.setenv("USE_OPENAI_EMBEDDINGS", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-1234")
    monkeypatch.setattr(retriever, "AsyncOpenAI", lambda **_kw: _FailingClient(make_error()))

    with caplog.at_level("WARNING", logger=retriever.logger.name):
        assert await retriever.hybrid_retrieve(None, "parking") == ["keyword-result"]

    assert keyword_calls == ["parking"]
    # The log says what kind of failure it was, and never repeats the key.
    assert "keyword search only" in caplog.text
    assert "sk-secret" not in caplog.text


async def test_indexing_keeps_the_keyword_index_when_embedding_fails(caplog):
    client = _FailingClient(_auth_error())
    with caplog.at_level("ERROR", logger=embed_chunks.logger.name):
        result = await embed_chunks.embed_texts(client, ["a chunk"], "text-embedding-3-small")

    assert result is None  # the caller stores the chunk without a vector
    assert "AuthenticationError" in caplog.text
    assert "sk-secret" not in caplog.text
