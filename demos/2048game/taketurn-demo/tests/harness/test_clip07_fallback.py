"""Headless unit tests for Clip 07 TT-144 frames-only fallback (Phase 4 Sprint 3 Task 1, AC-3)."""

from __future__ import annotations

from pathlib import Path

import pytest

import scripts.clip_07_package_tour as clip07


class FakeTT144Error(Exception):
    """Test double exception carrying the TT-144 error code."""

    def __init__(self, message: str) -> None:
        self.code = "TT-144"
        super().__init__(message)


class FakeMessageOnlyTT144Error(Exception):
    """Test double exception with code=None and TT-144 in the message text."""

    def __init__(self, message: str) -> None:
        self.code = None
        super().__init__(message)


class FakeRuns:
    """Fake TakeTurn runs facade returning no listed runs and raising on load."""

    def __init__(self, load_error: Exception) -> None:
        self._load_error = load_error

    def list(self) -> list[object]:
        return []

    def load(self, run_id: str) -> object:
        raise self._load_error


class FakeTurn:
    """Fake TakeTurn facade exposing only the runs namespace."""

    def __init__(self, load_error: Exception) -> None:
        self.runs = FakeRuns(load_error)


class FakeCtx:
    """Duck-typed ScriptContext double for driving clip07._tour_package."""

    def __init__(self, load_error: Exception) -> None:
        self.turn = FakeTurn(load_error)
        self.run_id = "run_0123456789abcdef"
        self.package_path: Path | None = None
        self.failures: list[str] = []

    def fail(self, msg: str) -> None:
        self.failures.append(msg)


def _make_package(tmp_path: Path) -> Path:
    """Create a minimal frames-only package directory under tmp_path."""
    package_dir = tmp_path / "run_0123456789abcdef"
    frames_dir = package_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    (frames_dir / "frame_0001.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    return package_dir


def test_tour_package_tt144_lists_directory_and_cites_f033(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """TC-17 (AC-3): TT-144 fallback lists directory, cites F-033, and does not call ctx.fail."""
    # Arrange
    package_dir = _make_package(tmp_path)
    ctx = FakeCtx(FakeTT144Error("manifest_missing: frames-only package"))
    # Act
    clip07._tour_package(ctx, package_dir)  # type: ignore[arg-type]
    stdout = capsys.readouterr().out
    # Assert
    assert ctx.failures == []
    assert "PACKAGE_TOUR_FALLBACK=directory-listing" in stdout
    assert "KNOWN_FINDING=F-033" in stdout
    assert "TT144_FALLBACK=manifest_missing" in stdout
    assert "TT144_MESSAGE=manifest_missing" in stdout
    assert "PACKAGE_ENTRY_COUNT=" in stdout
    assert "PACKAGE_ENTRY=frames/" in stdout
    assert "PACKAGE_ENTRY=frames/frame_0001.png" in stdout
    assert "RUNS_LISTED=0" in stdout


def test_tour_package_tt144_detected_by_message_text_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """TC-18 (AC-3): TT-144 is also detected when code=None and only the message contains TT-144."""
    # Arrange
    package_dir = _make_package(tmp_path)
    ctx = FakeCtx(FakeMessageOnlyTT144Error("TT-144 manifest_missing"))
    # Act
    clip07._tour_package(ctx, package_dir)  # type: ignore[arg-type]
    stdout = capsys.readouterr().out
    # Assert
    assert ctx.failures == []
    assert "KNOWN_FINDING=F-033" in stdout
    assert "TT144_FALLBACK=manifest_missing" in stdout


def test_tour_package_reraises_non_tt144_error(tmp_path: Path) -> None:
    """TC-19: non-TT-144 exceptions from runs.load propagate unchanged."""
    # Arrange
    package_dir = _make_package(tmp_path)
    ctx = FakeCtx(RuntimeError("boom"))
    # Act / Assert
    with pytest.raises(RuntimeError, match="boom"):
        clip07._tour_package(ctx, package_dir)  # type: ignore[arg-type]


def test_tour_package_tt144_without_evidence_calls_fail(tmp_path: Path) -> None:
    """TC-20: TT-144 fallback with an empty package directory calls ctx.fail."""
    # Arrange
    ctx = FakeCtx(FakeTT144Error("manifest_missing: empty package"))
    # Act
    clip07._tour_package(ctx, tmp_path)  # type: ignore[arg-type]
    # Assert
    assert len(ctx.failures) == 1
    assert "no frames or video" in ctx.failures[0]
