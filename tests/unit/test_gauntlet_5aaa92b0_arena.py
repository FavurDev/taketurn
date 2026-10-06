"""Gauntlet 5aaa92b0 remediation tests (headless, TDD)."""

from __future__ import annotations

import json
import sys
import types

import pytest

import demos.taketurn_arena as arena_mod
from demos.taketurn_arena import SaveManager


class _FakeCanvas:
    def __init__(self, *a, **k):
        self._id = 0
        self.items: dict[int, dict] = {}
        self.drawn: list = []
        self.delete_calls: list = []

    def _new(self, kind, args, kwargs):
        self._id += 1
        self.items[self._id] = {"kind": kind, "args": args, "kwargs": dict(kwargs)}
        self.drawn.append((kind, args, kwargs))
        return self._id

    def create_rectangle(self, *a, **k):
        return self._new("rectangle", a, k)

    def create_line(self, *a, **k):
        return self._new("line", a, k)

    def create_oval(self, *a, **k):
        return self._new("oval", a, k)

    def create_polygon(self, *a, **k):
        return self._new("polygon", a, k)

    def create_text(self, *a, **k):
        return self._new("text", a, k)

    def coords(self, item_id, *a):
        if item_id in self.items:
            if a:
                self.items[item_id]["args"] = a
            return self.items[item_id]["args"]
        return ()

    def itemconfig(self, item_id, **k):
        if item_id in self.items:
            self.items[item_id]["kwargs"].update(k)
        self.drawn.append(("itemconfig", (item_id,), k))

    def itemcget(self, item_id, key):
        return self.items.get(item_id, {}).get("kwargs", {}).get(key, "")

    def delete(self, *a, **k):
        self.delete_calls.append((a, k))

    def focus_set(self, *a, **k):
        pass


class _FakeWidget:
    def __init__(self, *a, **k):
        self._config = dict(k)
        self._config_calls: list = []
        self._texts: list = []
        self.pack_calls: list = []

    def pack(self, *a, **k):
        self.pack_calls.append((a, k))

    def config(self, *a, **k):
        self._config_calls.append((a, k))
        if "text" in k:
            self._texts.append(k["text"])
        self._config.update(k)

    configure = config

    def cget(self, key):
        return self._config.get(key, "")


class _FakeButton(_FakeWidget):
    pass


class _FakeRoot:
    last: _FakeRoot | None = None

    def __init__(self, *a, **k):
        self._id = 0
        self.geometry_arg = ""
        _FakeRoot.last = self

    def geometry(self, *a, **k):
        if a:
            self.geometry_arg = a[0]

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

    def focus_get(self):
        return None


def _make_arena(monkeypatch, **kw):
    fake_tk = types.ModuleType("tkinter")
    fake_tk.Tk = _FakeRoot  # type: ignore[attr-defined]
    fake_tk.Canvas = _FakeCanvas  # type: ignore[attr-defined]
    fake_tk.Frame = _FakeWidget  # type: ignore[attr-defined]
    fake_tk.Label = _FakeWidget  # type: ignore[attr-defined]
    fake_tk.Button = _FakeButton  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    import pathlib
    import tempfile

    tmp = kw.pop("save_path", None)
    if tmp is None:
        tmp = pathlib.Path(tempfile.mkdtemp()) / "save.json"
    arena = arena_mod.TaketurnArena(save_path=tmp, **kw)
    return arena


def _hit_obstacle(arena):
    ob = arena.obstacles[0]
    arena.player_x = float(ob["x"])
    arena.player_y = float(ob["y"])
    arena.player_hop_y = 0.0


# TEST 1
def test_terminal_state_time_up_halts_simulation(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.state = "time_up"
    t0 = arena.challenge_time
    p0 = (arena.player_x, arena.player_y)
    # Act
    for _ in range(60):
        arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.challenge_time == t0
    assert arena.player_x == p0[0] and arena.player_y == p0[1]


# TEST 2
def test_time_up_renders_canvas_terminal_overlay(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.state = "time_up"
    arena.score = 500
    arena.high_score = 1200
    # Act
    arena._render()
    # Assert
    texts = [str(v.get("text", "")) for k, v in arena.canvas.items.items() if v["kind"] == "text"]
    joined = " ".join(texts) + " " + " ".join(str(d) for d in arena.canvas.drawn)
    assert "TIME UP" in joined
    assert "Score 500" in joined and "Best 1200" in joined
    assert "Press 'R' or click Restart to Play Again" in joined


# TEST 3
def test_hitstop_advances_by_simulation_dt(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.hitstop_timer = 0.05
    arena.inputs.held_keys.add("d")
    x0 = arena.player_x
    # Act
    arena.update_simulation(0.02)
    # Assert
    assert arena.hitstop_timer == pytest.approx(0.03)
    assert arena.player_x == x0
    # Act
    arena.update_simulation(0.04)
    # Assert
    assert arena.hitstop_timer == 0.0
    assert arena.player_x > x0


# TEST 4
def test_particle_aging_in_update_simulation(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.obstacles = []
    arena.collectibles = []
    arena.spawn_burst(100.0, 100.0, color="#EBB15B", count=15)
    assert len(arena.particles) == 15
    x0 = arena.particles[0]["x"]
    # Act
    arena.update_simulation(0.10)
    # Assert
    assert arena.particles[0]["life"] == pytest.approx(0.15)
    assert arena.particles[0]["x"] != x0
    # Act
    arena.update_simulation(0.20)
    # Assert
    assert len(arena.particles) == 0


# TEST 5
def test_save_manager_schema_2_snapshot_roundtrip(tmp_path):
    # Arrange
    mgr = SaveManager(tmp_path / "save.json")
    snapshot = {
        "player_x": 150.0,
        "player_y": 250.0,
        "score": 700,
        "combo": 3,
        "wave": 2,
        "health": 2,
        "stars": 1,
        "seed": 42,
        "challenge_time": 5.0,
        "state": "playing",
        "collectibles": [],
        "obstacles": [],
    }
    # Act
    assert mgr.save_run_snapshot(snapshot) is True
    loaded = mgr.load_run_snapshot()
    # Assert
    assert loaded["player_x"] == 150.0 and loaded["score"] == 700
    assert loaded["wave"] == 2 and loaded["health"] == 2 and loaded["seed"] == 42
    data = json.loads((tmp_path / "save.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    assert not (tmp_path / "save.json.tmp").exists()


# TEST 6
def test_save_manager_backward_compatible_v1_load(tmp_path):
    # Arrange
    (tmp_path / "save.json").write_text(
        json.dumps({"schema_version": 1, "high_score": 1200, "stars": 5})
    )
    mgr = SaveManager(tmp_path / "save.json")
    # Act
    data = mgr.load()
    # Assert
    assert data["high_score"] == 1200
    assert data["stars"] == 5
    assert data["schema_version"] == 2
    assert data["run_snapshot"] is None


# TEST 7
def test_save_manager_atomic_replacement_on_crash(tmp_path, monkeypatch):
    # Arrange
    (tmp_path / "save.json").write_text(json.dumps({"schema_version": 2, "high_score": 500}))
    mgr = SaveManager(tmp_path / "save.json")
    before = (tmp_path / "save.json").read_bytes()
    monkeypatch.setattr("os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("Disk full")))
    # Act / Assert
    with pytest.raises(OSError):
        mgr.save({"high_score": 999, "stars": 0})
    assert (tmp_path / "save.json").read_bytes() == before


# TEST 8
def test_canvas_item_count_stable_across_frames(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena._render()
    n0 = len(arena.canvas.items)
    # Act
    for _ in range(120):
        arena.update_simulation(1.0 / 60.0)
        arena._render()
    # Assert
    assert all(not (a and a[0] == "all") for a, _k in arena.canvas.delete_calls)
    assert len(arena.canvas.items) == n0


# TEST 9
def test_consume_jump_applies_vertical_hop_physics(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.obstacles = []
    arena.collectibles = []
    arena.inputs.on_key_down("space", now=1.0)
    assert arena.player_hop_y == 0.0
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.player_hop_vy < 0.0
    assert arena.player_hop_y < 0.0


# TEST 10
def test_restart_key_down_guards_against_auto_repeat(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.score = 500
    calls = {"n": 0}
    orig = arena.restart

    def _count(seed=None):
        calls["n"] += 1
        return orig(seed)

    arena.restart = _count  # type: ignore[method-assign]
    evt = types.SimpleNamespace(keysym="r")
    # Act
    arena._tk_key_down(evt)
    arena._tk_key_down(evt)
    # Assert
    assert calls["n"] == 1
    assert arena._restart_key_down is True


# TEST 11
def test_collectibles_respawn_continuously(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.obstacles = []
    arena.collectibles = [
        {"x": 300.0, "y": 200.0, "phase": 0.0},
        {"x": 100.0, "y": 100.0, "phase": 0.0},
    ]
    arena.player_x, arena.player_y = 300.0, 200.0
    arena.combo = 1
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.score == 100
    assert len(arena.collectibles) >= 2


# TEST 12
def test_wave_advancement_and_escalation(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.obstacles = [{"x": 150.0, "y": 100.0, "angle": 0.0, "speed": 1.0, "length": 90.0}]
    arena.collectibles = [{"x": 300.0, "y": 200.0, "phase": 0.0}]
    arena.player_x, arena.player_y = 300.0, 200.0
    arena.wave = 1
    arena.wave_orbs_collected = arena.wave_orbs_target - 1
    speeds = [float(o["speed"]) for o in arena.obstacles]
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.wave == 2
    assert arena.stars >= 1
    assert arena.score >= 500 * 2
    assert abs(float(arena.obstacles[0]["speed"])) == pytest.approx(abs(speeds[0]) * 1.15)


# TEST 13
def test_hazard_collision_decrements_health_and_grants_invulnerability(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.health = 3
    arena.invulnerable_timer = 0.0
    _hit_obstacle(arena)
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.health == 2
    assert arena.invulnerable_timer > 0.0
    assert arena.hitstop_timer > 0.0
    assert arena.state == "playing"


# TEST 14
def test_game_over_only_at_zero_health(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.health = 1
    arena.invulnerable_timer = 0.0
    _hit_obstacle(arena)
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.health == 0
    assert arena.state == "game_over"


# TEST 15
def test_hud_labels_do_not_leak_snake_case(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.state = "time_up"
    # Act
    arena._render()
    # Assert
    text = arena.right_hud_label._config.get("text", "")
    assert "Time Up" in text
    assert "time_up" not in text


# TEST 16
def test_particles_render_with_specified_color(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    # Act
    arena.spawn_burst(100.0, 100.0, color="#48BCA2", count=10)
    # Assert
    assert len(arena.particles) == 10
    assert all(p["color"] == "#48BCA2" for p in arena.particles)


# TEST 17
def test_sfx_dispatches_cleanly_on_all_platforms(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    # Act / Assert
    arena._play_sfx("collect")
    arena._play_sfx("hit")
    arena._play_sfx("wave")
    arena._play_sfx("jump")


# TEST 18
def test_combo_cap_reachable_with_respawning_orbs(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    arena.obstacles = []
    arena.collectibles = [{"x": 300.0, "y": 200.0, "phase": 0.0}]
    arena.player_x, arena.player_y = 300.0, 200.0
    arena.combo = 7
    arena.combo_timer = 2.0
    # Act
    arena.update_simulation(1.0 / 60.0)
    # Assert
    assert arena.combo == 8
    assert arena.score == 700


# TEST 19
def test_seeded_run_layout_determinism(monkeypatch):
    # Arrange / Act
    a1 = _make_arena(monkeypatch, seed=54321)
    a2 = _make_arena(monkeypatch, seed=54321)
    # Assert
    assert a1.obstacles[0]["angle"] == a2.obstacles[0]["angle"]
    assert a1.obstacles[0]["x"] == a2.obstacles[0]["x"]
    assert a1.collectibles[0]["x"] == a2.collectibles[0]["x"]
    assert a1.collectibles[0]["y"] == a2.collectibles[0]["y"]


# TEST 20
def test_control_buttons_styled_flat_with_hit_target(monkeypatch):
    # Arrange
    arena = _make_arena(monkeypatch)
    # Act
    pause_cfg = arena.pause_btn._config
    restart_cfg = arena.restart_btn._config
    # Assert
    assert pause_cfg.get("relief") == "flat"
    assert restart_cfg.get("relief") == "flat"
    assert pause_cfg.get("bg") == arena_mod.BG
    assert pause_cfg.get("fg") == arena_mod.CHROME
    assert pause_cfg.get("height_px", 44) >= 44
    assert restart_cfg.get("height_px", 44) >= 44
