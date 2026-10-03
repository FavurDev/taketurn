"""IT-7.3.1 + IT-7.3.3: headless replay equivalence over seeded packages.

Seeds mixed window+MCP / window+TTIC packages with PackageBuilder (real codec),
replays via tt.runs.replay into a new or attached session, and asserts
tt.runs.compare equivalence. Headless: FakeTarget + async spy providers only.
"""

from __future__ import annotations

from pathlib import Path

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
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


def _seed_mixed_package(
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


def test_replay_mixed_window_and_mcp_equivalence(tmp_path: Path) -> None:
    """IT-7.3.1: mixed window+MCP package replays equivalent into a new session."""
    # Arrange: seed with one spy instance, replay with a fresh identical one.
    run_id = "run_aaaaaaaa7001"
    seed_spy = SpyInstrumentationProvider("mcp", "fixture")
    _seed_mixed_package(tmp_path, run_id, seed_spy, "target_mixed_731")
    coordinator = SpyConcurrencyCoordinator()
    tt = TakeTurn(storage_root=tmp_path / "store", coordinator=coordinator)
    try:
        target = FakeTarget(target_key="target_mixed_731")
        session_id = tt.sessions.create(target)
        replay_spy = SpyInstrumentationProvider("mcp", "fixture")
        tt.instrument.attach_mcp(session_id, provider=replay_spy)

        # Act: replay into the new session, then compare against the original.
        result = tt.runs.replay(run_id, session_id=session_id)
        comparison = tt.runs.compare(run_id, result.run_id)

        # Assert: fresh replay id linked to the source, equivalent, real execution.
        assert result.status == "completed"
        assert result.source_run_id == run_id
        assert result.run_id != run_id
        assert comparison.equivalent is True
        assert len(comparison.differences) == 0
        assert len(target.call_log) == 1
        assert replay_spy.call_tool_count == 0
        assert replay_spy.read_resource_count == 0
    finally:
        tt.shutdown(timeout_s=5.0)


def test_replay_ttic_attached_session_equivalence(tmp_path: Path) -> None:
    """IT-7.3.3: TTIC-bound package replays equivalent into an attached session."""
    # Arrange: seed with a TTIC spy, attach an existing session, bind a fresh spy.
    from taketurn.instrument.models import ProviderHandshake

    run_id = "run_aaaaaaaa7003"
    seed_spy = SpyInstrumentationProvider("ttic", "ttic-fixture")
    _seed_mixed_package(tmp_path, run_id, seed_spy, "target_ttic_733")
    coordinator = SpyConcurrencyCoordinator()
    tt = TakeTurn(storage_root=tmp_path / "store", coordinator=coordinator)
    try:
        target = FakeTarget(target_key="target_ttic_733")
        session_id = tt.sessions.attach(target)
        replay_spy = SpyInstrumentationProvider("ttic", "ttic-fixture")
        handshake = ProviderHandshake(provider_kind="ttic", protocol_version="ttic/1")
        tt._instrument._service.bindings.bind(session_id, "ttic", replay_spy, handshake)

        # Act: replay into the attached session and compare.
        result = tt.runs.replay(run_id, session_id=session_id)
        comparison = tt.runs.compare(run_id, result.run_id)

        # Assert: replay links to the source run and compares equivalent.
        assert result.status == "completed"
        assert result.source_run_id == run_id
        assert comparison.equivalent is True
        assert len(comparison.differences) == 0
        assert len(target.call_log) == 1
        assert replay_spy.call_tool_count == 0
    finally:
        tt.shutdown(timeout_s=5.0)
