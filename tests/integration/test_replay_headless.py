"""IT-7.3.1 + IT-7.3.3: headless replay equivalence over seeded packages.

Seeds mixed window+MCP / window+TTIC packages with PackageBuilder (real codec),
replays via tt.runs.replay into a new or attached session, and asserts
tt.runs.compare equivalence. Headless: FakeTarget + async spy providers only.
"""

from __future__ import annotations

from pathlib import Path

from taketurn import TakeTurn
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.run_seed import seed_replay_package
from tests.fixtures.spy_replay_doubles import (
    SpyConcurrencyCoordinator,
    SpyInstrumentationProvider,
)


def test_replay_mixed_window_and_mcp_equivalence(tmp_path: Path) -> None:
    """IT-7.3.1: mixed window+MCP package replays equivalent into a new session."""
    # Arrange: seed with one spy instance, replay with a fresh identical one.
    run_id = "run_aaaaaaaa7001"
    seed_spy = SpyInstrumentationProvider("mcp", "fixture")
    seed_replay_package(tmp_path, run_id, seed_spy, "target_mixed_731")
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
    seed_replay_package(tmp_path, run_id, seed_spy, "target_ttic_733")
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
