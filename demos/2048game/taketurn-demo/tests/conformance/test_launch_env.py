"""Headless unit tests for tests.conformance._launch env allowlist and atomic evidence (GR-166eeb33.1.5)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from harness.launch import BASE_ENV_ALLOWLIST
from tests.conformance import _launch as conformance_launch


def test_child_env_contains_only_allowlisted_names(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setenv("TAKETURN_SCAN_SECRET", "leak-me")
    overrides = {"FAVUR2048_MCP": "1"}
    build_env = getattr(conformance_launch, "_build_child_env")
    # Act
    env = build_env(overrides)
    # Assert
    assert "TAKETURN_SCAN_SECRET" not in env
    assert env["FAVUR2048_MCP"] == "1"
    assert env["PYTHONUNBUFFERED"] == "1"
    allowed = set(BASE_ENV_ALLOWLIST) | {"PYTHONUNBUFFERED", "PYTHONIOENCODING"} | set(overrides)
    assert set(env.keys()).issubset(allowed)


def test_write_evidence_is_atomic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    replace_calls: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def _recording_replace(src: Any, dst: Any) -> None:
        replace_calls.append((Path(src), Path(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _recording_replace)
    # Act
    conformance_launch._write_evidence(run_dir, ["out"], ["err"])
    # Assert
    assert len(replace_calls) == 2
    assert (run_dir / "stdout.txt").read_text(encoding="utf-8") == "out\n"
    assert (run_dir / "stderr.txt").read_text(encoding="utf-8") == "err\n"
    assert not list(run_dir.glob("*.tmp"))


def test_write_evidence_leaves_no_partial_file_on_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    run_dir = tmp_path / "run"
    run_dir.mkdir()

    def _fail_write(self: Path, *_args: Any, **_kwargs: Any) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", _fail_write)
    # Act
    conformance_launch._write_evidence(run_dir, ["out"], ["err"])
    # Assert
    assert not (run_dir / "stdout.txt").exists()
    assert not (run_dir / "stderr.txt").exists()
