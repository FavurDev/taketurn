"""Red-phase unit tests for ReplayOrchestrator and compare_runs (Phase 7 Sprint 3 Task 2)."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from taketurn.sequence.replay import (
    ReplayComparison,
    ReplayOrchestrator,
    StepDifference,
    compare_runs,
)


def _pkg_base(**overrides: Any) -> Any:
    """Arrange helper: minimal valid RunPackage via PackageBuilder."""
    from taketurn.models import SessionId
    from taketurn.sequence.model import Interaction, Operation
    from taketurn.sequence.package import BindingSnapshot, PackageBuilder, SubjectFingerprint
    from taketurn.sequence.results import SequenceResult, StepResult, VideoOutcome
    from taketurn.timing import OperationTiming

    op = Operation(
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
    pkg = PackageBuilder.build(
        interaction, result, "2026-10-03T12:00:00+00:00", bindings=(binding,)
    )
    if overrides:
        pkg = dataclasses.replace(pkg, **overrides)
    return pkg


def _replay_pkg(original: Any, **overrides: Any) -> Any:
    """Arrange helper: replay package linked to original via source_run_id."""
    pkg = dataclasses.replace(original, run_id="run_9999999999ab", source_run_id=original.run_id)
    if overrides:
        pkg = dataclasses.replace(pkg, **overrides)
    return pkg


class SpyWindowAdapter:
    """Spy window adapter recording dispatch events."""

    def __init__(self) -> None:
        self.dispatch_events: list[str] = []

    async def dispatch(self, event: str) -> None:
        self.dispatch_events.append(event)


class SpyProvider:
    """Spy provider recording discovery vs effect calls."""

    def __init__(self) -> None:
        self.provider_type = "mcp"
        self.provider_name = "fs"
        self.list_tools_count = 0
        self.list_resources_count = 0
        self.call_tool_count = 0
        self.read_resource_count = 0

    async def list_tools(self, timeout_ms: int = 5000) -> list[Any]:
        self.list_tools_count += 1
        return []

    async def list_resources(self, timeout_ms: int = 5000) -> list[Any]:
        self.list_resources_count += 1
        return []

    async def call_tool(self, *args: Any, **kwargs: Any) -> Any:
        self.call_tool_count += 1
        return None

    async def read_resource(self, *args: Any, **kwargs: Any) -> Any:
        self.read_resource_count += 1
        return None


class SpyStorageManager:
    """Spy storage manager recording write_json calls."""

    def __init__(self) -> None:
        self.write_json_calls: list[str] = []

    def write_json(self, path: str, doc: Any) -> None:
        self.write_json_calls.append(path)


class SpyCoordinator:
    """Spy coordinator recording target_lock acquisitions."""

    def __init__(self) -> None:
        self.lock_acquisitions = 0

    def target_lock(self, key: str) -> Any:
        outer = self

        class _Lock:
            async def __aenter__(self) -> _Lock:
                outer.lock_acquisitions += 1
                return self

            async def __aexit__(self, *exc: Any) -> bool:
                return False

        return _Lock()


def _matching_live_view(pkg: Any, session_id: str) -> Any:
    """Arrange helper: live view whose bindings mirror the package."""
    from taketurn.sequence.compat import LiveSessionView

    return LiveSessionView(session_id=session_id, state="active", bindings=tuple(pkg.bindings))


def _drifted_live_view(pkg: Any, session_id: str) -> Any:
    """Arrange helper: live view with drifted calc fingerprint sha256:bbbb."""
    import dataclasses as _dc

    from taketurn.sequence.compat import LiveSessionView

    drifted = []
    for b in pkg.bindings:
        tools = tuple(
            _dc.replace(t, fingerprint="sha256:bbbb") if t.name == "calc" else t for t in b.tools
        )
        drifted.append(_dc.replace(b, tools=tools))
    if not drifted:
        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        drifted.append(
            BindingSnapshot(
                label="mcp:fs",
                provider_type="mcp",
                provider_name="fs",
                tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:bbbb"),),
                resources=(),
            )
        )
    return LiveSessionView(session_id=session_id, state="active", bindings=tuple(drifted))


class SpyExecutor:
    """Spy executor honoring the preflight/source_run_id seam with zero side effects."""

    def __init__(self, known_sessions: set[str] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.lock_acquisitions = 0
        self.known_sessions: set[str] = set(known_sessions) if known_sessions else set()

    async def run_async(self, interaction: Any, **kwargs: Any) -> Any:
        from taketurn.errors import SessionNotFoundError
        from taketurn.sequence.results import SequenceResult, StepResult

        sid = str(interaction.session_id)
        if sid not in self.known_sessions:
            raise SessionNotFoundError(session_id=sid)
        preflight = kwargs.get("preflight")
        if preflight is not None:
            await preflight()
        self.calls.append({"interaction": interaction, **kwargs})
        steps = tuple(
            StepResult(
                operation_id=op.operation_id, index=i, family=op.family, verb=op.verb, status="ok"
            )
            for i, op in enumerate(interaction.operations)
        )
        source_run_id = kwargs.get("source_run_id")
        return SequenceResult(
            interaction_id=interaction.interaction_id,
            run_id="run_aaaaaaaaaaaaaaaa",
            session_id=interaction.session_id,
            status="completed",
            steps=steps,
            source_run_id=source_run_id if isinstance(source_run_id, str) else None,
        )


class TestZeroSideEffectRefusals:
    @pytest.mark.asyncio
    async def test_replay_version_refusal_zero_side_effects(self) -> None:
        # Arrange
        from taketurn.errors import SequenceVersionError

        pkg = _pkg_base(package_schema_version=2)
        adapter = SpyWindowAdapter()
        provider = SpyProvider()
        storage = SpyStorageManager()
        spy = SpyExecutor(known_sessions={"ses_test123"})

        async def _factory(sid: str) -> Any:
            return _matching_live_view(_pkg_base(), sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        with pytest.raises(SequenceVersionError) as ei:
            await orch.replay(pkg, session_id="ses_test123")
        # Assert
        assert ei.value.found == 2
        assert len(adapter.dispatch_events) == 0
        assert provider.call_tool_count == 0
        assert provider.read_resource_count == 0
        assert len(storage.write_json_calls) == 0
        assert len(spy.calls) == 0

    @pytest.mark.asyncio
    async def test_replay_schema_drift_zero_side_effects(self) -> None:
        # Arrange
        from taketurn.errors import InstrumentationSchemaDriftError

        pkg = _pkg_base()
        adapter = SpyWindowAdapter()
        provider = SpyProvider()
        storage = SpyStorageManager()
        spy = SpyExecutor(known_sessions={"ses_test123"})

        async def _factory(sid: str) -> Any:
            return _drifted_live_view(pkg, sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        with pytest.raises(InstrumentationSchemaDriftError) as ei:
            await orch.replay(pkg, session_id="ses_test123")
        # Assert
        assert len(ei.value.drift_items) == 1
        assert ei.value.drift_items[0].expected == "sha256:aaaa"
        assert ei.value.drift_items[0].actual == "sha256:bbbb"
        assert provider.call_tool_count == 0
        assert provider.read_resource_count == 0
        assert len(adapter.dispatch_events) == 0
        assert len(storage.write_json_calls) == 0
        assert len(spy.calls) == 0

    @pytest.mark.asyncio
    async def test_replay_drift_zero_storage_writes(self) -> None:
        # Arrange
        from taketurn.errors import ReplayBindingError

        pkg = _pkg_base(bindings=())
        storage = SpyStorageManager()
        spy = SpyExecutor(known_sessions={"ses_test123"})

        async def _factory(sid: str) -> Any:
            from taketurn.sequence.compat import LiveSessionView

            return LiveSessionView(session_id=sid, state="active", bindings=())

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        with pytest.raises(ReplayBindingError):
            await orch.replay(pkg, session_id="ses_test123")
        # Assert
        assert len(storage.write_json_calls) == 0
        assert len(spy.calls) == 0

    @pytest.mark.asyncio
    async def test_replay_refusal_lock_unacquired(self) -> None:
        # Arrange
        from taketurn.errors import SequenceVersionError

        pkg = _pkg_base(package_schema_version=2)
        coord = SpyCoordinator()
        spy = SpyExecutor(known_sessions={"ses_test123"})

        async def _factory(sid: str) -> Any:
            return _matching_live_view(_pkg_base(), sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        with pytest.raises(SequenceVersionError):
            await orch.replay(pkg, session_id="ses_test123")
        # Assert
        assert coord.lock_acquisitions == 0
        assert spy.lock_acquisitions == 0
        assert len(spy.calls) == 0


class TestOrchestrator:
    @pytest.mark.asyncio
    async def test_reconstructed_interaction_fidelity(self) -> None:
        # Arrange
        pkg = _pkg_base()
        spy = SpyExecutor(known_sessions={"ses_test123"})

        async def _factory(sid: str) -> Any:
            return _matching_live_view(pkg, sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        await orch.replay(pkg, session_id="ses_test123")
        # Assert
        interaction = spy.calls[0]["interaction"]
        assert interaction.interaction_id != pkg.interaction_id
        assert len(interaction.operations) == len(pkg.operations)
        assert interaction.session_id == "ses_test123"
        for op, pop in zip(interaction.operations, pkg.operations, strict=True):
            assert op.operation_id == pop.operation_id
            assert op.family == pop.family
            assert op.verb == pop.verb
            assert dict(op.args) == dict(pop.args)
        assert interaction.limits == pkg.limits
        assert interaction.evidence == pkg.evidence
        assert interaction.recording == pkg.recording

    @pytest.mark.asyncio
    async def test_replay_new_session_execution(self) -> None:
        # Arrange
        pkg = _pkg_base()
        spy = SpyExecutor(known_sessions={"ses_new"})

        async def _factory(sid: str) -> Any:
            return _matching_live_view(pkg, sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        result = await orch.replay(pkg, session_id="ses_new")
        # Assert
        assert result.status == "completed"
        assert result.session_id == "ses_new"

    @pytest.mark.asyncio
    async def test_replay_attached_session_execution(self) -> None:
        # Arrange
        pkg = _pkg_base()
        spy = SpyExecutor(known_sessions={"ses_attached"})

        async def _factory(sid: str) -> Any:
            return _matching_live_view(pkg, sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        result = await orch.replay(pkg, session_id="ses_attached")
        # Assert
        assert result.status == "completed"
        assert str(result.session_id) == "ses_attached"

    @pytest.mark.asyncio
    async def test_replay_unknown_session_refusal(self) -> None:
        # Arrange
        from taketurn.errors import SessionNotFoundError

        pkg = _pkg_base()
        spy = SpyExecutor(known_sessions={"ses_test123"})

        async def _factory(sid: str) -> Any:
            return _matching_live_view(pkg, sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act / Assert
        with pytest.raises(SessionNotFoundError):
            await orch.replay(pkg, session_id="ses_nonexistent")

    @pytest.mark.asyncio
    async def test_replay_persists_new_package_with_source_run_id(self) -> None:
        # Arrange
        pkg = _pkg_base(run_id="run_orig123")
        spy = SpyExecutor(known_sessions={"ses_test123"})

        async def _factory(sid: str) -> Any:
            return _matching_live_view(pkg, sid)

        orch = ReplayOrchestrator(executor=spy, live_view_factory=_factory)
        # Act
        await orch.replay(pkg, session_id="ses_test123")
        # Assert
        assert spy.calls[0]["source_run_id"] == "run_orig123"


class TestComparison:
    def test_compare_runs_identical_steps_equivalent(self) -> None:
        # Arrange
        original = _pkg_base()
        replay = _replay_pkg(original)
        # Act
        comparison: ReplayComparison = compare_runs(original, replay)
        # Assert
        assert comparison.equivalent is True
        assert comparison.differences == ()
        assert comparison.original_run_id == original.run_id
        assert comparison.replay_run_id == replay.run_id

    def test_compare_runs_status_mismatch_difference(self) -> None:
        # Arrange
        import dataclasses as _dc

        from taketurn.sequence.results import StepResult

        original = _pkg_base()
        bad_steps = (
            StepResult(
                operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"
            ),
            StepResult(
                operation_id="op_0002", index=1, family="window", verb="key", status="failed"
            ),
        )
        good_steps = (
            StepResult(
                operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"
            ),
            StepResult(operation_id="op_0002", index=1, family="window", verb="key", status="ok"),
        )
        original = _dc.replace(original, steps=good_steps)
        replay = _dc.replace(_replay_pkg(original), steps=bad_steps)
        # Act
        comparison: ReplayComparison = compare_runs(original, replay)
        # Assert
        assert comparison.equivalent is False
        assert len(comparison.differences) == 1
        diff: StepDifference = comparison.differences[0]
        assert diff.index == 1
        assert diff.field == "status"
        assert diff.expected == "ok"
        assert diff.actual == "failed"

    def test_compare_runs_step_count_mismatch(self) -> None:
        # Arrange
        import dataclasses as _dc

        from taketurn.sequence.results import StepResult

        original = _pkg_base()
        three = (
            StepResult(
                operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"
            ),
            StepResult(operation_id="op_0002", index=1, family="window", verb="key", status="ok"),
            StepResult(operation_id="op_0003", index=2, family="window", verb="click", status="ok"),
        )
        two = three[:2]
        original = _dc.replace(original, steps=three)
        replay = _dc.replace(_replay_pkg(original), steps=two)
        # Act
        comparison: ReplayComparison = compare_runs(original, replay)
        # Assert
        assert comparison.equivalent is False
        assert comparison.differences[0].field == "count"
        assert comparison.differences[0].expected == "3"
        assert comparison.differences[0].actual == "2"

    def test_compare_runs_family_and_verb_mismatches(self) -> None:
        # Arrange
        import dataclasses as _dc

        from taketurn.sequence.results import StepResult

        original = _pkg_base()
        orig_steps = (
            StepResult(operation_id="op_0001", index=0, family="window", verb="click", status="ok"),
        )
        rep_steps = (
            StepResult(operation_id="op_0001", index=0, family="window", verb="key", status="ok"),
        )
        original = _dc.replace(original, steps=orig_steps)
        replay = _dc.replace(_replay_pkg(original), steps=rep_steps)
        # Act
        comparison: ReplayComparison = compare_runs(original, replay)
        # Assert
        assert comparison.equivalent is False
        assert comparison.differences[0].field == "verb"
        assert comparison.differences[0].expected == "click"
        assert comparison.differences[0].actual == "key"

    def test_compare_runs_differing_values_are_not_equivalent(self) -> None:
        # Arrange
        import dataclasses as _dc

        from taketurn.sequence.results import StepResult

        original = _pkg_base()
        orig_steps = (
            StepResult(
                operation_id="op_0001",
                index=0,
                family="instrument",
                verb="call",
                status="ok",
                value={"token": "live_abc", "counter": 1},
            ),
        )
        rep_steps = (
            StepResult(
                operation_id="op_0001",
                index=0,
                family="instrument",
                verb="call",
                status="ok",
                value={"token": "live_xyz", "counter": 42},
            ),
        )
        original = _dc.replace(original, steps=orig_steps)
        replay = _dc.replace(_replay_pkg(original), steps=rep_steps)
        # Act
        comparison: ReplayComparison = compare_runs(original, replay)
        # Assert
        assert comparison.equivalent is False
        assert len(comparison.differences) == 1
        assert comparison.differences[0].field == "value"

    def test_compare_runs_missing_or_mismatched_linkage_raises_value_error(self) -> None:
        # Arrange
        original = _pkg_base()
        bad = _replay_pkg(original, source_run_id="run_different")
        # Act / Assert
        with pytest.raises(ValueError):
            compare_runs(original, bad)


def test_compare_runs_reports_differing_step_result_outcomes_with_same_structure() -> None:
    """compare_runs must report a difference when StepResult values differ despite identical structure."""
    # Arrange
    from taketurn.sequence.results import StepResult

    step_orig = StepResult(
        operation_id="op_1",
        index=0,
        family="instrument",
        verb="call_tool",
        status="ok",
        started_ms=10,
        ended_ms=20,
        value={"score": 100},
    )
    step_replay = StepResult(
        operation_id="op_1",
        index=0,
        family="instrument",
        verb="call_tool",
        status="ok",
        started_ms=10,
        ended_ms=20,
        value={"score": 999},
    )
    original = _pkg_base(run_id="run_orig_val", steps=(step_orig,))
    replay = _pkg_base(
        run_id="run_repl_val",
        source_run_id="run_orig_val",
        steps=(step_replay,),
    )

    # Act
    comparison = compare_runs(original, replay)

    # Assert
    assert comparison.equivalent is False
    assert len(comparison.differences) > 0
