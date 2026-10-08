"""Gauntlet 2431d1eb R8: emitter snapshot attachment test."""

from __future__ import annotations


def test_emitter_emits_window_attach_from_recorded_snapshot() -> None:
    # Arrange
    from taketurn.regression.emitter import GenerationSpec, WindowTarget, emit_module

    spec = GenerationSpec(
        run_id="r1",
        interaction_id="ix1",
        test_name="test_r1",
        session_mode="create",
        targets=[
            WindowTarget(binding_ref="win1", title="App Window", process_id=1234, class_name=None)
        ],
        steps=[],
        expectations=[],
        provenance=[],
    )
    # Act
    source = emit_module(spec)
    # Assert
    assert "tt.window.attach(session_id, title='App Window', process_id=1234)" in source
    assert "class _ReplayTarget" not in source
    # Wave-A emitter fix (D-18..D-24): generated modules must be runnable, so the
    # emitter emits tt.execute(ix.run()) — execute takes a finalized Interaction,
    # not the builder. The snapshot contract asserts the corrected emission.
    assert "tt.interact(session_id" in source and "tt.execute(ix.run())" in source
