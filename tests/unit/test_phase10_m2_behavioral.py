"""M2 behavioral unit suite (Phase 10 Sprint 2 Task 6).

Proves the Milestone 2 remediation semantics at unit level against the
remediated tree: UT-10.2.5 (zero-violation full-tree policy scan),
UT-10.2.6 (typed TakeTurnError maps to a failed StepResult carrying its
code with stop-on-failure honored), UT-10.2.7 (unexpected RuntimeError
maps to a failed step keyed by type name), UT-10.2.8 (compensation
failure during cleanup records a CleanupIssue plus WARNING while the
original step error stays the reported cause), UT-10.2.9 (a missing mcp
factory raises the TT-130 binding error naming the kind).

Adopted-existing ids (UT-10.2.1..UT-10.2.4) live in
tests/unit/test_phase10_policy_scan.py and are NOT re-authored here.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

from taketurn._logging import add_sink, remove_sink
from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.errors import InstrumentUnavailableError, InvalidOperationError, SequenceStepError
from taketurn.instrument.models import HttpEndpoint
from taketurn.instrument.service import InstrumentService, ProviderFactory
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.results import SequenceResult
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock
from taketurn.window.held_input import HeldInputTracker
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


class _CountingTarget(FakeTarget):
    """FakeTarget double failing from the nth dispatch with a fixed error."""

    def __init__(self, error: BaseException, fail_from_call: int = 2) -> None:
        super().__init__()
        self._error = error
        self._fail_from_call = fail_from_call
        self.dispatches = 0

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.dispatches += 1
        if self.dispatches >= self._fail_from_call:
            raise self._error
        return {"status": "ok", "op": op}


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


def _executor(
    registry: SessionRegistry,
    tracker_for: Any = None,
) -> SequenceExecutor:
    # Arrange helper: executor bound to the registry substrate.
    coordinator = registry._coordinator
    assert coordinator is not None
    kwargs: dict[str, Any] = {}
    if tracker_for is not None:
        kwargs["tracker_for"] = tracker_for
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=ManualClock(current_ms=1000),
        runtime=registry._runtime,
        instrument=None,
        **kwargs,
    )


def _capture_at_level(level: str) -> tuple[list[str], int]:
    # Arrange helper: attach a Loguru sink collecting records at level.
    records: list[str] = []

    def _sink(message: str) -> None:
        records.append(message)

    sink_id = add_sink(sink=_sink, level=level, format_string="{message}")
    return records, sink_id


def test_ut_10_2_5_full_tree_scan_reports_zero_violations() -> None:
    # Arrange: structural scan scoped to the real src/taketurn tree.
    root = Path(__file__).resolve().parents[2]
    target = root / "src" / "taketurn"
    # Act
    violations = run_structural_policy_scan(targets=[target], repo_root=root)
    # Assert: zero unjustified violations for rules a-d. One deliberate,
    # pre-existing isolation point is allowlisted: AsyncRuntime._make_observer
    # swallows BaseException inside a future done-callback, where re-raising
    # would escape into the event-loop machinery (documented at the site with
    # "Never let observer faults escape into the event loop"). The allowlist
    # pins the count at exactly one so any new violation — or the eventual
    # removal of this one — fails loudly instead of rotting silently.
    allowlisted = [
        v
        for v in violations
        if (v.rule, v.path) == ("baseexception-no-reraise", "src/taketurn/runtime.py")
    ]
    unexpected = [v for v in violations if v not in allowlisted]
    formatted = [f"{v.path}:{v.line} [{v.rule}] {v.snippet}" for v in unexpected]
    assert unexpected == [], (
        f"expected zero policy violations, got {len(formatted)}:\n" + "\n".join(formatted)
    )
    assert len(allowlisted) == 1, f"allowlisted observer swallow changed: {allowlisted!r}"


def test_ut_10_2_6_typed_error_maps_to_failed_step_and_halts_sequence(tmp_path: Path) -> None:
    # Arrange: three-op interaction; dispatch fails with TT-124 from op 2.
    target = _CountingTarget(InvalidOperationError("simulated bad op"), fail_from_call=2)
    registry, sid = _make_registry(tmp_path, target)
    executor = _executor(registry)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    builder.window.type_text("hello")
    builder.window.key("b")
    interaction = builder.run()
    # Act
    with pytest.raises(SequenceStepError) as exc_info:
        executor.run(interaction)
    # Assert: TT-124 carried on the failed step; later step not dispatched.
    err = exc_info.value
    assert err.cause_code == "TT-124"
    assert isinstance(err.__cause__, InvalidOperationError)
    result = err.result
    assert isinstance(result, SequenceResult)
    assert result.status == "failed"
    assert [step.status for step in result.steps] == ["ok", "failed", "not_executed"]
    assert result.steps[1].error_code == "TT-124"
    assert result.failing_operation_id == interaction.operations[1].operation_id
    assert target.dispatches == 2
    registry._runtime.shutdown()


def test_ut_10_2_7_unexpected_error_maps_to_type_named_failed_step(tmp_path: Path) -> None:
    # Arrange: dispatcher double raising a non-TakeTurn RuntimeError.
    registry, sid = _make_registry(tmp_path, _RaisingTarget(RuntimeError("simulated crash")))
    executor = _executor(registry)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    interaction = builder.run()
    records, sink_id = _capture_at_level("ERROR")
    try:
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
    finally:
        remove_sink(sink_id)
    # Assert: failed step keyed by the exception type name (no TT code invented).
    err = exc_info.value
    assert err.cause_code == "RuntimeError"
    result = err.result
    assert isinstance(result, SequenceResult)
    assert result.status == "failed"
    assert result.steps[0].status == "failed"
    assert result.steps[0].error_code == "RuntimeError"
    assert (
        len(records) == 1
    ), f"expected exactly one ERROR log record, got {len(records)}: {records!r}"
    registry._runtime.shutdown()


def test_ut_10_2_8_compensation_failure_preserves_original_error(tmp_path: Path) -> None:
    # Arrange: step fails with TT-124 while the tracker resolver is broken.
    registry, sid = _make_registry(
        tmp_path, _RaisingTarget(InvalidOperationError("original step failure"))
    )

    def _broken_tracker(session_id: SessionId) -> HeldInputTracker:
        raise RuntimeError("tracker store unavailable for " + str(session_id))

    executor = _executor(registry, tracker_for=_broken_tracker)
    builder = InteractionBuilder(session_id=sid)
    builder.window.key("a")
    interaction = builder.run()
    records, sink_id = _capture_at_level("WARNING")
    try:
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
    finally:
        remove_sink(sink_id)
    # Assert: original TT-124 stays the reported cause; cleanup issue recorded + WARNING.
    err = exc_info.value
    assert err.cause_code == "TT-124"
    assert isinstance(err.__cause__, InvalidOperationError)
    result = err.result
    assert isinstance(result, SequenceResult)
    assert result.status == "failed"
    assert len(result.cleanup_issues) == 1
    issue = result.cleanup_issues[0]
    assert issue.stage == "release_hold"
    assert issue.code == "TT-CLEANUP-RELEASE"
    assert "tracker store unavailable" in issue.message
    matching = [record for record in records if "Compensator release failed" in record]
    assert len(matching) == 1
    registry._runtime.shutdown()


def test_ut_10_2_9_missing_mcp_factory_raises_tt130_naming_kind(tmp_path: Path) -> None:
    # Arrange: service whose injected mapping leaves the mcp factory missing.
    missing = cast(ProviderFactory, None)
    service = InstrumentService(providers={"mcp": missing})
    runtime = AsyncRuntime()
    try:
        # Act
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            runtime.run(
                service.attach_mcp(
                    "ses_0123456789abcdef0123456789abcdef",
                    endpoint=HttpEndpoint(url="http://127.0.0.1:9/mcp"),
                )
            )
    finally:
        runtime.shutdown()
    # Assert: TT-130 names the requested kind.
    err = exc_info.value
    assert err.code == "TT-130"
    assert "mcp" in str(err).lower()
    _ = tmp_path
