#!/usr/bin/env python3
"""Thin CLI wrapper around `discovery.whisper_asr.transcribe_whisper_cpp`,
for invocation by an external caller, such as a media-to-transcript pipeline
that lives in another repository.

The external caller launches this as a **detached, non-blocking** subprocess (never
waits on it, never reads stdout for the result) and polls for
`--result-file` to appear on disk. Sequence:

1. An ffmpeg loudness pre-check (`-af volumedetect`) on the input WAV --
   audio at or below `--silence-threshold-db` for effectively the whole
   file classifies `error_code="no_speech_content"` immediately, without
   ever invoking whisper.cpp. This exists because whisper.cpp itself
   *hallucinates* text on pure silence rather than returning empty
   segments (verified empirically against the installed whisper-cli
   1.8.6 -- see the plan's Stack decisions), so an empty-segment check
   alone cannot reliably catch this case.
2. A cheap language-detection preflight, `whisper-cli -l auto -dl`
   (explicitly `-l auto`, never `-l en` -- copying transcribe_whisper_cpp's
   own `-l en` hardcode into this call would force English decoding and
   make the preflight always report "en", silently defeating the whole
   check). A non-English result classifies `error_code="non_english"`,
   skipping the full transcription pass entirely.
3. The full transcription pass via `transcribe_whisper_cpp` (`-l en` is
   correct there, *because* step 2 already confirmed English). An empty
   segment list is a secondary, belt-and-suspenders `no_speech_content`
   trigger.

The result -- `{"segments": [...]}` on success, or `{"error_code": ...,
"error_text": ...}` on a classified failure -- is written to
`<result-file>.tmp` and `os.rename()`d onto `--result-file` only once the
write is complete: `os.rename` is atomic on the same filesystem, so any
poll tick that observes `--result-file` existing is guaranteed to see a
complete, valid file, never a torn write (Stack decisions' atomic-
publication contract). Any genuinely unexpected failure (missing
whisper-cli/model, a corrupt WAV, an ffmpeg/whisper-cli crash) is caught
at the top level and published as `error_code="unknown"` the same way --
non-zero process exit is reserved for that case alone (mirroring the
existing `RuntimeError` in `discovery/whisper_asr.py`'s
`transcribe_whisper_cpp`); a classified failure (`non_english`,
`no_speech_content`) still exits 0, since the result file -- not the
exit code -- is the contract the caller's poll job reads.

Usage:
    python backend/scripts/transcribe_wav.py <wav_path> --result-file <path> \\
        [--model <path>] [--threads N] [--silence-threshold-db -33.0]

Manipulates sys.path itself (rather than relying on the caller's cwd or
PYTHONPATH) so it works regardless of how the detached subprocess is
launched -- this is a cross-repo entrypoint, not something invoked the
same way civic-meetings' own `python -m scripts.*` workers are.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend/

from discovery.whisper_asr import (  # noqa: E402
    default_model_path,
    transcribe_whisper_cpp,
    whisper_cli_command,
)

# Default mean-loudness cutoff (dBFS, via ffmpeg's volumedetect) below which
# audio is classified near-silent without ever running whisper.cpp. Tuned
# empirically in Phase 0 against three fixture recordings (normal
# conversation: -29.5 dB, garbled-but-audible: -24.4 dB, near-silent/noise:
# -36.0 dB) -- see the plan's Phase 0 results. Provisional: only ~6.5 dB
# separated "near-silent" from "normal" in that single-fixture-per-class
# sample, so treat this as a starting point, not a settled constant.
DEFAULT_SILENCE_THRESHOLD_DB = -33.0

_MEAN_VOLUME_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
_DETECTED_LANGUAGE_RE = re.compile(r"auto-detected language:\s*(\w+)")


class _ClassifiedFailure(Exception):
    """Not an error in this script -- a *result* that happens to short-
    circuit the rest of the pipeline (no_speech_content / non_english).
    Carried as an exception purely to unwind out of `_run` cleanly; caught
    and turned back into a normal result dict by `main`, never allowed to
    propagate as an "unknown" failure."""

    def __init__(self, error_code: str, error_text: str) -> None:
        super().__init__(error_text)
        self.error_code = error_code
        self.error_text = error_text


def _loudness_precheck(wav_path: Path, *, threshold_db: float) -> None:
    """Raise `_ClassifiedFailure("no_speech_content", ...)` if `wav_path`'s
    mean loudness is at or below `threshold_db`. Returns normally (no
    exception) for audio above the threshold. Any ffmpeg failure, or output
    this can't parse a mean_volume out of, is a genuine unexpected error
    (propagates as a plain exception -> "unknown"), not a silence verdict --
    a parsing hiccup must never be silently treated as "this audio is
    fine," since that would mask signal we can't actually read."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(wav_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    # A nonzero ffmpeg
    # exit that still happens to emit a parseable mean_volume line (e.g. a
    # truncated/corrupted WAV that decodes partially before erroring) must
    # not be accepted as a valid loudness result -- this docstring's own
    # "any ffmpeg failure is an unexpected error" promise didn't actually
    # hold without this check.
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg volumedetect exited {proc.returncode}: {proc.stderr[-500:]}")
    match = _MEAN_VOLUME_RE.search(proc.stderr)
    if match is None:
        raise RuntimeError(
            f"could not parse ffmpeg volumedetect output: {proc.stderr[-500:]}"
        )
    mean_volume_db = float(match.group(1))
    if mean_volume_db <= threshold_db:
        raise _ClassifiedFailure(
            "no_speech_content",
            f"audio mean loudness {mean_volume_db} dB at or below "
            f"threshold {threshold_db} dB",
        )


def _detect_language(wav_path: Path, model_path: Path, *, threads: int) -> str:
    """Run the language-detection preflight and return the detected language
    code. Explicitly `-l auto`, never `-l en` -- see module docstring."""
    cmd = [
        whisper_cli_command(), "-m", str(model_path), "-f", str(wav_path),
        "-l", "auto", "-dl", "-t", str(threads),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "whisper-cli language detection failed")[:500])
    match = _DETECTED_LANGUAGE_RE.search(proc.stdout + proc.stderr)
    if match is None:
        raise RuntimeError("could not parse detected language from whisper-cli output")
    return match.group(1)


def _run(
    wav_path: Path, *, model_path: Path, threads: int, silence_threshold_db: float,
) -> dict:
    """Run the full pipeline, returning a result dict -- either
    `{"segments": [...]}` or `{"error_code": ..., "error_text": ...}`.
    Unexpected exceptions (missing tools, a crash) are left to propagate to
    the caller, which classifies them "unknown"."""
    try:
        _loudness_precheck(wav_path, threshold_db=silence_threshold_db)
        detected_language = _detect_language(wav_path, model_path, threads=threads)
        if detected_language != "en":
            raise _ClassifiedFailure(
                "non_english", f"detected language: {detected_language}"
            )
        segments = transcribe_whisper_cpp(wav_path, model_path=model_path, threads=threads)
    except _ClassifiedFailure as failure:
        return {"error_code": failure.error_code, "error_text": failure.error_text}

    if not segments:
        # Belt-and-suspenders secondary trigger -- the loudness pre-check is
        # the primary signal (see module docstring); empty output is still
        # possible even when not silent by this check's measure.
        return {"error_code": "no_speech_content", "error_text": "empty segment list"}
    return {"segments": segments}


def _publish(result_file: Path, result: dict) -> None:
    """Write `result` to `result_file` via temp-file + os.rename() -- atomic
    on the same filesystem, so a poll tick never observes a partial write."""
    tmp_path = result_file.with_suffix(result_file.suffix + ".tmp")
    tmp_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    os.rename(tmp_path, result_file)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav_path", type=Path)
    parser.add_argument("--result-file", type=Path, required=True)
    parser.add_argument(
        "--model", type=Path, default=None, dest="model_path",
        help="whisper.cpp model file (default: WHISPER_MODEL_PATH, else data/models/ggml-base.en.bin)",
    )
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument(
        "--silence-threshold-db", type=float, default=DEFAULT_SILENCE_THRESHOLD_DB,
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        result = _run(
            args.wav_path,
            model_path=args.model_path or default_model_path(),
            threads=args.threads,
            silence_threshold_db=args.silence_threshold_db,
        )
        exit_code = 0
    except Exception as exc:  # noqa: BLE001 -- deliberately broad, see module docstring
        result = {"error_code": "unknown", "error_text": str(exc)[:500]}
        exit_code = 1

    try:
        _publish(args.result_file, result)
    except OSError as exc:
        # Publication itself
        # failing (a missing result-file directory, permissions, a full
        # disk) previously exited via an unhandled traceback with no
        # result file and no diagnostic. The caller's own pending-staleness
        # recovery already tolerates "no result file ever appears" for
        # this download's transcript row, but a clean stderr message and
        # a distinct exit code beats a raw traceback with the same
        # end-effect either way.
        print(f"failed to publish result to {args.result_file}: {exc}", file=sys.stderr)
        return 2

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
