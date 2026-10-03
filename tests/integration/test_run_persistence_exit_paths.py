"""Exit-path persistence integration suite (Phase 7 Sprint 2 Task 4).

Verifies every terminal SequenceExecutor exit path persists a complete,
loadable RunPackage through the REAL storage substrate (real
StorageManager + real RunPackageWriter + real SequenceExecutor on tmp_path),
loaded back via RunCatalog.load(run_id).

IMPLEMENTATION DECISION: each exit-path package is loaded through a real
RunCatalog bound to the same StorageManager. Rationale: IdAllocator.new_run_id
now emits ``run_<16 hex>`` conforming to the frozen v1 RUN_ID_PATTERN
(``^run_[0-9a-f]{12,32}$``), so RunCatalog.load() accepts every
executor-produced package.
"""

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
from taketurn.sequence.catalog import RunCatalog
from taketurn.sequence.package import RunPackage
from taketurn.sequence.results import SequenceResult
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
            raise TargetOperationError(op, self.target_id, "injected step failure")
        return await super().execute(op, payload)


class FailingWriter(RunPackageWriter):
    """RunPackageWriter double always raising EvidenceWriteError (TT-126)."""

    def write(self, pkg: Any, policy: Any) -> str | None:
        raise EvidenceWriteError(
            reason="simulated storage fault", run_id=pkg.run_id, path="runs/" + pkg.run_id
        )


def _make_harness(
    tmp_path: Path,
    target: FakeTarget | None = None,
    clock: Any | None = None,
    package_writer: RunPackageWriter | None = None,
) -> tuple[SequenceExecutor, SessionRegistry, SessionId, AsyncRuntime, StorageManager]:
    # Arrange helper
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=clock if clock is not None else SystemClock(),
    )
    tgt = target if target is not None else FakeTarget()
    sid = registry.attach(tgt)
    coordinator = registry._coordinator
    assert coordinator is not None
    writer = package_writer if package_writer is not None else RunPackageWriter(storage)
    executor = SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=clock if clock is not None else ManualClock(),
        runtime=runtime,
        instrument=None,
        package_writer=writer,
    )
    return executor, registry, sid, runtime, storage


def _load_pkg(storage: StorageManager, run_id: str) -> RunPackage:
    # Arrange helper: load the persisted package via the real catalog.
    return RunCatalog(storage).load(run_id)


def _step_statuses_pkg(pkg: RunPackage) -> list[str]:
    return [str(step.status) for step in pkg.steps]


def test_completed_run_persists_completed_package(tmp_path: Path) -> None:
    # Arrange
    executor, _registry, sid, runtime, storage = _make_harness(tmp_path)
    try:
        b = InteractionBuilder(session_id=sid)
        b.window.key("x")
        b.wait(10)
        interaction = b.run()
        object.__setattr__(interaction, "evidence", EvidencePolicy(retention="always"))
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert result.evidence_dir == "runs/" + result.run_id
        pkg = _load_pkg(storage, result.run_id)
        assert pkg.run_id == result.run_id
        assert pkg.status == "completed"
        assert pkg.failing_index is None
        assert pkg.package_schema_version == 1
        assert _step_statuses_pkg(pkg) == ["ok", "ok"]
        assert pkg.primary_code is None
    finally:
        runtime.shutdown(timeout_s=1.0)


def test_failed_step_persists_failed_package(tmp_path: Path) -> None:
    # Arrange
    executor, _registry, sid, runtime, storage = _make_harness(
        tmp_path, target=FailingTarget(("key_press",))
    )
    try:
        b = InteractionBuilder(session_id=sid)
        b.window.type_text("hello")
        b.window.key("enter")
        b.wait(50)
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
        # Assert
        assert exc_info.value.index == 1
        err_result = exc_info.value.result
        assert isinstance(err_result, SequenceResult)
        assert err_result.status == "failed"
        assert err_result.evidence_dir == "runs/" + err_result.run_id
        run_id = err_result.run_id
        pkg = _load_pkg(storage, run_id)
        assert pkg.status == "failed"
        assert pkg.failing_index == 1
        assert _step_statuses_pkg(pkg) == ["ok", "failed", "not_executed"]
    finally:
        runtime.shutdown(timeout_s=1.0)


def test_timeout_persists_timeout_outcome(tmp_path: Path) -> None:
    # Arrange
    clock = ManualClock(current_ms=1000)
    executor, _registry, sid, runtime, storage = _make_harness(tmp_path, clock=clock)
    try:
        b = InteractionBuilder(session_id=sid)
        b.wait(200)
        interaction = b.run()
        object.__setattr__(interaction, "limits", SequenceLimits(max_runtime_ms=100))
        # Act
        with pytest.raises(RuntimeLimitExceededError) as exc_info:
            executor.run(interaction)
        # Assert
        assert exc_info.value.code == "TT-123"
        err_result = exc_info.value.result
        assert isinstance(err_result, SequenceResult)
        assert err_result.status == "failed"
        assert err_result.evidence_dir == "runs/" + err_result.run_id
        run_id = err_result.run_id
        pkg = _load_pkg(storage, run_id)
        assert pkg.status == "failed"
        assert pkg.primary_code == "TT-123"
    finally:
        runtime.shutdown(timeout_s=1.0)


def test_lock_refusal_persists_refusal_record(tmp_path: Path) -> None:
    # Arrange
    executor, registry, sid, runtime, storage = _make_harness(tmp_path)
    try:
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.wait(10)
        interaction = b.run()
        object.__setattr__(interaction, "limits", SequenceLimits(max_runtime_ms=20))

        async def _run() -> None:
            lock_key = executor._derive_lock_key(registry.get(sid))
            assert registry._coordinator is not None
            lock_cm = registry._coordinator.target_lock(lock_key)
            await lock_cm.__aenter__()
            try:
                with pytest.raises(QueueWaitTimeoutError) as exc_info:
                    await executor.run_async(interaction)
            finally:
                await lock_cm.__aexit__(None, None, None)
            assert exc_info.value.code == "TT-120"
            err_result = exc_info.value.result
            assert isinstance(err_result, SequenceResult)
            assert err_result.status == "failed"
            assert err_result.evidence_dir == "runs/" + err_result.run_id
            run_id = err_result.run_id
            pkg = _load_pkg(storage, run_id)
            assert pkg.status == "failed"
            assert pkg.primary_code == "TT-120"
            assert _step_statuses_pkg(pkg) == ["not_executed", "not_executed"]

        # Act
        runtime.run(_run())
        # Assert (inside _run)
    finally:
        runtime.shutdown(timeout_s=1.0)


def test_cancelled_run_persists_cancelled_package_and_propagates(tmp_path: Path) -> None:
    # Arrange
    executor, _registry, sid, runtime, storage = _make_harness(
        tmp_path, target=FakeTarget(delay_s=0.25)
    )
    try:
        b = InteractionBuilder(session_id=sid)
        b.window.key("1")
        b.window.key("2")
        b.window.key("3")
        interaction = b.run()

        async def _run() -> None:
            task = asyncio.ensure_future(executor.run_async(interaction))
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        # Act
        runtime.run(_run())
        # Assert
        runs_dir = tmp_path / "runs"
        assert runs_dir.exists()
        entries = [p for p in runs_dir.iterdir() if p.is_dir()]
        assert len(entries) == 1
        run_id = entries[0].name
        pkg = _load_pkg(storage, run_id)
        assert pkg.status == "failed"
        assert pkg.primary_class == "CancelledError"
        assert pkg.primary_code == "TT-CANCELLED"
    finally:
        runtime.shutdown(timeout_s=1.0)


def test_preflight_refusal_writes_zero_files(tmp_path: Path) -> None:
    # Arrange
    executor, _registry, sid, runtime, _storage = _make_harness(tmp_path)
    try:
        b = InteractionBuilder(session_id=sid)
        for _ in range(6):
            b.window.key("a")
        interaction = b.run()
        object.__setattr__(interaction, "limits", SequenceLimits(max_steps=3))
        # Act
        with pytest.raises(StepLimitExceededError) as exc_info:
            executor.run(interaction)
        # Assert
        assert exc_info.value.code == "TT-121"
        runs_dir = tmp_path / "runs"
        assert not runs_dir.exists() or list(runs_dir.iterdir()) == []
    finally:
        runtime.shutdown(timeout_s=1.0)


def test_persist_failure_leaves_result_unmasked(tmp_path: Path) -> None:
    # Arrange
    failing = FailingWriter(StorageManager(tmp_path))
    executor, _registry, sid, runtime, _storage = _make_harness(tmp_path, package_writer=failing)
    try:
        b = InteractionBuilder(session_id=sid)
        b.window.key("z")
        b.wait(10)
        interaction = b.run()
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert result.evidence_dir is None
        assert any(i.stage == "evidence" and i.code == "TT-126" for i in result.cleanup_issues)
    finally:
        runtime.shutdown(timeout_s=1.0)


def test_no_nested_pytest_in_suite() -> None:
    # Arrange
    source = Path("tests/integration/test_run_persistence_exit_paths.py").read_text(
        encoding="utf-8"
    )
    # Act
    tree = ast.parse(source)
    # Assert
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        dotted = ""
        if isinstance(func, ast.Attribute):
            value = func.value
            if isinstance(value, ast.Name):
                dotted = value.id + "." + func.attr
            else:
                dotted = func.attr
        elif isinstance(func, ast.Name):
            dotted = func.id
        assert dotted not in (
            "subprocess.run",
            "subprocess.Popen",
            "subprocess.call",
            "subprocess.check_call",
            "subprocess.check_output",
            "os.system",
            "os.popen",
            "pytest.main",
        ), dotted
