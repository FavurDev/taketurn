"""Emitter lifecycle unit tests (Phase 8 Sprint 2 Task 3, green phase).

Verifies session-mode create/attach emission, finally-detach teardown,
retention-always policy, and headless pass/teardown against the existing
emitter surface in src/taketurn/regression/emitter.py.

Regression scope: TT-140, TT-141.

Citations: TD-GP8-10 (emitter attach-from-snapshot vs _ReplayTarget, closed Phase 9 Sprint 1 Task 7); Phase 8 Sprint 2 Task 3 (session lifecycle emission, TT-140, TT-141); protects against regression of commit-fixed snapshot attach emission defect and unhandled session teardown.
"""

from __future__ import annotations

import ast

from taketurn.regression.emitter import EmittableStep, GenerationSpec, WindowTarget, emit_module


def _make_spec(session_mode: str, session_id: str = "run_test_001") -> GenerationSpec:
    """Build a minimal GenerationSpec for the given session mode."""
    steps = (
        EmittableStep(
            position=1,
            family="window",
            verb="key",
            binding_ref="win_main",
            args=(("key", "Enter"),),
            before_ms=0,
            after_ms=0,
            timeout_ms=None,
            origin=None,
        ),
    )
    return GenerationSpec(
        run_id=session_id,
        interaction_id="ix_001",
        steps=steps,
        targets=(WindowTarget(binding_ref="win_main", title="Seed Window"),),
        session_mode=session_mode,
        test_name="test_replay_regression",
    )


def test_emitter_emits_session_mode_create_with_finally_cleanup() -> None:
    # Arrange
    spec = _make_spec("create", "run_test_001")
    # Act
    source = emit_module(spec)
    # Assert
    assert "session_id = None" in source
    assert "tt.runs.load(SOURCE_RUN_ID)" in source
    assert "try:" in source
    assert "run_regression" in source
    assert "finally:" in source
    assert "tt.release_all(session_id)" in source
    assert "tt.sessions.close(session_id)" in source
    assert "tt.shutdown()" in source


def test_emitter_emits_session_mode_attach_with_finally_cleanup() -> None:
    # Arrange
    spec = _make_spec("attach", "run_rec_002")
    # Act
    source = emit_module(spec)
    # Assert
    assert 'os.environ.get("TAKETURN_SESSION_ID")' in source
    assert "tt.sessions.attach(session_id)" in source
    assert "try:" in source
    assert "finally:" in source
    assert "tt.release_all(session_id)" in source
    assert "tt.sessions.detach(session_id)" in source
    assert "tt.shutdown()" in source


def test_emitted_finally_executes_detach_on_failure() -> None:
    # Arrange
    spec = _make_spec("attach", "run_rec_002")
    source = emit_module(spec)
    tree = ast.parse(source)
    # Act
    func = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "test_replay_regression"
    )
    tries = [node for node in func.body if isinstance(node, ast.Try)]
    # Assert
    assert len(tries) == 1
    final_src = ast.unparse(ast.Module(body=tries[0].finalbody, type_ignores=[]))
    assert "release_all" in final_src
    assert ("close" in final_src) or ("detach" in final_src)
    assert "shutdown" in final_src


def test_emitted_run_regression_specifies_retention_always() -> None:
    # Arrange
    spec = _make_spec("create", "run_test_001")
    # Act
    source = emit_module(spec)
    # Assert
    assert 'taketurn.EvidencePolicy(retention="always")' in source
    interact_lines = [line for line in source.splitlines() if ".interact(" in line]
    assert len(interact_lines) >= 1
    assert all('retention="always"' in line for line in interact_lines)


def test_headless_emitter_pass_and_clean_teardown() -> None:
    # Arrange
    spec = _make_spec("create", "run_test_001")
    # Act
    source = emit_module(spec)
    tree = ast.parse(source)
    # Assert
    assert "tkinter" not in source
    assert "pygame" not in source
    assert "input(" not in source
    assert "tt.shutdown()" in source
    assert ("tt.sessions.close(session_id)" in source) or (
        "tt.sessions.detach(session_id)" in source
    )
    compile(source, "<emitted_regression>", "exec")
    assert isinstance(tree, ast.Module)
