"""
Import YouTube channels from a CSV — no Agent.ai required.

CSV columns:
  name, state, jurisdiction_type, channel_url, channel_title (optional)
"""

import argparse
import asyncio
import csv
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import (
    DiscoveryStatus,
    Jurisdiction,
    JurisdictionChannel,
    VerificationStatus,
    YoutubeChannel,
)
from app.db.session import async_session_factory
from discovery.query_templates import get_body_types_for_jurisdiction
from discovery.scoring import parse_channel_id

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_CSV = DATA_DIR / "ma_channels_manual.csv"


def _channel_id_from_url(url: str) -> str:
    return parse_channel_id(url, {})


async def import_row(session, row: dict[str, str]) -> bool:
    name = row["name"].strip()
    state = row["state"].strip().upper()
    channel_url = row["channel_url"].strip()
    channel_title = (row.get("channel_title") or name).strip()

    channel_id = _channel_id_from_url(channel_url)

    channel_stmt = insert(YoutubeChannel).values(
        id=uuid.uuid4(),
        channel_id=channel_id,
        title=channel_title,
        url=channel_url,
        discovery_method="manual_import",
        confidence_score=1.0,
        verification_status=VerificationStatus.verified,
    )
    channel_stmt = channel_stmt.on_conflict_do_update(
        index_elements=["channel_id"],
        set_={
            "title": channel_title,
            "url": channel_url,
            "verification_status": VerificationStatus.verified,
            "confidence_score": 1.0,
            "discovery_method": "manual_import",
        },
    )
    await session.execute(channel_stmt)

    channel_uuid = (
        await session.execute(
            select(YoutubeChannel.id).where(YoutubeChannel.channel_id == channel_id)
        )
    ).scalar_one()

    jurisdiction = (
        await session.execute(
            select(Jurisdiction)
            .where(Jurisdiction.name == name, Jurisdiction.state == state)
            .limit(1)
        )
    ).scalar_one_or_none()

    if jurisdiction:
        body_types = get_body_types_for_jurisdiction(jurisdiction.jurisdiction_type, state)
        link_stmt = insert(JurisdictionChannel).values(
            id=uuid.uuid4(),
            jurisdiction_id=jurisdiction.id,
            channel_id=channel_uuid,
            government_body_type=body_types[0] if body_types else None,
            confidence_score=1.0,
        )
        link_stmt = link_stmt.on_conflict_do_nothing(constraint="uq_jurisdiction_channel")
        await session.execute(link_stmt)
        jurisdiction.discovery_status = DiscoveryStatus.completed

    return True


async def _deactivate_unlinked_manual_channels(session) -> int:
    """Hide stale manual channels no longer tied to a jurisdiction."""
    linked = select(JurisdictionChannel.channel_id)
    result = await session.execute(
        select(YoutubeChannel)
        .where(YoutubeChannel.discovery_method == "manual_import")
        .where(YoutubeChannel.id.not_in(linked))
    )
    stale = list(result.scalars().all())
    for channel in stale:
        channel.verification_status = VerificationStatus.rejected
    return len(stale)


async def main(csv_path: Path) -> None:
    if not csv_path.exists():
        raise FileNotFoundError(csv_path)

    count = 0
    async with async_session_factory() as session:
        with csv_path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if not row.get("channel_url"):
                    continue
                await import_row(session, row)
                count += 1
        stale = await _deactivate_unlinked_manual_channels(session)
        await session.commit()

    print(f"Imported {count} channels from {csv_path}")
    if stale:
        print(f"Deactivated {stale} stale manual channels no longer linked to a jurisdiction")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import YouTube channels from CSV")
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV,
        help="Path to channels CSV",
    )
    args = parser.parse_args()
    asyncio.run(main(args.csv))
