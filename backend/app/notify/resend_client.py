import logging

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"


async def send_request_access_email(
    requester: str,
    questions: list[str],
    *,
    reply_to: str | None = None,
) -> None:
    """Send the operator one "request access" notification.

    This only sends. Whether a request may send at all (one per identity per day, a daily
    cap) is decided by the route before it calls this. ``reply_to`` must be an email that
    was verified upstream; pass None for anonymous visitors.
    """
    settings = get_settings()
    if not settings.resend_api_key or not settings.owner_notification_email:
        logger.warning("Request-access email is not configured (Resend key or recipient missing)")
        return

    question_list = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1)) or "(no prior questions)"
    payload: dict = {
        "from": settings.resend_from_email,
        "to": [settings.owner_notification_email],
        "subject": f"Civic Meetings access request — {requester}",
        "text": (
            f"Access request from {requester}\n\n"
            f"They've asked {len(questions)} question(s):\n\n{question_list}"
        ),
    }
    if reply_to:
        payload["reply_to"] = reply_to
    headers = {
        "Authorization": f"Bearer {settings.resend_api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(RESEND_API_URL, json=payload, headers=headers)
        response.raise_for_status()
