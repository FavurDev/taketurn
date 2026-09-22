"""Headless red-phase TDD suite for the Spike D concurrency harness.

Covers verdict construction, AST no-termination scan, D6 queue-wait
measurement, interval recording, survivor operability, teardown
emptiness, target liveness, and verdict-line regex contract. Headless
with FakeTarget/FakeMcpTarget doubles; no display, subprocess, network.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from probes.spikes._contract import HostConfiguration, VerdictLabel
from tests.fixtures.fake_mcp_target import FakeMcpTarget
from tests.fixtures.fake_target import FakeTarget

HARNESS_PATH = Path("probes/spikes/spike_d_concurrency.py")
VERDICT_RE = r"^VERDICT spike=D question=D[1-6]-.* result=[A-Z_]+$"
EXPECTED_QIDS = (
    "D1-target-key-isolation",
    "D2-surviving-session-operable",
    "D3-held-input-empty-at-teardown",
    "D4-ledger-empty-at-teardown",
    "D5-target-process-liveness",
    "D6-fifo-queue-wait",
)


def test_harness_constructs_six_verdicts_with_contract_invariants(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    # Act
    verdicts = harness.run_spike_d(
        window_target=window,
        second_target=mcp,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    # Assert
    assert len(verdicts) == 6
    assert tuple(v.question_id for v in verdicts) == EXPECTED_QIDS
    for verdict in verdicts:
        assert verdict.spike_id == "D"
        assert len(verdict.evidence_refs) > 0
        assert isinstance(verdict.host_config, HostConfiguration)
        assert isinstance(verdict.verdict, VerdictLabel)


def test_harness_ast_scan_has_no_termination_paths() -> None:
    # Arrange
    source = HARNESS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(HARNESS_PATH))
    # Act
    bad_calls: list[str] = []
    bad_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute):
                name = func.attr
                if isinstance(func.value, ast.Name) and func.value.id == "os":
                    name = f"os.{func.attr}"
            elif isinstance(func, ast.Name):
                name = func.id
            if name in ("terminate", "kill", "send_signal", "os.kill", "pthread_kill"):
                bad_calls.append(f"{HARNESS_PATH}:{node.lineno}: forbidden call '{name}'")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "signal" or alias.name.startswith("signal."):
                    bad_imports.append(f"{HARNESS_PATH}:{node.lineno}: signal import")
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None and (
                node.module == "signal"
                or node.module.startswith("signal.")
                or node.module.startswith("taketurn._")
                or node.module.startswith("taketurn.window.adapters.")
            ):
                bad_imports.append(
                    f"{HARNESS_PATH}:{node.lineno}: forbidden import '{node.module}'"
                )
            if node.module == "subprocess":
                for alias in node.names:
                    if alias.name == "Popen":
                        bad_imports.append(f"{HARNESS_PATH}:{node.lineno}: subprocess.Popen import")
    # Assert
    assert bad_calls == [], "Termination calls found:\n" + "\n".join(bad_calls)
    assert bad_imports == [], "Forbidden imports found:\n" + "\n".join(bad_imports)


def test_d6_measured_mapping_records_data_with_no_bound(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    window = FakeTarget(target_key="T1", delay_s=0.0)
    # Act
    verdicts = harness.run_spike_d(
        window_target=window,
        second_target=window,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    d6 = next(v for v in verdicts if v.question_id == "D6-fifo-queue-wait")
    # Assert
    assert d6.measured is not None
    assert "queue_wait_ms" in d6.measured
    assert isinstance(d6.measured["queue_wait_ms"], (int, float))
    assert float(d6.measured["queue_wait_ms"]) >= 0.0


def test_per_operation_intervals_recorded_via_operation_timing(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness
    from taketurn.timing import OperationTiming

    timing = OperationTiming(before_ms=5, after_ms=5)
    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    # Act
    result = harness.run_concurrent_intervals(
        window_target=window,
        second_target=mcp,
        timing=timing,
        storage_root=str(tmp_path),
    )
    # Assert
    assert len(result.intervals) >= 2
    for record in result.intervals:
        assert {"session_id", "op_name", "start_ms", "end_ms", "duration_ms"} <= set(record)
        assert record["end_ms"] >= record["start_ms"]
    assert isinstance(result.interleaved, bool)


def test_surviving_session_operable_after_peer_failure(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    # Act
    verdicts = harness.run_spike_d(
        window_target=window,
        second_target=mcp,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    d2 = next(v for v in verdicts if v.question_id == "D2-surviving-session-operable")
    # Assert
    assert any(op == "call_tool" for op, _ in mcp.call_log)
    assert d2.verdict == VerdictLabel.CONFIRMED


def test_teardown_verifies_held_input_and_ledger_empty(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    # Act
    verdicts = harness.run_spike_d(
        window_target=window,
        second_target=mcp,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    teardown = harness.inspect_teardown(verdicts)
    d3 = next(v for v in verdicts if v.question_id == "D3-held-input-empty-at-teardown")
    d4 = next(v for v in verdicts if v.question_id == "D4-ledger-empty-at-teardown")
    # Assert
    assert teardown["held_input_count"] == 0
    assert teardown["ledger_count"] == 0
    assert d3.verdict == VerdictLabel.CONFIRMED
    assert d4.verdict == VerdictLabel.CONFIRMED


def test_target_process_liveness_before_and_after(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    assert window.alive is True
    # Act
    verdicts = harness.run_spike_d(
        window_target=window,
        second_target=mcp,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    d5 = next(v for v in verdicts if v.question_id == "D5-target-process-liveness")
    # Assert
    assert window.alive is True
    assert window.release_count >= 1
    assert d5.verdict == VerdictLabel.CONFIRMED


def test_verdict_lines_match_regex_contract(tmp_path: Path, capsys: object) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness
    from probes.spikes._contract import format_verdict_line

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    # Act
    verdicts = harness.run_spike_d(
        window_target=window,
        second_target=mcp,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    for verdict in verdicts:
        print(format_verdict_line(verdict))
    out = str(capsys.readouterr().out)  # type: ignore[attr-defined]
    # Assert
    lines = [line for line in out.splitlines() if line.startswith("VERDICT")]
    assert len(lines) == 6
    for line in lines:
        assert re.match(VERDICT_RE, line) is not None, f"Line failed regex: {line!r}"
