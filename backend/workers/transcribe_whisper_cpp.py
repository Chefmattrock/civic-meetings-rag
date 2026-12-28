"""
Transcribe no_captions videos with local whisper.cpp and store transcript_segments.

Resumable pipeline: parallel yt-dlp downloads feed whisper.cpp transcribers.

Usage:
  python -m workers.transcribe_whisper_cpp --limit 10 --max-minutes 15
  python -m workers.transcribe_whisper_cpp --max-minutes 90 --download-workers 3
  python -m workers.transcribe_whisper_cpp --jurisdiction Melrose --include-pending
  ./scripts/run_asr.sh --jurisdiction Melrose --include-pending
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.db.models import (
    Jurisdiction,
    JurisdictionChannel,
    TranscriptSegment,
    TranscriptStatus,
    Video,
    YoutubeChannel,
)
from app.db.session import async_session_factory
from discovery.whisper_asr import (
    cleanup_video_artifacts,
    download_audio,
    probe_youtube_duration,
    require_asr_tools,
    transcribe_whisper_cpp,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

BATCH_SIZE = 50
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_DOWNLOAD_WORKERS = 4
DEFAULT_TRANSCRIBE_WORKERS = 2
DURATION_PROBE_WORKERS = 4


def _pending_filter(
    retry_failed: bool,
    max_attempts: int,
    include_pending: bool,
):
    clauses = [Video.transcript_status == TranscriptStatus.no_captions]
    if include_pending:
        clauses.append(Video.transcript_status == TranscriptStatus.pending)
    if retry_failed:
        clauses.append(
            (Video.transcript_status == TranscriptStatus.failed)
            & (Video.transcript_attempts < max_attempts)
        )
    return or_(*clauses)


def _apply_scope(
    stmt,
    *,
    target_state_only: bool,
    jurisdiction: str | None,
    channel_urls: list[str] | None,
):
    if not (target_state_only or jurisdiction or channel_urls):
        return stmt
    stmt = (
        stmt.join(YoutubeChannel, YoutubeChannel.id == Video.channel_id)
        .join(JurisdictionChannel, JurisdictionChannel.channel_id == YoutubeChannel.id)
        .join(Jurisdiction, Jurisdiction.id == JurisdictionChannel.jurisdiction_id)
    )
    if target_state_only:
        # TARGET_STATE, as the discovery worker and the importer read it. Empty means every state.
        target_state = get_settings().target_state.strip().upper()
        if target_state:
            stmt = stmt.where(Jurisdiction.state == target_state)
    if jurisdiction:
        stmt = stmt.where(Jurisdiction.name.ilike(jurisdiction))
    if channel_urls:
        normalized = {u.rstrip("/") for u in channel_urls}
        stmt = stmt.where(YoutubeChannel.url.in_(normalized))
    return stmt


async def _count_pending(
    target_state_only: bool,
    retry_failed: bool,
    max_attempts: int,
    include_pending: bool,
    jurisdiction: str | None,
    channel_urls: list[str] | None,
) -> int:
    async with async_session_factory() as session:
        stmt = select(func.count(func.distinct(Video.id))).select_from(Video).where(
            _pending_filter(retry_failed, max_attempts, include_pending)
        )
        stmt = _apply_scope(
            stmt,
            target_state_only=target_state_only,
            jurisdiction=jurisdiction,
            channel_urls=channel_urls,
        )
        return int(await session.scalar(stmt) or 0)


async def _fetch_batch(
    batch_size: int,
    target_state_only: bool,
    retry_failed: bool,
    max_attempts: int,
    include_pending: bool,
    jurisdiction: str | None,
    channel_urls: list[str] | None,
) -> list[Video]:
    async with async_session_factory() as session:
        stmt = (
            select(Video)
            .where(_pending_filter(retry_failed, max_attempts, include_pending))
            .order_by(
                Video.duration_sec.asc().nullslast(),
                Video.transcript_attempts.asc(),
                Video.published_at.desc().nullslast(),
                Video.created_at,
            )
            .limit(batch_size)
        )
        stmt = _apply_scope(
            stmt,
            target_state_only=target_state_only,
            jurisdiction=jurisdiction,
            channel_urls=channel_urls,
        )
        result = await session.execute(stmt)
        return list(result.scalars().unique().all())


async def _ensure_durations(videos: list[Video]) -> None:
    missing = [v for v in videos if v.duration_sec is None]
    if not missing:
        return

    sem = asyncio.Semaphore(DURATION_PROBE_WORKERS)

    async def probe_one(video: Video) -> tuple[Video, int | None]:
        async with sem:
            duration = await asyncio.to_thread(probe_youtube_duration, video.url)
            return video, duration

    results = await asyncio.gather(*(probe_one(v) for v in missing))
    async with async_session_factory() as session:
        for video, duration in results:
            if duration is None:
                continue
            merged = await session.merge(video)
            merged.duration_sec = duration
        await session.commit()


class WorkSource:
    """Streams pending videos in short-first order without loading the full corpus upfront."""

    def __init__(
        self,
        target: int,
        target_state_only: bool,
        retry_failed: bool,
        max_attempts: int,
        batch_size: int,
        include_pending: bool,
        jurisdiction: str | None,
        channel_urls: list[str] | None,
    ) -> None:
        self.target = target
        self.target_state_only = target_state_only
        self.retry_failed = retry_failed
        self.max_attempts = max_attempts
        self.batch_size = batch_size
        self.include_pending = include_pending
        self.jurisdiction = jurisdiction
        self.channel_urls = channel_urls
        self._buffer: asyncio.Queue[Video] = asyncio.Queue()
        self._issued = 0
        self._exhausted = False
        self._lock = asyncio.Lock()
        # Videos already dispatched to a worker but not yet written back to
        # the DB (still in-flight download/transcription) would otherwise be
        # re-selected by the next refill's status-based query and double-
        # dispatched to another worker. Track them in-memory so a refill
        # never reissues a video that's already out.
        self._claimed_ids: set = set()

    async def _refill(self) -> None:
        if self._exhausted or self._issued >= self.target:
            return
        need = min(self.batch_size, self.target - self._issued - self._buffer.qsize())
        if need <= 0:
            return
        # Overfetch a bit since some rows may already be claimed in-memory.
        batch = await _fetch_batch(
            need + len(self._claimed_ids),
            self.target_state_only,
            self.retry_failed,
            self.max_attempts,
            self.include_pending,
            self.jurisdiction,
            self.channel_urls,
        )
        batch = [v for v in batch if v.id not in self._claimed_ids][:need]
        if not batch:
            self._exhausted = True
            return
        logger.info("Prefetch batch — %d videos (probing durations…)", len(batch))
        await _ensure_durations(batch)
        for video in batch:
            self._claimed_ids.add(video.id)
            await self._buffer.put(video)

    async def take(self) -> Video | None:
        if self._issued >= self.target:
            return None
        if self._buffer.empty() and not self._exhausted:
            async with self._lock:
                if self._buffer.empty() and not self._exhausted:
                    await self._refill()
        if self._buffer.empty():
            return None
        async with self._lock:
            if self._issued >= self.target:
                return None
            self._issued += 1
            return self._buffer.get_nowait()


@dataclass
class DownloadResult:
    video: Video
    wav_path: Path | None
    error: Exception | None


@dataclass
class Stats:
    target: int
    ok: int = 0
    failed: int = 0
    permanent: int = 0
    processed: int = 0
    run_started: float = 0.0


def _cleanup_audio(wav_path: Path) -> None:
    cleanup_video_artifacts(wav_path.stem.replace("_clip", ""))


async def _download_worker(
    work_source: WorkSource,
    ready_queue: asyncio.Queue[DownloadResult | None],
    max_sec: float | None,
    download_sem: asyncio.Semaphore,
) -> None:
    while True:
        video = await work_source.take()
        if video is None:
            return
        try:
            async with download_sem:
                wav_path = await asyncio.to_thread(
                    download_audio,
                    video.video_id,
                    video.url,
                    max_sec=max_sec,
                )
            await ready_queue.put(DownloadResult(video=video, wav_path=wav_path, error=None))
        except Exception as exc:  # noqa: BLE001
            await ready_queue.put(DownloadResult(video=video, wav_path=None, error=exc))


async def _transcribe_worker(
    worker_id: int,
    ready_queue: asyncio.Queue[DownloadResult | None],
    stats: Stats,
    keep_audio: bool,
    max_attempts: int,
) -> None:
    while True:
        result = await ready_queue.get()
        try:
            if result is None:
                return
            stats.processed += 1
            idx = stats.processed
            t0 = time.perf_counter()
            video = result.video
            dur = f"{video.duration_sec // 60}m" if video.duration_sec else "?"
            logger.info(
                "[%d/%d] (w%d) transcribing %s (%s, ~%s)",
                idx,
                stats.target,
                worker_id,
                video.title[:70],
                video.video_id,
                dur,
            )
            success, is_permanent = await _transcribe_ready(result, keep_audio, max_attempts)
            elapsed = time.perf_counter() - t0
            if success:
                async with async_session_factory() as session:
                    seg_count = await session.scalar(
                        select(func.count())
                        .select_from(TranscriptSegment)
                        .where(TranscriptSegment.video_id == video.id)
                    )
                logger.info("  OK [%s] — %d segments in %.0fs", video.video_id, seg_count or 0, elapsed)
                stats.ok += 1
            else:
                stats.failed += 1
                if is_permanent:
                    stats.permanent += 1

            if idx % 10 == 0:
                wall = time.perf_counter() - stats.run_started
                rate = idx / wall * 3600 if wall > 0 else 0
                logger.info(
                    "Progress: %d/%d done (%d ok, %d failed, %d permanent) — "
                    "%.1f videos/hr, %.1f hr elapsed",
                    idx,
                    stats.target,
                    stats.ok,
                    stats.failed,
                    stats.permanent,
                    rate,
                    wall / 3600,
                )
        finally:
            ready_queue.task_done()


async def _save_transcript(video: Video, segments: list[dict]) -> None:
    async with async_session_factory() as session:
        merged = await session.merge(video)
        await session.execute(delete(TranscriptSegment).where(TranscriptSegment.video_id == merged.id))
        for seg in segments:
            await session.execute(
                insert(TranscriptSegment).values(
                    id=uuid.uuid4(),
                    video_id=merged.id,
                    start_sec=float(seg["start_sec"]),
                    end_sec=seg.get("end_sec"),
                    text=str(seg["text"]).strip(),
                )
            )
        merged.transcript_status = TranscriptStatus.success
        merged.has_transcript = True
        merged.transcript_attempts = 0
        await session.commit()


async def _mark_failed(
    video: Video,
    error: Exception,
    max_attempts: int,
) -> bool:
    """Increment attempts; return True if permanently skipped from future runs.

    Uses a conditional UPDATE (not session.merge) so a failure from a
    duplicate/concurrent attempt can never clobber a status already written
    as success by another attempt on the same video.
    """
    async with async_session_factory() as session:
        result = await session.execute(
            update(Video)
            .where(Video.id == video.id, Video.transcript_status != TranscriptStatus.success)
            .values(
                transcript_attempts=Video.transcript_attempts + 1,
                transcript_status=TranscriptStatus.failed,
                has_transcript=False,
            )
            .returning(Video.transcript_attempts)
        )
        row = result.first()
        await session.commit()

    if row is None:
        logger.info(
            "  %s already marked success by a concurrent attempt — not overwriting",
            video.video_id,
        )
        return False

    attempts = row[0]
    permanent = attempts >= max_attempts
    if permanent:
        logger.error(
            "  PERMANENTLY FAILED after %d attempts — %s: %s",
            attempts,
            video.video_id,
            error,
        )
    else:
        logger.error(
            "  FAILED (attempt %d/%d) — %s",
            attempts,
            max_attempts,
            error,
        )
    return permanent


async def _transcribe_ready(
    result: DownloadResult,
    keep_audio: bool,
    max_attempts: int,
) -> tuple[bool, bool]:
    """Returns (success, permanent_failure)."""
    video = result.video
    if result.error is not None:
        permanent = await _mark_failed(video, result.error, max_attempts)
        return False, permanent

    wav_path = result.wav_path
    assert wav_path is not None
    try:
        segments = await asyncio.to_thread(transcribe_whisper_cpp, wav_path)
        await _save_transcript(video, segments)
        return True, False
    except Exception as exc:  # noqa: BLE001
        permanent = await _mark_failed(video, exc, max_attempts)
        return False, permanent
    finally:
        if not keep_audio and wav_path is not None:
            try:
                _cleanup_audio(wav_path)
            except OSError as cleanup_exc:
                logger.warning("Audio cleanup failed for %s: %s", video.video_id, cleanup_exc)


async def run(
    limit: int | None = None,
    max_minutes: float | None = None,
    target_state_only: bool = True,
    batch_size: int = BATCH_SIZE,
    retry_failed: bool = False,
    keep_audio: bool = False,
    download_workers: int = DEFAULT_DOWNLOAD_WORKERS,
    transcribe_workers: int = DEFAULT_TRANSCRIBE_WORKERS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    include_pending: bool = False,
    jurisdiction: str | None = None,
    channel_urls: list[str] | None = None,
) -> None:
    require_asr_tools()
    pending = await _count_pending(
        target_state_only,
        retry_failed,
        max_attempts,
        include_pending,
        jurisdiction,
        channel_urls,
    )
    if pending == 0:
        logger.info("No videos pending transcription.")
        return

    target = min(pending, limit) if limit else pending
    max_sec = max_minutes * 60 if max_minutes and max_minutes > 0 else None
    scope_bits = []
    if jurisdiction:
        scope_bits.append(f"jurisdiction={jurisdiction}")
    if channel_urls:
        scope_bits.append(f"channels={len(channel_urls)}")
    scope_label = ", ".join(scope_bits) if scope_bits else "all"
    logger.info(
        "Starting ASR pipeline — scope=%s, pending=%d, target=%d, max_minutes=%s, "
        "download_workers=%d, transcribe_workers=%d, max_attempts=%d, target_state_only=%s, "
        "include_pending=%s",
        scope_label,
        pending,
        target,
        "full" if not max_minutes else f"{max_minutes:.0f}",
        download_workers,
        transcribe_workers,
        max_attempts,
        target_state_only,
        include_pending,
    )

    work_source = WorkSource(
        target,
        target_state_only,
        retry_failed,
        max_attempts,
        batch_size,
        include_pending,
        jurisdiction,
        channel_urls,
    )
    ready_queue: asyncio.Queue[DownloadResult | None] = asyncio.Queue(
        maxsize=download_workers + transcribe_workers + 2,
    )
    download_sem = asyncio.Semaphore(download_workers)

    stats = Stats(target=target, run_started=time.perf_counter())

    download_tasks = [
        asyncio.create_task(
            _download_worker(work_source, ready_queue, max_sec, download_sem),
            name=f"download-{i}",
        )
        for i in range(download_workers)
    ]
    transcribe_tasks = [
        asyncio.create_task(
            _transcribe_worker(i + 1, ready_queue, stats, keep_audio, max_attempts),
            name=f"transcribe-{i}",
        )
        for i in range(transcribe_workers)
    ]

    try:
        # Wait for all downloads to finish, then signal transcribers to drain and stop.
        await asyncio.gather(*download_tasks)
        await ready_queue.join()
    finally:
        for _ in range(transcribe_workers):
            await ready_queue.put(None)
        await asyncio.gather(*transcribe_tasks, return_exceptions=True)
        for task in download_tasks:
            task.cancel()

    wall = time.perf_counter() - stats.run_started
    logger.info(
        "ASR run finished at %s — processed=%d, ok=%d, failed=%d, permanent=%d, wall=%.1f hr",
        datetime.now(UTC).isoformat(),
        stats.processed,
        stats.ok,
        stats.failed,
        stats.permanent,
        wall / 3600,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Local whisper.cpp transcription worker")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Max videos to process (default: all pending)",
    )
    parser.add_argument(
        "--max-minutes",
        type=float,
        default=0,
        help="Clip each video to N minutes (0 = full length)",
    )
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument(
        "--download-workers",
        type=int,
        default=DEFAULT_DOWNLOAD_WORKERS,
        help="Parallel yt-dlp download workers (default: 4)",
    )
    parser.add_argument(
        "--transcribe-workers",
        type=int,
        default=DEFAULT_TRANSCRIBE_WORKERS,
        help="Concurrent whisper.cpp transcribers (default: 2; GPU saturates ~2)",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=DEFAULT_MAX_ATTEMPTS,
        help="Stop retrying a video after this many failures (default: 5)",
    )
    parser.add_argument(
        "--all-states",
        action="store_true",
        help="Ignore TARGET_STATE and include videos from every state",
    )
    parser.add_argument(
        "--include-pending",
        action="store_true",
        help="Also transcribe pending videos (skip YouTube caption fetch)",
    )
    parser.add_argument(
        "--jurisdiction",
        metavar="NAME",
        help="Only videos linked to this city/town (e.g. Melrose)",
    )
    parser.add_argument(
        "--channel-urls",
        nargs="+",
        metavar="URL",
        help="Only videos from these channel URLs",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry failed videos that have not exceeded --max-attempts",
    )
    parser.add_argument(
        "--keep-audio",
        action="store_true",
        help="Keep downloaded wav files after transcription (uses a lot of disk)",
    )
    args = parser.parse_args()
    asyncio.run(
        run(
            limit=args.limit,
            max_minutes=args.max_minutes if args.max_minutes > 0 else None,
            target_state_only=not args.all_states,
            batch_size=args.batch_size,
            retry_failed=args.retry_failed,
            keep_audio=args.keep_audio,
            download_workers=max(1, args.download_workers),
            transcribe_workers=max(1, args.transcribe_workers),
            max_attempts=max(1, args.max_attempts),
            include_pending=args.include_pending,
            jurisdiction=args.jurisdiction,
            channel_urls=args.channel_urls,
        )
    )


if __name__ == "__main__":
    main()
