"""TDD RED-phase unit tests for shielded every-exit-path persist (Phase 7 Sprint 2 Task 3, UT-7.2.10-7.2.16)."""

from __future__ import annotations

import ast
import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.errors import (
    EvidenceWriteError,
    QueueWaitTimeoutError,
    RuntimeLimitExceededError,
    SequenceStepError,
    StepLimitExceededError,
    TargetOperationError,
)
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import EvidencePolicy, SequenceLimits
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock


class FailingTarget(FakeTarget):
    """FakeTarget double raising TargetOperationError for chosen ops."""

    def __init__(self, fail_ops: tuple[str, ...]) -> None:
        super().__init__()
        self.fail_ops = fail_ops

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        if op in self.fail_ops:
            raise TargetOperationError(op, self.target_id, "injected failure")
        return await super().execute(op, payload)


class SpyStorageManager(StorageManager):
    """Record write_json calls then delegate."""

    def __init__(self, root: Path) -> None:
        self.write_calls: list[str] = []
        super().__init__(root)
        self.write_calls.clear()

    def write_json(self, relative_path: object, payload: Mapping[str, object]) -> Path:
        if not hasattr(self, "write_calls"):
            self.write_calls = []
        self.write_calls.append(str(relative_path))
        return super().write_json(relative_path, payload)  # type: ignore[arg-type]


class FailingWriter(RunPackageWriter):
    """RunPackageWriter double always raising EvidenceWriteError (TT-126)."""

    def write(self, pkg: Any, policy: Any) -> str | None:
        raise EvidenceWriteError(
            reason="Simulated disk fault", run_id=pkg.run_id, path="runs/" + pkg.run_id
        )


def _make_registry(
    tmp_path: Path, target: FakeTarget | None = None
) -> tuple[SessionRegistry, FakeTarget, SessionId]:
    # Arrange helper
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    tgt = target if target is not None else FakeTarget()
    sid = registry.attach(tgt)
    return registry, tgt, sid


def _make_executor(
    registry: SessionRegistry, storage: StorageManager, clock: ManualClock | None = None
) -> SequenceExecutor:
    # Arrange helper
    coordinator = registry._coordinator
    assert coordinator is not None
    writer = RunPackageWriter(storage)
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=clock if clock is not None else ManualClock(),
        runtime=registry._runtime,
        instrument=None,
        package_writer=writer,  # type: ignore[call-arg]
    )


def _read_manifest(tmp_path: Path, run_id: str) -> dict[str, Any]:
    storage = StorageManager(tmp_path)
    return storage.read_json(f"runs/{run_id}/manifest.json")  # type: ignore[return-value]


def _read_diagnostics(tmp_path: Path, run_id: str) -> dict[str, Any]:
    storage = StorageManager(tmp_path)
    return storage.read_json(f"runs/{run_id}/diagnostics.json")  # type: ignore[return-value]


def test_ut_7_2_10_completed_run_persists_completed_package(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path)
    try:
        executor = _make_executor(registry, StorageManager(tmp_path))
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.wait(10)
        interaction = b.run()
        object.__setattr__(interaction, "evidence", EvidencePolicy(retention="always"))
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert result.evidence_dir == "runs/" + result.run_id
        manifest = _read_manifest(tmp_path, result.run_id)
        assert manifest["status"] == "completed"
        assert manifest["package_schema_version"] == 1
    finally:
        registry._runtime.shutdown()


def test_ut_7_2_11_failed_step_persists_failed_package(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path, FailingTarget(("key_press",)))
    try:
        executor = _make_executor(registry, StorageManager(tmp_path))
        b = InteractionBuilder(session_id=sid)
        b.window.type_text("hello")
        b.window.key("a")
        b.wait(10)
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
        # Assert
        assert exc_info.value.index == 1
        assert exc_info.value.result.evidence_dir == "runs/" + exc_info.value.result.run_id
        manifest = _read_manifest(tmp_path, exc_info.value.result.run_id)
        assert manifest["status"] == "failed"
        assert manifest["failing_index"] == 1
    finally:
        registry._runtime.shutdown()


def test_ut_7_2_12_cancelled_run_persists_and_propagates_cancel(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path, FakeTarget(delay_s=0.2))
    try:
        executor = _make_executor(registry, StorageManager(tmp_path))
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.window.key("b")
        b.window.key("c")
        interaction = b.run()

        async def _run() -> None:
            task = asyncio.ensure_future(executor.run_async(interaction))
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        # Act
        registry._runtime.run(_run())
        # Assert
        runs_dir = tmp_path / "runs"
        assert runs_dir.exists()
        entries = [p for p in runs_dir.iterdir() if p.is_dir()]
        assert len(entries) == 1
        manifest = _read_manifest(tmp_path, entries[0].name)
        assert manifest["status"] == "failed"
        diagnostics = _read_diagnostics(tmp_path, entries[0].name)
        assert diagnostics["primary_class"] == "CancelledError"
        assert diagnostics["primary_code"] == "TT-CANCELLED"
    finally:
        registry._runtime.shutdown()


def test_ut_7_2_13_timeout_persists_timeout_outcome(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path)
    try:
        executor = _make_executor(registry, StorageManager(tmp_path), ManualClock(current_ms=1000))
        b = InteractionBuilder(session_id=sid)
        b.wait(100)
        interaction = b.run()
        object.__setattr__(interaction, "limits", SequenceLimits(max_runtime_ms=50))
        # Act
        with pytest.raises(RuntimeLimitExceededError) as exc_info:
            executor.run(interaction)
        # Assert
        assert exc_info.value.code == "TT-123"
        assert exc_info.value.result.evidence_dir == "runs/" + exc_info.value.result.run_id
        diagnostics = _read_diagnostics(tmp_path, exc_info.value.result.run_id)
        assert diagnostics["primary_code"] == "TT-123"
    finally:
        registry._runtime.shutdown()


def test_ut_7_2_14_lock_refusal_persists_refusal_record(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path)
    try:
        executor = _make_executor(registry, StorageManager(tmp_path))
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        interaction = b.run()
        object.__setattr__(interaction, "limits", SequenceLimits(max_runtime_ms=10))

        async def _run() -> None:
            lock_key = executor._derive_lock_key(registry.get(sid))
            lock_cm = registry._coordinator.target_lock(lock_key)  # type: ignore[union-attr]
            await lock_cm.__aenter__()
            try:
                with pytest.raises(QueueWaitTimeoutError) as exc_info:
                    await executor.run_async(interaction)
            finally:
                await lock_cm.__aexit__(None, None, None)
            assert exc_info.value.code == "TT-120"
            assert exc_info.value.result.evidence_dir == "runs/" + exc_info.value.result.run_id
            diagnostics = _read_diagnostics(tmp_path, exc_info.value.result.run_id)
            assert diagnostics["primary_code"] == "TT-120"

        # Act
        registry._runtime.run(_run())
        # Assert (inside _run)
    finally:
        registry._runtime.shutdown()


def test_ut_7_2_15_preflight_refusal_writes_nothing(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path)
    try:
        spy = SpyStorageManager(tmp_path)
        coordinator = registry._coordinator
        assert coordinator is not None
        executor = SequenceExecutor(
            sessions=registry,
            coordinator=coordinator,
            clock=ManualClock(),
            runtime=registry._runtime,
            instrument=None,
            package_writer=RunPackageWriter(spy),  # type: ignore[call-arg]
        )
        b = InteractionBuilder(session_id=sid)
        for _ in range(5):
            b.window.key("a")
        interaction = b.run()
        object.__setattr__(interaction, "limits", SequenceLimits(max_steps=2))
        # Act
        with pytest.raises(StepLimitExceededError) as exc_info:
            executor.run(interaction)
        # Assert
        assert exc_info.value.code == "TT-121"
        assert len(spy.write_calls) == 0
        runs_dir = tmp_path / "runs"
        assert not runs_dir.exists() or list(runs_dir.iterdir()) == []
    finally:
        registry._runtime.shutdown()


def test_ut_7_2_16_persist_failure_logged_and_recorded_as_cleanup_issue(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path)
    try:
        coordinator = registry._coordinator
        assert coordinator is not None
        executor = SequenceExecutor(
            sessions=registry,
            coordinator=coordinator,
            clock=ManualClock(),
            runtime=registry._runtime,
            instrument=None,
            package_writer=FailingWriter(StorageManager(tmp_path)),  # type: ignore[call-arg]
        )
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.wait(10)
        interaction = b.run()
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert any(i.stage == "evidence" and i.code == "TT-126" for i in result.cleanup_issues)
        assert result.evidence_dir is None
    finally:
        registry._runtime.shutdown()


def test_executor_retention_pass_through_and_shielding(tmp_path: Path) -> None:
    # Arrange
    registry, _target, sid = _make_registry(tmp_path)
    try:
        storage = StorageManager(tmp_path)
        executor = _make_executor(registry, storage)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        interaction = b.run()
        object.__setattr__(interaction, "evidence", EvidencePolicy(retention="always"))
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.evidence_dir == "runs/" + result.run_id
        source = Path("src/taketurn/sequence/executor.py").read_text(encoding="utf-8")
        assert "asyncio.shield" in source
    finally:
        registry._runtime.shutdown()


def test_no_json_import_in_executor() -> None:
    # Arrange
    source = Path("src/taketurn/sequence/executor.py").read_text(encoding="utf-8")
    # Act
    tree = ast.parse(source)
    # Assert
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.append(node.module.split(".")[0])
    assert "json" not in imported


def test_passing_run_package_kept_by_default_without_keep_passing_flag(tmp_path: Path) -> None:
    """Passing runs must persist their run package by default without any keep-passing flag."""
    # Arrange
    registry, _target, sid = _make_registry(tmp_path)
    try:
        storage = StorageManager(tmp_path)
        executor = _make_executor(registry, storage)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        interaction = b.run()

        # Act
        result = executor.run(interaction)

        # Assert
        assert result.status == "completed"
        assert result.evidence_dir == "runs/" + result.run_id
        manifest_path = tmp_path / "runs" / result.run_id / "manifest.json"
        assert manifest_path.is_file(), "passing run package must be persisted by default"
    finally:
        registry._runtime.shutdown()
