"""IT-7.4.2: headless pre-flight schema drift refusal with zero dispatches.

Seeds a valid run package carrying v1 fingerprints, mutates the live
provider's echo schema, and proves replay raises
InstrumentationSchemaDriftError (TT-142) pre-flight with zero adapter
inputs, zero provider calls/reads, and zero storage writes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.errors import InstrumentationSchemaDriftError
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
    SpyWindowAdapter,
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
    # Arrange: mirror the Sprint 3 drift seed, plus binding + window target.
    interaction = Interaction(
        interaction_id="int_5eed000200aa",
        session_id="ses_seed_0002",  # type: ignore[arg-type]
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
        interaction_id="int_5eed000200aa",
        run_id=run_id,
        session_id="ses_seed_0002",  # type: ignore[arg-type]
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
        "2026-10-04T12:00:00+00:00",
        bindings=(spy.snapshot_binding(),),
        window_target=window_target,
        ended_utc="2026-10-04T12:00:05+00:00",
    )
    store = StorageManager(tmp_path / "store")
    RunPackageWriter(store).write(package, EvidencePolicy(retention="always"))
    return store


def test_it742_drift_refusal_raises_tt142_with_zero_dispatches(tmp_path: Path) -> None:
    # Arrange: seed with the spy's fingerprints, then drift the live provider.
    run_id = "run_c00000000742"
    seed_spy = SpyInstrumentationProvider("mcp", "fixture")
    stored_binding = seed_spy.snapshot_binding()
    stored_fp = next(t.fingerprint for t in stored_binding.tools if t.name == "echo")
    _seed_window_package(tmp_path, run_id, seed_spy, "target_drift_742")
    coordinator = SpyConcurrencyCoordinator()
    store = StorageManager(tmp_path / "store")
    spy_adapter = SpyWindowAdapter()
    tt = TakeTurn(storage_root=tmp_path / "store", coordinator=coordinator)
    try:
        target = FakeTarget(target_key="target_drift_742")
        replay_handle = tt.open(target)
        live_spy = SpyInstrumentationProvider("mcp", "fixture")
        tt.instrument.attach_mcp(replay_handle.session_id, provider=live_spy)
        live_spy.mutate_echo_schema()
        live_fp = next(t.fingerprint for t in live_spy.snapshot_binding().tools if t.name == "echo")
        assert live_fp != stored_fp
        spy_adapter.input_count = 0
        spy_adapter.dispatch_events = []
        live_spy.call_tool_count = 0
        live_spy.read_resource_count = 0
        live_spy.call_log = []
        # Baseline: attach_mcp legitimately takes the coordinator lock once
        # during setup; the refusal itself must acquire nothing further.
        coordinator.lock_acquisitions = 0
        before = set(store.list_json("runs"))

        # Act: replay must refuse pre-flight with TT-142.
        with pytest.raises(InstrumentationSchemaDriftError) as exc_info:
            tt.runs.replay(run_id, session_id=replay_handle.session_id)

        # Assert: TT-142 diagnostics plus zero side effects across all spies.
        exc = exc_info.value
        assert exc.code == "TT-142"
        assert len(exc.drift_items) == 1
        item = exc.drift_items[0]
        assert item.subject_name == "echo"
        assert item.expected != item.actual
        assert item.expected == stored_fp
        assert item.actual == live_fp
        assert "echo" in str(exc)
        assert live_spy.list_tools_count >= 1
        spy_adapter.assert_zero_inputs()
        assert spy_adapter.input_count == 0
        assert len(spy_adapter.dispatch_events) == 0
        assert live_spy.call_tool_count == 0
        assert live_spy.read_resource_count == 0
        assert len(live_spy.call_log) == 0
        live_spy.assert_zero_calls_or_reads()
        coordinator.assert_never_acquired()
        assert set(store.list_json("runs")) == before
    finally:
        replay_handle.close()
        tt.shutdown(timeout_s=5.0)
