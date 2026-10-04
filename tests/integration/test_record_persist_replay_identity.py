"""Record-to-persist-to-load-to-replay identity invariant (Phase 8 Sprint 1 Task 6, AC-9).

Headless, deterministic, AAA-structured; FakeTarget + spy providers only.
"""

from __future__ import annotations

from pathlib import Path

from taketurn import TakeTurn
from taketurn.sequence.model import EvidencePolicy
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


def test_record_persist_load_replay_identity_invariant(tmp_path: Path) -> None:
    """AC-9: executed package persisted and reloaded equals the recorded package."""
    # Arrange
    store = tmp_path / "store"
    tt = TakeTurn(storage_root=store)
    try:
        target = FakeTarget(target_key="target_identity_win")
        session_id = tt.sessions.create(target)
        spy = SpyInstrumentationProvider("mcp", "identity_fixture")
        tt.instrument.attach_mcp(session_id, provider=spy)
        builder = tt.interact(session_id, evidence=EvidencePolicy(retention="always"))
        builder.window.click({"x": 15, "y": 25})
        builder.instrument.call("echo", {"text": "hi"}, instrument="mcp")
        interaction = builder.run()
        # Act: execute, then load the persisted package.
        original_result = tt.execute(interaction)
        run_id = original_result.run_id
        loaded_pkg = tt.runs.load(run_id)
        # Assert: load identity across all fields.
        assert loaded_pkg.run_id == run_id
        assert loaded_pkg.status == "completed"
        assert loaded_pkg.interaction_id == original_result.interaction_id
        assert len(loaded_pkg.operations) == len(interaction.operations)
        assert len(loaded_pkg.steps) == len(original_result.steps)
        for pkg_op, int_op in zip(loaded_pkg.operations, interaction.operations, strict=True):
            assert pkg_op.position == int_op.position
            assert pkg_op.family == int_op.family
            assert pkg_op.verb == int_op.verb
            assert pkg_op.args == int_op.args
        for pkg_step, res_step in zip(loaded_pkg.steps, original_result.steps, strict=True):
            assert pkg_step.status == res_step.status
            assert pkg_step.family == res_step.family
            assert pkg_step.verb == res_step.verb
        assert loaded_pkg.limits == interaction.limits
        assert loaded_pkg.evidence == interaction.evidence
        assert loaded_pkg.replay_config.requires_window_target is True
        assert loaded_pkg.bindings == ()
        assert loaded_pkg.replay_config.required_bindings == ()
        # Act: replay into a second compatible session and compare.
        second_target = FakeTarget(target_key="target_identity_win")
        second_session_id = tt.sessions.create(second_target)
        replay_spy = SpyInstrumentationProvider("mcp", "identity_fixture")
        tt.instrument.attach_mcp(second_session_id, provider=replay_spy)
        replay_result = tt.runs.replay(run_id, session_id=second_session_id)
        comparison = tt.runs.compare(run_id, replay_result.run_id)
        # Assert: replay identity.
        assert replay_result.status == "completed"
        assert replay_result.source_run_id == run_id
        assert comparison.equivalent is True
        assert len(comparison.differences) == 0
    finally:
        tt.shutdown(timeout_s=5.0)
