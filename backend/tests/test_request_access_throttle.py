"""POST /api/request-access: who may send the operator an email, and how often.

Every test here runs against the compose Postgres (see conftest.py) because the throttle
is database state: a row in `access_requests` is the claim. The email provider is replaced
by a recorder, so nothing is sent.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy.exc import OperationalError

from app.api import request_access as route_module
from app.db.session import get_db
from app.notify import resend_client

pytestmark = pytest.mark.db

ANON_A = "11111111-1111-4111-8111-111111111111"
ANON_B = "22222222-2222-4222-8222-222222222222"
ENABLED = {"resend_api_key": "test-resend-key", "owner_notification_email": "owner@example.com"}


def anon(user_id: str) -> dict[str, str]:
    return {"X-Anonymous-User-Id": user_id}


class Outbox:
    """Stands in for the Resend client and records each attempt."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.fail_with: Exception | None = None

    async def __call__(self, requester, questions, *, reply_to=None):
        self.sent.append({"requester": requester, "questions": questions, "reply_to": reply_to})
        if self.fail_with is not None:
            raise self.fail_with


@pytest.fixture
def outbox(monkeypatch) -> Outbox:
    box = Outbox()
    monkeypatch.setattr(route_module, "send_request_access_email", box)
    return box


async def _claims() -> list[tuple[str, date]]:
    from sqlalchemy import select

    from app.db.models import AccessRequest
    from app.db.session import async_session_factory

    async with async_session_factory() as db:
        rows = await db.execute(select(AccessRequest.user_key, AccessRequest.requested_on))
        return [tuple(r) for r in rows.all()]


class TestOneEmailPerIdentityPerDay:
    async def test_first_request_sends_and_a_second_the_same_day_does_not(
        self, make_app, client_for, outbox
    ):
        app = make_app(**ENABLED)
        async with client_for(app) as client:
            first = await client.post("/api/request-access", headers=anon(ANON_A))
            second = await client.post("/api/request-access", headers=anon(ANON_A))
        assert first.status_code == second.status_code == 204
        assert len(outbox.sent) == 1
        assert await _claims() == [(ANON_A, route_module._today_utc())]

    async def test_another_identity_is_not_blocked_by_the_first(self, make_app, client_for, outbox):
        app = make_app(**ENABLED)
        async with client_for(app) as client:
            await client.post("/api/request-access", headers=anon(ANON_A))
            await client.post("/api/request-access", headers=anon(ANON_B))
        assert [m["requester"] for m in outbox.sent] == [
            f"anonymous visitor {ANON_A}",
            f"anonymous visitor {ANON_B}",
        ]

    async def test_the_same_identity_may_ask_again_on_the_next_utc_day(
        self, make_app, client_for, outbox, monkeypatch
    ):
        app = make_app(**ENABLED)
        today = route_module._today_utc()
        async with client_for(app) as client:
            monkeypatch.setattr(route_module, "_today_utc", lambda: today)
            await client.post("/api/request-access", headers=anon(ANON_A))
            await client.post("/api/request-access", headers=anon(ANON_A))
            monkeypatch.setattr(route_module, "_today_utc", lambda: today + timedelta(days=1))
            await client.post("/api/request-access", headers=anon(ANON_A))
            await client.post("/api/request-access", headers=anon(ANON_A))
        assert len(outbox.sent) == 2


class TestDailyCap:
    async def test_requests_after_the_cap_send_nothing_and_still_answer_204(
        self, make_app, client_for, outbox
    ):
        app = make_app(request_access_daily_cap=2, **ENABLED)
        ids = [f"{n}{n}{n}{n}{n}{n}{n}{n}-0000-4000-8000-000000000000" for n in range(1, 5)]
        async with client_for(app) as client:
            statuses = [
                (await client.post("/api/request-access", headers=anon(i))).status_code for i in ids
            ]
        assert statuses == [204, 204, 204, 204]  # the cap is not observable
        assert len(outbox.sent) == 2
        assert len(await _claims()) == 2  # refused requests leave no row

    async def test_the_cap_applies_per_utc_day(self, make_app, client_for, outbox, monkeypatch):
        app = make_app(request_access_daily_cap=1, **ENABLED)
        today = route_module._today_utc()
        async with client_for(app) as client:
            monkeypatch.setattr(route_module, "_today_utc", lambda: today)
            await client.post("/api/request-access", headers=anon(ANON_A))
            await client.post("/api/request-access", headers=anon(ANON_B))
            monkeypatch.setattr(route_module, "_today_utc", lambda: today + timedelta(days=1))
            await client.post("/api/request-access", headers=anon(ANON_B))
        assert len(outbox.sent) == 2

    async def test_a_cap_of_zero_turns_the_emails_off(self, make_app, client_for, outbox):
        app = make_app(request_access_daily_cap=0, **ENABLED)
        async with client_for(app) as client:
            response = await client.post("/api/request-access", headers=anon(ANON_A))
        assert response.status_code == 204
        assert outbox.sent == []
        assert await _claims() == []


class TestConcurrency:
    async def test_ten_concurrent_calls_from_one_identity_send_exactly_one_email(
        self, make_app, client_for, outbox
    ):
        app = make_app(**ENABLED)
        async with client_for(app) as client:
            responses = await asyncio.gather(
                *[client.post("/api/request-access", headers=anon(ANON_A)) for _ in range(10)]
            )
        assert [r.status_code for r in responses] == [204] * 10
        assert len(outbox.sent) == 1
        assert len(await _claims()) == 1

    async def test_concurrent_calls_from_many_identities_cannot_overshoot_the_cap(
        self, make_app, client_for, outbox
    ):
        # The count-then-insert race the advisory lock exists for: ten different identities
        # all see "under the cap" unless the claim is serialized.
        app = make_app(request_access_daily_cap=3, **ENABLED)
        ids = [f"{n:08d}-0000-4000-8000-000000000000" for n in range(10)]
        async with client_for(app) as client:
            responses = await asyncio.gather(
                *[client.post("/api/request-access", headers=anon(i)) for i in ids]
            )
        assert [r.status_code for r in responses] == [204] * 10
        assert len(outbox.sent) == 3
        assert len(await _claims()) == 3


class TestDurability:
    async def test_a_claim_made_before_a_restart_still_blocks_after_it(
        self, make_app, client_for, outbox
    ):
        from app.db.session import engine

        first_app = make_app(**ENABLED)
        async with client_for(first_app) as client:
            await client.post("/api/request-access", headers=anon(ANON_A))
        assert len(outbox.sent) == 1

        # "Restart": a brand-new app object, settings rebuilt, every pooled connection and
        # all in-process state dropped. Only the database remains.
        await engine.dispose()
        second_app = make_app(**ENABLED)
        assert second_app is not first_app
        async with client_for(second_app) as client:
            response = await client.post("/api/request-access", headers=anon(ANON_A))
        assert response.status_code == 204
        assert len(outbox.sent) == 1


class TestProviderFailure:
    async def test_a_failing_provider_leaves_the_claim_in_place_and_is_not_retried(
        self, make_app, client_for, outbox
    ):
        outbox.fail_with = httpx.ConnectError("provider down")
        app = make_app(**ENABLED)
        async with client_for(app) as client:
            first = await client.post("/api/request-access", headers=anon(ANON_A))
            outbox.fail_with = None
            second = await client.post("/api/request-access", headers=anon(ANON_A))
        assert first.status_code == second.status_code == 204
        assert len(outbox.sent) == 1  # one attempt; the second request found the claim
        assert await _claims() == [(ANON_A, route_module._today_utc())]

    async def test_the_claim_is_committed_before_the_email_is_sent(
        self, make_app, client_for, monkeypatch
    ):
        seen_during_send: list[list] = []

        async def recorder(requester, questions, *, reply_to=None):
            seen_during_send.append(await _claims())

        monkeypatch.setattr(route_module, "send_request_access_email", recorder)
        app = make_app(**ENABLED)
        async with client_for(app) as client:
            await client.post("/api/request-access", headers=anon(ANON_A))
        # Seen from a different connection, so the row was committed by then.
        assert seen_during_send == [[(ANON_A, route_module._today_utc())]]

    async def test_an_unavailable_database_is_a_503_and_sends_nothing(
        self, make_app, client_for, outbox
    ):
        class BrokenSession:
            async def execute(self, *args, **kwargs):
                raise OperationalError("SELECT 1", {}, Exception("connection refused"))

            async def commit(self):
                raise AssertionError("must not commit after a failed claim")

            async def rollback(self):
                pass

        async def broken_db():
            yield BrokenSession()

        app = make_app(**ENABLED)
        app.dependency_overrides[get_db] = broken_db
        async with client_for(app) as client:
            response = await client.post("/api/request-access", headers=anon(ANON_A))
        assert response.status_code == 503
        assert outbox.sent == []


class TestOffSwitch:
    @pytest.mark.parametrize(
        "settings",
        [
            {},  # defaults: no Resend key, no recipient
            {"resend_api_key": "test-resend-key"},  # key but no recipient
            {"owner_notification_email": "owner@example.com"},  # recipient but no key
        ],
    )
    async def test_without_a_key_and_a_recipient_nothing_is_claimed_or_sent(
        self, make_app, client_for, outbox, settings
    ):
        app = make_app(**settings)
        async with client_for(app) as client:
            response = await client.post("/api/request-access", headers=anon(ANON_A))
        assert response.status_code == 204
        assert outbox.sent == []
        assert await _claims() == []

    def test_no_owner_address_ships_as_a_default(self):
        from app.config import Settings

        assert Settings(_env_file=None).owner_notification_email == ""


class TestWhatTheEmailSays:
    async def test_reply_to_is_set_only_for_a_verified_email(
        self, make_app, client_for, outbox, access_jwt
    ):
        # Anonymous visitor: no reply-to, and the identifier is labelled as anonymous.
        app = make_app(**ENABLED)
        async with client_for(app) as client:
            await client.post("/api/request-access", headers=anon(ANON_A))
        assert outbox.sent[0]["reply_to"] is None

        # Verified email: that email, and only that, becomes the reply-to.
        outbox.sent.clear()
        app = make_app(cf_access_aud="test-aud", cf_access_team_domain="your-team", **ENABLED)
        headers = {"Cf-Access-Jwt-Assertion": access_jwt("person@example.com")}
        async with client_for(app) as client:
            await client.post("/api/request-access", headers=headers)
        assert outbox.sent[0]["reply_to"] == "person@example.com"
        assert outbox.sent[0]["requester"] == "person@example.com"

    async def test_the_email_lists_the_identitys_own_questions_only(
        self, make_app, client_for, outbox
    ):
        app = make_app(**ENABLED)
        async with client_for(app) as client:
            await client.post("/api/chat", json={"message": "zoning?"}, headers=anon(ANON_A))
            await client.post("/api/chat", json={"message": "budget?"}, headers=anon(ANON_B))
            await client.post("/api/request-access", headers=anon(ANON_A))
        assert outbox.sent[0]["questions"] == ["zoning?"]


class TestResendClient:
    """The client only sends: it builds the request and does no throttling."""

    @pytest.fixture
    def captured(self, monkeypatch) -> list[dict]:
        requests: list[dict] = []

        async def fake_post(self, url, *, json=None, headers=None):
            requests.append({"url": url, "json": json, "headers": headers})
            return httpx.Response(200, request=httpx.Request("POST", url))

        monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
        return requests

    async def test_reply_to_is_omitted_unless_given(self, monkeypatch, captured):
        monkeypatch.setenv("RESEND_API_KEY", "test-resend-key")
        monkeypatch.setenv("OWNER_NOTIFICATION_EMAIL", "owner@example.com")
        await resend_client.send_request_access_email("anonymous visitor x", ["q1"])
        await resend_client.send_request_access_email(
            "person@example.com", ["q1", "q2"], reply_to="person@example.com"
        )
        anonymous, verified = (r["json"] for r in captured)
        assert "reply_to" not in anonymous
        assert verified["reply_to"] == "person@example.com"
        assert anonymous["to"] == verified["to"] == ["owner@example.com"]
        assert "2 question(s)" in verified["text"]
        assert json.dumps(anonymous)  # serializable

    async def test_it_sends_nothing_without_a_key_or_recipient(self, monkeypatch, captured):
        monkeypatch.setenv("RESEND_API_KEY", "test-resend-key")  # recipient still empty
        await resend_client.send_request_access_email("someone", [])
        assert captured == []
