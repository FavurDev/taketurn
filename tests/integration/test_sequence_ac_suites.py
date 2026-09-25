"""Consolidated AC-1..AC-4 headless verification suites (Phase 6 Sprint 1 Task 8).

Maps every VC-1.1..VC-1.10 verification case to its covering test node IDs and
re-verifies the headline acceptance criteria behaviorally in-process: facade
lifecycle, capture inertness, timing determinism, stop-on-error with cleanup,
and the end-to-end example run. No subprocess, no nested pytest (stdlib ast
for the mapping check only).
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path

import pytest

from taketurn import SessionId, TakeTurn
from taketurn.errors import SequenceStepError
from taketurn.sequence.results import SequenceResult
from tests.fixtures.manual_clock import ManualClock

ROOT = Path(__file__).resolve().parents[2]

# VC id -> covering test node IDs (the single source of truth for M1 coverage).
VC_MAP: dict[str, list[str]] = {
    "VC-1.1": [
        "tests/integration/test_sessions_facade.py::test_sessions_surface_exact_attribute_set",
        "tests/integration/test_sessions_facade.py::test_sessions_delegation_spies_single_identical_calls",
    ],
    "VC-1.2": [
        "tests/integration/test_sessions_facade.py::test_sessions_lifecycle_create_list_get_close",
        "tests/integration/test_sessions_facade.py::test_sessions_close_leaves_target_alive",
    ],
    "VC-1.3": [
        "tests/integration/test_sessions_facade.py::test_attach_mcp_endpoint_only_loopback_no_tt132",
    ],
    "VC-1.4": [
        "tests/integration/test_sessions_facade.py::test_start_ttic_listener_twice_returns_same_handle",
        "tests/integration/test_sessions_facade.py::test_ttic_listener_stop_bounded_and_idempotent",
        "tests/unit/test_examples_private_access.py::test_examples_have_no_private_attribute_access",
    ],
    "VC-1.5": [
        "tests/unit/test_sequence_builder.py",
        "tests/unit/test_sequence_capture_guard.py",
        "tests/unit/test_sequence_executor.py::TestPreflightLimits::test_step_limit_exceeded_raises_tt121",
    ],
    "VC-1.6": [
        "tests/unit/test_sequence_executor.py::TestTimingBarrier::test_timing_determinism_under_manual_clock",
        "tests/unit/test_sequence_executor.py::TestTimingBarrier::test_instrumentation_barrier",
        "tests/unit/test_sequence_executor.py::test_instrumentation_timeout_halts_successor",
    ],
    "VC-1.7": [
        "tests/unit/test_sequence_executor.py::TestStopOnError::test_step_failure_stops_and_compensates",
        "tests/unit/test_sequence_executor.py::TestStopOnError::test_compensating_release_failure_is_isolated",
    ],
    "VC-1.8": [
        "tests/unit/test_td_register_lint.py",
    ],
    "VC-1.9": [
        "tests/contract/test_ttic_matrix.py",
    ],
    "VC-1.10": [
        "tests/unit/test_sequence_scope_guards.py",
        "tests/unit/test_errors.py",
    ],
    "SPRINT-DEMO": [
        "tests/unit/test_demo_carrier_phase6.py::test_workflow6_main_runs_bounded_and_cleans_up",
    ],
}


class _RecordingTarget:
    """Headless target double recording dispatched ops; optionally failing one.

    Attributes:
        calls: Dispatched operation names in order.
        release_count: Number of release calls observed.
        alive: Liveness flag for lifecycle assertions.
    """

    def __init__(self, fail_op: str | None = None) -> None:
        self._key = "ac_suite_target"
        self.calls: list[str] = []
        self.release_count = 0
        self.alive = True
        self._fail_op = fail_op

    def target_key(self) -> str:
        return self._key

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.calls.append(op)
        if self._fail_op is not None and op == self._fail_op:
            from taketurn.errors import WindowNotFoundError

            raise WindowNotFoundError(handle="ac_suite")
        return {"status": "ok", "op": op}

    async def release(self) -> None:
        self.release_count += 1


def _client(tmp_path: Path, clock: ManualClock | None = None) -> TakeTurn:
    """Build a TakeTurn client over an isolated storage root.

    Args:
        tmp_path: Pytest temporary directory scoping the storage root.
        clock: Optional deterministic clock for timing assertions.

    Returns:
        Configured TakeTurn client for the test.
    """
    return TakeTurn(storage_root=tmp_path / "storage", clock=clock)


class TestVCMapping:
    """Every VC id maps to at least one existing covering test node."""

    def test_vc_map_covers_all_vcs(self) -> None:
        # Arrange
        expected = [f"VC-1.{i}" for i in range(1, 11)] + ["SPRINT-DEMO"]
        # Act / Assert
        for vc in expected:
            assert vc in VC_MAP, f"{vc} missing from VC_MAP"
            assert VC_MAP[vc], f"{vc} has no covering node IDs"

    def test_every_mapped_node_exists(self) -> None:
        # Arrange / Act / Assert (stdlib ast only; no subprocess, no pytest run)
        for vc, nodes in VC_MAP.items():
            for node in nodes:
                file_part, _, name_part = node.partition("::")
                path = ROOT / file_part
                assert path.is_file(), f"{vc}: mapped file missing: {file_part}"
                if not name_part:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                names = {
                    n.name
                    for n in ast.walk(tree)
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                }
                for part in name_part.split("::"):
                    assert part in names, f"{vc}: node {node} not found in {file_part}"


class TestVC12Lifecycle:
    """VC-1.2 behavioral: create -> list -> get -> close against a fake target."""

    def test_public_lifecycle_via_sessions_facade(self, tmp_path: Path) -> None:
        # Arrange
        client = _client(tmp_path)
        target = _RecordingTarget()
        # Act
        sid = client.sessions.create(target)
        listed = client.sessions.list()
        record = client.sessions.get(sid)
        report = client.sessions.close(sid)
        listed_after = client.sessions.list()
        # Assert
        assert sid in [s.session_id for s in listed]
        assert record.status.value == "ACTIVE"
        assert report.already_closed is False
        assert target.alive is True
        assert sid not in [s.session_id for s in listed_after]
        client.shutdown()


class TestVC15CaptureInertness:
    """VC-1.5 behavioral: capture is inert; QueueAcks are sequential."""

    def test_capture_side_effect_free_with_sequential_acks(self, tmp_path: Path) -> None:
        # Arrange
        client = _client(tmp_path)
        target = _RecordingTarget()
        sid = client.sessions.create(target)
        # Act
        builder = client.interact(sid)
        acks = [
            builder.window.click(at={"x": 1, "y": 1}),
            builder.window.type_text("ac"),
            builder.hold_key("shift", 10),
            builder.wait(10),
            builder.observe.screenshot(),
        ]
        flat: list = []
        for ack in acks:
            flat.extend(ack if isinstance(ack, tuple) else [ack])
        # Assert: sequential op_0001.. positions, zero dispatch before run
        positions = [a.position for a in flat]
        assert positions == list(range(1, len(flat) + 1))
        assert [a.operation_id for a in flat] == [f"op_{i:04d}" for i in positions]
        assert target.calls == [], "capture must be inert (no dispatch before run)"
        interaction = builder.run()
        assert len(interaction.operations) == len(flat)
        client.sessions.close(sid)
        client.shutdown()


class TestVC16TimingDeterminism:
    """VC-1.6 behavioral: identical timelines under ManualClock regardless of capture delays."""

    def _capture_and_run(self, client: TakeTurn, sid: SessionId, delay: bool) -> SequenceResult:
        import time as _time

        builder = client.interact(sid)
        builder.window.click(at={"x": 5, "y": 5}, before_ms=10, after_ms=20)
        if delay:
            _time.sleep(0.01)
        builder.wait(30)
        if delay:
            _time.sleep(0.02)
        builder.window.key("a", before_ms=5, after_ms=5)
        interaction = builder.run()
        return client.execute(interaction)

    def test_capture_delays_do_not_change_timeline(self, tmp_path: Path) -> None:
        # Arrange
        clock_a = ManualClock()
        clock_b = ManualClock()
        client_a = _client(tmp_path / "a", clock=clock_a)
        client_b = _client(tmp_path / "b", clock=clock_b)
        sid_a = client_a.sessions.create(_RecordingTarget())
        sid_b = client_b.sessions.create(_RecordingTarget())
        # Act
        result_a = self._capture_and_run(client_a, sid_a, delay=False)
        result_b = self._capture_and_run(client_b, sid_b, delay=True)
        # Assert
        assert result_a.status == "completed"
        assert result_b.status == "completed"
        starts_a = [(s.operation_id, s.started_ms) for s in result_a.steps]
        starts_b = [(s.operation_id, s.started_ms) for s in result_b.steps]
        assert starts_a == starts_b, "ManualClock timelines must be identical"
        ends_a = [(s.operation_id, s.ended_ms) for s in result_a.steps]
        ends_b = [(s.operation_id, s.ended_ms) for s in result_b.steps]
        assert ends_a == ends_b, "ManualClock end times must be identical"
        for client in (client_a, client_b):
            client.shutdown()


class TestVC17StopOnError:
    """VC-1.7 behavioral: mid-sequence failure raises TT-125 with cleanup."""

    def test_failure_stops_run_and_releases_holds(self, tmp_path: Path) -> None:
        # Arrange
        client = _client(tmp_path)
        target = _RecordingTarget(fail_op="type_text")
        sid = client.sessions.create(target)
        builder = client.interact(sid)
        builder.window.key_down("shift")
        builder.window.type_text("will fail")
        builder.window.key("a")
        interaction = builder.run()
        # Act / Assert
        with pytest.raises(SequenceStepError) as excinfo:
            client.execute(interaction)
        err = excinfo.value
        assert err.operation_id == "op_0002"
        assert err.index == 1
        assert target.calls.count("type_text") == 1
        assert "key_press" not in target.calls, "successor must not be dispatched"
        assert target.release_count == 0, "executor must never call target.release()"
        result = err.result
        assert result is not None
        assert result.status == "failed"
        assert result.failing_operation_id == "op_0002"
        statuses = [s.status for s in result.steps]
        assert statuses[0] == "ok"
        assert statuses[1] == "failed"
        assert statuses[2:] == ["not_executed"] * (len(statuses) - 2)
        # compensating key_up dispatched during cleanup
        assert "key_up" in target.calls
        # session accepts a new interaction afterwards (reuse)
        builder2 = client.interact(sid)
        builder2.window.key("b")
        result2 = client.execute(builder2.run())
        assert result2.status == "completed"
        client.sessions.close(sid)
        client.shutdown()
