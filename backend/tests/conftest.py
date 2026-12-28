"""Shared pytest setup for the backend.

Two jobs:

1. Hermetic settings. The suite never reads a developer's `.env` or the environment's
   app settings: a real `.env` can switch on paid APIs, and a test must never spend money
   or depend on someone's machine. Defaults apply unless a test sets a value explicitly
   through `make_app(...)`.

2. A throwaway Postgres database for the tests marked `db`. It is dropped and rebuilt with
   `alembic upgrade head` once per session (which also proves the newest migration
   reverses), and emptied before each test. It needs the compose Postgres:
   `docker compose up -d` from the repo root. Run `pytest -m "not db"` to skip those tests.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace

import asyncpg
import httpx
import jwt
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.engine import make_url

from app.config import Settings, get_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Hermetic settings: this module is imported before any test module, so this runs before
# `app.db.session` reads DATABASE_URL.
Settings.model_config["env_file"] = None
for _field in Settings.model_fields:
    os.environ.pop(_field.upper(), None)

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://civic:civic@localhost:5432/civic_meetings_test",
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _loggers_enabled():
    """Alembic's env.py configures logging with `disable_existing_loggers` on, and the database
    fixture runs migrations part-way through a session. Without this, any logger that already
    existed goes silent for the tests that follow and `caplog` sees nothing."""
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.disabled = False
    yield


@pytest.fixture(autouse=True)
def _fresh_settings():
    """Settings are cached per process; rebuild them around every test."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def database() -> str:
    url = make_url(TEST_DATABASE_URL)
    name = url.database or ""
    # The fixture drops this database, so refuse anything that is not clearly a test one.
    if not name.endswith("_test"):
        pytest.fail(
            f"TEST_DATABASE_URL must point at a database whose name ends in _test (got {name!r})",
            pytrace=False,
        )
    admin_dsn = url.set(drivername="postgresql", database="postgres").render_as_string(
        hide_password=False
    )

    async def recreate() -> None:
        conn = await asyncpg.connect(admin_dsn)
        try:
            await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            await conn.execute(f'CREATE DATABASE "{name}"')
        finally:
            await conn.close()

    try:
        asyncio.run(recreate())
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.fail(
            f"Postgres is not reachable ({exc!r}). Run `docker compose up -d` from the repo "
            "root, or skip these tests with `pytest -m 'not db'`.",
            pytrace=False,
        )

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "-1")  # the newest migration must reverse cleanly
    command.upgrade(cfg, "head")
    return TEST_DATABASE_URL


async def _truncate_all_tables(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename <> 'alembic_version'"
        )
        if rows:
            tables = ", ".join(f'"{r["tablename"]}"' for r in rows)
            await conn.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
    finally:
        await conn.close()


@pytest.fixture(autouse=True)
def _empty_database_for_db_tests(request):
    if request.node.get_closest_marker("db") is None:
        yield
        return
    request.getfixturevalue("database")
    dsn = make_url(TEST_DATABASE_URL).set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    asyncio.run(_truncate_all_tables(dsn))
    yield


@pytest_asyncio.fixture
async def make_app(monkeypatch):
    """Build the API under explicit settings: ``make_app(admin_api_token="x")``.

    Names are the `Settings` field names; values are passed through the environment, so
    every code path that reads `get_settings()` sees them.
    """
    from app.main import create_app

    def _make(**overrides):
        for name, value in overrides.items():
            monkeypatch.setenv(name.upper(), str(value))
        get_settings.cache_clear()
        return create_app()

    yield _make

    # Pooled connections belong to this test's event loop; drop them before the next test.
    from app.db.session import engine

    await engine.dispose()


@pytest.fixture
def client_for():
    """``async with client_for(app) as client:`` talks to the app in-process."""

    def _client_for(app) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    return _client_for


@pytest.fixture(scope="session")
def _rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def access_jwt(monkeypatch, _rsa_key):
    """Mint Cloudflare-Access-style JWTs and make the app trust their key.

    Only the key lookup is replaced; signature, audience and expiry checks are the real
    ones in `app.api.deps`.
    """

    class _FakeJwksClient:
        def get_signing_key_from_jwt(self, token):
            return SimpleNamespace(key=_rsa_key.public_key())

    monkeypatch.setattr("app.api.deps._get_jwks_client", lambda: _FakeJwksClient())

    def mint(email: str | None, *, aud: str = "test-aud", expires_in: int = 300) -> str:
        claims: dict = {"aud": aud, "exp": int(time.time()) + expires_in}
        if email is not None:
            claims["email"] = email
        return jwt.encode(claims, _rsa_key, algorithm="RS256")

    return mint
