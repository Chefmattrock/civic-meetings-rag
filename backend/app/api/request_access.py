"""POST /api/request-access: tell the operator someone wants access.

This route owns the throttle; app/notify/resend_client.py only sends. State lives in the
``access_requests`` table, so it survives restarts and is shared by every worker process.

  * one email per identity per UTC calendar day, and at most REQUEST_ACCESS_DAILY_CAP
    emails per UTC day across all identities;
  * the claim is atomic: one transaction takes a Postgres advisory lock, counts today's
    rows, and inserts with ON CONFLICT DO NOTHING; only a returned row is a claim;
  * the email is sent after the claim commits, and only for a successful claim. If the
    provider fails the claim stands and nothing is retried, so the worst case is a lost
    notification, never a flood;
  * the answer is 204 whether or not an email went out, so the cap is not observable;
  * with no Resend key, no recipient, or a cap of 0, nothing is claimed or sent;
  * if the database is unavailable the route answers 503 and sends nothing.
"""

import logging
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Identity, get_current_identity
from app.config import get_settings
from app.db.models import AccessRequest, Chat, ChatMessage, MessageRole
from app.db.session import get_db
from app.notify import send_request_access_email

logger = logging.getLogger(__name__)

router = APIRouter()

# Arbitrary fixed key for pg_advisory_xact_lock; it only has to be unique among this
# application's advisory locks. It serializes the count-then-insert below.
ACCESS_REQUEST_LOCK_KEY = 7_302_150_226_001


def _today_utc() -> date:
    return datetime.now(UTC).date()


async def _claim_access_request(db: AsyncSession, user_key: str, daily_cap: int) -> bool:
    """Try to claim today's one email for ``user_key``. The caller commits."""
    await db.execute(select(func.pg_advisory_xact_lock(ACCESS_REQUEST_LOCK_KEY)))
    today = _today_utc()
    sent_today = (
        await db.execute(
            select(func.count()).select_from(AccessRequest).where(AccessRequest.requested_on == today)
        )
    ).scalar_one()
    if sent_today >= daily_cap:
        return False
    claimed = await db.execute(
        pg_insert(AccessRequest)
        .values(user_key=user_key, requested_on=today)
        .on_conflict_do_nothing(constraint="uq_access_requests_user_day")
        .returning(AccessRequest.id)
    )
    return claimed.first() is not None


@router.post("/request-access", status_code=204)
async def request_access(
    db: AsyncSession = Depends(get_db),
    identity: Identity = Depends(get_current_identity),
):
    settings = get_settings()
    if (
        not settings.resend_api_key
        or not settings.owner_notification_email
        or settings.request_access_daily_cap <= 0
    ):
        return None

    try:
        claimed = await _claim_access_request(
            db, identity.key, settings.request_access_daily_cap
        )
        questions: list[str] = []
        if claimed:
            result = await db.execute(
                select(ChatMessage.content)
                .join(Chat, Chat.id == ChatMessage.chat_id)
                .where(Chat.user_key == identity.key, ChatMessage.role == MessageRole.user)
                .order_by(ChatMessage.created_at)
            )
            questions = [row[0] for row in result.all()]
        # Commit before sending: the claim must be durable before the email goes out.
        await db.commit()
    except (SQLAlchemyError, OSError):
        logger.exception("request-access: database unavailable, nothing sent")
        raise HTTPException(status_code=503, detail="Service temporarily unavailable") from None

    if not claimed:
        return None

    requester = identity.key if identity.verified_email else f"anonymous visitor {identity.key}"
    try:
        await send_request_access_email(
            requester,
            questions,
            reply_to=identity.key if identity.verified_email else None,
        )
    except Exception:
        # The claim stands and there is no retry: a lost notification, never a flood.
        logger.exception("request-access: email provider failed; claim kept, not retried")
    return None
