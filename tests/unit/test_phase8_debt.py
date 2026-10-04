"""Red-phase regression suite for TD-SP7S3-001..004 linkage/compare remediation.

Headless, deterministic, AAA-structured. Tests only; no production changes.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.errors import SequenceStepError, TargetOperationError
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, RunPackage
from taketurn.sequence.replay import ReplayOrchestrator
from taketurn.sequence.results import SequenceResult, StepResult
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock
from tests.fixtures.fake_target import FakeTarget

_ALWAYS = EvidencePolicy(retention="always")
_INTERACTION_ID = "int_abcdef012345"
_SESSION_ID = "ses_debt00000001"


def _make_registry(tmp_path: Path, target: FakeTarget | None = None) -> tuple[SessionRegistry, Any]:
    # Arrange helper: registry with attached target double.
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    owned = target if target is not None else FakeTarget()
    sid = registry.attach(owned)
    return registry, sid


def _make_executor(registry: SessionRegistry) -> SequenceExecutor:
    # Arrange helper: executor bound to the registry substrate.
    coordinator = registry._coordinator
    assert coordinator is not None
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=SystemClock(),
        runtime=registry._runtime,
        instrument=None,
    )


def _interaction(sid: Any) -> Interaction:
    # Arrange helper: single wait interaction (no window binding needed).
    builder = InteractionBuilder(session_id=sid)
    builder.wait(10)
    return builder.run()


def _steps() -> tuple[StepResult, ...]:
    # Arrange helper: one ok step matching the facade seed interaction.
    return (
        StepResult(
            operation_id="op_0001",
            index=0,
            family="window",
            verb="click",
            status="ok",
            started_ms=10,
            ended_ms=40,
        ),
    )


def _facade_interaction() -> Interaction:
    # Arrange helper: single-click interaction for package seeding.
    return Interaction(
        interaction_id=_INTERACTION_ID,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        operations=(
            Operation(
                operation_id="op_0001",
                position=1,
                family="window",
                verb="click",
                args={"x": 10, "y": 20},
            ),
        ),
        limits=SequenceLimits(),
        evidence=_ALWAYS,
        recording=RecordingPolicy(),
    )


def _seed_package(tmp_path: Path, run_id: str) -> RunPackage:
    # Arrange helper: persist a valid completed package under tmp storage.
    result = SequenceResult(
        interaction_id=_INTERACTION_ID,
        run_id=run_id,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        status="completed",  # type: ignore[arg-type]
        steps=_steps(),
        failing_operation_id=None,
        failing_index=None,
    )
    pkg = PackageBuilder.build(
        _facade_interaction(),
        result,
        "2026-10-03T12:00:00+00:00",
        ended_utc="2026-10-03T12:00:05+00:00",
    )
    writer = RunPackageWriter(StorageManager(tmp_path / "store"))
    writer.write(pkg, _ALWAYS)
    return pkg


def _pkg_base(**overrides: Any) -> Any:
    # Arrange helper: minimal valid RunPackage via PackageBuilder.
    from taketurn.models import SessionId
    from taketurn.sequence.model import Operation as OpModel
    from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint
    from taketurn.sequence.results import VideoOutcome
    from taketurn.timing import OperationTiming

    op = OpModel(
        operation_id="op_0001",
        position=1,
        family="instrument",
        verb="call",
        args={"provider": "mcp:fs", "tool": "calc"},
        timing=OperationTiming(),
    )
    interaction = Interaction(
        interaction_id="int_0123456789ab",
        session_id=SessionId("ses_test123"),
        operations=(op,),
    )
    result = SequenceResult(
        interaction_id="int_0123456789ab",
        run_id="run_0123456789ab",
        session_id=SessionId("ses_test123"),
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"
            ),
        ),
        video=VideoOutcome(status="not_requested"),
    )
    binding = BindingSnapshot(
        label="mcp:fs",
        provider_type="mcp",
        provider_name="fs",
        tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:aaaa"),),
        resources=(),
    )
    import dataclasses

    pkg = PackageBuilder.build(
        interaction, result, "2026-10-03T12:00:00+00:00", bindings=(binding,)
    )
    if overrides:
        pkg = dataclasses.replace(pkg, **overrides)
    return pkg


class _FailingTarget(FakeTarget):
    """FakeTarget double raising TargetOperationError for chosen ops."""

    def __init__(self, fail_ops: tuple[str, ...]) -> None:
        super().__init__()
        self.fail_ops = fail_ops

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        if op in self.fail_ops:
            raise TargetOperationError(op, self.target_id, "injected failure")
        return await super().execute(op, payload)


class _NullLinkExecutor:
    """Stub executor returning a SequenceResult with source_run_id=None."""

    def __init__(self, result: SequenceResult) -> None:
        self._result = result
        self.calls: list[str] = []

    async def run_async(self, interaction: Any, **kwargs: Any) -> SequenceResult:
        _ = (interaction, kwargs)
        self.calls.append("run_async")
        return self._result


def test_replayed_sequence_result_source_run_id_linked_through_executor(tmp_path: Path) -> None:
    # Arrange
    registry, sid = _make_registry(tmp_path)
    executor = _make_executor(registry)
    interaction = _interaction(sid)
    source_run_id = "run_aaaaaaaa0001"
    # Act
    result = registry._runtime.run(executor.run_async(interaction, source_run_id=source_run_id))
    # Assert
    assert result.status == "completed"
    assert result.source_run_id == "run_aaaaaaaa0001"
    assert result.run_id != result.source_run_id


def test_replay_execution_preserves_source_run_id_on_failed_operation(tmp_path: Path) -> None:
    # Arrange
    target = _FailingTarget(fail_ops=("key_press",))
    registry, sid = _make_registry(tmp_path, target)
    executor = _make_executor(registry)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    interaction = builder.run()
    # Act
    with pytest.raises(SequenceStepError) as exc_info:
        registry._runtime.run(executor.run_async(interaction, source_run_id="run_bbbbbbbb0002"))
    # Assert
    assert exc_info.value.result is not None
    assert exc_info.value.result.source_run_id == "run_bbbbbbbb0002"
    assert exc_info.value.result.status == "failed"


def test_replay_orchestrator_inconsistent_linkage_raises_runtime_error_with_hint() -> None:
    # Arrange
    from taketurn.models import SessionId
    from taketurn.sequence.results import VideoOutcome

    pkg = _pkg_base()
    bad_result = SequenceResult(
        interaction_id="int_replay000001",
        run_id="run_replay000001",
        session_id=SessionId("ses_replay_01"),
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"
            ),
        ),
        source_run_id=None,
        video=VideoOutcome(status="not_requested"),
    )
    orch = ReplayOrchestrator(executor=_NullLinkExecutor(bad_result))
    # Act & Assert
    with pytest.raises(RuntimeError) as exc_info:
        registry_runtime_run(orch, pkg)
    message = str(exc_info.value)
    assert "invalid source_run_id" in message
    assert (
        "remediation hint: executor must return SequenceResult "
        "with source_run_id matching replayed package run_id" in message
    )


def registry_runtime_run(orch: ReplayOrchestrator, pkg: Any) -> Any:
    """Drive the orchestrator replay coroutine to completion on a fresh runtime."""
    runtime = AsyncRuntime()
    try:
        return runtime.run(orch.replay(pkg, session_id="ses_replay_01"))
    finally:
        runtime.shutdown()


def test_runs_facade_compare_unpersisted_sequence_result_without_catalog_load(
    tmp_path: Path,
) -> None:
    # Arrange
    tt = TakeTurn(storage_root=tmp_path / "store")
    try:
        original_pkg = _seed_package(tmp_path, "run_cccc00000001")
        replay_result = SequenceResult(
            interaction_id=_INTERACTION_ID,
            run_id="run_dddd00000002",
            session_id=_SESSION_ID,  # type: ignore[arg-type]
            status="completed",  # type: ignore[arg-type]
            steps=_steps(),
            failing_operation_id=None,
            failing_index=None,
            source_run_id="run_cccc00000001",
        )
        # Act
        with mock.patch.object(tt.runs._catalog, "load", wraps=tt.runs._catalog.load) as load_spy:
            comparison = tt.runs.compare(original_pkg, replay_result)
        # Assert
        assert comparison.equivalent is True
        assert comparison.original_run_id == "run_cccc00000001"
        assert comparison.replay_run_id == "run_dddd00000002"
        for call in load_spy.call_args_list:
            assert call.args[0] != "run_dddd00000002"
    finally:
        tt.shutdown()


def test_runs_facade_compare_rejects_non_run_original_id_with_type_error(
    tmp_path: Path,
) -> None:
    # Arrange
    from taketurn import RunsFacade

    tt = TakeTurn(storage_root=tmp_path / "store")
    try:
        valid_pkg = _seed_package(tmp_path, "run_eeee00000003")
        bad_original = SequenceResult(
            interaction_id=_INTERACTION_ID,
            run_id="run_ffff00000004",
            session_id=_SESSION_ID,  # type: ignore[arg-type]
            status="completed",  # type: ignore[arg-type]
            steps=_steps(),
            failing_operation_id=None,
            failing_index=None,
        )
        # Act & Assert: runtime guards reject non-run original arguments.
        with pytest.raises(TypeError) as exc_info:
            tt.runs.compare(bad_original, valid_pkg)  # type: ignore[arg-type]
        assert "original_id must be a string or RunPackage instance" in str(exc_info.value)
        with pytest.raises(TypeError):
            tt.runs.compare(12345, valid_pkg)  # type: ignore[arg-type]
        with pytest.raises(TypeError) as replay_exc:
            tt.runs.compare(valid_pkg, 12345)  # type: ignore[arg-type]
        assert "replay_id must be a string, RunPackage, or SequenceResult instance" in str(
            replay_exc.value
        )
        # Assert: static annotation narrowed to str | RunPackage (no SequenceResult).
        annotation = inspect.signature(RunsFacade.compare).parameters["original_id"].annotation
        assert "SequenceResult" not in str(annotation)
    finally:
        tt.shutdown()
