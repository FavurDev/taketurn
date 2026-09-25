"""Red-phase unit tests for the InteractionBuilder recorders (Task 5, AC-5.1..AC-5.5, AC-5.8)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from taketurn.errors import NestedCaptureError, SessionNotFoundError
from taketurn.models import SessionId
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.model import Operation
from taketurn.timing import OperationTiming
from taketurn.window.target._session import WindowSessionTarget

_WINDOW_CONTROL_VERBS = {
    "key",
    "key_down",
    "key_up",
    "type_text",
    "hotkey",
    "click",
    "double_click",
    "move",
    "pointer_down",
    "pointer_up",
    "drag",
    "scroll",
}


class TestMixedCaptureInertness:
    """Mixed capture returns sequential QueueAcks with zero side effects (VC-1.5, AC-5.1)."""

    def test_mixed_capture_inertness_and_queue_acks(self, tmp_path: Path) -> None:
        from taketurn import TakeTurn
        from tests.fixtures.fake_target import FakeTarget

        tt = TakeTurn(storage_root=tmp_path)
        try:
            target = FakeTarget()
            sid = tt.sessions.create(target)
            with tt.interact(sid) as builder:
                ack1 = builder.window.click(at={"x": 100, "y": 200}, before_ms=50)
                ack2 = builder.wait(duration_ms=150)
                ack3 = builder.observe.screenshot(label="test_shot")
                ack4 = builder.instrument.call("echo", {"msg": "hi"}, timeout_ms=3000)
                ack5 = builder.instrument.read("app://state/config")

                acks = [ack1, ack2, ack3, ack4, ack5]
                for index, ack in enumerate(acks, start=1):
                    assert ack.queued is True
                    assert ack.operation_id == f"op_{index:04d}"
                    assert ack.position == index
                assert len({ack.interaction_id for ack in acks}) == 1
                assert re.fullmatch(r"int_[0-9a-f]{12}", acks[0].interaction_id) is not None

                # Zero side effects before run(): no target dispatch, no storage write.
                assert target.call_log == []
                assert target.release_count == 0
                runs_dir = tmp_path / "runs"
                assert not runs_dir.exists() or list(runs_dir.iterdir()) == []
        finally:
            tt.shutdown()

    def test_capture_is_inert_against_fake_adapter(self) -> None:
        sid = SessionId("sess_inert_adapter")
        builder = InteractionBuilder(session_id=sid)
        builder.window.click(at={"x": 1, "y": 2})
        builder.window.type_text("hello")
        builder.observe.screenshot()
        builder.instrument.call("tool", {"a": 1})
        builder.wait(10)
        # Capture never touches any adapter, provider, or clock; the only state
        # accumulated is the builder's own inert operation buffer.
        interaction = builder.run()
        assert len(interaction.operations) == 5
        assert all(isinstance(op, Operation) for op in interaction.operations)


class TestValidationRejections:
    """Invalid recorder arguments raise before anything is queued (AC-5.2)."""

    def _builder(self) -> InteractionBuilder:
        return InteractionBuilder(session_id=SessionId("sess_val"))

    def test_negative_before_ms_rejected(self) -> None:
        builder = self._builder()
        with pytest.raises(ValueError, match="before_ms"):
            builder.window.key("a", before_ms=-10)

    def test_negative_after_ms_rejected(self) -> None:
        builder = self._builder()
        with pytest.raises(ValueError, match="after_ms"):
            builder.wait(50, after_ms=-5)

    def test_non_int_coordinate_rejected(self) -> None:
        builder = self._builder()
        with pytest.raises(ValueError, match="x"):
            builder.window.click(at={"x": "100", "y": 200})

    def test_bool_coordinate_rejected(self) -> None:
        builder = self._builder()
        with pytest.raises(ValueError, match="y"):
            builder.window.click(at={"x": 100, "y": True})

    def test_empty_key_rejected(self) -> None:
        builder = self._builder()
        with pytest.raises(ValueError, match="key"):
            builder.window.key("")

    def test_non_json_args_rejected(self) -> None:
        builder = self._builder()
        with pytest.raises(ValueError):
            builder.instrument.call("tool", {"bad": object()})

    def test_nothing_appended_after_failures(self) -> None:
        builder = self._builder()
        attempts: tuple[Callable[[], object], ...] = (
            lambda: builder.window.key("a", before_ms=-1),
            lambda: builder.window.click(at={"x": "1", "y": 2}),
            lambda: builder.wait(-5),
        )
        for attempt in attempts:
            with pytest.raises(ValueError):
                attempt()
        interaction = builder.run()
        assert interaction.operations == ()


class TestHoldExpansions:
    """hold_key/hold_button expand to down/wait/up triples tagged origin='hold' (AC-5.3)."""

    def test_hold_key_expands_to_triple(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_hold"))
        acks = builder.hold_key("ctrl", duration_ms=200)
        assert len(acks) == 3
        interaction = builder.run()
        ops = interaction.operations
        assert len(ops) == 3
        assert (ops[0].family, ops[0].verb) == ("window", "key_down")
        assert (ops[1].family, ops[1].verb) == ("timing", "wait")
        assert (ops[1].args["duration_ms"]) == 200
        assert (ops[2].family, ops[2].verb) == ("window", "key_up")
        assert all(op.origin == "hold" for op in ops)
        assert [op.operation_id for op in ops] == ["op_0001", "op_0002", "op_0003"]

    def test_hold_button_expands_to_triple(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_hold_btn"))
        acks = builder.hold_button("left", duration_ms=400, at={"x": 50, "y": 50})
        assert len(acks) == 3
        interaction = builder.run()
        ops = interaction.operations
        assert (ops[0].family, ops[0].verb) == ("window", "pointer_down")
        assert (ops[2].family, ops[2].verb) == ("window", "pointer_up")
        assert all(op.origin == "hold" for op in ops)
        assert [op.operation_id for op in ops] == ["op_0001", "op_0002", "op_0003"]

    def test_negative_hold_duration_rejected(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_hold_neg"))
        with pytest.raises(ValueError, match="duration_ms"):
            builder.hold_key("ctrl", duration_ms=-1)

    def test_hold_expansion_args_isolated(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_hold_iso"))
        at = {"x": 1, "y": 2}
        builder.hold_button("left", duration_ms=10, at=at)
        at["x"] = 999
        interaction = builder.run()
        assert interaction.operations[0].args["x"] == 1


class TestWindowVerbParity:
    """Builder window verbs match the WindowSessionTarget op table (AC-5.5)."""

    def test_window_verb_parity_with_target(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_parity"))
        builder_verbs = {
            name
            for name in dir(builder.window)
            if not name.startswith("_") and callable(getattr(builder.window, name))
        }
        assert builder_verbs == _WINDOW_CONTROL_VERBS

        target_ops = set(WindowSessionTarget._OP_DESCRIPTORS.keys())
        # Builder 'key' maps to the target's 'key_press' op; the rest are 1:1.
        mapped = {("key_press" if v == "key" else v) for v in builder_verbs}
        assert mapped <= target_ops
        # No window_management verbs leak into the builder surface.
        management_ops = {
            "get_bounds",
            "refresh_bounds",
            "focus_once",
            "is_alive",
            "is_renderable",
            "capture_client_area",
            "grid_cell_bounds",
        }
        assert not (builder_verbs & management_ops)
        assert len(builder_verbs) == 12


class TestBuilderLifecycle:
    """Builder reuse refusal and context-manager semantics."""

    def test_recorder_after_run_raises(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_reuse"))
        builder.wait(1)
        builder.run()
        with pytest.raises(RuntimeError):
            builder.wait(2)

    def test_context_manager_clean_exit_runs(self) -> None:
        with InteractionBuilder(session_id=SessionId("sess_ctx")) as ix:
            ix.wait(5)
        with pytest.raises(RuntimeError):
            ix.wait(6)

    def test_context_manager_exception_discards(self) -> None:
        with pytest.raises(RuntimeError, match="boom"):
            with InteractionBuilder(session_id=SessionId("sess_ctx_err")) as ix:
                ix.wait(5)
                raise RuntimeError("boom")
        with pytest.raises(RuntimeError):
            ix.wait(6)

    def test_run_returns_frozen_snapshot(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_snap"))
        builder.wait(5)
        interaction = builder.run()
        with pytest.raises(Exception):
            interaction.operations[0].verb = "scroll"  # type: ignore[misc]


class TestFacadeInteractWiring:
    """tt.interact wiring and session resolution (AC-5.8)."""

    def test_interact_unknown_session_raises_tt080(self, tmp_path: object) -> None:
        from pathlib import Path

        from taketurn import TakeTurn

        root = tmp_path if isinstance(tmp_path, Path) else Path(str(tmp_path))
        tt = TakeTurn(storage_root=root)
        try:
            with pytest.raises(SessionNotFoundError):
                tt.interact(SessionId("nonexistent"))
        finally:
            tt.shutdown()

    def test_interact_valid_session_returns_builder(self, tmp_path: object) -> None:
        from pathlib import Path

        from taketurn import TakeTurn

        root = tmp_path if isinstance(tmp_path, Path) else Path(str(tmp_path))
        tt = TakeTurn(storage_root=root)
        try:
            from tests.fixtures.fake_target import FakeTarget

            sid = tt.sessions.create(FakeTarget())
            with tt.interact(sid, max_steps=100) as ix:
                ack = ix.wait(10)
                assert ack.operation_id == "op_0001"
            # Guard entry removed after clean exit: a new builder opens.
            with tt.interact(sid) as ix2:
                ix2.wait(1)
        finally:
            tt.shutdown()

    def test_interact_nested_capture_raises_tt122(self, tmp_path: object) -> None:
        from pathlib import Path

        from taketurn import TakeTurn

        root = tmp_path if isinstance(tmp_path, Path) else Path(str(tmp_path))
        tt = TakeTurn(storage_root=root)
        try:
            from tests.fixtures.fake_target import FakeTarget

            sid = tt.sessions.create(FakeTarget())
            with tt.interact(sid) as first:
                first.wait(1)
                with pytest.raises(NestedCaptureError) as exc_info:
                    tt.interact(sid)
                assert exc_info.value.code == "TT-122"
                # Existing builder unaffected.
                first.wait(2)
        finally:
            tt.shutdown()

    def test_interact_invalid_limits_raise_valueerror(self, tmp_path: object) -> None:
        from pathlib import Path

        from taketurn import TakeTurn

        root = tmp_path if isinstance(tmp_path, Path) else Path(str(tmp_path))
        tt = TakeTurn(storage_root=root)
        try:
            from tests.fixtures.fake_target import FakeTarget

            sid = tt.sessions.create(FakeTarget())
            with pytest.raises(ValueError, match="max_steps"):
                tt.interact(sid, max_steps=0)
        finally:
            tt.shutdown()


class TestArgsMappingShape:
    """Recorder args are JSON-compatible frozen mappings."""

    def test_window_click_args_shape(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_shape"))
        builder.window.click(at={"x": 3, "y": 4}, button="right")
        interaction = builder.run()
        args: Mapping[str, object] = interaction.operations[0].args
        assert args["x"] == 3
        assert args["y"] == 4
        assert args["button"] == "right"

    def test_instrument_call_args_shape(self) -> None:
        builder = InteractionBuilder(session_id=SessionId("sess_shape2"))
        builder.instrument.call("echo", {"msg": "hi"}, timeout_ms=3000)
        interaction = builder.run()
        op = interaction.operations[0]
        assert op.family == "instrument"
        assert op.verb == "call"
        assert op.args["name"] == "echo"
        assert op.args["arguments"] == {"msg": "hi"}
        assert op.timing.timeout_ms == 3000


class TestHoldExpansion:
    """Task 3 hold expansion triples with origin='hold' (AC-1 + edges)."""

    def test_hold_key_expansion_triple(self) -> None:
        # Arrange
        builder = InteractionBuilder(session_id=SessionId("sess_hold"))
        # Act
        acks = builder.hold_key("shift", 300)
        # Assert
        assert [a.operation_id for a in acks] == ["op_0001", "op_0002", "op_0003"]
        assert [a.position for a in acks] == [1, 2, 3]
        interaction = builder.run()
        assert len(interaction.operations) == 3
        assert interaction.operations[0].verb == "key_down"
        assert dict(interaction.operations[0].args) == {"key": "shift"}
        assert interaction.operations[0].origin == "hold"
        assert interaction.operations[1].verb == "wait"
        assert dict(interaction.operations[1].args) == {"duration_ms": 300}
        assert interaction.operations[1].origin == "hold"
        assert interaction.operations[2].verb == "key_up"
        assert dict(interaction.operations[2].args) == {"key": "shift"}
        assert interaction.operations[2].origin == "hold"
        assert all(op.timing == OperationTiming() for op in interaction.operations)

    def test_hold_button_expansion_triple_with_coordinates(self) -> None:
        # Arrange
        builder = InteractionBuilder(session_id=SessionId("sess_hold"))
        # Act
        acks = builder.hold_button("left", 200, at={"x": 150, "y": 250})
        # Assert
        assert [a.position for a in acks] == [1, 2, 3]
        interaction = builder.run()
        assert interaction.operations[0].verb == "pointer_down"
        assert dict(interaction.operations[0].args) == {"button": "left", "x": 150, "y": 250}
        assert interaction.operations[0].origin == "hold"
        assert interaction.operations[1].verb == "wait"
        assert dict(interaction.operations[1].args) == {"duration_ms": 200}
        assert interaction.operations[1].origin == "hold"
        assert interaction.operations[2].verb == "pointer_up"
        assert dict(interaction.operations[2].args) == {"button": "left", "x": 150, "y": 250}
        assert interaction.operations[2].origin == "hold"

    def test_hold_key_zero_duration(self) -> None:
        # Arrange
        builder = InteractionBuilder(session_id=SessionId("sess_hold"))
        # Act
        builder.hold_key("alt", 0)
        # Assert
        interaction = builder.run()
        assert interaction.operations[1].verb == "wait"
        assert dict(interaction.operations[1].args) == {"duration_ms": 0}
        assert interaction.operations[1].origin == "hold"
        assert len(interaction.operations) == 3

    def test_hold_button_without_coordinates(self) -> None:
        # Arrange
        builder = InteractionBuilder(session_id=SessionId("sess_hold"))
        # Act
        builder.hold_button("right", 100, at=None)
        # Assert
        interaction = builder.run()
        assert interaction.operations[0].verb == "pointer_down"
        assert dict(interaction.operations[0].args) == {"button": "right"}
        assert "x" not in dict(interaction.operations[0].args)
        assert interaction.operations[2].verb == "pointer_up"
        assert dict(interaction.operations[2].args) == {"button": "right"}
        assert "y" not in dict(interaction.operations[2].args)
