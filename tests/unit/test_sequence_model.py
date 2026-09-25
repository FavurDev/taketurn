"""Red-phase unit tests for the Phase 6 sequence domain models and ID allocator (Task 5, AC-5.6/AC-5.7)."""

from __future__ import annotations

import re

import pytest

from taketurn.sequence.ids import IdAllocator
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    QueueAck,
    RecordingPolicy,
    SequenceLimits,
)


class TestSequenceLimitsValidation:
    """SequenceLimits construction-time validation (AC-5.6)."""

    def test_defaults_construct_cleanly(self) -> None:
        limits = SequenceLimits()
        assert limits.max_steps == 256
        assert limits.max_runtime_ms == 60000

    def test_zero_max_steps_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_steps"):
            SequenceLimits(max_steps=0)

    def test_bool_max_steps_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_steps"):
            SequenceLimits(max_steps=True)  # type: ignore[arg-type]

    def test_negative_max_runtime_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_runtime_ms"):
            SequenceLimits(max_runtime_ms=-1)

    def test_non_int_max_steps_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_steps"):
            SequenceLimits(max_steps="64")  # type: ignore[arg-type]

    def test_frozen_and_slotted(self) -> None:
        limits = SequenceLimits()
        with pytest.raises(Exception):
            limits.max_steps = 10  # type: ignore[misc]
        assert not hasattr(limits, "__dict__")


class TestPolicyValidation:
    """EvidencePolicy and RecordingPolicy construction-time validation (AC-5.6)."""

    def test_evidence_defaults(self) -> None:
        policy = EvidencePolicy()
        assert policy.retention == "on_failure"

    def test_evidence_invalid_retention_rejected(self) -> None:
        with pytest.raises(ValueError, match="retention"):
            EvidencePolicy(retention="invalid")  # type: ignore[arg-type]

    def test_recording_defaults(self) -> None:
        policy = RecordingPolicy()
        assert policy.frames is False
        assert policy.frame_interval_ms == 250
        assert policy.video == "off"
        assert policy.max_frames == 600

    def test_recording_low_frame_interval_rejected(self) -> None:
        with pytest.raises(ValueError, match="frame_interval_ms"):
            RecordingPolicy(frame_interval_ms=50)

    def test_recording_invalid_video_rejected(self) -> None:
        with pytest.raises(ValueError, match="video"):
            RecordingPolicy(video="unknown")  # type: ignore[arg-type]

    def test_recording_zero_max_frames_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_frames"):
            RecordingPolicy(max_frames=0)

    def test_recording_non_bool_frames_rejected(self) -> None:
        with pytest.raises(ValueError, match="frames"):
            RecordingPolicy(frames="yes")  # type: ignore[arg-type]


class TestQueueAck:
    """QueueAck shape and validation."""

    def test_valid_ack(self) -> None:
        ack = QueueAck(interaction_id="int_0123456789ab", operation_id="op_0001", position=1)
        assert ack.queued is True

    def test_zero_position_rejected(self) -> None:
        with pytest.raises(ValueError, match="position"):
            QueueAck(interaction_id="int_0123456789ab", operation_id="op_0001", position=0)


class TestOperationModel:
    """Operation frozen model, verb closure, and arg isolation (AC-5.2/AC-5.6)."""

    def _make_operation(self, **overrides: object) -> Operation:
        from taketurn.timing import OperationTiming

        fields: dict[str, object] = {
            "operation_id": "op_0001",
            "position": 1,
            "family": "window",
            "verb": "click",
            "args": {"x": 10, "y": 20},
            "timing": OperationTiming(),
        }
        fields.update(overrides)
        return Operation(**fields)  # type: ignore[arg-type]

    def test_args_are_deep_copied_and_isolated(self) -> None:
        caller_args = {"x": 10, "nested": {"y": [1, 2]}}
        op = self._make_operation(args=caller_args)
        caller_args["x"] = 999
        caller_args["nested"]["y"].append(3)
        assert op.args["x"] == 10
        nested = op.args["nested"]
        assert isinstance(nested, dict) or hasattr(nested, "keys")
        assert nested["y"] == [1, 2]  # type: ignore[index]

    def test_unknown_window_verb_rejected(self) -> None:
        with pytest.raises(ValueError, match="verb"):
            self._make_operation(verb="teleport")

    def test_unknown_family_rejected(self) -> None:
        with pytest.raises(ValueError, match="family"):
            self._make_operation(family="network")

    def test_bad_operation_id_rejected(self) -> None:
        with pytest.raises(ValueError, match="operation_id"):
            self._make_operation(operation_id="op1")

    def test_frozen(self) -> None:
        op = self._make_operation()
        with pytest.raises(Exception):
            op.verb = "scroll"  # type: ignore[misc]


class TestInteractionModel:
    """Interaction snapshot validation."""

    def test_valid_interaction(self) -> None:
        op = TestOperationModel()._make_operation()
        interaction = Interaction(
            interaction_id="int_0123456789ab",
            session_id="sess_1",
            operations=(op,),
        )
        assert interaction.limits.max_steps == 256
        assert interaction.evidence.retention == "on_failure"

    def test_bad_interaction_id_rejected(self) -> None:
        with pytest.raises(ValueError, match="interaction_id"):
            Interaction(
                interaction_id="int_short",
                session_id="sess_1",
                operations=(),
            )


class TestIdAllocator:
    """IdAllocator ID formats and monotonicity (AC-5.7)."""

    def test_interaction_id_format(self) -> None:
        allocator = IdAllocator()
        int_id = allocator.next_interaction_id()
        assert re.fullmatch(r"int_[0-9a-f]{12}", int_id) is not None

    def test_operation_ids_sequential(self) -> None:
        allocator = IdAllocator()
        op_id1, pos1 = allocator.next_operation_id()
        op_id2, pos2 = allocator.next_operation_id()
        assert op_id1 == "op_0001"
        assert pos1 == 1
        assert op_id2 == "op_0002"
        assert pos2 == 2

    def test_run_id_format(self) -> None:
        allocator = IdAllocator()
        run_id = allocator.new_run_id()
        assert re.fullmatch(r"run_\d{8}T\d{6}Z_[0-9a-f]{6}", run_id) is not None

    def test_independent_allocators_restart_positions(self) -> None:
        a = IdAllocator()
        b = IdAllocator()
        a.next_operation_id()
        op_id, pos = b.next_operation_id()
        assert op_id == "op_0001"
        assert pos == 1
