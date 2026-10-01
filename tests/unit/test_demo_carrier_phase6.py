"""Demo-carrier regression tests for workflow_6_sequence (Phase 6 Sprint 1 Task 8).

Headless suite proving the Phase 6 example runs in-process within a bounded
timeout, uses no private-attribute access, and closes its session cleanly.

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
    "op_0001 index=0 instrument.call",
    "op_0002 index=1 window.click",
    "op_0003 index=2 window.type_text",
    "op_0004 index=3 window.key_down",
    "op_0005 index=4 timing.wait",
    "op_0006 index=5 window.key_up",
    "op_0007 index=6 timing.wait",
    "op_0008 index=7 observe.screenshot",
    "op_0009 index=8 instrument.read",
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
    monkeypatch.chdir(ROOT)  # example resolves probes/mcp/fixture_server.py relative to repo
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC, f"example ran unbounded: {elapsed:.1f}s"
    assert "[WORKFLOW 6] SequenceResult 1: status=completed" in out
    assert "[WORKFLOW 6] SequenceResult 2: status=completed" in out
    ok_lines = [line for line in lines if "status=ok" in line]
    assert len(ok_lines) >= 11, f"expected >=11 ok steps, got {len(ok_lines)}:\n{out}"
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


def test_workflow6_prints_evidence_frames_and_video_lines(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    monkeypatch.chdir(ROOT)
    # Act
    exit_code, lines, elapsed = _run_and_record(monkeypatch)
    out = "\n".join(lines)
    # Assert
    assert exit_code == 0
    assert elapsed < _BOUND_SEC, f"example ran unbounded: {elapsed:.1f}s"
    assert "[WORKFLOW 6] Evidence directory: runs/" in out
    frame_lines = [line for line in lines if line.startswith("[WORKFLOW 6] Frames captured: ")]
    assert frame_lines, f"missing frames captured line in output:\n{out}"
    count = int(frame_lines[0].split("[WORKFLOW 6] Frames captured: ", 1)[1].strip())
    assert count > 0, f"expected non-zero frames, got {count}"
    assert "[WORKFLOW 6] Video outcome: status=unavailable reason=" in out
    from taketurn.sequence.recording import NullVideoBackend

    assert NullVideoBackend.UNAVAILABLE_REASON in out
    assert "ADR-609" in out
    assert "a2_single_session.json" in out


def test_workflow6_regression_honest_video_and_guaranteed_teardown(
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
    video_lines = [line for line in lines if line.startswith("[WORKFLOW 6] Video outcome:")]
    assert (
        len(video_lines) == 1
    ), f"expected exactly one video outcome line, got {len(video_lines)}:\n{out}"
    assert "status=unavailable" in video_lines[0]
    from taketurn.sequence.recording import NullVideoBackend

    assert NullVideoBackend.UNAVAILABLE_REASON in video_lines[0]
    assert "status=recorded" not in video_lines[0]
    assert "status=recorded" not in out
    assert "[WORKFLOW 6] Session closed: already_closed=False" in out
    assert "[WORKFLOW 6] Cleanup completed" in out
