"""
Import jurisdiction seed data from data/jurisdictions_seed.csv.

Respects TARGET_STATE from .env when set (defaults to MA for the pilot).
"""

import argparse
import asyncio
import csv
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.db.models import (
    DiscoveryStatus,
    GovernmentBody,
    Jurisdiction,
    JurisdictionType,
)
from app.db.session import async_session_factory
from discovery.query_templates import get_body_types_for_jurisdiction

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
SEED_CSV = DATA_DIR / "jurisdictions_seed.csv"

TYPE_MAP = {
    "city": JurisdictionType.city,
    "town": JurisdictionType.town,
    "village": JurisdictionType.village,
    "borough": JurisdictionType.borough,
    "county": JurisdictionType.county,
    "township": JurisdictionType.township,
}


async def upsert_jurisdiction(
    session,
    name: str,
    state: str,
    fips_code: str | None,
    jurisdiction_type: JurisdictionType,
    population: int | None = None,
    official_website: str | None = None,
) -> None:
    stmt = insert(Jurisdiction).values(
        id=uuid.uuid4(),
        name=name,
        state=state.upper(),
        fips_code=fips_code,
        jurisdiction_type=jurisdiction_type,
        population=population,
        official_website=official_website,
        discovery_status=DiscoveryStatus.pending,
    )
    stmt = stmt.on_conflict_do_nothing(constraint="uq_jurisdiction_identity")
    await session.execute(stmt)


async def ensure_government_bodies(session, jurisdiction: Jurisdiction) -> None:
    bodies = get_body_types_for_jurisdiction(jurisdiction.jurisdiction_type, jurisdiction.state)
    for body_type in bodies:
        stmt = insert(GovernmentBody).values(
            id=uuid.uuid4(),
            jurisdiction_id=jurisdiction.id,
            body_type=body_type,
        )
        stmt = stmt.on_conflict_do_nothing(constraint="uq_government_body_per_jurisdiction")
        await session.execute(stmt)


async def import_from_csv(path: Path, state_filter: str | None) -> int:
    if not path.exists():
        raise FileNotFoundError(f"Seed file not found: {path}")

    count = 0
    skipped = 0
    async with async_session_factory() as session:
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                state = row["state"].strip().upper()
                if state_filter and state != state_filter:
                    skipped += 1
                    continue

                jtype = TYPE_MAP.get(row["jurisdiction_type"].strip().lower())
                if not jtype:
                    continue
                pop = row.get("population")
                await upsert_jurisdiction(
                    session,
                    name=row["name"].strip(),
                    state=state,
                    fips_code=row.get("fips_code") or None,
                    jurisdiction_type=jtype,
                    population=int(pop) if pop and pop.isdigit() else None,
                    official_website=(row.get("official_website") or "").strip() or None,
                )
                count += 1
        await session.commit()

        stmt = select(Jurisdiction)
        if state_filter:
            stmt = stmt.where(Jurisdiction.state == state_filter)
        result = await session.execute(stmt)
        jurisdictions = result.scalars().all()
        for jurisdiction in jurisdictions:
            await ensure_government_bodies(session, jurisdiction)
        await session.commit()

    if state_filter and skipped:
        print(f"Skipped {skipped} rows outside {state_filter}")
    return count


async def main() -> None:
    parser = argparse.ArgumentParser(description="Import jurisdictions from seed CSV")
    parser.add_argument(
        "--state",
        help="Override TARGET_STATE with a two-letter state code",
    )
    parser.add_argument(
        "--all-states",
        action="store_true",
        help="Import every state in the seed file",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=SEED_CSV,
        help="Seed CSV to import (default: data/jurisdictions_seed.csv)",
    )
    args = parser.parse_args()

    settings = get_settings()
    state_filter: str | None
    if args.all_states:
        state_filter = None
    elif args.state:
        state_filter = args.state.upper()
    elif settings.target_state:
        state_filter = settings.target_state.upper()
    else:
        state_filter = None

    imported = await import_from_csv(args.csv, state_filter)
    scope = state_filter or "all states"
    print(f"Imported {imported} jurisdictions ({scope}) from {args.csv}")


if __name__ == "__main__":
    asyncio.run(main())
