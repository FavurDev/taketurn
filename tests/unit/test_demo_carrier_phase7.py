"""Demo-carrier regression tests for workflow_7_replay (Phase 7 Sprint 4 Task 4).

Headless red-phase suite proving the replay example runs boundedly,
reports outcomes and comparison verdicts, closes sessions on refusal,
uses no private-attribute access, and leaks no threads.

NOTE: output is recorded by intercepting builtins.print rather than
capsys — capsys replaces sys.stdout with a fileno-less object.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from examples.workflow_7_replay import main

ROOT = Path(__file__).resolve().parents[2]

_BOUND_SEC = 120.0


def _run_and_record(monkeypatch: pytest.MonkeyPatch) -> tuple[int, list[str], float]:
    """Run the example with print intercepted; return (exit, lines, elapsed).

    Args:
        monkeypatch: Pytest fixture used to intercept builtins.print.

    Returns:
        Tuple of (exit code, captured print lines, elapsed seconds).
    """
    lines: list[str] = []

    def _record(*args: object, **kwargs: object) -> None:
        lines.append(" ".join(str(a) for a in args))

    monkeypatch.setattr("builtins.print", _record)
    started = time.monotonic()
    exit_code = main()
    elapsed = time.monotonic() - started
    return exit_code, lines, elapsed


def test_workflow7_main_runs_bounded_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    _ = tmp_path
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC, f"example ran unbounded: {elapsed:.1f}s"
    assert "[WORKFLOW 7] TakeTurn facade initialized" in out
    assert "[WORKFLOW 7] SequenceResult 1: status=completed" in out
    assert "[WORKFLOW 7] SequenceResult 2 (replay): status=completed" in out
    assert "[WORKFLOW 7] Comparison verdict: equivalent=True" in out
    assert "[WORKFLOW 7] Session 1 closed: already_closed=False" in out
    assert "[WORKFLOW 7] Session 2 closed: already_closed=False" in out
    assert "[WORKFLOW 7] Cleanup completed: runtime_stopped=True" in out


def test_workflow7_reports_outcomes_and_comparison_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    _ = tmp_path
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    _ = exit_code
    _ = elapsed
    assert "[WORKFLOW 7] Sequence result.status=completed" in out
    assert "[WORKFLOW 7] Sequence failing_operation_id=None" in out
    step_lines = [line for line in lines if "Step op_" in line and "status=ok" in line]
    assert len(step_lines) >= 4, f"expected >=4 step lines, got {len(step_lines)}:\n{out}"
    assert "[WORKFLOW 7] Comparison differences count=0" in out


def test_workflow7_closes_session_on_replay_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    _ = tmp_path
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    _ = exit_code
    _ = elapsed
    assert "[WORKFLOW 7] Replay refused honestly: code=" in out
    assert "[WORKFLOW 7] Session 3 closed in finally:" in out
    assert "Unexpected pass on refusal path" not in out


def test_workflow7_uses_no_private_attribute_access() -> None:
    # Arrange
    from tests.unit.test_examples_private_access import _collect_violations

    example = ROOT / "examples" / "workflow_7_replay.py"
    # Act
    violations = _collect_violations(example)
    # Assert
    assert violations == [], "Private attribute access in workflow_7:\n" + "\n".join(violations)


def test_workflow7_responsiveness_and_lifecycle_discipline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    _ = tmp_path
    before_threads = {t.ident for t in threading.enumerate()}
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    _ = lines
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC, f"example ran unbounded: {elapsed:.1f}s"
    leaked = [
        t
        for t in threading.enumerate()
        if t.ident not in before_threads and not t.daemon and t.is_alive()
    ]
    assert leaked == [], f"leaked non-daemon threads: {[t.name for t in leaked]}"


def test_new_phase7_test_files_have_zero_nested_pytest_violations() -> None:
    # Arrange
    from tests.gate.nested_pytest_guard import scan_source_for_nested_pytest

    target_paths = [
        ROOT / "tests" / "unit" / "test_demo_carrier_phase7.py",
        ROOT / "tests" / "integration" / "test_replay_it741_cross_process.py",
        ROOT / "tests" / "integration" / "test_replay_it742_drift.py",
        ROOT / "examples" / "workflow_7_replay.py",
    ]
    # Act
    all_violations: list[str] = []
    for target_path in target_paths:
        source_text = target_path.read_text(encoding="utf-8")
        for violation in scan_source_for_nested_pytest(source_text):
            all_violations.append(str(target_path) + ": " + violation)
    # Assert
    assert all_violations == [], "Nested pytest violations:\n" + "\n".join(all_violations)


def test_workflow_7_replay_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    _ = tmp_path
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC
    assert "[WORKFLOW 7] SequenceResult 1: status=completed" in out
    assert "[WORKFLOW 7] Comparison verdict: equivalent=True" in out
