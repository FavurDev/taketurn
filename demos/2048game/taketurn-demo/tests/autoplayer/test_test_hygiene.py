"""Hygiene regression tests for Phase 6 Sprint 3 Task 1 (TD-P6S2-1).

Verifies that:
- Running the audit headless and CLI audit tests leaves ``autoplayer/results/``
  unchanged (AC-1).
- The engine timing budget assertion still fails on an over-budget measurement
  such as 251.0 ms (AC-2).
- Running the timing test without ``AUTOPLAYER_REGENERATE_TIMING=1`` leaves the
  tracked ``docs/evidence/phase-6-sprint-2/engine-timing.json`` blob unchanged
  (AC-3).
- Opt-in timing regeneration writes only to its configured target path.

Calls target test functions in-process to avoid nested pytest subprocesses
(TD-604) and computes git blob hashes in pure Python (byte-identical to
``git hash-object``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from autoplayer import __main__ as autoplayer_main
from tests.autoplayer import (
    test_audit_headless as audit_tests,
)
from tests.autoplayer import (
    test_cli_headless as cli_tests,
)
from tests.autoplayer import (
    test_engine_timing as timing_tests,
)

DEMO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = DEMO_ROOT / "autoplayer" / "results"
TIMING_RECORD = DEMO_ROOT / "docs" / "evidence" / "phase-6-sprint-2" / "engine-timing.json"


def _dir_snapshot(directory: Path) -> tuple[bool, dict[str, tuple[int, int]]]:
    """Capture existence and ``(size, mtime_ns)`` for every direct entry in ``directory``.

    Args:
        directory: Directory path to inspect.

    Returns:
        Tuple ``(exists, entries)`` where ``entries`` maps each entry name to
        ``(st_size, st_mtime_ns)``. Returns ``(False, {})`` when ``directory``
        does not exist.
    """
    if not directory.exists():
        return (False, {})
    return (
        True,
        {
            entry.name: (entry.stat().st_size, entry.stat().st_mtime_ns)
            for entry in sorted(directory.iterdir())
        },
    )


def _git_blob_hash(path: Path) -> str | None:
    """Compute the Git SHA-1 blob hash of ``path`` without spawning ``git``.

    Produces the exact same hex digest as ``git hash-object <path>``.

    Args:
        path: File path to hash.

    Returns:
        40-character lowercase SHA-1 hex digest, or ``None`` if ``path`` does
        not exist.
    """
    if not path.exists():
        return None
    data = path.read_bytes()
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def test_audit_headless_tests_leave_results_dir_unchanged(tmp_path: Path) -> None:
    """AC-1: Audit headless tests must not create or modify files in autoplayer/results/."""
    # Arrange
    assert autoplayer_main._RESULTS_DIR == RESULTS_DIR
    before = _dir_snapshot(RESULTS_DIR)
    case_dir = tmp_path / "audit-case"
    case_dir.mkdir()

    # Act
    audit_tests.test_audit_reports_one_violation_and_exits_1_for_load_board_after_reset(case_dir)
    audit_tests.test_audit_clean_game_has_zero_violations_and_exits_0(case_dir)

    # Assert
    after = _dir_snapshot(RESULTS_DIR)
    assert after == before
    assert (case_dir / "audit.json").exists()


def test_cli_headless_audit_test_leaves_results_dir_unchanged(tmp_path: Path) -> None:
    """AC-1: CLI headless audit test must not create or modify files in autoplayer/results/."""
    # Arrange
    before = _dir_snapshot(RESULTS_DIR)
    case_dir = tmp_path / "cli-audit-case"
    case_dir.mkdir()

    # Act
    cli_tests.test_cli_audit_exits_1_on_violations_and_0_on_clean(case_dir)

    # Assert
    assert _dir_snapshot(RESULTS_DIR) == before
    assert (case_dir / "audit-dirty.json").exists()
    assert (case_dir / "audit-clean.json").exists()


def test_timing_assertion_fires_on_over_budget_measurement() -> None:
    """AC-2: Budget assertion raises AssertionError at 251 ms and passes at 250 ms."""
    # Arrange / Act / Assert
    with pytest.raises(AssertionError) as exc_info:
        timing_tests.assert_within_budget(251.0)
    assert "251.000" in str(exc_info.value)
    assert "250.0" in str(exc_info.value)

    timing_tests.assert_within_budget(250.0)


def test_timing_test_leaves_tracked_record_blob_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-3: Running the timing test without the opt-in flag leaves engine-timing.json unchanged."""
    # Arrange
    monkeypatch.delenv(timing_tests.REGENERATE_ENV, raising=False)
    before_hash = _git_blob_hash(TIMING_RECORD)
    assert before_hash is not None
    before_stat = (TIMING_RECORD.stat().st_size, TIMING_RECORD.stat().st_mtime_ns)

    # Act
    timing_tests.test_timing_200_positions_within_budget()

    # Assert
    assert _git_blob_hash(TIMING_RECORD) == before_hash
    assert (TIMING_RECORD.stat().st_size, TIMING_RECORD.stat().st_mtime_ns) == before_stat


def test_timing_regeneration_is_opt_in_and_writes_only_to_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Opt-in timing regeneration writes a valid record only to its configured target."""
    # Arrange
    target = tmp_path / "engine-timing.json"
    monkeypatch.setenv(timing_tests.REGENERATE_ENV, "1")
    monkeypatch.setattr(timing_tests, "RECORD_PATH", target)
    before_hash = _git_blob_hash(TIMING_RECORD)

    # Act
    timing_tests.test_timing_200_positions_within_budget()

    # Assert
    assert target.exists()
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["schema"] == "taketurn-demo/engine-timing/1"
    assert payload["positions"] == timing_tests.POSITION_COUNT
    assert payload["max_ms"] <= timing_tests.BUDGET_MS
    assert _git_blob_hash(TIMING_RECORD) == before_hash
