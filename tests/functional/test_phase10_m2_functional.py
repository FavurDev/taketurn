"""M2 functional suite (Phase 10 Sprint 2 Task 6).

FT-10.2.1: the workflow_6 sequence and workflow_7 replay carrier flows,
driven headlessly through the public facade, produce unchanged
SequenceResult outcomes after the remediation. Unlike the existing
demo-carrier suites (which assert carrier stdout), this suite asserts at
the SequenceResult-object level: statuses, failing ids, per-step
outcomes, and replay equivalence.
"""

from __future__ import annotations

from pathlib import Path

from taketurn import TakeTurn
from taketurn.sequence.model import EvidencePolicy
from tests.fixtures.fake_target import FakeTarget


def test_ft_10_2_1_sequence_and_replay_outcomes_unchanged(tmp_path: Path) -> None:
    # Arrange: facade over an isolated storage root (mirrors both carriers).
    tt = TakeTurn(storage_root=tmp_path)
    try:
        # Act: workflow_6 flow — capture and execute a click/type sequence.
        handle_1 = tt.open(FakeTarget())
        try:
            builder_1 = handle_1.interact()
            builder_1.window.click(at={"x": 40, "y": 40}, button="left")
            builder_1.window.type_text("TakeTurn sequence demo")
            interaction_1 = builder_1.run()
            result_1 = handle_1.execute(interaction_1)
        finally:
            handle_1.close()
        # Assert: unchanged completed SequenceResult outcome.
        assert result_1.status == "completed"
        assert result_1.failing_operation_id is None
        assert len(result_1.steps) == 2
        assert [step.status for step in result_1.steps] == ["ok", "ok"]

        # Act: workflow_7 flow — record, then replay into a fresh session.
        handle_2 = tt.open(FakeTarget())
        try:
            # Default retention is on_failure, which skips persisting
            # completed runs; request always-retention so the recorded run
            # is listable/loadable for the replay half below.
            builder_2 = handle_2.interact(evidence=EvidencePolicy(retention="always"))
            builder_2.window.click(at={"x": 50, "y": 50}, button="left")
            builder_2.window.type_text("TakeTurn replay proof")
            builder_2.wait(50)
            interaction_2 = builder_2.run()
            result_2 = handle_2.execute(interaction_2)
            recorded_run_id = result_2.run_id
        finally:
            handle_2.close()
        assert result_2.status == "completed"
        summaries = tt.runs.list()
        assert any(summary.run_id == recorded_run_id for summary in summaries)
        loaded = tt.runs.load(recorded_run_id)
        assert loaded.package_schema_version == 1

        handle_3 = tt.open(FakeTarget())
        try:
            replay_result = tt.runs.replay(recorded_run_id, session_id=handle_3.session_id)
        finally:
            handle_3.close()
        # Assert: replay completes and compares equivalent (AC-7 carriers green).
        assert replay_result.status == "completed"
        assert replay_result.failing_operation_id is None
        comparison = tt.runs.compare(recorded_run_id, replay_result.run_id)
        assert comparison.equivalent is True
        assert tuple(comparison.differences) == ()
    finally:
        tt.shutdown()
