"""Demo-carrier regression tests for workflow_6_sequence (Phase 6 Sprint 1 Task 8).

Headless suite proving the Phase 6 example runs in-process within a bounded
timeout, uses no private-attribute access, and closes its session cleanly.

Reconciled to the gauntlet 76a9ac9f facade-only rewrite of workflow_6
(public imports only, local headless target, SequenceResult outcome
reporting): expectations below match the rewritten example output
(6 Interaction-1 steps + 2 Interaction-2 steps + dispatch/summary lines).

NOTE: we record output by intercepting builtins.print rather than capsys —
capsys replaces sys.stdout with a fileno-less object, which the MCP stdio
transport requires (pytest's default fd-level capture keeps a real fd).
"""

from __future__ import annotations

import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

from examples.workflow_6_sequence import main  # noqa: E402

_BOUND_SEC = 120.0

_EXPECTED_STEPS = [
    "op_0001 index=0 window.click",
    "op_0002 index=1 window.type_text",
    "op_0003 index=2 window.key_down",
    "op_0004 index=3 timing.wait",
    "op_0005 index=4 window.key_up",
    "op_0006 index=5 timing.wait",
]


def _run_and_record(monkeypatch) -> tuple[int, list[str], float]:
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


def test_workflow6_main_runs_bounded_and_cleans_up(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    monkeypatch.chdir(
        ROOT
    )  # example resolves tests/fixtures/mcp_fixture_server.py relative to repo
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC, f"example ran unbounded: {elapsed:.1f}s"
    assert "[WORKFLOW 6] SequenceResult 1: status=completed" in out
    assert "[WORKFLOW 6] SequenceResult 2: status=completed" in out
    ok_lines = [line for line in lines if "status=ok" in line]
    # 6 Interaction-1 steps + 2 Interaction-2 steps + 1 dispatch result line.
    assert len(ok_lines) == 9, f"expected 9 ok lines, got {len(ok_lines)}:\n{out}"
    assert "[WORKFLOW 6] Session closed: already_closed=False" in out
    assert "[WORKFLOW 6] Cleanup completed" in out


def test_workflow6_lists_each_operation_id_in_order(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC
    for fragment in _EXPECTED_STEPS:
        assert fragment in out, f"missing step line {fragment!r} in output:\n{out}"


def test_workflow6_executes_serialized_interactions_in_fifo_order(
    tmp_path: Path, monkeypatch
) -> None:
    # Arrange
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    idx_int1_capture = out.index("[WORKFLOW 6] Interaction 1 captured:")
    idx_int1_complete = out.index("[WORKFLOW 6] SequenceResult 1: status=completed")
    idx_int2_start = out.index("[WORKFLOW 6] Starting Interaction 2 (serialized)...")
    idx_int2_complete = out.index("[WORKFLOW 6] SequenceResult 2: status=completed")
    assert idx_int1_capture < idx_int1_complete < idx_int2_start < idx_int2_complete
    tail = out[idx_int2_start:]
    assert "window.click status=ok" in tail
    assert "window.type_text status=ok" in tail


def test_workflow6_reports_honest_limits_failure(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert "[WORKFLOW 6] Small-limits interaction failed honestly: code=" in out
    assert "code=TT-123" in out or "code=TT-120" in out
    assert "Unexpected pass for small limits" not in out


def test_workflow6_uses_no_private_attribute_access() -> None:
    # Arrange
    from tests.unit.test_examples_private_access import _collect_violations

    example = ROOT / "examples" / "workflow_6_sequence.py"
    # Act
    violations = _collect_violations(example)
    # Assert
    assert violations == [], "Private attribute access in workflow_6:\n" + "\n".join(violations)


def test_workflow6_reports_sequence_outcomes_and_dispatch(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC, f"example ran unbounded: {elapsed:.1f}s"
    assert "[WORKFLOW 6] Sequence result.status=completed" in out
    assert "[WORKFLOW 6] Sequence failing_operation_id=None" in out
    result_lines = [line for line in lines if "Sequence result.status=" in line]
    assert len(result_lines) == 2, f"expected 2 result reports, got {len(result_lines)}:\n{out}"
    assert "[WORKFLOW 6] Dispatch result status=ok" in out
    assert "[WORKFLOW 6] Session summary status=ACTIVE" in out


def test_workflow6_regression_honest_outcomes_and_guaranteed_teardown(
    tmp_path: Path, monkeypatch
) -> None:
    # Arrange
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC, f"example ran unbounded: {elapsed:.1f}s"
    assert "status=recorded" not in out
    assert "[WORKFLOW 6] Small-limits interaction failed honestly: code=" in out
    assert "[WORKFLOW 6] Unexpected status" not in out
    assert "Unexpected pass for small limits" not in out
    assert "[WORKFLOW 6] Session closed: already_closed=False" in out
    assert "[WORKFLOW 6] Cleanup completed" in out


def test_workflow_6_sequence_execution(tmp_path, monkeypatch) -> None:
    # Arrange
    import time as _time

    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC
    assert "[WORKFLOW 6] Sequence result.status=completed" in out
    assert "[WORKFLOW 6] Sequence failing_operation_id=None" in out
    _ = tmp_path
    _ = _time
