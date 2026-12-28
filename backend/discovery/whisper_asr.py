"""Local ASR via whisper.cpp (Metal on a Mac, CPU elsewhere)."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from pathlib import Path

from app.config import get_settings

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUDIO_DIR = REPO_ROOT / "data" / "asr_audio"

# The model used when WHISPER_MODEL_PATH is empty: a small English model, quick even on a CPU.
DEFAULT_MODEL_NAME = "ggml-base.en.bin"
DEFAULT_MODEL_PATH = REPO_ROOT / "data" / "models" / DEFAULT_MODEL_NAME
MODEL_DOWNLOAD_URL = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{DEFAULT_MODEL_NAME}"

AUDIO_EXTENSIONS = {".wav", ".m4a", ".webm", ".opus", ".mp3", ".ogg", ".aac", ".flac", ".mp4", ".mkv"}

SRT_TIMING = re.compile(
    r"(\d\d):(\d\d):(\d\d),(\d\d\d)\s*-->\s*(\d\d):(\d\d):(\d\d),(\d\d\d)"
)


def _ts(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def whisper_cli_command() -> str:
    """The whisper-cli executable to run: WHISPER_CLI_PATH if set, else `whisper-cli` on PATH.

    Never raises. When nothing is found it returns the configured value or the bare name, so
    the caller's own `subprocess.run` fails with a message that names what was looked for.
    `require_asr_tools` is where a missing tool gets a full explanation.
    """
    configured = get_settings().whisper_cli_path.strip()
    return shutil.which(configured or "whisper-cli") or configured or "whisper-cli"


def default_model_path() -> Path:
    """The whisper.cpp model to use when the caller names none: WHISPER_MODEL_PATH, else
    data/models/ggml-base.en.bin under the repo root."""
    configured = get_settings().whisper_model_path.strip()
    return Path(configured).expanduser() if configured else DEFAULT_MODEL_PATH


def require_asr_tools() -> None:
    for tool in ("yt-dlp", "ffmpeg"):
        if not shutil.which(tool):
            raise RuntimeError(f"Missing required tool: {tool}")
    cli = whisper_cli_command()
    if not shutil.which(cli):
        raise RuntimeError(
            f"whisper-cli not found (looked for {cli!r}). Install whisper.cpp and put "
            "whisper-cli on PATH, or set WHISPER_CLI_PATH to its location."
        )
    model = default_model_path()
    if not model.is_file():
        raise RuntimeError(
            f"Whisper model not found at {model}. Download one, for example:\n"
            f"  mkdir -p {DEFAULT_MODEL_PATH.parent} && "
            f"curl -L -o {DEFAULT_MODEL_PATH} {MODEL_DOWNLOAD_URL}\n"
            "or set WHISPER_MODEL_PATH to a ggml model file you already have."
        )


def cleanup_video_artifacts(
    youtube_video_id: str,
    *,
    audio_dir: Path | None = None,
) -> None:
    """Remove stale audio and whisper output files for a video id."""
    audio_dir = audio_dir or DEFAULT_AUDIO_DIR
    if not audio_dir.exists():
        return
    for path in audio_dir.glob(f"{youtube_video_id}*"):
        if path.suffix.lower() in AUDIO_EXTENSIONS or path.suffix in (".srt", ".json", ".txt"):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        elif path.name.startswith(f"{youtube_video_id}.whisper"):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
    wav_path = audio_dir / f"{youtube_video_id}.wav"
    clip_path = audio_dir / f"{youtube_video_id}_clip.wav"
    for path in (wav_path, clip_path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    whisper_base = audio_dir / f"{youtube_video_id}.whisper"
    for suffix in (".srt", ".json", ".txt"):
        try:
            Path(f"{whisper_base}{suffix}").unlink(missing_ok=True)
        except OSError:
            pass


def probe_youtube_duration(url: str) -> int | None:
    """Return video duration in seconds via yt-dlp metadata, or None if unavailable."""
    proc = subprocess.run(
        ["yt-dlp", "--print", "duration", "--no-download", url],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        logger.debug("Duration probe failed for %s: %s", url, (proc.stderr or proc.stdout)[:200])
        return None
    raw = (proc.stdout or "").strip().splitlines()
    if not raw:
        return None
    try:
        seconds = float(raw[0])
    except ValueError:
        return None
    if seconds <= 0:
        return None
    return int(seconds)


def download_audio(
    youtube_video_id: str,
    url: str,
    *,
    audio_dir: Path | None = None,
    max_sec: float | None = None,
) -> Path:
    """Download 16 kHz mono wav for a YouTube video."""
    audio_dir = audio_dir or DEFAULT_AUDIO_DIR
    audio_dir.mkdir(parents=True, exist_ok=True)
    wav_path = audio_dir / f"{youtube_video_id}.wav"
    raw_pattern = audio_dir / f"{youtube_video_id}.%(ext)s"

    cleanup_video_artifacts(youtube_video_id, audio_dir=audio_dir)

    cmd = [
        "yt-dlp",
        "-x",
        "--audio-format",
        "wav",
        "--postprocessor-args",
        "ffmpeg:-ar 16000 -ac 1",
        "-o",
        str(raw_pattern),
        url,
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=600)

    produced = None
    for candidate in audio_dir.glob(f"{youtube_video_id}.*"):
        if candidate.suffix.lower() in AUDIO_EXTENSIONS:
            produced = candidate
            break
    if produced is None:
        raise RuntimeError(f"No audio produced for {youtube_video_id}")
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
        clipped = audio_dir / f"{youtube_video_id}_clip.wav"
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

    return wav_path


def parse_srt_segments(srt_text: str) -> list[dict]:
    segments: list[dict] = []
    for block in srt_text.strip().split("\n\n"):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        timing_line = lines[1] if lines[0].isdigit() else lines[0]
        text_lines = lines[2:] if lines[0].isdigit() else lines[1:]
        match = SRT_TIMING.search(timing_line)
        if not match or not text_lines:
            continue
        text = " ".join(text_lines).strip()
        if not text:
            continue
        segments.append(
            {
                "start_sec": _ts(*match.group(1, 2, 3, 4)),
                "end_sec": _ts(*match.group(5, 6, 7, 8)),
                "text": text,
            }
        )
    return segments


def parse_whisper_json_segments(payload: dict | list) -> list[dict]:
    """Parse whisper.cpp -oj output."""
    segments: list[dict] = []
    items: list = []
    if isinstance(payload, dict):
        if "transcription" in payload and isinstance(payload["transcription"], list):
            items = payload["transcription"]
        elif "segments" in payload and isinstance(payload["segments"], list):
            items = payload["segments"]
    elif isinstance(payload, list):
        items = payload

    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        offsets = item.get("offsets") or {}
        start_ms = item.get("start") or item.get("t0") or offsets.get("from")
        end_ms = item.get("end") or item.get("t1") or offsets.get("to")
        if start_ms is None:
            timestamps = item.get("timestamps") or {}
            start_ms = timestamps.get("from")
            end_ms = timestamps.get("to")
        if start_ms is None:
            continue
        start_sec = float(start_ms) / 1000.0 if float(start_ms) > 1000 else float(start_ms)
        end_sec = (
            float(end_ms) / 1000.0
            if end_ms is not None and float(end_ms) > 1000
            else float(end_ms)
            if end_ms is not None
            else start_sec + 2.0
        )
        segments.append({"start_sec": start_sec, "end_sec": end_sec, "text": text})
    return segments


def transcribe_whisper_cpp(
    wav_path: Path,
    *,
    model_path: Path | None = None,
    threads: int = 8,
) -> list[dict]:
    """Run whisper.cpp and return timed transcript segments."""
    model_path = model_path or default_model_path()
    out_base = wav_path.with_suffix(".whisper")
    for ext in (".srt", ".json", ".txt"):
        Path(f"{out_base}{ext}").unlink(missing_ok=True)

    cmd = [
        whisper_cli_command(),
        "-m",
        str(model_path),
        "-f",
        str(wav_path),
        "-l",
        "en",
        "-osrt",
        "-oj",
        "-of",
        str(out_base),
        "-t",
        str(threads),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "whisper-cli failed")[:500])

    json_path = Path(f"{out_base}.json")
    if json_path.exists():
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        segments = parse_whisper_json_segments(payload)
        if segments:
            return segments

    srt_path = Path(f"{out_base}.srt")
    if srt_path.exists():
        segments = parse_srt_segments(srt_path.read_text(encoding="utf-8"))
        if segments:
            return segments

    txt_path = Path(f"{out_base}.txt")
    if txt_path.exists():
        text = txt_path.read_text(encoding="utf-8").strip()
        if text:
            return [{"start_sec": 0.0, "end_sec": None, "text": text}]

    raise RuntimeError("whisper-cli produced no transcript output")
