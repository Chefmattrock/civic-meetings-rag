"""
Phase 1: Resumable YouTube channel discovery for jurisdictions.
"""

import asyncio
import logging
import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import case, exists, func, select
from sqlalchemy.dialects.postgresql import insert

from app.agent_ai.client import AgentAIClient, AgentAIRateLimitError
from app.config import get_settings
from app.db.models import (
    DiscoveryStatus,
    Jurisdiction,
    JurisdictionChannel,
    JurisdictionType,
    VerificationStatus,
    YoutubeChannel,
)
from app.db.session import async_session_factory
from discovery.channel_parser import extract_video_items, normalize_youtube_channel_response
from discovery.query_templates import generate_queries, get_body_types_for_jurisdiction
from discovery.scoring import extract_channel_urls_from_search, parse_channel_id, score_channel_candidate

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BATCH_SIZE = 50
CONFIDENCE_VERIFIED = 0.65
CONFIDENCE_REVIEW = 0.45
MIN_CANDIDATES_BEFORE_GOOGLE = 2
MAX_CHANNEL_LOOKUPS = 4
YOUTUBE_URL_PATTERN = re.compile(r"https?://(?:www\.)?youtube\.com/[^\s\"']+")


def _dedupe_urls(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            unique.append(url)
    return unique


async def _collect_candidates(
    client: AgentAIClient,
    jurisdiction: Jurisdiction,
) -> list[str]:
    """Search for channel URLs using as few API calls as possible."""
    queries = generate_queries(
        jurisdiction.name,
        jurisdiction.state,
        jurisdiction.jurisdiction_type,
        jurisdiction.official_website,
    )
    candidate_urls: list[str] = []

    for query in queries:
        try:
            yt_results = await client.run_youtube_search(query)
            candidate_urls.extend(extract_channel_urls_from_search(yt_results))
        except AgentAIRateLimitError:
            raise
        except Exception as e:
            logger.warning("YouTube search failed for %s: %s", query, e)

        candidate_urls = _dedupe_urls(candidate_urls)
        if len(candidate_urls) >= MIN_CANDIDATES_BEFORE_GOOGLE:
            logger.debug(
                "Skipping extra searches for %s — %d candidates already",
                jurisdiction.name,
                len(candidate_urls),
            )
            break

    if len(candidate_urls) < MIN_CANDIDATES_BEFORE_GOOGLE:
        google_query = (
            f'site:youtube.com "{jurisdiction.name}" {jurisdiction.state} '
            f"select board town council meeting"
        )
        try:
            google_results = await client.get_search_results(google_query, search_engine="google")
            candidate_urls.extend(extract_channel_urls_from_search(google_results))
        except AgentAIRateLimitError:
            raise
        except Exception as e:
            logger.warning("Google search failed for %s: %s", jurisdiction.name, e)

    candidate_urls = _dedupe_urls(candidate_urls)

    if not candidate_urls and jurisdiction.official_website:
        try:
            page = await client.grab_web_text(jurisdiction.official_website)
            text = str(page.get("text") or page.get("content") or "")
            for match in YOUTUBE_URL_PATTERN.findall(text):
                if "/watch" not in match and "/shorts/" not in match:
                    candidate_urls.append(match.rstrip(".,)"))
        except AgentAIRateLimitError:
            raise
        except Exception as e:
            logger.debug("Web scrape failed for %s: %s", jurisdiction.official_website, e)

    return _dedupe_urls(candidate_urls)


async def discover_for_jurisdiction(
    client: AgentAIClient,
    jurisdiction: Jurisdiction,
) -> None:
    candidate_urls = await _collect_candidates(client, jurisdiction)

    best_score = 0.0
    best_channel_data: dict | None = None
    best_url: str | None = None

    for url in candidate_urls[:MAX_CHANNEL_LOOKUPS]:
        try:
            channel_data = normalize_youtube_channel_response(await client.get_youtube_channel(url))
            video_items = extract_video_items(channel_data)
            video_titles = [str(v.get("title") or v.get("name") or "") for v in video_items]
            score = score_channel_candidate(
                jurisdiction.name,
                jurisdiction.state,
                str(channel_data.get("title") or channel_data.get("name") or ""),
                str(channel_data.get("description") or ""),
                video_titles,
            )
            if score > best_score:
                best_score = score
                best_channel_data = channel_data
                best_url = url
            if best_score >= CONFIDENCE_VERIFIED:
                break
        except AgentAIRateLimitError:
            raise
        except Exception as e:
            logger.debug("Channel fetch failed for %s: %s", url, e)

    async with async_session_factory() as session:
        jurisdiction = await session.merge(jurisdiction)
        jurisdiction.discovery_attempted_at = datetime.now(UTC)

        if not best_channel_data or not best_url or best_score < CONFIDENCE_REVIEW:
            jurisdiction.discovery_status = DiscoveryStatus.no_channel_found
            await session.commit()
            return

        channel_id = parse_channel_id(best_url, best_channel_data)
        verification = (
            VerificationStatus.verified
            if best_score >= CONFIDENCE_VERIFIED
            else VerificationStatus.needs_review
        )

        channel_uuid = uuid.uuid4()
        channel_stmt = insert(YoutubeChannel).values(
            id=channel_uuid,
            channel_id=channel_id,
            title=str(best_channel_data.get("title") or best_channel_data.get("name") or channel_id),
            url=best_url,
            description=str(best_channel_data.get("description") or "") or None,
            subscriber_count=_safe_int(best_channel_data.get("subscriber_count")),
            video_count=_safe_int(best_channel_data.get("video_count")),
            discovery_method="agent_ai_search",
            confidence_score=best_score,
            verification_status=verification,
            raw_metadata=best_channel_data,
        )
        channel_stmt = channel_stmt.on_conflict_do_update(
            index_elements=["channel_id"],
            set_={
                "confidence_score": best_score,
                "verification_status": verification,
                "raw_metadata": best_channel_data,
                "updated_at": datetime.now(UTC),
            },
        )
        await session.execute(channel_stmt)

        existing = await session.execute(
            select(YoutubeChannel.id).where(YoutubeChannel.channel_id == channel_id)
        )
        channel_uuid = existing.scalar_one()

        body_types = get_body_types_for_jurisdiction(
            jurisdiction.jurisdiction_type, jurisdiction.state
        )
        link_stmt = insert(JurisdictionChannel).values(
            id=uuid.uuid4(),
            jurisdiction_id=jurisdiction.id,
            channel_id=channel_uuid,
            government_body_type=body_types[0] if body_types else None,
            confidence_score=best_score,
        )
        link_stmt = link_stmt.on_conflict_do_nothing(constraint="uq_jurisdiction_channel")
        await session.execute(link_stmt)

        jurisdiction.discovery_status = DiscoveryStatus.completed
        await session.commit()
        logger.info(
            "Discovered channel for %s, %s (score=%.2f, status=%s)",
            jurisdiction.name,
            jurisdiction.state,
            best_score,
            verification.value,
        )


def _safe_int(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


async def _reset_jurisdiction_status(jurisdiction_id: uuid.UUID, status: DiscoveryStatus) -> None:
    async with async_session_factory() as session:
        jurisdiction = await session.get(Jurisdiction, jurisdiction_id)
        if jurisdiction:
            jurisdiction.discovery_status = status
            await session.commit()


def _jurisdiction_has_channel_subquery():
    return exists(
        select(JurisdictionChannel.id).where(
            JurisdictionChannel.jurisdiction_id == Jurisdiction.id
        )
    )


def _name_already_covered_subquery():
    """Skip duplicate seed rows when another record for the same place has a channel."""
    alias = Jurisdiction.__table__.alias("covered")
    return exists(
        select(JurisdictionChannel.id)
        .select_from(JurisdictionChannel)
        .join(alias, alias.c.id == JurisdictionChannel.jurisdiction_id)
        .where(
            func.lower(alias.c.name) == func.lower(Jurisdiction.name),
            alias.c.state == Jurisdiction.state,
            alias.c.id != Jurisdiction.id,
        )
    )


async def _fetch_next_batch(
    batch_size: int,
    target_state: str | None,
    include_retries: bool,
) -> list[Jurisdiction]:
    eligible_statuses = [DiscoveryStatus.pending]
    if include_retries:
        eligible_statuses.append(DiscoveryStatus.no_channel_found)

    type_rank = case(
        (Jurisdiction.jurisdiction_type == JurisdictionType.city, 0),
        (Jurisdiction.jurisdiction_type == JurisdictionType.town, 1),
        else_=2,
    )

    async with async_session_factory() as session:
        stmt = (
            select(Jurisdiction)
            .where(Jurisdiction.discovery_status.in_(eligible_statuses))
            .where(~_jurisdiction_has_channel_subquery())
            .where(~_name_already_covered_subquery())
            .order_by(type_rank, Jurisdiction.name)
            .limit(batch_size)
        )
        if target_state:
            stmt = stmt.where(Jurisdiction.state == target_state.upper())
        result = await session.execute(stmt)
        jurisdictions = list(result.scalars().all())

        for jurisdiction in jurisdictions:
            jurisdiction.discovery_status = DiscoveryStatus.in_progress
        await session.commit()
        return jurisdictions


async def run(
    batch_size: int = BATCH_SIZE,
    limit: int | None = None,
    max_requests: int | None = None,
    include_retries: bool = True,
) -> None:
    client = AgentAIClient()
    settings = get_settings()
    processed = 0
    discovered = 0
    attempted_ids: set[uuid.UUID] = set()

    if settings.target_state:
        logger.info("Discovery scoped to state: %s", settings.target_state.upper())
    if max_requests:
        logger.info("Stopping before %d Agent.ai API requests.", max_requests)

    while True:
        if max_requests and client.request_count >= max_requests:
            logger.info(
                "Reached API request budget (%d/%d). Stopping.",
                client.request_count,
                max_requests,
            )
            break

        jurisdictions = await _fetch_next_batch(
            batch_size,
            settings.target_state,
            include_retries,
        )
        jurisdictions = [j for j in jurisdictions if j.id not in attempted_ids]

        if not jurisdictions:
            logger.info("No eligible jurisdictions remaining.")
            break

        for jurisdiction in jurisdictions:
            attempted_ids.add(jurisdiction.id)
            if max_requests and client.request_count >= max_requests:
                logger.info(
                    "API request budget reached mid-batch (%d/%d). Resetting %s to pending.",
                    client.request_count,
                    max_requests,
                    jurisdiction.name,
                )
                await _reset_jurisdiction_status(jurisdiction.id, DiscoveryStatus.pending)
                break

            try:
                before = client.request_count
                await discover_for_jurisdiction(client, jurisdiction)
                used = client.request_count - before
                logger.info(
                    "API calls for %s: %d (total %d)",
                    jurisdiction.name,
                    used,
                    client.request_count,
                )
                async with async_session_factory() as session:
                    refreshed = await session.get(Jurisdiction, jurisdiction.id)
                    if refreshed and refreshed.discovery_status == DiscoveryStatus.completed:
                        discovered += 1
            except AgentAIRateLimitError as e:
                logger.error(
                    "Rate limit exhausted — pausing discovery. Reset %s to pending.",
                    jurisdiction.name,
                )
                await _reset_jurisdiction_status(jurisdiction.id, DiscoveryStatus.pending)
                raise SystemExit(
                    f"{e} (used {client.request_count} API requests, discovered {discovered} channels)"
                ) from e
            except Exception as e:
                logger.error(
                    "Discovery failed for %s, %s: %s",
                    jurisdiction.name,
                    jurisdiction.state,
                    e,
                )
                await _reset_jurisdiction_status(jurisdiction.id, DiscoveryStatus.failed)

            processed += 1
            if limit and processed >= limit:
                logger.info(
                    "Reached limit of %d jurisdictions. API requests: %d, discovered: %d",
                    limit,
                    client.request_count,
                    discovered,
                )
                return
        else:
            logger.info(
                "Processed batch — jurisdictions: %d, API requests: %d, discovered: %d",
                processed,
                client.request_count,
                discovered,
            )
            continue
        break

    logger.info(
        "Discovery finished — processed: %d, API requests: %d, new channels: %d",
        processed,
        client.request_count,
        discovered,
    )


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Discover YouTube channels via Agent.ai")
    parser.add_argument("--limit", type=int, help="Max jurisdictions to process (e.g. 5)")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument(
        "--max-requests",
        type=int,
        default=950,
        help="Stop before this many Agent.ai API calls (default: 950)",
    )
    parser.add_argument(
        "--no-retries",
        action="store_true",
        help="Only process pending jurisdictions, skip no_channel_found retries",
    )
    args = parser.parse_args()
    asyncio.run(
        run(
            batch_size=args.batch_size,
            limit=args.limit,
            max_requests=args.max_requests,
            include_retries=not args.no_retries,
        )
    )


if __name__ == "__main__":
    main()
