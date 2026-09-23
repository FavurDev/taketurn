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

import pytest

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


def test_verdict_lines_match_regex_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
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
    out = str(capsys.readouterr().out)
    # Assert
    lines = [line for line in out.splitlines() if line.startswith("VERDICT")]
    assert len(lines) == 6
    for line in lines:
        assert re.match(VERDICT_RE, line) is not None, f"Line failed regex: {line!r}"


def test_d3_d4_derive_from_close_report_warnings(tmp_path: Path) -> None:
    # Arrange
    from unittest.mock import patch

    from probes.spikes import spike_d_concurrency as harness
    from taketurn.models import CleanupWarning, CloseReport, ResourceKind, SessionId
    from taketurn.session import SessionRegistry

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    hold_report = CloseReport(
        session_id=SessionId("ses_hold"),
        warnings=(
            CleanupWarning(kind=ResourceKind.INPUT_HOLD, handle="key:A", message="Unreleased hold"),
        ),
    )
    real_close = SessionRegistry.close

    def _close_with_hold(self: object, sid: object) -> CloseReport:
        if getattr(self, "_hold_returned", False):
            return real_close(self, sid)  # type: ignore[arg-type]
        object.__setattr__(self, "_hold_returned", True)
        return hold_report

    # Act
    with patch.object(SessionRegistry, "close", _close_with_hold):
        verdicts = harness.run_spike_d(
            window_target=window,
            second_target=mcp,
            failure_mode="cancel",
            storage_root=str(tmp_path),
            force_fakes=True,
        )
    d3 = next(v for v in verdicts if v.question_id == "D3-held-input-empty-at-teardown")
    # Assert
    assert (
        d3.verdict == VerdictLabel.NEGATIVE_RESULT
    ), "D3 must derive NEGATIVE_RESULT from INPUT_HOLD warning"


def test_inspect_teardown_projects_evidence_counts(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    verdicts = harness.run_spike_d(
        window_target=window,
        second_target=mcp,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    # Act
    case_a = harness.inspect_teardown(verdicts, {"held_input_count": 3, "ledger_count": 2})
    # Assert
    assert case_a == {
        "held_input_count": 3,
        "ledger_count": 2,
    }, "inspect_teardown must project evidence counts"
    # Act
    d3_idx = next(
        i for i, v in enumerate(verdicts) if v.question_id == "D3-held-input-empty-at-teardown"
    )
    neg_d3 = tuple(
        v
        if i != d3_idx
        else harness._build_verdicts(
            v.host_config,
            v.evidence_refs,
            {"d1": True, "d2": True, "d3": False, "d4": True, "d5": True},
            0.0,
        )[d3_idx]
        for i, v in enumerate(verdicts)
    )
    case_b = harness.inspect_teardown(neg_d3)
    # Assert
    assert case_b == {"held_input_count": 1, "ledger_count": 0}


def test_run_spike_d_emits_limited_verdicts_when_requested(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    # Act
    verdicts = harness.run_spike_d(force_limited=True, storage_root=str(tmp_path))
    # Assert
    assert len(verdicts) == 6
    for verdict in verdicts:
        assert verdict.verdict == VerdictLabel.ENVIRONMENT_LIMITED
        assert verdict.diagnostic_verbatim and verdict.diagnostic_verbatim.strip()
        assert verdict.rerun_instructions and verdict.rerun_instructions.strip()


def test_limited_verdicts_reachable_and_valid_contract(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness
    from probes.spikes._contract import HostConfiguration

    host = HostConfiguration()
    # Act
    verdicts = harness.run_spike_d(force_limited=True, storage_root=str(tmp_path))
    report = Path(str(tmp_path)) / "probes/spikes/reports/spike_d/report.md"
    # Assert
    assert len(verdicts) == 6
    assert all(v.verdict == VerdictLabel.ENVIRONMENT_LIMITED for v in verdicts)
    assert report.exists(), "limited branch must write evidence bundle"
    assert "ENVIRONMENT_LIMITED" in report.read_text(encoding="utf-8")
    assert host is not None


def test_ast_no_bare_except_pass_on_closes() -> None:
    # Arrange
    source = HARNESS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(HARNESS_PATH))
    # Act
    bare_pass: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                bare_pass.append(f"{HARNESS_PATH}:{node.lineno}: bare except-pass")
            elif all(isinstance(n, ast.Pass) for n in node.body):
                bare_pass.append(f"{HARNESS_PATH}:{node.lineno}: bare except-pass")
    # Assert
    assert bare_pass == [], "Bare except-pass blocks found:\n" + "\n".join(bare_pass)


def test_live_run_emits_six_verdicts(capsys: pytest.CaptureFixture[str]) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    # Act
    rc = harness.main()
    out = capsys.readouterr().out
    # Assert
    assert rc == 0
    lines = [line for line in out.splitlines() if line.startswith("VERDICT")]
    assert len(lines) == 6
    for line in lines:
        assert re.match(VERDICT_RE, line) is not None, f"Line failed regex: {line!r}"


def test_teardown_assertions_derive_from_close_report(tmp_path: Path) -> None:
    # Arrange
    import json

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
    payload = json.loads(
        (Path(str(tmp_path)) / "probes/spikes/reports/spike_d/teardown.json").read_text(
            encoding="utf-8"
        )
    )
    # Assert
    assert set(("held_input_count", "ledger_count", "target_liveness")) <= set(payload)
    assert isinstance(payload["held_input_count"], int) and payload["held_input_count"] >= 0
    assert isinstance(payload["ledger_count"], int) and payload["ledger_count"] >= 0
    assert payload["target_liveness"] is True
    assert payload["held_input_count"] == harness.inspect_teardown(verdicts)["held_input_count"]


def test_contention_close_failure_recorded_with_phase(tmp_path: Path) -> None:
    # Arrange
    from unittest.mock import patch

    from probes.spikes import spike_d_concurrency as harness
    from taketurn.session import SessionRegistry

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    real_close = SessionRegistry.close
    calls = {"n": 0}

    def _flaky_close(self: object, sid: object) -> object:
        calls["n"] += 1
        # NOTE (Phase 4 Sprint 3 Task 2 green phase): run_spike_d makes exactly
        # 4 closes (sid1, sid2, sid3, sid4), so sid3 is the 3rd close call.
        if calls["n"] >= 3:
            raise RuntimeError("Contention close failed")
        return real_close(self, sid)  # type: ignore[arg-type]

    # Act
    with patch.object(SessionRegistry, "close", _flaky_close):
        harness.run_spike_d(
            window_target=window,
            second_target=mcp,
            failure_mode="cancel",
            storage_root=str(tmp_path),
            force_fakes=True,
        )
    report = (Path(str(tmp_path)) / "probes/spikes/reports/spike_d/report.md").read_text(
        encoding="utf-8"
    )
    # Assert
    assert "Contention sid3 close raised RuntimeError; absorbing phase Phase 6" in report


def test_visual_proof_or_gap_documented(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency as harness

    window = FakeTarget(target_key="window:1", delay_s=0.0)
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="mcp:conn_1")
    # Act
    harness.run_spike_d(
        window_target=window,
        second_target=mcp,
        failure_mode="cancel",
        storage_root=str(tmp_path),
        force_fakes=True,
    )
    png = Path("visual-proof/spike-d-sessions.png")
    report = Path(str(tmp_path)) / "probes/spikes/reports/spike_d/report.md"
    # Assert
    if png.exists():
        assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "visual proof must be a valid PNG"
    else:
        text = report.read_text(encoding="utf-8")
        assert (
            "visual" in text.lower() and "environment" in text.lower()
        ), "report must document visual-proof gap"
