"""Red-phase tests for taketurn_arena loop/input/save (Gauntlet 4a3c800c)."""

from __future__ import annotations

import json

import pytest

from demos.taketurn_arena import InputBuffer, SaveManager, SemiFixedTimestepLoop


def _make_arena(monkeypatch):
    """Build a TaketurnArena headless via fake tkinter (no display)."""
    import sys
    import types

    import demos.taketurn_arena as arena_mod

    class _FakeWidget:
        def __init__(self, *a, **k):
            pass

        def pack(self, *a, **k):
            pass

        def config(self, *a, **k):
            pass

        def delete(self, *a, **k):
            pass

        def create_rectangle(self, *a, **k):
            pass

        def create_line(self, *a, **k):
            pass

        def create_oval(self, *a, **k):
            pass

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
            if ms == 0:
                try:
                    fn(*a)
                except Exception:
                    pass
            return str(self._id)

        def after_cancel(self, _id):
            pass

        def unbind_all(self, *a, **k):
            pass

        def destroy(self):
            pass

    fake_tk = types.ModuleType("tkinter")
    fake_tk.Tk = _FakeRoot  # type: ignore[attr-defined]
    fake_tk.Canvas = _FakeWidget  # type: ignore[attr-defined]
    fake_tk.Frame = _FakeWidget  # type: ignore[attr-defined]
    fake_tk.Label = _FakeWidget  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    return arena_mod.TaketurnArena()


def test_semi_fixed_timestep_determinism_30_vs_144_fps():
    # Arrange
    loop_30 = SemiFixedTimestepLoop()
    loop_144 = SemiFixedTimestepLoop()
    ticks_30 = {"n": 0}
    ticks_144 = {"n": 0}
    # Act
    for _ in range(30):
        loop_30.step(1.0 / 30.0, lambda dt: ticks_30.__setitem__("n", ticks_30["n"] + 1))
    for _ in range(144):
        loop_144.step(1.0 / 144.0, lambda dt: ticks_144.__setitem__("n", ticks_144["n"] + 1))
    # Assert
    assert ticks_30["n"] == 60
    assert ticks_144["n"] == 60
    assert loop_30.current_sim_time == pytest.approx(1.0)
    assert loop_144.current_sim_time == pytest.approx(1.0)


def test_max_frame_time_clamp_prevents_spiral_of_death():
    # Arrange
    loop = SemiFixedTimestepLoop()
    ticks = {"n": 0}
    # Act
    loop.step(5.0, lambda dt: ticks.__setitem__("n", ticks["n"] + 1))
    # Assert
    assert ticks["n"] == 15


def test_pause_freezes_sim_ticks():
    # Arrange
    loop = SemiFixedTimestepLoop()
    loop.toggle_pause()
    ticks = {"n": 0}
    # Act
    alpha = loop.step(0.1, lambda dt: ticks.__setitem__("n", ticks["n"] + 1))
    # Assert
    assert ticks["n"] == 0
    assert alpha == 0.0


def test_action_buffer_consumes_early_jump():
    # Arrange
    buf = InputBuffer()
    buf.on_key_down("space", now=1.000)
    # Act
    result = buf.consume_jump(now=1.080, is_on_ground=True)
    # Assert
    assert result is True


def test_action_buffer_rejects_expired_jump():
    # Arrange
    buf = InputBuffer()
    buf.on_key_down("space", now=1.000)
    # Act
    result = buf.consume_jump(now=1.120, is_on_ground=True)
    # Assert
    assert result is False


def test_coyote_time_permits_jump_after_leaving_ground():
    # Arrange
    buf = InputBuffer()
    buf.update_coyote(dt=0.050, is_on_ground=False)
    # Act
    buf.on_key_down("space", now=1.050)
    result = buf.consume_jump(now=1.050, is_on_ground=False)
    # Assert
    assert result is True


def test_save_manager_atomic_write_creates_valid_schema(tmp_path):
    # Arrange
    mgr = SaveManager(tmp_path / "save.json")
    # Act
    assert mgr.save({"high_score": 4200, "stars": 3, "run_snapshot": None}) is True
    # Assert
    data = json.loads((tmp_path / "save.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    assert data["high_score"] == 4200
    assert data["stars"] == 3
    assert data["run_snapshot"] is None
    assert mgr.load()["high_score"] == 4200
    assert not (tmp_path / "save.json.tmp").exists()
    assert not (tmp_path / "save.tmp").exists()


def test_save_manager_refuses_unsupported_version(tmp_path):
    # Arrange
    (tmp_path / "save.json").write_text(json.dumps({"schema_version": 99, "score": 100}))
    mgr = SaveManager(tmp_path / "save.json")
    # Act / Assert
    with pytest.raises(ValueError, match="Unsupported save schema version: 99"):
        mgr.load()


def test_save_manager_fails_closed_on_corrupt_file(tmp_path):
    # Arrange
    (tmp_path / "save.json").write_bytes(b"NOT_JSON_DATA")
    mgr = SaveManager(tmp_path / "save.json")
    # Act / Assert
    with pytest.raises(ValueError, match="Corrupt save file"):
        mgr.load()


def test_arena_spawn_burst_creates_particles(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    # Act
    arena.spawn_burst(100.0, 100.0, count=15)
    # Assert
    assert len(arena.particles) == 15


def test_arena_collect_spawns_burst_and_scores(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.obstacles = []
    node = arena.collectibles[0]
    arena.player_x = float(node["x"])
    arena.player_y = float(node["y"])
    before = len(arena.particles)
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.score == 100
    assert len(arena.particles) == before + 15
    assert len(arena.collectibles) >= 3


def test_arena_obstacle_collision_hitstop_and_shake(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    for node in arena.collectibles:
        node["x"] = -1000.0
        node["y"] = -1000.0
    ob = arena.obstacles[0]
    arena.player_x = float(ob["x"])
    arena.player_y = float(ob["y"])
    assert arena.health == 3
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.health == 2
    assert arena.invulnerable_timer > 0.0
    assert arena.hitstop_timer > 0.0
    assert arena.hitstop_frames == 3
    assert arena.shake_trauma == 0.6
    assert arena.state == "playing"
    # Arrange — a hit at 1 heart ends the run.
    arena.health = 1
    arena.invulnerable_timer = 0.0
    arena.hitstop_timer = 0.0
    arena.player_x = float(ob["x"])
    arena.player_y = float(ob["y"])
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.state == "game_over"


def test_arena_stop_bounded_under_two_seconds(monkeypatch):
    # Arrange
    import time

    arena = _make_arena(monkeypatch)
    # Act
    start = time.monotonic()
    arena.stop(timeout_sec=2.0)
    elapsed = time.monotonic() - start
    # Assert
    assert elapsed < 2.0
    assert arena._destroyed is True


def test_headless_simulation_without_display(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    # Act
    for _ in range(60):
        arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.challenge_time == pytest.approx(1.0)
    assert arena.state in ("playing", "game_over", "win")
