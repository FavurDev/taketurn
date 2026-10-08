"""Gauntlet fix 19f8ca03 arena remediation tests (TDD red phase, headless)."""

from __future__ import annotations

import ast
from pathlib import Path


def _make_arena(monkeypatch):
    """Build TaketurnArena headless via fake tkinter (no display)."""
    import sys
    import types

    import demos.taketurn_arena as arena_mod

    class _FakeWidget:
        def __init__(self, *a, **k):
            self._config_calls: list[dict] = []
            self._texts: list[str] = []
            self._kwargs = dict(k)

        def pack(self, *a, **k):
            pass

        def config(self, *a, **k):
            self._config_calls.append(dict(k))
            if "text" in k:
                self._texts.append(k["text"])

        def delete(self, *a, **k):
            pass

        def create_rectangle(self, *a, **k):
            pass

        def create_line(self, *a, **k):
            pass

        def create_oval(self, *a, **k):
            pass

        def create_text(self, *a, **k):
            pass

    class _FakeCanvas(_FakeWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.drawn: list[tuple] = []

        def create_rectangle(self, *a, **k):
            self.drawn.append(("rect", a, k))

        def create_text(self, *a, **k):
            self.drawn.append(("text", a, k))

    class _FakeRoot:
        def __init__(self, *a, **k):
            self._id = 0

        def geometry(self, *a, **k):
            pass

        def title(self, *a, **k):
            pass

        def bind(self, *a, **k):
            pass

        def after(self, ms, fn, *a):
            self._id += 1
            return str(self._id)

        def after_cancel(self, _id):
            pass

        def unbind_all(self, *a, **k):
            pass

        def destroy(self):
            pass

    fake_tk = types.ModuleType("tkinter")
    fake_tk.Tk = _FakeRoot  # type: ignore[attr-defined]
    fake_tk.Canvas = _FakeCanvas  # type: ignore[attr-defined]
    fake_tk.Frame = _FakeWidget  # type: ignore[attr-defined]
    fake_tk.Label = _FakeWidget  # type: ignore[attr-defined]
    fake_tk.Button = _FakeWidget  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    return arena_mod.TaketurnArena()


def test_state_gating_halts_simulation_on_game_over_and_win(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.state = "game_over"
    x0, y0 = arena.player_x, arena.player_y
    s0, t0 = arena.score, arena.challenge_time
    arena.inputs.held_keys.update({"d", "s"})
    # Act
    arena.update_simulation(dt=1.0 / 60.0)
    # Assert
    assert arena.player_x == x0
    assert arena.player_y == y0
    assert arena.score == s0
    assert arena.challenge_time == t0


def test_state_gating_halts_simulation_on_win(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.state = "win"
    x0, t0 = arena.player_x, arena.challenge_time
    # Act
    arena.update_simulation(dt=1.0 / 60.0)
    # Assert
    assert arena.player_x == x0
    assert arena.challenge_time == t0
    assert arena.state == "win"


def test_restart_resets_all_run_state(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.score = 500
    arena.combo = 4
    arena.challenge_time = 8.5
    arena.state = "game_over"
    arena.player_x = 100.0
    arena.player_y = 50.0
    arena.collectibles.clear()
    arena.loop.is_paused = True
    # Act
    arena.restart()
    # Assert
    assert arena.score == 0
    assert arena.combo == 1
    assert arena.challenge_time == 0.0
    assert arena.player_x == 300.0 and arena.player_y == 200.0
    assert len(arena.collectibles) == 2
    assert len(arena.obstacles) == 2
    assert arena.state == "playing"
    assert arena.loop.is_paused is False


def test_pause_toggling_and_loop_interaction(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    assert arena.loop.is_paused is False
    # Act
    paused = arena.toggle_pause()
    # Assert
    assert paused is True
    assert arena.loop.is_paused is True
    # Act
    paused2 = arena.toggle_pause()
    # Assert
    assert paused2 is False
    assert arena.loop.is_paused is False


def test_hud_throttled_update_caching(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)

    class _Spy:
        def __init__(self):
            self.calls = 0

        def config(self, **k):
            self.calls += 1

    spy = _Spy()
    # Act / Assert
    assert arena._set_label_throttled(spy, "Score 100", "hud_score") is True
    assert spy.calls == 1
    assert arena._set_label_throttled(spy, "Score 100", "hud_score") is False
    assert spy.calls == 1
    assert arena._set_label_throttled(spy, "Score 200", "hud_score") is True
    assert spy.calls == 2


def test_one_time_state_announcement_trigger(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    # Per-hit damage is 1 heart (demos/taketurn_arena.py:930/937); a single hit
    # reaches game_over only at 1 remaining heart, so pre-set health honestly.
    arena.health = 1
    ob = arena.obstacles[0]
    arena.player_x = float(ob["x"])
    arena.player_y = float(ob["y"])
    # Act
    arena.update_simulation(dt=1.0 / 60.0)
    # Assert
    assert arena.state == "game_over"
    texts = getattr(arena.hud_announcement, "_texts", [])
    assert any("GAME OVER" in t for t in texts)
    n = len(texts)
    # Act
    arena.update_simulation(dt=1.0 / 60.0)
    # Assert
    assert len(getattr(arena.hud_announcement, "_texts", [])) == n


def test_end_state_overlay_drawn_on_canvas(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.state = "game_over"
    # Act
    arena._render()
    # Assert
    drawn = getattr(arena.canvas, "drawn", [])
    assert any(k == "rect" for k, _, _ in drawn)
    texts = [str(kw.get("text", "")) for kind, _, kw in drawn if kind == "text"]
    assert any("GAME OVER" in t for t in texts)
    assert any("Restart" in t for t in texts)


def test_control_legend_present_and_visible(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    # Act
    legend = getattr(arena, "legend_label", None)
    # Assert
    assert legend is not None


def test_workflow_5_input_validation_and_labelframe():
    # Arrange
    from examples.workflow_5_window import validate_target_input

    # Act / Assert
    assert validate_target_input("") == (False, "Input cannot be empty")
    assert validate_target_input("   ") == (False, "Input cannot be empty")
    assert validate_target_input("valid session 123") == (True, "")
    src = Path("examples/workflow_5_window.py").read_text(encoding="utf-8")
    assert "LabelFrame" in src


def test_arena_entrypoint_ast_block():
    # Arrange
    src = Path("demos/taketurn_arena.py").read_text(encoding="utf-8")
    # Act
    tree = ast.parse(src)
    # Assert
    found = any(isinstance(n, ast.If) for n in ast.walk(tree))
    assert found
    assert "__name__" in src and "__main__" in src
