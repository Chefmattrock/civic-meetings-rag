"""Authentication, identity and exposure tests for the HTTP API.

These pin the security boundaries of a default install:

  * the admin API does not exist unless ADMIN_API_TOKEN is set, and then needs the token;
    a token too short to be a real secret stops the app from starting;
  * an anonymous caller is a UUID and nothing else, so an email in X-Anonymous-User-Id is
    refused and can neither read a verified user's chats nor earn the query-limit bypass;
  * only a verified Cloudflare Access JWT yields an email identity or the bypass;
  * /docs, /redoc and /openapi.json are off by default;
  * one identity cannot touch another's chats;
  * the set of write routes reachable without credentials is exactly an allowlist, so a new
    unauthenticated write route fails this suite until someone adds it on purpose.

Tests marked `db` need the compose Postgres (see conftest.py).
"""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError
from starlette.routing import Route

from app.api.deps import require_admin_token
from app.config import ADMIN_API_TOKEN_MIN_LENGTH, get_settings

WRITE_METHODS = {"POST", "PATCH", "PUT", "DELETE"}

# The anonymous write surface (plan: "The anonymous write surface is an explicit allowlist").
# Each is scoped to the caller's own ID by an ownership check, bounded by field caps and
# QUERY_LIMIT, or throttled.
ALLOWED_UNAUTHENTICATED_WRITES = {
    ("POST", "/api/chat"),  # post a message (creating the caller's own chat if needed)
    ("POST", "/api/chat/stream"),  # the same, streamed
    ("POST", "/api/chats"),  # create a chat
    ("PATCH", "/api/chats/{chat_id}"),  # rename the caller's own chat
    ("DELETE", "/api/chats/{chat_id}"),  # delete the caller's own chat
    ("POST", "/api/request-access"),  # file one throttled access request
}

ADMIN_TOKEN = "test-admin-token-0123456789abcdef"
ANON_A = "11111111-1111-4111-8111-111111111111"
ANON_B = "22222222-2222-4222-8222-222222222222"
UNKNOWN_CHANNEL = "33333333-3333-4333-8333-333333333333"


def anon(user_id: str) -> dict[str, str]:
    return {"X-Anonymous-User-Id": user_id}


def _route_depends_on(dependant, call) -> bool:
    return any(d.call is call or _route_depends_on(d, call) for d in dependant.dependencies)


def _write_routes(app, *, include_admin_guarded: bool) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            if not include_admin_guarded and _route_depends_on(route.dependant, require_admin_token):
                continue
            found |= {(m, route.path) for m in route.methods & WRITE_METHODS}
        elif isinstance(route, Route):
            # Plain starlette routes (docs, schema) must be read-only.
            found |= {(m, route.path) for m in (route.methods or set()) & WRITE_METHODS}
        else:
            raise AssertionError(f"unexpected route type {type(route).__name__}: {route!r}")
    return found


# --- Admin API ----------------------------------------------------------------------


class TestAdminApi:
    async def test_routes_are_absent_when_token_is_unset(self, make_app, client_for):
        app = make_app()
        async with client_for(app) as client:
            get = await client.get("/api/admin/channels")
            patch = await client.patch(
                f"/api/admin/channels/{UNKNOWN_CHANNEL}",
                json={"verification_status": "verified"},
            )
            # Even with a token header: there is nothing to authenticate against.
            with_header = await client.get(
                "/api/admin/channels", headers={"X-Admin-Token": ADMIN_TOKEN}
            )
        for response in (get, patch, with_header):
            assert response.status_code == 404
            # The framework's own "no such route" body, not the handler's "Channel not found".
            assert response.json() == {"detail": "Not Found"}

    @pytest.mark.parametrize(
        "headers",
        [
            {},
            {"X-Admin-Token": "wrong"},
            {"X-Admin-Token": ""},
            # Right length, wrong content: a length or prefix comparison would let these in.
            {"X-Admin-Token": ADMIN_TOKEN[:-1] + "X"},
            {"X-Admin-Token": "X" + ADMIN_TOKEN[1:]},
        ],
    )
    async def test_missing_or_wrong_token_is_401(self, make_app, client_for, headers):
        app = make_app(admin_api_token=ADMIN_TOKEN)
        async with client_for(app) as client:
            get = await client.get("/api/admin/channels", headers=headers)
            patch = await client.patch(
                f"/api/admin/channels/{UNKNOWN_CHANNEL}",
                json={"verification_status": "verified"},
                headers=headers,
            )
            # No body either: auth must be decided before validation.
            bare_patch = await client.patch(
                f"/api/admin/channels/{UNKNOWN_CHANNEL}", headers=headers
            )
        assert get.status_code == 401
        assert patch.status_code == 401
        assert bare_patch.status_code == 401

    async def test_non_ascii_token_is_401_not_a_server_error(self, make_app, client_for):
        app = make_app(admin_api_token=ADMIN_TOKEN)
        async with client_for(app) as client:
            response = await client.get(
                "/api/admin/channels",
                headers=[(b"x-admin-token", "caf\u00e9".encode("utf-8"))],
            )
        assert response.status_code == 401

    @pytest.mark.db
    async def test_correct_token_succeeds(self, make_app, client_for):
        app = make_app(admin_api_token=ADMIN_TOKEN)
        headers = {"X-Admin-Token": ADMIN_TOKEN}
        async with client_for(app) as client:
            listing = await client.get("/api/admin/channels", headers=headers)
            patch = await client.patch(
                f"/api/admin/channels/{UNKNOWN_CHANNEL}",
                json={"verification_status": "verified"},
                headers=headers,
            )
        assert listing.status_code == 200
        assert listing.json() == []
        # Authenticated and routed: the handler's own answer for an unknown channel.
        assert patch.status_code == 404
        assert patch.json() == {"detail": "Channel not found"}

    @pytest.mark.parametrize("token", ["zq9", "short-token", "a" * (ADMIN_API_TOKEN_MIN_LENGTH - 1)])
    async def test_short_token_refuses_to_start(self, make_app, token):
        with pytest.raises(ValidationError) as excinfo:
            make_app(admin_api_token=token)
        message = str(excinfo.value)
        assert "ADMIN_API_TOKEN must be at least" in message
        # The rejected secret must not be echoed into the startup log.
        assert token not in message

    async def test_padding_does_not_count_toward_the_minimum(self, make_app):
        with pytest.raises(ValidationError):
            make_app(admin_api_token="short" + " " * ADMIN_API_TOKEN_MIN_LENGTH)

    async def test_token_of_exactly_the_minimum_length_is_accepted(self, make_app, client_for):
        token = "a" * ADMIN_API_TOKEN_MIN_LENGTH
        app = make_app(admin_api_token=token)
        async with client_for(app) as client:
            response = await client.get("/api/admin/channels")
        # Mounted and guarded: 401, not the 404 of a router that is not there.
        assert response.status_code == 401

    async def test_blank_token_leaves_the_admin_api_off(self, make_app, client_for):
        app = make_app(admin_api_token="   ")
        async with client_for(app) as client:
            response = await client.get(
                "/api/admin/channels", headers={"X-Admin-Token": "   "}
            )
        assert response.status_code == 404

    async def test_surrounding_whitespace_is_dropped_from_the_token(self, make_app):
        make_app(admin_api_token=f"  {ADMIN_TOKEN}\t")
        assert get_settings().admin_api_token == ADMIN_TOKEN


# --- API docs -----------------------------------------------------------------------


class TestApiDocs:
    @pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
    async def test_off_by_default(self, make_app, client_for, path):
        app = make_app()
        async with client_for(app) as client:
            assert (await client.get(path)).status_code == 404

    @pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
    async def test_on_when_enabled(self, make_app, client_for, path):
        app = make_app(enable_api_docs="true")
        async with client_for(app) as client:
            assert (await client.get(path)).status_code == 200


# --- Identity -----------------------------------------------------------------------


class TestAnonymousIdentity:
    @pytest.mark.parametrize(
        "value",
        [
            "someone@example.com",
            "not-a-uuid",
            "1234",
            "11111111-1111-4111-8111-11111111111",  # one character short
            "11111111-1111-4111-8111-1111111111111",  # one character long
            "' OR 1=1 --",
        ],
    )
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/chats"),
            ("POST", "/api/chats"),
            ("POST", "/api/chat"),
            ("POST", "/api/chat/stream"),
            ("POST", "/api/request-access"),
        ],
    )
    async def test_non_uuid_id_is_rejected_with_400(self, make_app, client_for, value, method, path):
        app = make_app()
        async with client_for(app) as client:
            response = await client.request(
                method,
                path,
                headers=anon(value),
                json={"message": "hello"} if path.startswith("/api/chat") else None,
            )
        assert response.status_code == 400

    async def test_missing_header_is_400(self, make_app, client_for):
        app = make_app()
        async with client_for(app) as client:
            assert (await client.get("/api/chats")).status_code == 400

    @pytest.mark.db
    async def test_uuid_is_accepted_and_case_does_not_make_a_second_identity(self, make_app, client_for):
        app = make_app()
        async with client_for(app) as client:
            created = await client.post("/api/chats", json={"title": "mine"}, headers=anon(ANON_A))
            upper = await client.get("/api/chats", headers=anon(ANON_A.upper()))
        assert created.status_code == 200
        assert [c["title"] for c in upper.json()] == ["mine"]

    @pytest.mark.db
    async def test_email_as_anonymous_id_gets_no_bypass_and_no_200(self, make_app, client_for):
        # An email that is on the bypass list, sent as the anonymous ID.
        app = make_app(query_limit_bypass_emails="vip@example.com", query_limit=1)
        async with client_for(app) as client:
            for path in ("/api/chat", "/api/chat/stream"):
                response = await client.post(
                    path, json={"message": "hello"}, headers=anon("vip@example.com")
                )
                assert response.status_code == 400, path
            listing = await client.get("/api/chats", headers=anon("vip@example.com"))
        assert listing.status_code == 400

    @pytest.mark.db
    async def test_email_header_cannot_read_a_verified_users_chats(self, make_app, client_for, access_jwt):
        # Access mode first: a verified user makes a chat under their email.
        app = make_app(cf_access_aud="test-aud", cf_access_team_domain="your-team")
        verified = {"Cf-Access-Jwt-Assertion": access_jwt("victim@example.com")}
        async with client_for(app) as client:
            created = await client.post("/api/chats", json={"title": "private"}, headers=verified)
            assert created.status_code == 200
        # Then the same data, reached the way A2 used to work: anonymous mode, email header.
        app = make_app(cf_access_aud="", cf_access_team_domain="")
        async with client_for(app) as client:
            attack = await client.get("/api/chats", headers=anon("victim@example.com"))
        assert attack.status_code == 400
        assert "private" not in attack.text


class TestAccessMode:
    async def test_anonymous_header_is_ignored_and_a_jwt_is_required(self, make_app, client_for):
        app = make_app(cf_access_aud="test-aud", cf_access_team_domain="your-team")
        async with client_for(app) as client:
            no_jwt = await client.get("/api/chats", headers=anon(ANON_A))
            junk_jwt = await client.get(
                "/api/chats", headers={**anon(ANON_A), "Cf-Access-Jwt-Assertion": "junk"}
            )
        assert no_jwt.status_code == 401
        assert junk_jwt.status_code == 401

    @pytest.mark.parametrize(
        "settings",
        [{"cf_access_aud": "test-aud"}, {"cf_access_team_domain": "your-team"}],
    )
    async def test_half_configured_access_fails_closed(self, make_app, client_for, settings):
        app = make_app(**settings)
        async with client_for(app) as client:
            response = await client.get("/api/chats", headers=anon(ANON_A))
        assert response.status_code == 401

    async def test_bad_jwt_gets_a_fixed_message_not_the_library_error(self, make_app, client_for, access_jwt):
        app = make_app(cf_access_aud="test-aud", cf_access_team_domain="your-team")
        wrong_audience = access_jwt("someone@example.com", aud="another-app")
        expired = access_jwt("someone@example.com", expires_in=-60)
        async with client_for(app) as client:
            for token in (wrong_audience, expired):
                response = await client.get(
                    "/api/chats", headers={"Cf-Access-Jwt-Assertion": token}
                )
                assert response.status_code == 401
                assert response.json() == {"detail": "Invalid Cloudflare Access token"}

    async def test_jwt_without_an_email_is_401(self, make_app, client_for, access_jwt):
        app = make_app(cf_access_aud="test-aud", cf_access_team_domain="your-team")
        async with client_for(app) as client:
            response = await client.get(
                "/api/chats", headers={"Cf-Access-Jwt-Assertion": access_jwt(None)}
            )
        assert response.status_code == 401


# --- Query limit and bypass ---------------------------------------------------------


class TestBypassDecision:
    """The bypass is decided from the verified flag, never from the identity's text."""

    @pytest.mark.parametrize(
        ("key", "verified", "expected"),
        [
            ("vip@example.com", True, True),
            ("VIP@EXAMPLE.COM", True, True),
            ("vip@example.com", False, False),  # same text, not verified
            ("someone@example.com", True, False),  # verified, not on the list
            (ANON_A, False, False),
        ],
    )
    def test_requires_a_verified_email_on_the_list(self, key, verified, expected):
        from app.api.chat import _is_bypassed
        from app.api.deps import Identity
        from app.config import Settings

        settings = Settings(_env_file=None, query_limit_bypass_emails="vip@example.com")
        assert _is_bypassed(Identity(key=key, verified_email=verified), settings) is expected



@pytest.mark.db
class TestQueryLimit:
    async def _ask(self, client, headers, path="/api/chat"):
        return await client.post(path, json={"message": "zoning"}, headers=headers)

    async def test_anonymous_id_is_limited(self, make_app, client_for):
        app = make_app(query_limit=1)
        async with client_for(app) as client:
            first = await self._ask(client, anon(ANON_A))
            second = await self._ask(client, anon(ANON_A))
        assert first.status_code == 200
        assert first.json()["queries_remaining"] == 0
        assert second.status_code == 402

    async def test_verified_bypass_email_is_not_limited(self, make_app, client_for, access_jwt):
        app = make_app(
            cf_access_aud="test-aud",
            cf_access_team_domain="your-team",
            query_limit=1,
            query_limit_bypass_emails="vip@example.com, other@example.com",
        )
        # Case-insensitive, like the list itself.
        headers = {"Cf-Access-Jwt-Assertion": access_jwt("VIP@Example.com")}
        async with client_for(app) as client:
            for _ in range(3):
                response = await self._ask(client, headers)
                assert response.status_code == 200
                assert response.json()["queries_remaining"] == -1
            streamed = await self._ask(client, headers, "/api/chat/stream")
        assert streamed.status_code == 200
        assert "limit_reached" not in streamed.text

    async def test_verified_email_not_on_the_list_is_limited(self, make_app, client_for, access_jwt):
        app = make_app(
            cf_access_aud="test-aud",
            cf_access_team_domain="your-team",
            query_limit=1,
            query_limit_bypass_emails="vip@example.com",
        )
        headers = {"Cf-Access-Jwt-Assertion": access_jwt("someone@example.com")}
        async with client_for(app) as client:
            first = await self._ask(client, headers)
            second = await self._ask(client, headers)
            streamed = await self._ask(client, headers, "/api/chat/stream")
        assert first.status_code == 200
        assert second.status_code == 402
        assert "limit_reached" in streamed.text


# --- Ownership ----------------------------------------------------------------------


@pytest.mark.db
class TestChatOwnership:
    async def test_one_anonymous_id_cannot_touch_anothers_chat(self, make_app, client_for):
        app = make_app()
        async with client_for(app) as client:
            created = await client.post("/api/chats", json={"title": "A's chat"}, headers=anon(ANON_A))
            chat_id = created.json()["id"]
            sent = await client.post(
                "/api/chat", json={"message": "first", "chat_id": chat_id}, headers=anon(ANON_A)
            )
            assert sent.status_code == 200

            b = anon(ANON_B)
            read = await client.get(f"/api/chats/{chat_id}/messages", headers=b)
            rename = await client.patch(f"/api/chats/{chat_id}", json={"title": "pwned"}, headers=b)
            delete = await client.delete(f"/api/chats/{chat_id}", headers=b)
            post = await client.post(
                "/api/chat", json={"message": "hi", "chat_id": chat_id}, headers=b
            )
            stream = await client.post(
                "/api/chat/stream", json={"message": "hi", "chat_id": chat_id}, headers=b
            )
            b_list = await client.get("/api/chats", headers=b)

            for response in (read, rename, delete, post, stream):
                assert response.status_code == 404
            assert b_list.json() == []

            # And nothing changed for the owner.
            a_chats = (await client.get("/api/chats", headers=anon(ANON_A))).json()
            a_messages = (
                await client.get(f"/api/chats/{chat_id}/messages", headers=anon(ANON_A))
            ).json()
        assert [c["title"] for c in a_chats] == ["A's chat"]
        assert [m["role"] for m in a_messages] == ["user", "assistant"]

    async def test_owner_can_rename_and_delete_their_own_empty_chat(self, make_app, client_for):
        app = make_app()
        async with client_for(app) as client:
            chat_id = (
                await client.post("/api/chats", json={"title": "x"}, headers=anon(ANON_A))
            ).json()["id"]
            renamed = await client.patch(
                f"/api/chats/{chat_id}", json={"title": "renamed"}, headers=anon(ANON_A)
            )
            deleted = await client.delete(f"/api/chats/{chat_id}", headers=anon(ANON_A))
            after = await client.get("/api/chats", headers=anon(ANON_A))
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "renamed"
        assert deleted.status_code == 204
        assert after.json() == []

    async def test_owner_can_delete_a_chat_that_has_messages(self, make_app, client_for):
        # Regression: this used to be a 500, because the ORM tried to NULL chat_messages.chat_id
        # before the database's ON DELETE CASCADE could remove the rows.
        from sqlalchemy import func, select

        from app.db.models import ChatMessage
        from app.db.session import async_session_factory

        async def message_count() -> int:
            async with async_session_factory() as db:
                return (await db.execute(select(func.count()).select_from(ChatMessage))).scalar_one()

        app = make_app()
        async with client_for(app) as client:
            ids = []
            for owner in (ANON_A, ANON_B):
                chat_id = (
                    await client.post("/api/chats", json={"title": "x"}, headers=anon(owner))
                ).json()["id"]
                await client.post(
                    "/api/chat", json={"message": "q", "chat_id": chat_id}, headers=anon(owner)
                )
                ids.append(chat_id)
            assert await message_count() == 4  # a question and an answer in each chat

            deleted = await client.delete(f"/api/chats/{ids[0]}", headers=anon(ANON_A))
            a_after = await client.get("/api/chats", headers=anon(ANON_A))
            b_messages = await client.get(f"/api/chats/{ids[1]}/messages", headers=anon(ANON_B))

        assert deleted.status_code == 204
        assert a_after.json() == []
        assert await message_count() == 2  # only the other chat's messages are left
        assert [m["role"] for m in b_messages.json()] == ["user", "assistant"]


# --- Field caps ---------------------------------------------------------------------


class TestFieldCaps:
    async def test_chat_title_is_capped_at_the_column_width(self, make_app, client_for):
        app = make_app()
        async with client_for(app) as client:
            too_long = await client.post(
                "/api/chats", json={"title": "x" * 256}, headers=anon(ANON_A)
            )
        assert too_long.status_code == 422

    @pytest.mark.db
    async def test_chat_title_at_the_cap_is_accepted(self, make_app, client_for):
        app = make_app()
        async with client_for(app) as client:
            ok = await client.post("/api/chats", json={"title": "x" * 255}, headers=anon(ANON_A))
        assert ok.status_code == 200


# --- Route inventory ----------------------------------------------------------------


class TestWriteRouteInventory:
    async def test_default_install_exposes_exactly_the_allowlist(self, make_app, client_for):
        app = make_app()
        assert _write_routes(app, include_admin_guarded=True) == ALLOWED_UNAUTHENTICATED_WRITES

    async def test_admin_routes_do_not_widen_the_unauthenticated_surface(self, make_app, client_for):
        app = make_app(admin_api_token=ADMIN_TOKEN, enable_api_docs="true")  # gitleaks:allow
        everything = _write_routes(app, include_admin_guarded=True)
        unauthenticated = _write_routes(app, include_admin_guarded=False)
        # The admin write route exists in this configuration (so the exclusion is exercised)...
        assert ("PATCH", "/api/admin/channels/{channel_id}") in everything
        # ...but is guarded, so the credential-free surface is still the allowlist.
        assert unauthenticated == ALLOWED_UNAUTHENTICATED_WRITES

    async def test_every_admin_route_is_guarded(self, make_app, client_for):
        app = make_app(admin_api_token=ADMIN_TOKEN)
        admin_routes = [
            r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/api/admin")
        ]
        assert admin_routes
        for route in admin_routes:
            assert _route_depends_on(route.dependant, require_admin_token), route.path

    def test_helper_flags_an_unlisted_write_route(self):
        # Guards the guard: a new unauthenticated route would be reported as a difference.
        from fastapi import FastAPI

        app = FastAPI()

        @app.post("/api/surprise")
        async def surprise():
            return {}

        assert _write_routes(app, include_admin_guarded=False) == {("POST", "/api/surprise")}
