"""Tests for backend/scripts/transcribe_wav.py, the thin CLI entrypoint
an external caller launches as a detached subprocess.

No real whisper-cli/ffmpeg calls, no network: `subprocess.run` and
`transcribe_whisper_cpp` are patched throughout. Real-fixture behavior
(whisper-cli hallucinating on silence, the loudness threshold actually
separating the Phase 0 fixture recordings) was verified manually in Phase 0
against the installed whisper-cli 1.8.6 -- this suite covers the CLI
entrypoint's own dispatch/classification/publication logic, not whisper.cpp
itself.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import transcribe_wav as tw  # noqa: E402


def _completed(*, returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["fake"], returncode=returncode, stdout=stdout, stderr=stderr)


class TestLoudnessPrecheck:
    def test_below_threshold_raises_classified_failure(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        with patch.object(tw.subprocess, "run", return_value=_completed(
            stderr="[Parsed_volumedetect_0] mean_volume: -36.0 dB\nmax_volume: -8.2 dB",
        )):
            with pytest.raises(tw._ClassifiedFailure) as exc_info:
                tw._loudness_precheck(wav, threshold_db=-33.0)
        assert exc_info.value.error_code == "no_speech_content"

    def test_above_threshold_returns_none(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        with patch.object(tw.subprocess, "run", return_value=_completed(
            stderr="[Parsed_volumedetect_0] mean_volume: -29.5 dB\nmax_volume: -4.5 dB",
        )):
            assert tw._loudness_precheck(wav, threshold_db=-33.0) is None

    def test_exactly_at_threshold_is_classified_silent(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        with patch.object(tw.subprocess, "run", return_value=_completed(
            stderr="mean_volume: -33.0 dB",
        )):
            with pytest.raises(tw._ClassifiedFailure):
                tw._loudness_precheck(wav, threshold_db=-33.0)

    def test_unparsable_output_raises_plain_runtime_error(self, tmp_path: Path) -> None:
        # A parsing failure must never be silently treated as "not silent" --
        # it's a genuine unexpected error (-> "unknown"), not a verdict.
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        with patch.object(tw.subprocess, "run", return_value=_completed(stderr="garbage, no mean_volume here")):
            with pytest.raises(RuntimeError):
                tw._loudness_precheck(wav, threshold_db=-33.0)

    def test_nonzero_exit_with_parseable_output_still_raises(self, tmp_path: Path) -> None:
        # A nonzero
        # ffmpeg exit that still happens to emit a parseable mean_volume
        # line (e.g. a truncated/corrupted WAV decoding partially before
        # erroring) must not be accepted as a valid loudness verdict --
        # any ffmpeg failure is an unexpected error, per this function's
        # own docstring.
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        with patch.object(tw.subprocess, "run", return_value=_completed(
            returncode=1, stderr="mean_volume: -36.0 dB\ndecode error near end of stream",
        )):
            with pytest.raises(RuntimeError, match="exited 1"):
                tw._loudness_precheck(wav, threshold_db=-33.0)


class TestDetectLanguage:
    def test_parses_detected_language(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        with patch.object(tw.subprocess, "run", return_value=_completed(
            stderr="whisper_full_with_state: auto-detected language: en (p = 0.999792)",
        )):
            assert tw._detect_language(wav, Path("/model.bin"), threads=4) == "en"

    def test_parses_non_english_language(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        with patch.object(tw.subprocess, "run", return_value=_completed(
            stderr="whisper_full_with_state: auto-detected language: es (p = 0.87)",
        )):
            assert tw._detect_language(wav, Path("/model.bin"), threads=4) == "es"

    def test_nonzero_exit_raises(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        with patch.object(tw.subprocess, "run", return_value=_completed(returncode=1, stderr="boom")):
            with pytest.raises(RuntimeError, match="boom"):
                tw._detect_language(wav, Path("/model.bin"), threads=4)

    def test_unparsable_output_raises(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        with patch.object(tw.subprocess, "run", return_value=_completed(stderr="nothing useful")):
            with pytest.raises(RuntimeError):
                tw._detect_language(wav, Path("/model.bin"), threads=4)

    def test_never_passes_dash_l_en(self, tmp_path: Path) -> None:
        # The exact regression this preflight exists to prevent (iterate-plan
        # pass 4, architect HIGH finding): the detection call must be -l
        # auto, never -l en, or it always reports "en" regardless of content.
        wav = tmp_path / "a.wav"
        with patch.object(tw.subprocess, "run", return_value=_completed(
            stderr="auto-detected language: en",
        )) as fake_run:
            tw._detect_language(wav, Path("/model.bin"), threads=4)
        argv = fake_run.call_args.args[0]
        assert "-l" in argv
        assert argv[argv.index("-l") + 1] == "auto"
        assert "-dl" in argv


class TestRun:
    def _patch_not_silent(self, mean_volume_db: float = -29.5):
        return patch.object(tw.subprocess, "run", return_value=_completed(
            stderr=f"mean_volume: {mean_volume_db} dB",
        ))

    def test_silent_audio_short_circuits_before_language_detection(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        with patch.object(tw.subprocess, "run", return_value=_completed(
            stderr="mean_volume: -36.0 dB",
        )) as fake_run, patch.object(tw, "transcribe_whisper_cpp") as fake_transcribe:
            result = tw._run(wav, model_path=Path("/model.bin"), threads=4, silence_threshold_db=-33.0)
        assert result == {
            "error_code": "no_speech_content",
            "error_text": "audio mean loudness -36.0 dB at or below threshold -33.0 dB",
        }
        fake_run.assert_called_once()  # only the loudness check ran
        fake_transcribe.assert_not_called()

    def test_non_english_short_circuits_before_transcription(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        responses = iter([
            _completed(stderr="mean_volume: -29.5 dB"),
            _completed(stderr="auto-detected language: fr"),
        ])
        with patch.object(tw.subprocess, "run", side_effect=lambda *a, **k: next(responses)), \
                patch.object(tw, "transcribe_whisper_cpp") as fake_transcribe:
            result = tw._run(wav, model_path=Path("/model.bin"), threads=4, silence_threshold_db=-33.0)
        assert result == {"error_code": "non_english", "error_text": "detected language: fr"}
        fake_transcribe.assert_not_called()

    def test_empty_segments_classified_no_speech_content(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        responses = iter([
            _completed(stderr="mean_volume: -29.5 dB"),
            _completed(stderr="auto-detected language: en"),
        ])
        with patch.object(tw.subprocess, "run", side_effect=lambda *a, **k: next(responses)), \
                patch.object(tw, "transcribe_whisper_cpp", return_value=[]):
            result = tw._run(wav, model_path=Path("/model.bin"), threads=4, silence_threshold_db=-33.0)
        assert result == {"error_code": "no_speech_content", "error_text": "empty segment list"}

    def test_normal_audio_returns_segments(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        segments = [{"start_sec": 0.0, "end_sec": 1.2, "text": "hello"}]
        responses = iter([
            _completed(stderr="mean_volume: -29.5 dB"),
            _completed(stderr="auto-detected language: en"),
        ])
        with patch.object(tw.subprocess, "run", side_effect=lambda *a, **k: next(responses)), \
                patch.object(tw, "transcribe_whisper_cpp", return_value=segments):
            result = tw._run(wav, model_path=Path("/model.bin"), threads=4, silence_threshold_db=-33.0)
        assert result == {"segments": segments}


class TestPublish:
    def test_writes_final_file_and_leaves_no_tmp_file(self, tmp_path: Path) -> None:
        result_file = tmp_path / "job1.result.json"
        tw._publish(result_file, {"segments": []})
        assert result_file.exists()
        assert json.loads(result_file.read_text()) == {"segments": []}
        assert not result_file.with_suffix(result_file.suffix + ".tmp").exists()

    def test_overwrites_existing_result_file(self, tmp_path: Path) -> None:
        result_file = tmp_path / "job1.result.json"
        tw._publish(result_file, {"segments": ["first"]})
        tw._publish(result_file, {"segments": ["second"]})
        assert json.loads(result_file.read_text()) == {"segments": ["second"]}


class TestMain:
    def test_main_writes_result_and_exits_zero_on_classified_failure(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        result_file = tmp_path / "out.json"
        with patch.object(tw.subprocess, "run", return_value=_completed(stderr="mean_volume: -36.0 dB")):
            exit_code = tw.main([
                str(wav), "--result-file", str(result_file), "--model", "/model.bin",
            ])
        assert exit_code == 0
        assert json.loads(result_file.read_text())["error_code"] == "no_speech_content"

    def test_main_writes_unknown_and_exits_nonzero_on_unexpected_error(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        result_file = tmp_path / "out.json"
        with patch.object(tw.subprocess, "run", side_effect=OSError("whisper-cli not found")):
            exit_code = tw.main([
                str(wav), "--result-file", str(result_file), "--model", "/model.bin",
            ])
        assert exit_code == 1
        payload = json.loads(result_file.read_text())
        assert payload["error_code"] == "unknown"
        assert "whisper-cli not found" in payload["error_text"]

    def test_main_success_path_exits_zero(self, tmp_path: Path) -> None:
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        result_file = tmp_path / "out.json"
        responses = iter([
            _completed(stderr="mean_volume: -29.5 dB"),
            _completed(stderr="auto-detected language: en"),
        ])
        with patch.object(tw.subprocess, "run", side_effect=lambda *a, **k: next(responses)), \
                patch.object(tw, "transcribe_whisper_cpp", return_value=[{"start_sec": 0.0, "end_sec": 1.0, "text": "hi"}]):
            exit_code = tw.main([
                str(wav), "--result-file", str(result_file), "--model", "/model.bin",
            ])
        assert exit_code == 0
        assert json.loads(result_file.read_text())["segments"][0]["text"] == "hi"

    def test_main_publish_failure_exits_distinctly_without_traceback(self, tmp_path: Path, capsys) -> None:
        # _publish failing (a
        # missing result-file directory, permissions, a full disk) must
        # not exit via an unhandled traceback -- a clean stderr message
        # and a distinct exit code instead.
        wav = tmp_path / "a.wav"
        wav.write_bytes(b"")
        result_file = tmp_path / "does" / "not" / "exist" / "out.json"  # parent dir never created
        with patch.object(tw.subprocess, "run", return_value=_completed(stderr="mean_volume: -36.0 dB")):
            exit_code = tw.main([
                str(wav), "--result-file", str(result_file), "--model", "/model.bin",
            ])
        assert exit_code == 2
        assert not result_file.exists()
        assert "failed to publish result" in capsys.readouterr().err
