"""IT-7.3.2 + UT-7.3.6-7.3.9: replay refusal suites with zero-side-effect proof.

Every refusal test asserts via the spy doubles: zero adapter input events,
zero provider call/read, zero storage writes, interaction lock never acquired.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.errors import (
    InstrumentationSchemaDriftError,
    ReplayBindingError,
    ReplayError,
    SequenceVersionError,
)
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, WindowTargetSnapshot
from taketurn.sequence.results import SequenceResult, StepResult
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.spy_replay_doubles import (
    SpyConcurrencyCoordinator,
    SpyInstrumentationProvider,
)


def _seed_window_package(
    tmp_path: Path,
    run_id: str,
    spy: SpyInstrumentationProvider,
    target_key: str,
) -> StorageManager:
    """Seed a window-click package carrying the spy's binding fingerprints.

    Args:
        tmp_path: Pytest temporary directory hosting the store.
        run_id: Run identifier for the seeded package.
        spy: Provider spy supplying binding fingerprints.
        target_key: Window target key recorded in the snapshot.

    Returns:
        StorageManager rooted at the seeded store.
    """
    # Arrange: mirror the green runs-facade seed, plus binding + window target.
    interaction = Interaction(
        interaction_id="int_5eed000100aa",
        session_id="ses_seed_0001",  # type: ignore[arg-type]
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
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    result = SequenceResult(
        interaction_id="int_5eed000100aa",
        run_id=run_id,
        session_id="ses_seed_0001",  # type: ignore[arg-type]
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001",
                index=0,
                family="window",
                verb="click",
                status="ok",
                started_ms=10,
                ended_ms=40,
            ),
        ),
        failing_operation_id=None,
        failing_index=None,
    )
    window_target = WindowTargetSnapshot(
        target_key=target_key,
        title="Seed Window",
        client_width=800,
        client_height=600,
    )
    package = PackageBuilder.build(
        interaction,
        result,
        "2026-10-03T12:00:00+00:00",
        bindings=(spy.snapshot_binding(),),
        window_target=window_target,
        ended_utc="2026-10-03T12:00:05+00:00",
    )
    store = StorageManager(tmp_path / "store")
    RunPackageWriter(store).write(package, EvidencePolicy(retention="always"))
    return store


def _run_dirs(store: StorageManager) -> set[str]:
    """Return the set of persisted run directories.

    Args:
        store: Storage manager to inspect.

    Returns:
        Set of run directory names under the runs prefix.
    """
    return set(store.list_json("runs"))


def _assert_zero_side_effects(
    target: FakeTarget,
    spy: SpyInstrumentationProvider,
    coordinator: SpyConcurrencyCoordinator,
    store: StorageManager,
    before: set[str],
) -> None:
    """Assert the refusal produced zero adapter/provider/storage/lock effects.

    Args:
        target: Fake session target whose call log must stay empty.
        spy: Provider spy whose call/read counts must stay zero.
        coordinator: Coordinator spy whose lock must stay unacquired.
        store: Storage manager whose run set must be unchanged.
        before: Run directory set captured before the refusal attempt.
    """
    assert len(target.call_log) == 0
    assert spy.call_tool_count == 0
    assert spy.read_resource_count == 0
    assert len(spy.call_log) == 0
    coordinator.assert_never_acquired()
    assert _run_dirs(store) == before


def test_replay_schema_drift_refusal_zero_tool_calls(tmp_path: Path) -> None:
    """IT-7.3.2: drifted MCP tool schema refuses with TT-142 and zero tool calls."""
    # Arrange: seed with the spy's fingerprints, attach a fresh spy, then drift it.
    run_id = "run_bbbbbbbb7002"
    seed_spy = SpyInstrumentationProvider("mcp", "fixture")
    _seed_window_package(tmp_path, run_id, seed_spy, "target_drift_732")
    coordinator = SpyConcurrencyCoordinator()
    store = StorageManager(tmp_path / "store")
    tt = TakeTurn(storage_root=tmp_path / "store", coordinator=coordinator)
    try:
        target = FakeTarget(target_key="target_drift_732")
        session_id = tt.sessions.create(target)
        live_spy = SpyInstrumentationProvider("mcp", "fixture")
        tt.instrument.attach_mcp(session_id, provider=live_spy)
        live_spy.mutate_echo_schema()
        # Baseline: attach_mcp legitimately takes the coordinator lock once
        # during setup; the refusal itself must acquire nothing further.
        coordinator.lock_acquisitions = 0
        before = _run_dirs(store)

        # Act: replay must refuse with TT-142 naming the drifted echo tool.
        with pytest.raises(InstrumentationSchemaDriftError) as exc_info:
            tt.runs.replay(run_id, session_id=session_id)

        # Assert: TT-142 with drift items, discovery ran, zero side effects.
        assert exc_info.value.code == "TT-142"
        assert len(exc_info.value.drift_items) == 1
        item = exc_info.value.drift_items[0]
        assert item.subject_name == "echo"
        assert item.expected != item.actual
        assert "echo" in str(exc_info.value)
        assert live_spy.list_tools_count >= 1
        _assert_zero_side_effects(target, live_spy, coordinator, store, before)
    finally:
        tt.shutdown(timeout_s=5.0)


@pytest.mark.parametrize(
    "refusal_mode",
    ["version_refusal", "binding_refusal", "schema_drift"],
)
def test_replay_refusal_zero_side_effects(tmp_path: Path, refusal_mode: str) -> None:
    """UT-7.3.6-7.3.9: each refusal mode raises and leaves zero side effects."""
    # Arrange: seed a bound package, then break exactly one preflight stage.
    mode_ids = {
        "version_refusal": "run_d00000000701",
        "binding_refusal": "run_d00000000702",
        "schema_drift": "run_d00000000703",
    }
    run_id = mode_ids[refusal_mode]
    seed_spy = SpyInstrumentationProvider("mcp", "fixture")
    target_key = "target_refuse_" + refusal_mode
    _seed_window_package(tmp_path, run_id, seed_spy, target_key)
    coordinator = SpyConcurrencyCoordinator()
    store = StorageManager(tmp_path / "store")
    tt = TakeTurn(storage_root=tmp_path / "store", coordinator=coordinator)
    try:
        target = FakeTarget(target_key=target_key)
        session_id = tt.sessions.create(target)
        live_spy = SpyInstrumentationProvider("mcp", "fixture")
        if refusal_mode == "version_refusal":
            manifest_path = tmp_path / "store" / "runs" / run_id / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["package_schema_version"] = 999
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        elif refusal_mode == "binding_refusal":
            pass
        else:
            tt.instrument.attach_mcp(session_id, provider=live_spy)
            live_spy.mutate_echo_schema()
        # Baseline: attach_mcp legitimately takes the coordinator lock once
        # during setup; the refusal itself must acquire nothing further.
        coordinator.lock_acquisitions = 0
        before = _run_dirs(store)

        # Act + Assert: the expected refusal code, then zero side effects.
        if refusal_mode == "version_refusal":
            with pytest.raises(SequenceVersionError) as exc_version:
                tt.runs.replay(run_id, session_id=session_id)
            assert exc_version.value.code == "TT-140"
            assert isinstance(exc_version.value, ReplayError)
        elif refusal_mode == "binding_refusal":
            with pytest.raises(ReplayBindingError) as exc_binding:
                tt.runs.replay(run_id, session_id=session_id)
            assert exc_binding.value.code == "TT-143"
            assert exc_binding.value.kind == "instrument_binding"
            assert isinstance(exc_binding.value, ReplayError)
        else:
            with pytest.raises(InstrumentationSchemaDriftError) as exc_drift:
                tt.runs.replay(run_id, session_id=session_id)
            assert exc_drift.value.code == "TT-142"
            assert isinstance(exc_drift.value, ReplayError)
        _assert_zero_side_effects(target, live_spy, coordinator, store, before)
    finally:
        tt.shutdown(timeout_s=5.0)
