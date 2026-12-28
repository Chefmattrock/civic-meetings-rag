#!/usr/bin/env python3
"""Compare local ASR engines on civic-meeting YouTube audio.

Downloads audio via yt-dlp, runs faster-whisper and whisper.cpp on the same
wav, and writes a JSON + markdown report under data/asr_bakeoff/.

Usage:
    python -m scripts.asr_bakeoff
    python -m scripts.asr_bakeoff --max-minutes 10 --skip-openai
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from discovery.whisper_asr import whisper_cli_command

# Curated for channel diversity + length spread (all no_captions in DB).
BAKEOFF_VIDEOS = [
    {
        "video_id": "9j1fGti_21A",
        "title": "Springfield City Council Maintenance & Development",
        "channel": "Springfield Municipal Meetings",
        "url": "https://www.youtube.com/watch?v=9j1fGti_21A",
        "spot_check": ["Springfield", "Council", "Maintenance"],
    },
    {
        "video_id": "gFlVfmpk_Ok",
        "title": "Lynn City Council Meeting",
        "channel": "Lynn Community Television",
        "url": "https://www.youtube.com/watch?v=gFlVfmpk_Ok",
        "spot_check": ["Lynn", "Council", "city"],
    },
    {
        "video_id": "poytIx16maI",
        "title": "Fall River Traffic Board",
        "channel": "Fall River Government TV",
        "url": "https://www.youtube.com/watch?v=poytIx16maI",
        "spot_check": ["Fall River", "Traffic", "Board"],
    },
    {
        "video_id": "wH1rfsFajIA",
        "title": "Amherst Public Shade Tree Committee",
        "channel": "Town of Amherst MA",
        "url": "https://www.youtube.com/watch?v=wH1rfsFajIA",
        "spot_check": ["Amherst", "tree", "committee"],
    },
    {
        "video_id": "HuuLyVHDEgw",
        "title": "Newton Public Safety and Transportation Committee",
        "channel": "NewTV Government",
        "url": "https://www.youtube.com/watch?v=HuuLyVHDEgw",
        "spot_check": ["Newton", "Public Safety", "Transportation"],
    },
]

REPO_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = REPO_ROOT / "data" / "asr_bakeoff"
MODELS_DIR = OUTPUT_DIR / "models"
WHISPER_CPP_MODEL = MODELS_DIR / "ggml-large-v3-turbo.bin"


@dataclass
class EngineResult:
    engine: str
    wall_sec: float
    rtf: float | None = None
    word_count: int = 0
    excerpt: str = ""
    spot_check_hits: dict[str, bool] = field(default_factory=dict)
    peak_rss_mb: float | None = None
    error: str | None = None
    output_path: str | None = None


@dataclass
class VideoResult:
    video_id: str
    title: str
    channel: str
    url: str
    audio_sec: float
    audio_path: str
    download_sec: float
    engines: list[EngineResult] = field(default_factory=list)


def _peak_rss_mb() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    # macOS reports bytes; Linux reports KB
    if sys.platform == "darwin":
        return usage.ru_maxrss / (1024 * 1024)
    return usage.ru_maxrss / 1024


def _require_tools() -> None:
    for tool in ("yt-dlp", "ffmpeg"):
        if not shutil.which(tool):
            raise SystemExit(f"Missing required tool: {tool}")


def _probe_duration(url: str) -> float:
    proc = subprocess.run(
        ["yt-dlp", "-J", "--no-download", url],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    data = json.loads(proc.stdout)
    return float(data.get("duration") or 0)


def _download_audio(video_id: str, url: str, max_sec: float | None) -> tuple[Path, float, float]:
    audio_dir = OUTPUT_DIR / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    raw_path = audio_dir / f"{video_id}.%(ext)s"
    wav_path = audio_dir / f"{video_id}.wav"

    if wav_path.exists():
        wav_path.unlink()

    t0 = time.perf_counter()
    cmd = [
        "yt-dlp",
        "-x",
        "--audio-format",
        "wav",
        "--postprocessor-args",
        "ffmpeg:-ar 16000 -ac 1",
        "-o",
        str(raw_path),
        url,
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=600)

    # yt-dlp may emit .wav directly or via temp name
    candidates = list(audio_dir.glob(f"{video_id}.*"))
    if not candidates:
        raise RuntimeError(f"No audio file produced for {video_id}")
    produced = candidates[0]
    if produced.suffix != ".wav":
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(produced), "-ar", "16000", "-ac", "1", str(wav_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        produced.unlink(missing_ok=True)
    elif produced != wav_path:
        produced.rename(wav_path)

    if max_sec and max_sec > 0:
        clipped = audio_dir / f"{video_id}_clip.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(wav_path),
                "-t",
                str(max_sec),
                "-ar",
                "16000",
                "-ac",
                "1",
                str(clipped),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        wav_path.unlink()
        clipped.rename(wav_path)

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(wav_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    duration = float(probe.stdout.strip())
    return wav_path, duration, time.perf_counter() - t0


def _spot_check(text: str, terms: list[str]) -> dict[str, bool]:
    lower = text.lower()
    return {term: term.lower() in lower for term in terms}


def _run_faster_whisper(wav_path: Path, spot_check: list[str]) -> EngineResult:
    from faster_whisper import WhisperModel

    t0 = time.perf_counter()
    model = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        str(wav_path),
        beam_size=5,
        vad_filter=True,
        language="en",
    )
    parts: list[str] = []
    for seg in segments:
        parts.append(seg.text.strip())
    text = " ".join(parts).strip()
    wall = time.perf_counter() - t0

    out_path = wav_path.with_suffix(".faster_whisper.txt")
    out_path.write_text(text, encoding="utf-8")

    return EngineResult(
        engine="faster-whisper (large-v3-turbo, int8, cpu)",
        wall_sec=round(wall, 2),
        word_count=len(text.split()),
        excerpt=text[:600],
        spot_check_hits=_spot_check(text, spot_check),
        peak_rss_mb=round(_peak_rss_mb(), 1),
        output_path=str(out_path),
    )


def _run_whisper_cpp(wav_path: Path, spot_check: list[str]) -> EngineResult:
    whisper_cli = whisper_cli_command()
    if not shutil.which(whisper_cli):
        return EngineResult(
            engine="whisper.cpp (large-v3-turbo, Metal)",
            wall_sec=0,
            error=f"whisper-cli not found (looked for {whisper_cli!r}); set WHISPER_CLI_PATH",
        )
    if not WHISPER_CPP_MODEL.exists():
        return EngineResult(
            engine="whisper.cpp (large-v3-turbo, Metal)",
            wall_sec=0,
            error=f"Model not found: {WHISPER_CPP_MODEL}",
        )

    out_base = wav_path.with_suffix(".whisper_cpp")
    txt_path = Path(f"{out_base}.txt")
    for p in [txt_path, Path(f"{out_base}.json")]:
        p.unlink(missing_ok=True)

    cmd = [
        whisper_cli,
        "-m",
        str(WHISPER_CPP_MODEL),
        "-f",
        str(wav_path),
        "-l",
        "en",
        "-otxt",
        "-of",
        str(out_base),
        "-t",
        "8",
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    wall = time.perf_counter() - t0
    if proc.returncode != 0:
        return EngineResult(
            engine="whisper.cpp (large-v3-turbo, Metal)",
            wall_sec=round(wall, 2),
            error=(proc.stderr or proc.stdout or "whisper-cli failed")[:500],
        )

    text = txt_path.read_text(encoding="utf-8").strip() if txt_path.exists() else ""
    return EngineResult(
        engine="whisper.cpp (large-v3-turbo, Metal)",
        wall_sec=round(wall, 2),
        word_count=len(text.split()),
        excerpt=text[:600],
        spot_check_hits=_spot_check(text, spot_check),
        peak_rss_mb=round(_peak_rss_mb(), 1),
        output_path=str(txt_path) if txt_path.exists() else None,
    )


def _run_openai_whisper(wav_path: Path, spot_check: list[str]) -> EngineResult:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return EngineResult(
            engine="openai whisper-1",
            wall_sec=0,
            error="OPENAI_API_KEY not set",
        )

    from openai import OpenAI

    client = OpenAI(api_key=api_key)
    t0 = time.perf_counter()
    try:
        with wav_path.open("rb") as f:
            resp = client.audio.transcriptions.create(
                model="whisper-1",
                file=f,
                language="en",
                response_format="text",
            )
        text = resp if isinstance(resp, str) else str(resp)
    except Exception as exc:  # noqa: BLE001
        return EngineResult(
            engine="openai whisper-1",
            wall_sec=round(time.perf_counter() - t0, 2),
            error=str(exc)[:500],
        )

    wall = time.perf_counter() - t0
    out_path = wav_path.with_suffix(".openai_whisper.txt")
    out_path.write_text(text, encoding="utf-8")
    return EngineResult(
        engine="openai whisper-1",
        wall_sec=round(wall, 2),
        word_count=len(text.split()),
        excerpt=text[:600],
        spot_check_hits=_spot_check(text, spot_check),
        output_path=str(out_path),
    )


def _render_markdown(report: dict) -> str:
    lines = [
        "# ASR Bakeoff Report",
        "",
        f"Generated: {report['generated_at']}",
        f"Max audio clip: {report['max_minutes']} minutes",
        f"Machine: {report.get('machine', 'unknown')}",
        "",
        "## Summary",
        "",
        "| Video | Audio (min) | Engine | Wall (s) | RTF | Words | Spot check |",
        "|-------|-------------|--------|----------|-----|-------|------------|",
    ]
    for video in report["videos"]:
        audio_min = round(video["audio_sec"] / 60, 1)
        for eng in video["engines"]:
            if eng.get("error"):
                lines.append(
                    f"| {video['video_id']} | {audio_min} | {eng['engine']} | — | — | — | ERROR |"
                )
                continue
            rtf = eng.get("rtf")
            rtf_s = f"{rtf:.2f}x" if rtf else "—"
            hits = eng.get("spot_check_hits") or {}
            hit_count = sum(1 for v in hits.values() if v)
            hit_total = len(hits)
            lines.append(
                f"| {video['video_id']} | {audio_min} | {eng['engine']} | "
                f"{eng['wall_sec']} | {rtf_s} | {eng['word_count']} | {hit_count}/{hit_total} |"
            )

    lines.extend(["", "## Excerpts", ""])
    for video in report["videos"]:
        lines.append(f"### {video['title']} (`{video['video_id']}`)")
        lines.append(f"Channel: {video['channel']}")
        for eng in video["engines"]:
            lines.append(f"#### {eng['engine']}")
            if eng.get("error"):
                lines.append(f"_Error: {eng['error']}_")
            else:
                excerpt = (eng.get("excerpt") or "").replace("\n", " ")
                lines.append(f"> {excerpt[:500]}...")
            lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="ASR engine bakeoff on civic meeting videos")
    parser.add_argument(
        "--max-minutes",
        type=float,
        default=15.0,
        help="Clip each video to this many minutes (0 = full length)",
    )
    parser.add_argument(
        "--skip-openai",
        action="store_true",
        help="Skip OpenAI whisper-1 baseline (runs on all videos unless set)",
    )
    parser.add_argument(
        "--openai-only-first",
        action="store_true",
        default=True,
        help="Only run OpenAI on the first video (default: true)",
    )
    args = parser.parse_args()

    _require_tools()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    max_sec = args.max_minutes * 60 if args.max_minutes > 0 else None
    video_results: list[VideoResult] = []

    for idx, meta in enumerate(BAKEOFF_VIDEOS):
        print(f"\n=== [{idx + 1}/5] {meta['title']} ===", flush=True)
        url = meta["url"]
        vid = meta["video_id"]
        spot_check = meta["spot_check"]

        try:
            full_dur = _probe_duration(url)
            print(f"  YouTube duration: {full_dur / 60:.1f} min", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"  Warning: could not probe duration: {exc}", flush=True)

        wav_path, audio_sec, dl_sec = _download_audio(vid, url, max_sec)
        print(f"  Audio: {audio_sec / 60:.1f} min (download {dl_sec:.1f}s)", flush=True)

        vr = VideoResult(
            video_id=vid,
            title=meta["title"],
            channel=meta["channel"],
            url=url,
            audio_sec=audio_sec,
            audio_path=str(wav_path),
            download_sec=round(dl_sec, 2),
        )

        for runner, label in [
            (_run_faster_whisper, "faster-whisper"),
            (_run_whisper_cpp, "whisper.cpp"),
        ]:
            print(f"  Running {label}...", flush=True)
            try:
                result = runner(wav_path, spot_check)
            except Exception as exc:  # noqa: BLE001
                result = EngineResult(engine=label, wall_sec=0, error=str(exc)[:500])
            if result.wall_sec and audio_sec > 0 and not result.error:
                result.rtf = round(audio_sec / result.wall_sec, 2)
            vr.engines.append(result)
            status = "OK" if not result.error else f"ERR: {result.error[:80]}"
            print(f"    {label}: {result.wall_sec}s, {result.word_count} words — {status}", flush=True)

        run_openai = not args.skip_openai and (idx == 0 if args.openai_only_first else True)
        if run_openai:
            print("  Running openai whisper-1...", flush=True)
            oai = _run_openai_whisper(wav_path, spot_check)
            if oai.wall_sec and audio_sec > 0 and not oai.error:
                oai.rtf = round(audio_sec / oai.wall_sec, 2)
            vr.engines.append(oai)
            status = "OK" if not oai.error else f"ERR: {oai.error[:80]}"
            print(f"    openai: {oai.wall_sec}s — {status}", flush=True)

        video_results.append(vr)

    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "max_minutes": args.max_minutes,
        "machine": subprocess.getoutput("sysctl -n machdep.cpu.brand_string 2>/dev/null") or "unknown",
        "videos": [],
    }
    for vr in video_results:
        item = asdict(vr)
        for eng in item["engines"]:
            eng.pop("excerpt", None)  # keep JSON smaller; full text in .txt files
        report["videos"].append(item)

    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    json_path = OUTPUT_DIR / f"report_{ts}.json"
    md_path = OUTPUT_DIR / f"report_{ts}.md"

    # Re-include excerpts for markdown only
    md_report = {
        **report,
        "videos": [asdict(vr) for vr in video_results],
    }
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(_render_markdown(md_report), encoding="utf-8")

    print(f"\nWrote {json_path}")
    print(f"Wrote {md_path}")


if __name__ == "__main__":
    main()
