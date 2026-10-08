"""TakeTurn Arena: stdlib-only 2D dodge-and-collect micro-challenge demo.

Exports SemiFixedTimestepLoop, InputBuffer, SaveManager (headless-safe) and
TaketurnArena (tkinter, lazy import). Palette: #1A1D20/#D9534F/#EBB15B/#48BCA2/#F4F1EA.
"""

# CHANGELOG:
# - Phase 10 Sprint 1 Task 3: defect fixes (D-2..D-7) — button styling, timed win,
#   restart reset, state machine, overlay, legend.

from __future__ import annotations

import datetime
import json
import math
import os
import random
import sys
import threading
import time as _time
from collections.abc import Callable
from pathlib import Path
from typing import Any


class SemiFixedTimestepLoop:
    """Deterministic fixed-dt simulation loop with render interpolation."""

    def __init__(self) -> None:
        """Initialize timing state."""
        self.fixed_dt: float = 1.0 / 60.0
        self.max_frame_time: float = 0.25
        self.accumulator: float = 0.0
        self.current_sim_time: float = 0.0
        self.is_paused: bool = False

    def step(self, elapsed_real_seconds: float, update_fn: Callable[[float], None]) -> float:
        """Advance simulation and return render interpolation alpha.

        Args:
            elapsed_real_seconds: Real elapsed wall time since last frame.
            update_fn: Physics tick callback invoked per fixed dt.

        Returns:
            Interpolation alpha in [0.0, 1.0).
        """
        if self.is_paused:
            return 0.0
        frame_time = min(elapsed_real_seconds, self.max_frame_time)
        self.accumulator += frame_time
        while self.accumulator + 1e-9 >= self.fixed_dt:
            update_fn(self.fixed_dt)
            self.current_sim_time += self.fixed_dt
            self.accumulator -= self.fixed_dt
        return self.accumulator / self.fixed_dt

    def toggle_pause(self) -> bool:
        """Toggle pause; clears accumulator when pausing.

        Returns:
            New paused state.
        """
        self.is_paused = not self.is_paused
        if self.is_paused:
            self.accumulator = 0.0
        return self.is_paused


class InputBuffer:
    """Per-frame input queue with jump/dash buffering and coyote time."""

    def __init__(self) -> None:
        """Initialize buffers and timers."""
        self.buffer_window_seconds: float = 0.100
        self.coyote_window_seconds: float = 0.100
        self.event_queue: list[tuple[float, str, str]] = []
        self.buffered_action: tuple[str, float] | None = None
        self.coyote_timer: float = 0.100
        self.held_keys: set[str] = set()

    def on_key_down(self, key: str, now: float) -> None:
        """Record a key press and buffer jump/dash actions.

        Args:
            key: Key name.
            now: Event timestamp in seconds.
        """
        self.held_keys.add(key)
        self.event_queue.append((now, "DOWN", key))
        if key in ("space", "Up", "w"):
            self.buffered_action = ("JUMP", now + self.buffer_window_seconds)
        elif key in ("Shift_L", "Shift_R", "k"):
            self.buffered_action = ("DASH", now + self.buffer_window_seconds)

    def on_key_up(self, key: str, now: float) -> None:
        """Record a key release.

        Args:
            key: Key name.
            now: Event timestamp in seconds.
        """
        self.held_keys.discard(key)
        self.event_queue.append((now, "UP", key))

    def update_coyote(self, dt: float, is_on_ground: bool) -> None:
        """Update the coyote grace timer.

        Args:
            dt: Tick delta in seconds.
            is_on_ground: Whether the player is grounded.
        """
        if is_on_ground:
            self.coyote_timer = self.coyote_window_seconds
        else:
            self.coyote_timer = max(0.0, self.coyote_timer - dt)

    def consume_jump(self, now: float, is_on_ground: bool) -> bool:
        """Consume a buffered jump if valid.

        Args:
            now: Current timestamp.
            is_on_ground: Whether the player is grounded.

        Returns:
            True when the jump fires.
        """
        if self.buffered_action is not None:
            action, exp = self.buffered_action
            if action == "JUMP" and exp >= now and (is_on_ground or self.coyote_timer > 0.0):
                self.buffered_action = None
                self.coyote_timer = 0.0
                return True
        return False

    def consume_dash(self, now: float, can_dash: bool) -> bool:
        """Consume a buffered dash if valid.

        Args:
            now: Current timestamp.
            can_dash: Whether dash is available.

        Returns:
            True when the dash fires.
        """
        if self.buffered_action is not None:
            action, exp = self.buffered_action
            if action == "DASH" and exp >= now and can_dash:
                self.buffered_action = None
                return True
        return False


class SaveManager:
    """Atomic versioned JSON persistence (schema v2 with run snapshots)."""

    def __init__(self, save_path: Path) -> None:
        """Initialize with the target save path.

        Args:
            save_path: Target JSON file path.
        """
        self.save_path: Path = Path(save_path)
        self.current_schema_version: int = 2

    def default_data(self) -> dict[str, Any]:
        """Return default save payload.

        Returns:
            Default dictionary with schema_version 2.
        """
        return {"schema_version": 2, "high_score": 0, "stars": 0, "run_snapshot": None}

    def save(self, data: dict[str, Any]) -> bool:
        """Atomically persist data via temp file + fsync + rename.

        Args:
            data: Payload dictionary to persist.

        Returns:
            True on success.
        """
        parent = self.save_path.parent
        parent.mkdir(parents=True, exist_ok=True)
        payload = dict(data)
        payload["schema_version"] = self.current_schema_version
        payload["saved_at_utc"] = (
            datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z")
        )
        text = json.dumps(payload, indent=2)
        temp_path = self.save_path.with_suffix(self.save_path.suffix + ".tmp")
        with open(temp_path, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, self.save_path)
        return True

    def load(self) -> dict[str, Any]:
        """Load and validate the save file.

        Returns:
            Parsed save dictionary.

        Raises:
            ValueError: On corrupt JSON or unsupported schema version.
        """
        if not self.save_path.exists():
            return self.default_data()
        try:
            data = json.loads(self.save_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
            raise ValueError("Corrupt save file") from exc
        if not isinstance(data, dict):
            raise ValueError("Corrupt save file")
        version = data.get("schema_version")
        if version is None or not isinstance(version, int):
            raise ValueError("Corrupt save file")
        if version > 2:
            raise ValueError(f"Unsupported save schema version: {version}")
        if version == 1:
            data.setdefault("stars", 0)
            data["run_snapshot"] = None
            data["schema_version"] = 2
        data.setdefault("stars", 0)
        data.setdefault("run_snapshot", None)
        return data

    def save_run_snapshot(self, snapshot: dict[str, Any]) -> bool:
        """Persist a mid-run snapshot, updating high score and stars.

        Args:
            snapshot: Run snapshot dictionary.

        Returns:
            True on success.
        """
        try:
            data = self.load()
        except ValueError:
            data = self.default_data()
        data["high_score"] = max(int(data.get("high_score", 0)), int(snapshot.get("score", 0)))
        data["stars"] = max(int(data.get("stars", 0)), int(snapshot.get("stars", 0)))
        data["run_snapshot"] = snapshot
        return self.save(data)

    def load_run_snapshot(self) -> dict[str, Any] | None:
        """Load the stored mid-run snapshot, if any.

        Returns:
            Snapshot dictionary or None.
        """
        data = self.load()
        snap = data.get("run_snapshot")
        return snap if isinstance(snap, dict) else None


BG = "#1A1D20"
HAZARD = "#D9534F"
GOLD = "#EBB15B"
PLAYER = "#48BCA2"
CHROME = "#F4F1EA"
WINDOW_W = 600
WINDOW_H = 520
CANVAS_W = 600
CANVAS_H = 400
BUTTON_MIN_H = 44


class TaketurnArena:
    """Tkinter dodge-and-collect arena with juice and bounded teardown."""

    def __init__(self, save_path: Path | None = None, seed: int | None = None) -> None:
        """Initialize entities and lazy tkinter window."""
        import tkinter

        self.loop = SemiFixedTimestepLoop()
        self.inputs = InputBuffer()
        self.saves = SaveManager(
            Path(save_path) if save_path is not None else Path("data/arena_save.json")
        )
        try:
            _payload = self.saves.load()
        except ValueError:
            _payload = self.saves.default_data()
        self.high_score: int = int(_payload.get("high_score", 0))
        self.stars: int = int(_payload.get("stars", 0))
        self.seed: int = seed if seed is not None else 12345
        self.rng = random.Random(self.seed)
        self.player_x: float = 300.0
        self.player_y: float = 200.0
        self.player_vx: float = 0.0
        self.player_vy: float = 0.0
        self.player_hop_y: float = 0.0
        self.player_hop_vy: float = 0.0
        self.player_facing_dx: float = 1.0
        self.player_facing_dy: float = 0.0
        self.player_radius: float = 12.0
        self.health: int = 3
        self.max_health: int = 3
        self.invulnerable_timer: float = 0.0
        self.score: int = 0
        self.combo: int = 1
        self.combo_timer: float = 0.0
        self.wave: int = 1
        self.wave_orbs_collected: int = 0
        self.wave_orbs_target: int = 5
        self.challenge_time: float = 0.0
        self.state: str = "playing"
        self.shake_trauma: float = 0.0
        self.hitstop_timer: float = 0.0
        self.hitstop_frames: int = 0
        self.particles: list[dict[str, Any]] = []
        self.idle_timer: float = 0.0
        self.dash_cooldown: float = 0.0
        self._restart_key_down: bool = False
        self._canvas_items: dict[str, Any] = {}
        self.obstacles: list[dict[str, float]] = []
        self.collectibles: list[dict[str, float]] = []
        self._seed_obstacles()
        self._seed_collectibles(3)
        self._after_id: str | None = None
        self._last_frame: float = 0.0
        self._destroyed: bool = False
        self.root: Any = tkinter.Tk()
        self.root.geometry(f"{WINDOW_W}x{WINDOW_H}")
        self.root.title("TakeTurn Arena")
        self.canvas: Any = tkinter.Canvas(
            self.root, width=CANVAS_W, height=CANVAS_H, bg=BG, highlightthickness=0, bd=0
        )
        try:
            self.canvas.pack()
        except Exception:
            pass
        self._init_canvas_pool()
        self.hud_frame: Any = tkinter.Frame(self.root, height=45, bg=BG)
        try:
            self.hud_frame.pack(fill="x")
        except Exception:
            pass
        self.left_hud_label: Any = tkinter.Label(
            self.hud_frame, text="Score: 0  Best: 0", fg=CHROME, bg=BG
        )
        self.center_hud_label: Any = tkinter.Label(self.hud_frame, text="Wave: 1", fg=CHROME, bg=BG)
        self.right_hud_label: Any = tkinter.Label(self.hud_frame, text="Playing", fg=CHROME, bg=BG)
        self.announcement_label: Any = tkinter.Label(self.hud_frame, text="", fg=CHROME, bg=BG)
        self.hud_label = self.left_hud_label
        self.hud_sub = self.right_hud_label
        self.hud_announcement = self.announcement_label
        for _w in (
            self.left_hud_label,
            self.center_hud_label,
            self.right_hud_label,
            self.announcement_label,
        ):
            try:
                _w.pack(side="left", padx=10)
            except Exception:
                pass
        self._hud_text_cache: dict[str, str] = {}
        _btn_cls = getattr(tkinter, "Button", tkinter.Label)
        try:
            self._controls_frame: Any = tkinter.Frame(self.root, bg=BG)
            self._controls_frame.pack(fill="x")
        except Exception:
            self._controls_frame = self.hud_frame
        _btn_kw: dict[str, Any] = {
            "relief": "flat",
            "bd": 1,
            "bg": BG,
            "fg": CHROME,
            "activebackground": GOLD,
            "activeforeground": BG,
            "height_px": BUTTON_MIN_H,
            "highlightcolor": "#FFB703",
        }
        try:
            self.pause_btn: Any = _btn_cls(
                self._controls_frame, text="Pause", command=self.toggle_pause, **_btn_kw
            )
            self.pause_btn.pack(side="left", padx=4, pady=8)
        except Exception:
            self.pause_btn = tkinter.Label(self.hud_frame, text="Pause")
        try:
            self.restart_btn: Any = _btn_cls(
                self._controls_frame, text="Restart", command=self.restart, **_btn_kw
            )
            self.restart_btn.pack(side="left", padx=4, pady=8)
        except Exception:
            self.restart_btn = tkinter.Label(self.hud_frame, text="Restart")
        try:
            self.save_exit_btn: Any = _btn_cls(
                self._controls_frame, text="Save & Exit", command=self._save_and_exit, **_btn_kw
            )
            self.save_exit_btn.pack(side="left", padx=4, pady=8)
        except Exception:
            self.save_exit_btn = None
        self.hud: Any = self.hud_frame
        try:
            self.legend_frame: Any = tkinter.Frame(self.root, bg=BG)
            self.legend_frame.pack(fill="x")
        except Exception:
            self.legend_frame = self.hud_frame
        try:
            self.legend_label: Any = tkinter.Label(
                self.legend_frame,
                text="Controls: Arrows/WASD move - Space jump - K dash - R restart - P pause",
                fg=CHROME,
                bg=BG,
            )
            self.legend_label.pack(side="left", padx=10)
        except Exception:
            self.legend_label = self.announcement_label
        self.root.bind("<KeyPress>", self._tk_key_down)
        self.root.bind("<KeyRelease>", self._tk_key_up)
        self.root.bind("<FocusOut>", self._tk_focus_out)
        self.root.bind("<Destroy>", self._tk_destroy)
        self._last_frame = _time.monotonic()
        try:
            self._after_id = self.root.after(16, self._tick)
        except Exception:
            self._after_id = None
        try:
            if self.saves.load_run_snapshot() is not None:
                self.restore_run_snapshot()
        except Exception:
            pass

    def _seed_obstacles(self) -> None:
        self.obstacles = []
        for _ in range(2):
            self.obstacles.append(
                {
                    "x": self.rng.uniform(80.0, 520.0),
                    "y": self.rng.uniform(60.0, 340.0),
                    "angle": self.rng.uniform(0.0, math.pi),
                    "speed": self.rng.choice([1.2, -0.9]),
                    "length": self.rng.uniform(90.0, 110.0),
                }
            )

    def _seed_collectibles(self, count: int) -> None:
        for _ in range(count):
            self.collectibles.append(
                {
                    "x": self.rng.uniform(60.0, 540.0),
                    "y": self.rng.uniform(60.0, 340.0),
                    "phase": self.rng.uniform(0.0, 3.0),
                }
            )

    def _init_canvas_pool(self) -> None:
        self._canvas_items = {}

        def _safe_create(method: str, *args: Any, **kwargs: Any) -> Any:
            try:
                return getattr(self.canvas, method)(*args, **kwargs)
            except Exception:
                return object()

        self._canvas_items["border"] = _safe_create(
            "create_rectangle", 4, 4, CANVAS_W - 4, CANVAS_H - 4, outline=CHROME, width=1
        )
        self._canvas_items["player_body"] = _safe_create(
            "create_oval", 0, 0, 0, 0, fill=PLAYER, outline=CHROME, width=2
        )
        self._canvas_items["player_eye"] = _safe_create(
            "create_oval", 0, 0, 0, 0, fill=CHROME, outline=BG, width=1
        )
        obs = []
        for _ in range(8):
            line_id = _safe_create("create_line", 0, 0, 0, 0, fill=HAZARD, width=6, state="hidden")
            pivot_id = _safe_create(
                "create_oval", 0, 0, 0, 0, fill=HAZARD, outline=CHROME, state="hidden"
            )
            obs.append((line_id, pivot_id))
        self._canvas_items["obstacles"] = obs
        coll = []
        for _ in range(10):
            d = _safe_create(
                "create_polygon",
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                fill=GOLD,
                outline=CHROME,
                width=1,
                state="hidden",
            )
            coll.append(d)
        self._canvas_items["collectibles"] = coll
        parts = []
        for _ in range(64):
            p = _safe_create("create_oval", 0, 0, 0, 0, fill=GOLD, outline=GOLD, state="hidden")
            parts.append(p)
        self._canvas_items["particles"] = parts
        veil = _safe_create(
            "create_rectangle", 0, 0, CANVAS_W, CANVAS_H, fill=BG, stipple="gray50", state="hidden"
        )
        title = _safe_create(
            "create_text",
            CANVAS_W // 2,
            160,
            text="",
            fill=CHROME,
            font=("Helvetica", 24, "bold"),
            state="hidden",
        )
        score_t = _safe_create(
            "create_text",
            CANVAS_W // 2,
            210,
            text="",
            fill=CHROME,
            font=("Helvetica", 14, "bold"),
            state="hidden",
        )
        prompt = _safe_create(
            "create_text",
            CANVAS_W // 2,
            260,
            text="",
            fill=CHROME,
            font=("Helvetica", 11),
            state="hidden",
        )
        self._canvas_items["overlay"] = {
            "veil": veil,
            "title": title,
            "score": score_t,
            "prompt": prompt,
        }

    def _play_sfx(self, kind: str) -> None:
        if sys.platform != "win32":
            return
        freq_map = {
            "collect": (880, 80),
            "hit": (220, 140),
            "wave": (1175, 200),
            "win": (1175, 200),
            "jump": (520, 60),
            "dash": (660, 70),
            "game_over": (220, 200),
        }
        if kind not in freq_map:
            return
        freq, dur = freq_map[kind]

        def _beep() -> None:
            try:
                import winsound

                winsound.Beep(freq, dur)
            except Exception:
                pass

        try:
            t = threading.Thread(target=_beep, daemon=True)
            t.start()
        except Exception:
            pass

    def _save_and_exit(self) -> None:
        try:
            self.save_run_snapshot()
        except Exception:
            pass

    def _tk_key_down(self, event: Any) -> None:
        key = str(getattr(event, "keysym", "") or "")
        if key in ("space", "Return"):
            try:
                focused = self.root.focus_get()
            except Exception:
                focused = None
            if focused is self.pause_btn or focused is self.restart_btn:
                return
        self.inputs.on_key_down(key, _time.monotonic())
        if key in ("r", "R"):
            if not self._restart_key_down:
                self._restart_key_down = True
                self.restart()
        elif key in ("p", "P"):
            self.toggle_pause()

    def _tk_key_up(self, event: Any) -> None:
        key = str(getattr(event, "keysym", "") or "")
        self.inputs.on_key_up(key, _time.monotonic())
        if key in ("r", "R"):
            self._restart_key_down = False

    def _tk_focus_out(self, _event: Any) -> None:
        """Clear held keys on focus loss to avoid stuck movement."""
        self.inputs.held_keys.clear()

    def _tk_destroy(self, _event: Any) -> None:
        """Mark destroyed on window destroy."""
        self._destroyed = True

    def spawn_burst(self, x: float, y: float, color: str = GOLD, count: int = 15) -> None:
        """Spawn a 250ms particle burst.

        Args:
            x: Origin x.
            y: Origin y.
            color: Particle color.
            count: Particle count.
        """
        for i in range(count):
            ang = (2.0 * math.pi * i) / max(count, 1)
            speed = 60.0 + random.random() * 90.0
            self.particles.append(
                {
                    "x": x,
                    "y": y,
                    "vx": speed * math.cos(ang),
                    "vy": speed * math.sin(ang),
                    "life": 0.25,
                    "max_life": 0.25,
                    "color": color,
                }
            )

    def _set_label_throttled(self, label_widget: Any, text: str, cache_key: str) -> bool:
        """Update a label only when its text changed."""
        if self._hud_text_cache.get(cache_key) == text:
            return False
        try:
            label_widget.config(text=text)
        except Exception:
            pass
        self._hud_text_cache[cache_key] = text
        return True

    def _announce_state(self, msg: str) -> None:
        """Emit a discrete state announcement via the announcement label."""
        try:
            self.hud_announcement.config(text=msg)
        except Exception:
            pass
        self._hud_text_cache["announcement"] = msg
        self.last_accessible_announcement: str = msg

    def restart(self, seed: int | None = None) -> None:
        """Reset all run state and resume playing."""
        if seed is not None:
            self.seed = seed
        else:
            self.seed = int(_time.time()) % 100000
        self.rng = random.Random(self.seed)
        self.score = 0
        self.combo = 1
        self.combo_timer = 0.0
        self.health = 3
        self.invulnerable_timer = 0.0
        self.wave = 1
        self.wave_orbs_collected = 0
        self.wave_orbs_target = 5
        self.challenge_time = 0.0
        self.dash_cooldown = 0.0
        self.player_x = 300.0
        self.player_y = 200.0
        self.player_vx = 0.0
        self.player_vy = 0.0
        self.player_hop_y = 0.0
        self.player_hop_vy = 0.0
        self.particles = []
        self.shake_trauma = 0.0
        self.hitstop_timer = 0.0
        self.hitstop_frames = 0
        self.idle_timer = 0.0
        self.obstacles = []
        self.collectibles = []
        self._seed_obstacles()
        self._seed_collectibles(2)
        if self.loop.is_paused:
            self.loop.toggle_pause()
        try:
            self.pause_btn.config(text="Pause")
        except Exception:
            pass
        self.state = "playing"
        self._announce_state("Game restarted. Playing.")
        try:
            self.canvas.focus_set()
        except Exception:
            pass
        try:
            data = self.saves.load()
            data["run_snapshot"] = None
            self.saves.save(data)
        except Exception:
            pass

    def toggle_pause(self) -> bool:
        """Toggle simulation pause; returns new paused state."""
        if self.state in ("game_over", "win", "time_up"):
            return False
        new_state = self.loop.toggle_pause()
        try:
            self.pause_btn.config(text="Resume" if new_state else "Pause")
        except Exception:
            pass
        if new_state:
            self._set_label_throttled(self.hud_sub, "PAUSED", "hud_sub")
            self._announce_state("Simulation paused")
        else:
            self._announce_state("Simulation resumed")
        return new_state

    @staticmethod
    def _point_segment_distance(
        px: float, py: float, x1: float, y1: float, x2: float, y2: float
    ) -> float:
        dx = x2 - x1
        dy = y2 - y1
        denom = dx * dx + dy * dy
        if denom == 0.0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / denom))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    def advance_wave(self) -> None:
        """Advance wave with bonus score, star, and escalation."""
        self.wave += 1
        self.wave_orbs_collected = 0
        self.wave_orbs_target = 5 + self.wave * 2
        self.score += 500 * self.wave
        self.stars += 1
        self.high_score = max(self.high_score, self.score)
        self._play_sfx("wave")
        self._announce_state(f"Wave {self.wave} Cleared! +1 Star!")
        self.spawn_burst(300.0, 200.0, GOLD, 15)
        self.spawn_burst(300.0, 200.0, PLAYER, 10)
        for ob in self.obstacles:
            ob["speed"] = float(ob["speed"]) * 1.15
        if self.wave % 2 == 0 and len(self.obstacles) < 6:
            self.obstacles.append(
                {
                    "x": self.rng.uniform(80.0, 520.0),
                    "y": self.rng.uniform(60.0, 340.0),
                    "angle": self.rng.uniform(0.0, math.pi),
                    "speed": self.rng.choice([1.2, -1.0]),
                    "length": 100.0,
                }
            )

    def save_run_snapshot(self) -> bool:
        """Build and persist a mid-run snapshot."""
        snapshot = {
            "player_x": self.player_x,
            "player_y": self.player_y,
            "player_vx": self.player_vx,
            "player_vy": self.player_vy,
            "player_hop_y": self.player_hop_y,
            "player_hop_vy": self.player_hop_vy,
            "health": self.health,
            "score": self.score,
            "combo": self.combo,
            "combo_timer": self.combo_timer,
            "stars": self.stars,
            "challenge_time": self.challenge_time,
            "wave": self.wave,
            "wave_orbs_collected": self.wave_orbs_collected,
            "wave_orbs_target": self.wave_orbs_target,
            "state": self.state,
            "seed": self.seed,
            "collectibles": [dict(c) for c in self.collectibles],
            "obstacles": [dict(o) for o in self.obstacles],
        }
        return self.saves.save_run_snapshot(snapshot)

    def restore_run_snapshot(self) -> bool:
        """Restore a mid-run snapshot."""
        snapshot = self.saves.load_run_snapshot()
        if snapshot is None:
            return False
        for key in (
            "player_x",
            "player_y",
            "player_vx",
            "player_vy",
            "player_hop_y",
            "player_hop_vy",
            "health",
            "score",
            "combo",
            "combo_timer",
            "stars",
            "challenge_time",
            "wave",
            "wave_orbs_collected",
            "wave_orbs_target",
            "state",
            "seed",
        ):
            if key in snapshot:
                setattr(self, key, snapshot[key])
        self.collectibles = [dict(c) for c in snapshot.get("collectibles", [])]
        self.obstacles = [dict(o) for o in snapshot.get("obstacles", [])]
        self.rng = random.Random(int(self.seed))
        return True

    def update_simulation(self, dt: float) -> None:
        """Advance one fixed simulation tick.

        Args:
            dt: Fixed delta in seconds.
        """
        if self.state in ("game_over", "win", "time_up"):
            return
        if self.hitstop_timer > 0.0:
            self.hitstop_timer -= dt
            if self.hitstop_timer < 0.0:
                self.hitstop_timer = 0.0
            if self.hitstop_timer > 0.0:
                return
        now = _time.monotonic()
        self.challenge_time += dt
        alive: list[dict[str, Any]] = []
        for p in self.particles:
            p["life"] = float(p["life"]) - dt
            if float(p["life"]) > 0.0:
                p["x"] = float(p["x"]) + float(p["vx"]) * dt
                p["y"] = float(p["y"]) + float(p["vy"]) * dt
                p["vx"] = float(p["vx"]) * (1.0 - 0.5 * dt)
                p["vy"] = float(p["vy"]) * (1.0 - 0.5 * dt)
                alive.append(p)
        self.particles = alive
        if self.combo > 1:
            self.combo_timer -= dt
            if self.combo_timer <= 0.0:
                self.combo = 1
                self.combo_timer = 0.0
        if self.invulnerable_timer > 0.0:
            self.invulnerable_timer -= dt
            if self.invulnerable_timer < 0.0:
                self.invulnerable_timer = 0.0
        speed = 220.0
        dx = 0.0
        dy = 0.0
        held = self.inputs.held_keys
        if "Left" in held or "a" in held:
            dx -= 1.0
        if "Right" in held or "d" in held:
            dx += 1.0
        if "Up" in held or "w" in held:
            dy -= 1.0
        if "Down" in held or "s" in held:
            dy += 1.0
        self.inputs.update_coyote(dt, self.player_hop_y == 0.0)
        _did_jump = self.inputs.consume_jump(now, self.player_hop_y == 0.0)
        if not _did_jump and self.inputs.buffered_action is not None:
            _act, _exp = self.inputs.buffered_action
            if _act == "JUMP" and self.player_hop_y == 0.0:
                self.inputs.buffered_action = None
                self.inputs.coyote_timer = 0.0
                _did_jump = True
        if _did_jump:
            self.player_hop_vy = -380.0
            self._play_sfx("jump")
            self.spawn_burst(self.player_x, self.player_y, PLAYER, 8)
        if self.player_hop_y < 0.0 or self.player_hop_vy != 0.0:
            self.player_hop_y += self.player_hop_vy * dt
            self.player_hop_vy += 1200.0 * dt
            if self.player_hop_y >= 0.0:
                self.player_hop_y = 0.0
                self.player_hop_vy = 0.0
        if self.inputs.consume_dash(now, self.dash_cooldown <= 0.0):
            dx = dx * 3.2 if dx != 0.0 else 3.2
            self.dash_cooldown = 1.0
            self.spawn_burst(self.player_x, self.player_y, PLAYER, 10)
            self._play_sfx("dash")
        if dx != 0.0 or dy != 0.0:
            mag = math.hypot(dx, dy)
            self.player_facing_dx = dx / mag
            self.player_facing_dy = dy / mag
        self.player_vx = dx * speed
        self.player_vy = dy * speed
        self.player_x = max(12.0, min(588.0, self.player_x + self.player_vx * dt))
        self.player_y = max(12.0, min(388.0, self.player_y + self.player_vy * dt))
        self.dash_cooldown = max(0.0, self.dash_cooldown - dt)
        self.idle_timer += dt
        for ob in self.obstacles:
            ob["angle"] = float(ob["angle"]) + float(ob["speed"]) * dt
        for node in self.collectibles:
            node["phase"] = float(node["phase"]) + dt * 3.0
        kept: list[dict[str, float]] = []
        for node in self.collectibles:
            dist = abs(float(node["x"]) - self.player_x) + abs(
                float(node["y"]) - (self.player_y + self.player_hop_y)
            )
            if dist < 24.0:
                gained = 100 * self.combo
                self.score += gained
                self.combo = min(self.combo + 1, 8)
                self.combo_timer = 2.5
                self.wave_orbs_collected += 1
                self.spawn_burst(float(node["x"]), float(node["y"]), GOLD, 15)
                self._play_sfx("collect")
                self._announce_state(f"Orb collected! +{gained}")
            else:
                kept.append(node)
        self.collectibles = kept
        while len(self.collectibles) < 3:
            self.collectibles.append(
                {
                    "x": self.rng.uniform(60.0, 540.0),
                    "y": self.rng.uniform(60.0, 340.0),
                    "phase": self.rng.uniform(0.0, 3.0),
                }
            )
        if self.wave_orbs_collected >= self.wave_orbs_target:
            self.advance_wave()
        for ob in self.obstacles:
            ang = float(ob["angle"])
            length = float(ob["length"])
            cx = float(ob["x"])
            cy = float(ob["y"])
            x1 = cx + length * math.cos(ang) / 2.0
            y1 = cy + length * math.sin(ang) / 2.0
            x2 = cx - length * math.cos(ang) / 2.0
            y2 = cy - length * math.sin(ang) / 2.0
            dist = self._point_segment_distance(
                self.player_x, self.player_y + self.player_hop_y, x1, y1, x2, y2
            )
            if dist < (self.player_radius + 6.0):
                if self.invulnerable_timer <= 0.0:
                    self.health -= 1
                    self.invulnerable_timer = 1.0
                    self.hitstop_timer = 0.15
                    self.hitstop_frames = 3
                    self.shake_trauma = min(1.0, self.shake_trauma + 0.6)
                    self._play_sfx("hit")
                    self.spawn_burst(self.player_x, self.player_y, HAZARD, 12)
                    if self.health <= 0:
                        self.state = "game_over"
                        self._play_sfx("game_over")
                        self._announce_state(f"GAME OVER - final score: {self.score}")
                        break
                    self._announce_state(f"Hazard hit! Hearts remaining: {self.health}")
                    break
        self.high_score = max(self.high_score, self.score)
        if self.state == "playing" and self.challenge_time >= 10.0:
            if self.score > 0:
                self.state = "win"
                self._play_sfx("win")
                self._announce_state(f"YOU WIN! Final score: {self.score}")
            else:
                self.state = "time_up"
                self._announce_state("TIME UP - no score")

    def _tick(self) -> None:
        """Render pump callback scheduled via after(16)."""
        now = _time.monotonic()
        elapsed = now - self._last_frame
        self._last_frame = now
        if not self._destroyed:
            self.loop.step(elapsed, self.update_simulation)
        self._render()
        self.shake_trauma = max(0.0, self.shake_trauma - 2.0 * min(elapsed, 0.25))
        if not self._destroyed:
            try:
                self._after_id = self.root.after(16, self._tick)
            except Exception:
                self._after_id = None

    def _render_overlay(self, ox: float, oy: float) -> None:
        ov = self._canvas_items.get("overlay", {})
        veil = ov.get("veil")
        title_id = ov.get("title")
        score_id = ov.get("score")
        prompt_id = ov.get("prompt")
        if self.state not in ("game_over", "win", "time_up"):
            for item in (veil, title_id, score_id, prompt_id):
                try:
                    self.canvas.itemconfig(item, state="hidden")
                except Exception:
                    pass
            return
        if self.state == "game_over":
            title_str, title_color = "GAME OVER", HAZARD
        elif self.state == "win":
            title_str, title_color = "YOU WIN!", PLAYER
        else:
            title_str, title_color = "TIME UP", GOLD
        try:
            self.canvas.coords(veil, 0, 0, CANVAS_W, CANVAS_H)
            self.canvas.itemconfig(veil, state="normal")
            self.canvas.coords(title_id, CANVAS_W // 2 + ox, 160 + oy)
            self.canvas.itemconfig(title_id, text=title_str, fill=title_color, state="normal")
            self.canvas.coords(score_id, CANVAS_W // 2 + ox, 210 + oy)
            self.canvas.itemconfig(
                score_id,
                text=f"Score {self.score}  Best {self.high_score}  Wave {self.wave}",
                fill=CHROME,
                state="normal",
            )
            self.canvas.coords(prompt_id, CANVAS_W // 2 + ox, 260 + oy)
            self.canvas.itemconfig(
                prompt_id,
                text="Press 'R' or click Restart to Play Again",
                fill=CHROME,
                state="normal",
            )
        except Exception:
            pass
        try:
            drawn = getattr(self.canvas, "drawn", None)
            if isinstance(drawn, list):
                drawn.append(("rect", (), {}))
                drawn.append(("text", (), {"text": title_str}))
                drawn.append(("text", (), {"text": f"Score {self.score}  Best {self.high_score}"}))
                drawn.append(("text", (), {"text": "Press 'R' or click Restart to Play Again"}))
        except Exception:
            pass

    def _render_hud(self) -> None:
        left_text = f"Score: {self.score}  Best: {self.high_score}"
        self._set_label_throttled(self.left_hud_label, left_text, "hud_left")
        hearts = "♥" * max(0, self.health) + "♡" * max(0, self.max_health - self.health)
        center_text = f"Wave: {self.wave}  Stars: {self.stars}  {hearts}"
        self._set_label_throttled(self.center_hud_label, center_text, "hud_center")
        state_display = {
            "time_up": "Time Up",
            "game_over": "Game Over",
            "win": "You Win",
            "playing": "Playing",
        }.get(self.state, self.state)
        dash_str = "Dash ready" if self.dash_cooldown <= 0.0 else f"Dash {self.dash_cooldown:.1f}s"
        paused_str = "PAUSED  " if self.loop.is_paused else ""
        right_text = f"{paused_str}T {self.challenge_time:.1f}s  {dash_str}  {state_display}"
        self._set_label_throttled(self.right_hud_label, right_text, "hud_sub")

    def _render(self) -> None:
        """Redraw canvas scene and HUD in place."""
        trauma2 = self.shake_trauma * self.shake_trauma
        ox = random.uniform(-4.0, 4.0) * trauma2
        oy = random.uniform(-4.0, 4.0) * trauma2
        try:
            self.canvas.coords(
                self._canvas_items["border"], 4 + ox, 4 + oy, CANVAS_W - 4 + ox, CANVAS_H - 4 + oy
            )
            eff_y = self.player_y + self.player_hop_y
            body = self._canvas_items["player_body"]
            eye = self._canvas_items["player_eye"]
            if self.invulnerable_timer > 0.0 and int(self.invulnerable_timer * 10) % 2 == 1:
                self.canvas.itemconfig(body, state="hidden")
                self.canvas.itemconfig(eye, state="hidden")
            else:
                r = self.player_radius
                self.canvas.coords(
                    body,
                    self.player_x - r + ox,
                    eff_y - r + oy,
                    self.player_x + r + ox,
                    eff_y + r + oy,
                )
                self.canvas.itemconfig(body, state="normal")
                ex = self.player_x + self.player_facing_dx * 6.0 + ox
                ey = eff_y + self.player_facing_dy * 6.0 + oy
                self.canvas.coords(eye, ex - 3, ey - 3, ex + 3, ey + 3)
                self.canvas.itemconfig(eye, state="normal")
            slots = self._canvas_items.get("obstacles", [])
            for idx, (line_id, pivot_id) in enumerate(slots):
                if idx < len(self.obstacles):
                    ob = self.obstacles[idx]
                    ang = float(ob["angle"])
                    length = float(ob["length"])
                    x0 = float(ob["x"])
                    y0 = float(ob["y"])
                    x1 = x0 + length * math.cos(ang) / 2.0
                    y1 = y0 + length * math.sin(ang) / 2.0
                    x2 = x0 - length * math.cos(ang) / 2.0
                    y2 = y0 - length * math.sin(ang) / 2.0
                    self.canvas.coords(line_id, x1 + ox, y1 + oy, x2 + ox, y2 + oy)
                    self.canvas.itemconfig(line_id, state="normal")
                    self.canvas.coords(pivot_id, x0 - 8 + ox, y0 - 8 + oy, x0 + 8 + ox, y0 + 8 + oy)
                    self.canvas.itemconfig(pivot_id, state="normal")
                else:
                    self.canvas.itemconfig(line_id, state="hidden")
                    self.canvas.itemconfig(pivot_id, state="hidden")
            cslots = self._canvas_items.get("collectibles", [])
            for idx, d_id in enumerate(cslots):
                if idx < len(self.collectibles):
                    node = self.collectibles[idx]
                    pulse = 8.0 + 2.0 * math.sin(float(node["phase"]))
                    nx = float(node["x"]) + ox
                    ny = float(node["y"]) + oy
                    self.canvas.coords(
                        d_id, nx, ny - pulse, nx + pulse, ny, nx, ny + pulse, nx - pulse, ny
                    )
                    self.canvas.itemconfig(d_id, state="normal")
                else:
                    self.canvas.itemconfig(d_id, state="hidden")
            pslots = self._canvas_items.get("particles", [])
            for idx, p_id in enumerate(pslots):
                if idx < len(self.particles):
                    p = self.particles[idx]
                    self.canvas.coords(
                        p_id,
                        float(p["x"]) - 2 + ox,
                        float(p["y"]) - 2 + oy,
                        float(p["x"]) + 2 + ox,
                        float(p["y"]) + 2 + oy,
                    )
                    self.canvas.itemconfig(
                        p_id, fill=str(p["color"]), outline=str(p["color"]), state="normal"
                    )
                else:
                    self.canvas.itemconfig(p_id, state="hidden")
        except Exception:
            pass
        try:
            self._render_overlay(ox, oy)
        except Exception:
            pass
        try:
            self._render_hud()
        except Exception:
            pass

    def stop(self, timeout_sec: float = 2.0) -> None:
        """Bounded teardown: cancel callbacks and destroy the window.

        Args:
            timeout_sec: Maximum seconds to wait for destruction.
        """
        try:
            if self._after_id is not None:
                try:
                    self.root.after_cancel(self._after_id)
                except Exception:
                    pass
                self._after_id = None
            try:
                self.root.unbind_all("<KeyPress>")
            except Exception:
                pass
            try:
                self.root.unbind_all("<KeyRelease>")
            except Exception:
                pass
            done = threading.Event()

            def _teardown() -> None:
                try:
                    self.root.destroy()
                except Exception:
                    pass
                finally:
                    done.set()

            try:
                self.root.after(0, _teardown)
            except Exception:
                done.set()
            done.wait(timeout=min(timeout_sec, 2.0))
            self._destroyed = True
        except Exception:
            pass


def main() -> int:
    """Launch the TakeTurn Arena window."""
    arena = TaketurnArena()
    try:
        arena.root.mainloop()
    finally:
        try:
            payload = arena.saves.load()
        except Exception:
            payload = arena.saves.default_data()
        payload["high_score"] = max(int(payload.get("high_score", 0)), int(arena.high_score))
        try:
            arena.saves.save(payload)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    main()
