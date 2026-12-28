"""The settings and options that let a stranger run the ingestion tools on their own machine.

Nothing here needs Postgres, the network or a real whisper.cpp: the tools are stand-in
executables in a temporary directory, and the SQL is compiled, never run.
"""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.db.models import TranscriptStatus, Video
from discovery import whisper_asr
from workers import fetch_transcripts, transcribe_whisper_cpp


def _fake_executable(directory: Path, name: str) -> Path:
    path = directory / name
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """PATH points at an empty directory, so only the tools a test adds can be found."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.delenv("WHISPER_CLI_PATH", raising=False)
    monkeypatch.delenv("WHISPER_MODEL_PATH", raising=False)
    return bin_dir


class TestWhisperCli:
    def test_found_on_path(self, clean_env):
        cli = _fake_executable(clean_env, "whisper-cli")
        assert whisper_asr.whisper_cli_command() == str(cli)

    def test_the_setting_wins_over_path(self, clean_env, tmp_path, monkeypatch):
        _fake_executable(clean_env, "whisper-cli")
        other = _fake_executable(tmp_path, "my-whisper")
        monkeypatch.setenv("WHISPER_CLI_PATH", str(other))
        assert whisper_asr.whisper_cli_command() == str(other)

    def test_a_bare_name_in_the_setting_is_looked_up_on_path(self, clean_env, monkeypatch):
        cli = _fake_executable(clean_env, "whisper-cpp-main")
        monkeypatch.setenv("WHISPER_CLI_PATH", "whisper-cpp-main")
        assert whisper_asr.whisper_cli_command() == str(cli)

    def test_nothing_found_returns_the_bare_name(self, clean_env):
        # The caller's subprocess.run then fails naming the tool; no hard-coded location.
        assert whisper_asr.whisper_cli_command() == "whisper-cli"

    def test_a_wrong_setting_is_returned_as_is_so_the_error_names_it(self, clean_env, monkeypatch):
        monkeypatch.setenv("WHISPER_CLI_PATH", "/no/such/whisper-cli")
        assert whisper_asr.whisper_cli_command() == "/no/such/whisper-cli"

    def test_no_homebrew_path_is_baked_in(self):
        assert "/opt/homebrew" not in Path(whisper_asr.__file__).read_text()


class TestWhisperModel:
    def test_default_is_the_documented_small_model(self, clean_env):
        assert whisper_asr.default_model_path() == whisper_asr.DEFAULT_MODEL_PATH
        assert whisper_asr.DEFAULT_MODEL_PATH.parts[-3:] == ("data", "models", "ggml-base.en.bin")

    def test_the_setting_wins_and_expands_home(self, clean_env, monkeypatch):
        monkeypatch.setenv("WHISPER_MODEL_PATH", "~/models/ggml-small.en.bin")
        assert whisper_asr.default_model_path() == Path.home() / "models" / "ggml-small.en.bin"


class TestRequireAsrTools:
    def _install(self, directory: Path, *names: str) -> None:
        for name in names:
            _fake_executable(directory, name)

    def test_passes_when_everything_is_in_place(self, clean_env, tmp_path, monkeypatch):
        self._install(clean_env, "yt-dlp", "ffmpeg", "whisper-cli")
        model = tmp_path / "model.bin"
        model.write_bytes(b"x")
        monkeypatch.setenv("WHISPER_MODEL_PATH", str(model))
        whisper_asr.require_asr_tools()

    def test_missing_cli_says_how_to_fix_it(self, clean_env, tmp_path, monkeypatch):
        self._install(clean_env, "yt-dlp", "ffmpeg")
        with pytest.raises(RuntimeError) as err:
            whisper_asr.require_asr_tools()
        assert "WHISPER_CLI_PATH" in str(err.value)

    def test_missing_model_says_where_to_download_it(self, clean_env, tmp_path, monkeypatch):
        self._install(clean_env, "yt-dlp", "ffmpeg", "whisper-cli")
        monkeypatch.setenv("WHISPER_MODEL_PATH", str(tmp_path / "absent.bin"))
        with pytest.raises(RuntimeError) as err:
            whisper_asr.require_asr_tools()
        message = str(err.value)
        assert "absent.bin" in message
        assert whisper_asr.MODEL_DOWNLOAD_URL in message
        assert "WHISPER_MODEL_PATH" in message

    def test_missing_ffmpeg_is_named(self, clean_env):
        self._install(clean_env, "yt-dlp")
        with pytest.raises(RuntimeError, match="ffmpeg"):
            whisper_asr.require_asr_tools()


class TestWorkerStateScope:
    """transcribe_whisper_cpp follows TARGET_STATE like the other workers, not a fixed state."""

    def _sql(self, **kwargs) -> str:
        stmt = select(func.count(Video.id)).where(
            Video.transcript_status == TranscriptStatus.no_captions
        )
        stmt = transcribe_whisper_cpp._apply_scope(
            stmt, jurisdiction=None, channel_urls=None, **kwargs
        )
        return str(stmt.compile(compile_kwargs={"literal_binds": True}))

    def test_default_scope_is_the_default_target_state(self):
        assert "jurisdictions.state = 'MA'" in self._sql(target_state_only=True)

    def test_scope_follows_target_state(self, monkeypatch):
        monkeypatch.setenv("TARGET_STATE", "ri")
        sql = self._sql(target_state_only=True)
        assert "jurisdictions.state = 'RI'" in sql
        assert "'MA'" not in sql

    def test_empty_target_state_means_every_state(self, monkeypatch):
        monkeypatch.setenv("TARGET_STATE", "")
        assert "jurisdictions.state" not in self._sql(target_state_only=True)

    def test_all_states_flag_skips_the_state_filter(self):
        assert "jurisdictions" not in self._sql(target_state_only=False)


class TestFetchTranscriptsLimit:
    def _main_with(self, monkeypatch, argv: list[str]) -> dict:
        seen: dict = {}

        async def fake_run(limit=None, **_kwargs):
            seen["limit"] = limit

        monkeypatch.setattr(fetch_transcripts, "run", fake_run)
        monkeypatch.setattr(sys, "argv", ["fetch_transcripts", *argv])
        fetch_transcripts.main()
        return seen

    def test_limit_is_passed_to_run(self, monkeypatch):
        assert self._main_with(monkeypatch, ["--limit", "10"]) == {"limit": 10}

    def test_no_limit_means_every_pending_video(self, monkeypatch):
        assert self._main_with(monkeypatch, []) == {"limit": None}
