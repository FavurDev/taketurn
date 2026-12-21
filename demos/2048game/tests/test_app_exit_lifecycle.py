"""Headless TDD tests for GR-ace8aea2.3.1: App exit lifecycle and display ownership."""

from __future__ import annotations

import random
import sys
import threading
import types
from pathlib import Path

import pytest

from src.game import main as game_main
from src.game.achievements import Achievements
from src.game.app import App
from src.game.board import Board
from src.game.history import History
from src.game.score import Score
from src.game.twist import Twist
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.tools import CoreTools
from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher
from src.instrumentation.dispatcher.hook import install


def _make_stub_pygame(
    event_batches: list[list[object]],
    event_log: list[str],
) -> types.ModuleType:
    """Build a minimal headless pygame stub recording display.quit() calls."""
    mod = types.ModuleType("pygame")
    mod.QUIT = 256  # type: ignore[attr-defined]
    mod.KEYDOWN = 768  # type: ignore[attr-defined]
    mod.MOUSEBUTTONUP = 1026  # type: ignore[attr-defined]
    mod.K_UP = 1073741906  # type: ignore[attr-defined]
    mod.K_DOWN = 1073741905  # type: ignore[attr-defined]
    mod.K_LEFT = 1073741904  # type: ignore[attr-defined]
    mod.K_RIGHT = 1073741903  # type: ignore[attr-defined]
    mod.K_ESCAPE = 27  # type: ignore[attr-defined]
    mod.K_u = 117  # type: ignore[attr-defined]
    mod.K_z = 122  # type: ignore[attr-defined]
    mod.K_r = 114  # type: ignore[attr-defined]

    class _Error(Exception):
        pass

    mod.error = _Error  # type: ignore[attr-defined]

    batches = list(event_batches)

    class _EventNS:
        @staticmethod
        def get() -> list[object]:
            if batches:
                return batches.pop(0)
            return []

    class _Surface:
        def fill(self, *_args: object, **_kwargs: object) -> None:
            pass

    class _DisplayNS:
        quit_count = 0

        @classmethod
        def init(cls) -> None:
            event_log.append("display.init")

        @classmethod
        def set_mode(cls, _size: object) -> _Surface:
            return _Surface()

        @classmethod
        def set_caption(cls, _title: str) -> None:
            pass

        @classmethod
        def flip(cls) -> None:
            pass

        @classmethod
        def quit(cls) -> None:
            cls.quit_count += 1
            event_log.append("display.quit")

    class _Clock:
        def tick(self, _fps: int) -> int:
            return 16

    class _TimeNS:
        Clock = _Clock

    class _FontNS:
        @staticmethod
        def init() -> None:
            pass

        @staticmethod
        def SysFont(*_args: object, **_kwargs: object) -> object:
            return object()

    mod.event = _EventNS  # type: ignore[attr-defined]
    mod.display = _DisplayNS  # type: ignore[attr-defined]
    mod.time = _TimeNS  # type: ignore[attr-defined]
    mod.font = _FontNS  # type: ignore[attr-defined]
    mod.init = lambda: None  # type: ignore[attr-defined]
    return mod


def _make_app(tmp_path: Path, event_log: list[str]) -> App:
    """Create a real App wired with a headless render recorder."""
    board = Board(rng=random.Random(42))
    board.spawn_tile()
    board.spawn_tile()
    app = App(
        board=board,
        score=Score(),
        history=History(),
        achievements=Achievements(),
        twist=Twist(rng=random.Random(42)),
        high_score_path=tmp_path / "highscore.json",
    )
    app.initialize = lambda: None  # type: ignore[method-assign]
    app.clock = types.SimpleNamespace(tick=lambda _fps: 16)  # type: ignore[assignment]
    orig_exit = app.request_exit

    def _recording_exit() -> None:
        event_log.append("exit")
        orig_exit()

    app.request_exit = _recording_exit  # type: ignore[method-assign]
    app.render_frame = lambda: event_log.append("render")  # type: ignore[method-assign]
    return app


def test_request_exit_does_not_call_display_quit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """App.request_exit() must only stop the loop and save high score, never quit display."""
    event_log: list[str] = []
    stub = _make_stub_pygame([], event_log)
    monkeypatch.setitem(sys.modules, "pygame", stub)
    app = _make_app(tmp_path, event_log)
    app.running = True

    app.request_exit()

    assert stub.display.quit_count == 0
    assert app.running is False


def test_escape_key_breaks_loop_without_rendering(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pressing Escape breaks out of App.run() without rendering a dead frame."""
    event_log: list[str] = []
    stub = _make_stub_pygame([], event_log)
    esc_event = types.SimpleNamespace(type=stub.KEYDOWN, key=stub.K_ESCAPE)
    stub = _make_stub_pygame([[esc_event]], event_log)
    monkeypatch.setitem(sys.modules, "pygame", stub)
    app = _make_app(tmp_path, event_log)

    app.run()

    assert app.running is False
    assert "exit" in event_log
    exit_idx = event_log.index("exit")
    assert "render" not in event_log[exit_idx:]


def test_quit_event_breaks_before_render(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Receiving pygame.QUIT breaks out of App.run() with zero renders."""
    event_log: list[str] = []
    stub = _make_stub_pygame([], event_log)
    quit_event = types.SimpleNamespace(type=stub.QUIT)
    stub = _make_stub_pygame([[quit_event]], event_log)
    monkeypatch.setitem(sys.modules, "pygame", stub)
    app = _make_app(tmp_path, event_log)

    app.run()

    assert app.running is False
    assert event_log.count("render") == 0


def test_run_renders_normally_when_no_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Normal non-exit input renders once, then QUIT exits cleanly."""
    event_log: list[str] = []
    stub = _make_stub_pygame([], event_log)
    left_event = types.SimpleNamespace(type=stub.KEYDOWN, key=stub.K_LEFT)
    quit_event = types.SimpleNamespace(type=stub.QUIT)
    stub = _make_stub_pygame([[left_event], [quit_event]], event_log)
    monkeypatch.setitem(sys.modules, "pygame", stub)
    app = _make_app(tmp_path, event_log)

    app.run()

    assert event_log.count("render") == 1
    assert app.running is False


def test_main_returns_zero_on_escape_and_quits_display_after_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """main.main() returns 0 on Escape and calls pygame.display.quit() only after run() returns."""
    event_log: list[str] = []
    stub = _make_stub_pygame([], event_log)
    esc_event = types.SimpleNamespace(type=stub.KEYDOWN, key=stub.K_ESCAPE)
    stub = _make_stub_pygame([[esc_event]], event_log)
    monkeypatch.setitem(sys.modules, "pygame", stub)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    orig_run = App.run

    def _wrapped_run(self: App) -> None:
        self.initialize = lambda: None  # type: ignore[method-assign]
        self.clock = types.SimpleNamespace(tick=lambda _fps: 16)  # type: ignore[assignment]
        self.render_frame = lambda: event_log.append("render")  # type: ignore[method-assign]
        orig_run(self)
        event_log.append("run_returned")

    monkeypatch.setattr(App, "run", _wrapped_run)

    rc = game_main.main()

    assert rc == 0
    assert stub.display.quit_count == 1
    assert "run_returned" in event_log
    assert "display.quit" in event_log
    assert event_log.index("run_returned") < event_log.index("display.quit")


def test_hook_services_once_per_frame_repeated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeating the hooked App.run() lifecycle 3x passes deterministically with zero errors."""
    n_frames = 10
    for iteration in range(3):
        event_log: list[str] = []
        stub = _make_stub_pygame([], event_log)
        monkeypatch.setitem(sys.modules, "pygame", stub)

        board = Board(rng=random.Random(42 + iteration))
        board.spawn_tile()
        board.spawn_tile()
        app = App(
            board=board,
            score=Score(),
            history=History(),
            achievements=Achievements(),
            twist=Twist(rng=random.Random(42 + iteration)),
            high_score_path=tmp_path / f"hs_{iteration}.json",
        )
        app.initialize = lambda: None  # type: ignore[method-assign]
        app.clock = types.SimpleNamespace(tick=lambda _fps: 16)  # type: ignore[assignment]
        app.render_frame = lambda: None  # type: ignore[method-assign]

        port = ModelPort(app)
        core = CoreTools(port)
        dispatcher = MainThreadDispatcher(core)
        handle = install(app, dispatcher)
        frame_counter = [0]
        hooked_render = app.render_frame

        def _counting_render(
            _fc: list[int] = frame_counter,
            _hr: object = hooked_render,
            _app: App = app,
        ) -> None:
            _fc[0] += 1
            _hr()  # type: ignore[operator]
            if _fc[0] >= n_frames:
                _app.request_exit()

        app.render_frame = _counting_render  # type: ignore[method-assign]
        worker_result: list[object] = [None]
        submitted = threading.Event()

        def _worker(
            _sub: threading.Event = submitted,
            _res: list[object] = worker_result,
            _disp: MainThreadDispatcher = dispatcher,
        ) -> None:
            _sub.set()
            _res[0] = _disp.submit("get_state")

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        assert submitted.wait(2.0)
        try:
            app.run()
        finally:
            thread.join(5.0)
            handle.uninstall()
            dispatcher.shutdown()

        assert dispatcher.frame == n_frames
        assert frame_counter[0] == n_frames
        assert app.running is False
        assert stub.display.quit_count == 0
