"""Red-phase TDD suite for Phase 10 Sprint 2 Task 3 (ADR-003 remediation).

Covers UT-10.2.3 through UT-10.2.7 plus the rules a-c zero-violation
regression scan over ``src/taketurn/sequence/``. All tests assert the
REMEDIATED behavior and must FAIL against the unremediated tree.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Mapping
from concurrent.futures import CancelledError as FuturesCancelledError
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from taketurn._logging import add_sink, remove_sink
from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.errors import SequenceStepError
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.compensation_coordinator import SequenceCompensationCoordinator
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.results import CleanupIssue, SequenceResult
from taketurn.sequence.video_recorder import SequenceVideoRecorder
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock
from tests.unit.test_phase10_policy_scan import run_structural_policy_scan


class _RaisingTarget(FakeTarget):
    """FakeTarget double raising a caller-chosen exception from execute."""

    def __init__(self, error: BaseException) -> None:
        super().__init__()
        self._error = error

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        raise self._error


class _FailingBackend:
    """Video backend double whose start/stop always raise."""

    def start(self, path: str) -> str:
        raise RuntimeError("backend start boom " + path)

    def stop(self) -> str:
        raise RuntimeError("backend stop boom")


def _make_registry(tmp_path: Path, target: FakeTarget | None = None) -> tuple[SessionRegistry, Any]:
    # Arrange helper: registry with an attached target double.
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    attached = target if target is not None else FakeTarget()
    sid = registry.attach(attached)
    return registry, sid


def _executor(registry: SessionRegistry) -> SequenceExecutor:
    # Arrange helper: executor bound to the registry substrate.
    coordinator = registry._coordinator
    assert coordinator is not None
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=ManualClock(current_ms=1000),
        runtime=registry._runtime,
        instrument=None,
    )


def _capture_warnings() -> tuple[list[str], int]:
    # Arrange helper: attach a Loguru sink collecting WARNING records.
    records: list[str] = []

    def _sink(message: str) -> None:
        records.append(message)

    sink_id = add_sink(sink=_sink, level="WARNING", format_string="{message}")
    return records, sink_id


def test_ut_10_2_3_step_failure_narrows_to_exception(tmp_path: Path) -> None:
    # Arrange: dispatcher double raising ValueError (an Exception).
    registry, sid = _make_registry(tmp_path, _RaisingTarget(ValueError("simulated step crash")))
    executor = _executor(registry)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    interaction = builder.run()
    # Act
    with pytest.raises(SequenceStepError) as exc_info:
        executor.run(interaction)
    # Assert: absorbed into a failed StepResult wrapped in SequenceStepError.
    err = exc_info.value
    assert err.cause_code == "ValueError"
    assert isinstance(err.result, SequenceResult)
    assert err.result.status == "failed"
    assert err.result.steps[0].status == "failed"
    registry._runtime.shutdown()


def test_ut_10_2_4_b023_loop_variable_binding_preserves_iteration_op(tmp_path: Path) -> None:
    # Arrange: interaction with 3 distinct operations over a recording target.
    registry, sid = _make_registry(tmp_path)
    executor = _executor(registry)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    builder.window.type_text("hello")
    builder.window.key("b")
    interaction = builder.run()
    # Act
    result = executor.run(interaction)
    # Assert: dispatch order preserves each iteration's operation.
    assert result.status == "completed"
    assert len(result.steps) == 3
    assert [step.status for step in result.steps] == ["ok", "ok", "ok"]
    source = inspect.getsource(SequenceExecutor._execute_locked)
    assert "lambda op=op" in source
    registry._runtime.shutdown()


def test_ut_10_2_5_cancelled_error_reraised(tmp_path: Path) -> None:
    # Arrange: dispatcher double raising asyncio.CancelledError.
    registry, sid = _make_registry(tmp_path, _RaisingTarget(asyncio.CancelledError()))
    executor = _executor(registry)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    interaction = builder.run()
    # Act / Assert: cancellation propagates, never wrapped in SequenceStepError.
    with pytest.raises((asyncio.CancelledError, FuturesCancelledError)):
        executor.run(interaction)
    registry._runtime.shutdown()


def test_ut_10_2_6_keyboard_interrupt_propagates(tmp_path: Path) -> None:
    # Arrange: dispatcher double raising KeyboardInterrupt (a BaseException).
    registry, sid = _make_registry(
        tmp_path, _RaisingTarget(KeyboardInterrupt("simulated user interrupt"))
    )
    executor = _executor(registry)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    interaction = builder.run()
    # Act / Assert: interrupt propagates directly, never absorbed into StepResult.
    with pytest.raises(KeyboardInterrupt):
        executor.run(interaction)
    registry._runtime.shutdown()


def test_ut_10_2_7_compensation_failure_logs_warning_and_records_cleanup_issue() -> None:
    # Arrange: ledger double whose clear_held_inputs raises; WARNING sink attached.
    session_id = "ses_0123456789abcdef0123456789abcdef"
    failing_ledger = MagicMock()
    failing_ledger.held_inputs = ["held_key"]
    failing_ledger.clear_held_inputs.side_effect = RuntimeError("ledger lock timeout")
    mock_registry = MagicMock()
    mock_registry.get_ledger.return_value = failing_ledger
    coordinator = SequenceCompensationCoordinator(dispatcher=MagicMock())
    records, sink_id = _capture_warnings()
    try:
        # Act
        issues = coordinator.compensate_held_inputs(session_id, mock_registry)
    finally:
        remove_sink(sink_id)
    # Assert: one CleanupIssue recorded and one WARNING emitted.
    assert len(issues) == 1
    assert isinstance(issues[0], CleanupIssue)
    assert issues[0].stage == "release_hold"
    assert issues[0].code == "TT-HELD-INPUT-CLEAR"
    assert "ledger lock timeout" in issues[0].message
    assert any("Held input clear failed" in record for record in records)


def test_ut_10_2_7_video_start_failure_logs_warning() -> None:
    # Arrange: video recorder over a failing backend; WARNING sink attached.
    recorder = SequenceVideoRecorder(video_backend=_FailingBackend())
    records, sink_id = _capture_warnings()
    try:
        # Act
        recorder.start_recording("ses_0123456789abcdef0123456789abcdef", "in_01", MagicMock())
    finally:
        remove_sink(sink_id)
    # Assert: start failure surfaces as a WARNING log, never silent.
    assert any("Video recording start failed" in record for record in records)


def test_ut_10_2_7_video_stop_failure_logs_warning() -> None:
    # Arrange: video recorder over a failing backend; WARNING sink attached.
    recorder = SequenceVideoRecorder(video_backend=_FailingBackend())
    records, sink_id = _capture_warnings()
    try:
        # Act
        outcome = recorder.stop_recording({"session_id": "ses_0123456789abcdef0123456789abcdef"})
    finally:
        remove_sink(sink_id)
    # Assert: stop failure surfaces as a WARNING log with a null outcome.
    assert outcome.status == "not_requested"
    assert any("Video recording stop failed" in record for record in records)


def test_ut_10_2_7_evidence_cleanup_failure_logs_warning(tmp_path: Path) -> None:
    # Arrange: package writer over storage whose delete raises; WARNING sink.
    storage = MagicMock(spec=StorageManager)
    storage.list_json.return_value = ["obs/frame_001.png"]
    storage.resolve.side_effect = lambda rel: tmp_path / rel
    storage.storage_root = tmp_path
    storage.delete.side_effect = OSError("disk locked")
    writer = RunPackageWriter(storage=storage)
    obs_dir = tmp_path / "runs" / "run_01" / "observations"
    obs_dir.mkdir(parents=True, exist_ok=True)
    (obs_dir / "frame_001.png").write_bytes(b"fake-png-bytes")
    records, sink_id = _capture_warnings()
    try:
        # Act
        writer._cleanup_suppressed_observations("run_01")
    finally:
        remove_sink(sink_id)
    # Assert: purge failure surfaces as a WARNING log, never silent.
    assert any("Cleanup of observations" in record for record in records)


def test_policy_scan_sequence_rules_abc_zero_violations() -> None:
    # Arrange: structural scan scoped to src/taketurn/sequence/.
    root = Path(__file__).resolve().parents[2]
    target = root / "src" / "taketurn" / "sequence"
    # Act
    violations = run_structural_policy_scan(targets=[target], repo_root=root)
    scoped = [
        v
        for v in violations
        if v.rule in ("baseexception-no-reraise", "b023-loop-binding", "silent-pass")
    ]
    # Assert: all 12 baseline violations remediated, zero remain.
    assert isinstance(scoped, list)
    assert scoped == [], f"expected zero rule-a/b/c violations, got {len(scoped)}: {scoped[:12]}"
    assert isinstance(SequenceResult, type)
