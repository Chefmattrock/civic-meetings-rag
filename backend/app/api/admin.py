"""Admin endpoints for channel review.

Protected by a shared secret in the X-Admin-Token header (ADMIN_API_TOKEN). main.py only
mounts this router when that setting is non-empty, so by default these routes do not exist.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin_token
from app.db.models import Jurisdiction, JurisdictionChannel, VerificationStatus, YoutubeChannel
from app.db.session import get_db

router = APIRouter(dependencies=[Depends(require_admin_token)])


class ChannelReviewOut(BaseModel):
    id: uuid.UUID
    channel_id: str
    title: str
    url: str
    confidence_score: float | None
    verification_status: str
    jurisdictions: list[str]

    model_config = {"from_attributes": True}


class ChannelReviewUpdate(BaseModel):
    verification_status: VerificationStatus


@router.get("/admin/channels", response_model=list[ChannelReviewOut])
async def list_channels_for_review(
    status: VerificationStatus = Query(default=VerificationStatus.needs_review),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(YoutubeChannel).where(YoutubeChannel.verification_status == status).limit(100)
    )
    channels = result.scalars().all()

    output: list[ChannelReviewOut] = []
    for channel in channels:
        link_result = await db.execute(
            select(Jurisdiction.name, Jurisdiction.state)
            .join(JurisdictionChannel, JurisdictionChannel.jurisdiction_id == Jurisdiction.id)
            .where(JurisdictionChannel.channel_id == channel.id)
        )
        jurisdictions = [f"{name}, {state}" for name, state in link_result.all()]
        output.append(
            ChannelReviewOut(
                id=channel.id,
                channel_id=channel.channel_id,
                title=channel.title,
                url=channel.url,
                confidence_score=channel.confidence_score,
                verification_status=channel.verification_status.value,
                jurisdictions=jurisdictions,
            )
        )
    return output


@router.patch("/admin/channels/{channel_id}")
async def update_channel_status(
    channel_id: uuid.UUID,
    body: ChannelReviewUpdate,
    db: AsyncSession = Depends(get_db),
):
    channel = await db.get(YoutubeChannel, channel_id)
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")
    channel.verification_status = body.verification_status
    await db.flush()
    return {"status": "updated", "verification_status": body.verification_status.value}
