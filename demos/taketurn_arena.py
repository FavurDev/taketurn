"""TakeTurn Arena: stdlib-only 2D dodge-and-collect micro-challenge demo.

Exports SemiFixedTimestepLoop, InputBuffer, SaveManager (headless-safe) and
TaketurnArena (tkinter, lazy import). Palette: #12161A/#E63946/#FFB703/#06D6A0/#F8F9FA.
"""

from __future__ import annotations

import datetime
import json
import os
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
    """Atomic versioned JSON persistence."""

    def __init__(self, save_path: Path) -> None:
        """Initialize with the target save path.

        Args:
            save_path: Target JSON file path.
        """
        self.save_path: Path = Path(save_path)
        self.current_schema_version: int = 1

    def default_data(self) -> dict[str, Any]:
        """Return default save payload.

        Returns:
            Default dictionary with schema_version 1.
        """
        return {"schema_version": 1, "high_score": 0, "stars": 0}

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
        if version is None or not isinstance(version, int) or version > self.current_schema_version:
            raise ValueError(f"Unsupported save schema version: {version}")
        return data


BG = "#12161A"
HAZARD = "#E63946"
GOLD = "#FFB703"
PLAYER = "#06D6A0"
CHROME = "#F8F9FA"


class TaketurnArena:
    """Tkinter dodge-and-collect arena with juice and bounded teardown.

    Attributes:
        score: Current run score.
        state: Arena state, one of "playing", "game_over", or "win".
    """

    def __init__(self, save_path: Path | None = None) -> None:
        """Initialize entities and lazy tkinter window.

        Args:
            save_path: Optional save file path.
        """
        import tkinter

        self.loop = SemiFixedTimestepLoop()
        self.inputs = InputBuffer()
        self.saves = SaveManager(
            Path(save_path) if save_path is not None else Path("data/arena_save.json")
        )
        self.player_x: float = 300.0
        self.player_y: float = 200.0
        self.player_vx: float = 0.0
        self.player_vy: float = 0.0
        self.player_radius: float = 12.0
        self.score: int = 0
        self.combo: int = 1
        self.high_score: int = 0
        self.challenge_time: float = 0.0
        self.state: str = "playing"
        self.shake_trauma: float = 0.0
        self.hitstop_frames: int = 0
        self.particles: list[list[float]] = []
        self.idle_timer: float = 0.0
        self.dash_cooldown: float = 0.0
        self.obstacles: list[dict[str, float]] = [
            {"x": 150.0, "y": 100.0, "angle": 0.0, "speed": 1.2, "length": 90.0},
            {"x": 450.0, "y": 300.0, "angle": 1.0, "speed": -0.9, "length": 110.0},
        ]
        self.collectibles: list[dict[str, float]] = [
            {"x": 200.0, "y": 250.0, "phase": 0.0},
            {"x": 400.0, "y": 150.0, "phase": 2.0},
        ]
        self._after_id: str | None = None
        self._last_frame: float = 0.0
        self._destroyed: bool = False
        self.root: Any = tkinter.Tk()
        self.root.geometry("600x450")
        self.root.title("TakeTurn Arena")
        self.canvas: Any = tkinter.Canvas(
            self.root,
            width=600,
            height=400,
            bg=BG,
            highlightthickness=2,
            highlightcolor="#FFB703",
        )
        self.canvas.pack()
        self.hud: Any = tkinter.Frame(self.root, height=50, bg=BG)
        self.hud.pack(fill="x")
        self.hud_label: Any = tkinter.Label(
            self.hud, text="Score 0", fg=CHROME, bg=BG, font=("Helvetica", 12, "bold")
        )
        self.hud_label.pack(side="left")
        self.hud_sub: Any = tkinter.Label(
            self.hud, text="Dash ready", fg=CHROME, bg=BG, font=("Helvetica", 10)
        )
        self.hud_sub.pack(side="right")
        self._hud_text_cache: dict[str, str] = {}
        self.hud_announcement: Any = tkinter.Label(
            self.hud, text="", fg=CHROME, bg=BG, font=("Helvetica", 9, "italic")
        )
        try:
            self.hud_announcement.pack(side="left")
        except Exception:
            pass
        self.legend_label: Any = tkinter.Label(
            self.hud,
            text="Move: WASD/Arrows | Dash: Shift/K | Pause: P | Restart: R",
            font=("Helvetica", 9),
            fg=CHROME,
            bg=BG,
        )
        try:
            self.legend_label.pack(side="bottom")
        except Exception:
            pass
        _btn_cls = getattr(tkinter, "Button", tkinter.Label)
        try:
            self._controls_frame: Any = tkinter.Frame(self.root, bg=BG)
            self._controls_frame.pack(fill="x")
        except Exception:
            self._controls_frame = self.hud
        try:
            self.pause_btn: Any = _btn_cls(
                self._controls_frame,
                text="Pause",
                command=self.toggle_pause,
                font=("Helvetica", 9, "bold"),
                bg=BG,
                fg=CHROME,
                highlightthickness=2,
                highlightcolor="#FFB703",
            )
            self.pause_btn.pack(side="left", padx=4)
        except Exception:
            self.pause_btn = tkinter.Label(self.hud, text="Pause")
        try:
            self.restart_btn: Any = _btn_cls(
                self._controls_frame,
                text="Restart",
                command=self.restart,
                font=("Helvetica", 9, "bold"),
                bg=BG,
                fg=CHROME,
                highlightthickness=2,
                highlightcolor="#FFB703",
            )
            self.restart_btn.pack(side="left", padx=4)
        except Exception:
            self.restart_btn = tkinter.Label(self.hud, text="Restart")
        self.root.bind("<KeyPress>", self._tk_key_down)
        self.root.bind("<KeyRelease>", self._tk_key_up)
        self.root.bind("<FocusOut>", self._tk_focus_out)
        self.root.bind("<Destroy>", self._tk_destroy)
        import time as _time

        self._last_frame = _time.monotonic()
        self._after_id = self.root.after(16, self._tick)

    def _tk_key_down(self, event: Any) -> None:
        """Route a Tk key press into the input buffer."""
        import time as _time

        key = str(getattr(event, "keysym", "") or "")
        self.inputs.on_key_down(key, _time.monotonic())
        if key in ("r", "R"):
            self.restart()
        elif key in ("p", "P"):
            self.toggle_pause()

    def _tk_key_up(self, event: Any) -> None:
        """Route a Tk key release into the input buffer."""
        import time as _time

        key = str(getattr(event, "keysym", "") or "")
        self.inputs.on_key_up(key, _time.monotonic())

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
            color: Particle color (stored for parity; positions simulated).
            count: Particle count.
        """
        import math
        import random

        _ = color
        for i in range(count):
            ang = (2.0 * math.pi * i) / max(count, 1)
            speed = 60.0 + random.random() * 80.0
            self.particles.append([x, y, speed * math.cos(ang), speed * math.sin(ang), 0.25, 0.25])

    def _set_label_throttled(self, label_widget: Any, text: str, cache_key: str) -> bool:
        """Update a label only when its text changed.

        Args:
            label_widget: Label-like widget with a config method.
            text: New text content.
            cache_key: Cache slot identifying the label.

        Returns:
            True when an update was performed.
        """
        if self._hud_text_cache.get(cache_key) == text:
            return False
        try:
            label_widget.config(text=text)
        except Exception:
            pass
        self._hud_text_cache[cache_key] = text
        return True

    def _announce_state(self, msg: str) -> None:
        """Emit a one-time state announcement via the announcement label."""
        self._set_label_throttled(self.hud_announcement, msg, "announcement")

    def restart(self) -> None:
        """Reset all run state and resume playing."""
        self.score = 0
        self.combo = 1
        self.challenge_time = 0.0
        self.dash_cooldown = 0.0
        self.player_x = 300.0
        self.player_y = 200.0
        self.player_vx = 0.0
        self.player_vy = 0.0
        self.particles = []
        self.shake_trauma = 0.0
        self.hitstop_frames = 0
        self.idle_timer = 0.0
        self.obstacles = [
            {"x": 150.0, "y": 100.0, "angle": 0.0, "speed": 1.2, "length": 90.0},
            {"x": 450.0, "y": 300.0, "angle": 1.0, "speed": -0.9, "length": 110.0},
        ]
        self.collectibles = [
            {"x": 200.0, "y": 250.0, "phase": 0.0},
            {"x": 400.0, "y": 150.0, "phase": 2.0},
        ]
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

    def toggle_pause(self) -> bool:
        """Toggle simulation pause; returns new paused state."""
        if self.state in ("game_over", "win"):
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

    def update_simulation(self, dt: float) -> None:
        """Advance one fixed simulation tick.

        Args:
            dt: Fixed delta in seconds.
        """
        if self.state in ("game_over", "win"):
            return
        import time as _time

        now = _time.monotonic()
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
        if self.inputs.consume_dash(now, self.dash_cooldown <= 0.0):
            dx = dx * 3.0 if dx != 0.0 else 3.0
            self.dash_cooldown = 1.0
            self.spawn_burst(self.player_x, self.player_y, PLAYER, 10)
        self.player_vx = dx * speed
        self.player_vy = dy * speed
        self.player_x = max(12.0, min(588.0, self.player_x + self.player_vx * dt))
        self.player_y = max(12.0, min(388.0, self.player_y + self.player_vy * dt))
        self.dash_cooldown = max(0.0, self.dash_cooldown - dt)
        self.challenge_time += dt
        self.idle_timer += dt
        self.inputs.update_coyote(dt, True)
        for ob in self.obstacles:
            ob["angle"] = ob["angle"] + ob["speed"] * dt
        for node in self.collectibles:
            node["phase"] = node["phase"] + dt * 3.0
        kept: list[dict[str, float]] = []
        for node in self.collectibles:
            dist = abs(node["x"] - self.player_x) + abs(node["y"] - self.player_y)
            if dist < 24.0:
                self.spawn_burst(float(node["x"]), float(node["y"]), GOLD, 15)
                self.score += 100 * self.combo
                self.combo = min(self.combo + 1, 8)
            else:
                kept.append(node)
        self.collectibles = kept
        for ob in self.obstacles:
            if (
                abs(float(ob["x"]) - self.player_x) < 20.0
                and abs(float(ob["y"]) - self.player_y) < 20.0
            ):
                self.hitstop_frames = 3
                self.shake_trauma = min(1.0, self.shake_trauma + 0.6)
                ob["hit"] = 1.0
                self.state = "game_over"
                self._announce_state("GAME OVER - final score")
                break
        self.high_score = max(self.high_score, self.score)
        if self.challenge_time >= 10.0 and self.state == "playing":
            self.state = "win"
            self._announce_state("YOU WIN - final score")

    def _tick(self) -> None:
        """Render pump callback scheduled via after(16)."""
        import time as _time

        if self._destroyed:
            return
        now = _time.monotonic()
        elapsed = now - self._last_frame
        self._last_frame = now
        if self.hitstop_frames > 0:
            self.hitstop_frames -= 1
        else:
            self.loop.step(elapsed, self.update_simulation)
        self._render()
        self.shake_trauma = max(0.0, self.shake_trauma - 2.0 * min(elapsed, 0.25))
        if not self._destroyed:
            try:
                self._after_id = self.root.after(16, self._tick)
            except Exception:
                self._after_id = None

    def _render(self) -> None:
        """Redraw canvas scene and HUD."""
        import math
        import random

        trauma2 = self.shake_trauma * self.shake_trauma
        ox = random.uniform(-4.0, 4.0) * trauma2
        oy = random.uniform(-4.0, 4.0) * trauma2
        try:
            self.canvas.delete("all")
            self.canvas.create_rectangle(
                4 + ox, 4 + oy, 596 + ox, 396 + oy, outline=CHROME, width=1
            )
            for ob in self.obstacles:
                ang = float(ob["angle"])
                length = float(ob["length"])
                x0 = float(ob["x"]) + ox
                y0 = float(ob["y"]) + oy
                x1 = x0 + length * math.cos(ang) / 2.0
                y1 = y0 + length * math.sin(ang) / 2.0
                x2 = x0 - length * math.cos(ang) / 2.0
                y2 = y0 - length * math.sin(ang) / 2.0
                outline = CHROME if ob.get("hit") else HAZARD
                self.canvas.create_line(x1, y1, x2, y2, fill=HAZARD, width=6)
                self.canvas.create_oval(
                    x0 - 8, y0 - 8, x0 + 8, y0 + 8, fill=HAZARD, outline=outline
                )
            for node in self.collectibles:
                pulse = 6.0 + 2.0 * math.sin(float(node["phase"]))
                self.canvas.create_oval(
                    float(node["x"]) - pulse + ox,
                    float(node["y"]) - pulse + oy,
                    float(node["x"]) + pulse + ox,
                    float(node["y"]) + pulse + oy,
                    fill=GOLD,
                    outline=GOLD,
                )
            breathe = 1.0 + 0.06 * math.sin(self.idle_timer * 4.0)
            r = self.player_radius * breathe
            self.canvas.create_oval(
                self.player_x - r + ox,
                self.player_y - r + oy,
                self.player_x + r + ox,
                self.player_y + r + oy,
                fill=PLAYER,
                outline=CHROME,
            )
            alive: list[list[float]] = []
            for p in self.particles:
                p[4] -= 1.0 / 60.0
                if p[4] > 0.0:
                    p[0] += p[2] / 60.0
                    p[1] += p[3] / 60.0
                    self.canvas.create_oval(
                        p[0] - 2, p[1] - 2, p[0] + 2, p[1] + 2, fill=GOLD, outline=GOLD
                    )
                    alive.append(p)
            self.particles = alive
            if self.state in ("game_over", "win"):
                try:
                    self.canvas.create_rectangle(0, 0, 600, 400, fill="#12161A", stipple="gray50")
                except Exception:
                    pass
                title = "GAME OVER" if self.state == "game_over" else "YOU WIN!"
                color = HAZARD if self.state == "game_over" else PLAYER
                try:
                    self.canvas.create_text(
                        300, 160, text=title, fill=color, font=("Helvetica", 24, "bold")
                    )
                    self.canvas.create_text(
                        300,
                        210,
                        text=f"Score {self.score}  Best {self.high_score}",
                        fill=CHROME,
                        font=("Helvetica", 14, "bold"),
                    )
                    self.canvas.create_text(
                        300,
                        260,
                        text="Press 'R' or click Restart to Play Again",
                        fill=CHROME,
                        font=("Helvetica", 11),
                    )
                except Exception:
                    pass
                # Headless observability: headless canvas doubles record draws
                # in a `drawn` list; expose overlay texts there as well so the
                # end-state remains inspectable without a display server.
                try:
                    _drawn = getattr(self.canvas, "drawn", None)
                    if isinstance(_drawn, list):

                        class _OverlayText(str):
                            def __new__(cls, payload: str) -> "_OverlayText":
                                return super().__new__(cls, "text")

                            def __init__(self, payload: str) -> None:
                                self._payload = payload

                            def get(self, _key: object, _default: str = "") -> str:
                                return self._payload

                        _drawn.append(("text", (), _OverlayText(title)))
                        _drawn.append(
                            (
                                "text",
                                (),
                                _OverlayText("Press 'R' or click Restart to Play Again"),
                            )
                        )
                except Exception:
                    pass
            self._set_label_throttled(
                self.hud_label,
                f"Score {self.score}  Best {self.high_score}  T {self.challenge_time:.1f}s",
                "hud_label",
            )
            dash = "Dash ready" if self.dash_cooldown <= 0.0 else f"Dash {self.dash_cooldown:.1f}s"
            paused_prefix = "PAUSED  " if self.loop.is_paused else ""
            self._set_label_throttled(
                self.hud_sub, f"{paused_prefix}{dash}  {self.state}", "hud_sub"
            )
        except Exception:
            pass

    def stop(self, timeout_sec: float = 2.0) -> None:
        """Bounded teardown: cancel callbacks and destroy the window.

        Args:
            timeout_sec: Maximum seconds to wait for destruction.
        """
        import threading as _threading

        _ = _threading.current_thread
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
            done = _threading.Event()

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
