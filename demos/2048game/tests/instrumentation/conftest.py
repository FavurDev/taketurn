"""Headless seeded App fixtures for instrumentation core-state tests. Stdlib only, no pygame."""

import asyncio
import copy
import io
import threading
import time

import os
import random

import pytest
from src.game.achievements import Achievements
from src.game.app import App
from src.game.board import Board
from src.game.history import History
from src.game.score import Score
from src.game.twist import Twist

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

_ENV_LEAK_PREFIXES = ("TAKETURN_", "FAVUR2048_")


def _watched_env_snapshot():
    """Snapshot watched enablement vars (keys and values)."""
    return {k: v for k, v in os.environ.items() if k.startswith(_ENV_LEAK_PREFIXES)}


@pytest.fixture(autouse=True)
def _no_env_leak(monkeypatch):
    """Fail any test leaving TAKETURN_*/FAVUR2048_* vars changed.

    monkeypatch-managed changes are explicitly undone before the
    comparison, so legitimate monkeypatch.setenv/delenv use passes.
    Failure message names keys only, never values.
    """
    before = _watched_env_snapshot()
    yield
    monkeypatch.undo()
    after = _watched_env_snapshot()
    leaked = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if leaked:
        pytest.fail("test leaked environment variables: " + ", ".join(leaked))


DEFAULT_SEED = 12345


def snapshot(app):
    """Capture an alias-free picture of the live game model plus high-score bytes."""
    raw_grid = getattr(getattr(app, "board", None), "_grid", None)
    grid_copy = [list(row) for row in raw_grid] if raw_grid is not None else None
    score_value = getattr(getattr(app, "score", None), "value", None)
    best_value = getattr(app, "best", None)
    move_count_value = getattr(app, "move_count", None)
    game_over_value = getattr(app, "game_over", None)
    running_value = getattr(app, "running", None)
    history = getattr(app, "history", None)
    depth_fn = getattr(history, "depth", None)
    history_depth_value = depth_fn() if callable(depth_fn) else None
    path_value = getattr(app, "high_score_path", None)
    norm_path = None if path_value is None else os.fspath(path_value)
    achievements = getattr(app, "achievements", None)
    unlocked = getattr(achievements, "unlocked", None) if achievements is not None else None
    achievements_value = tuple(sorted(unlocked)) if unlocked is not None else ()
    twist = getattr(app, "twist", None)
    peek_fn = getattr(twist, "peek", None)
    twist_preview_value = peek_fn() if callable(peek_fn) else None
    if path_value is None:
        high_score_bytes = None
    else:
        try:
            with open(path_value, "rb") as handle:
                high_score_bytes = handle.read()
        except FileNotFoundError:
            high_score_bytes = None
        except OSError:
            high_score_bytes = "<unreadable>"
    return {
        "grid": grid_copy,
        "score": score_value,
        "best": best_value,
        "move_count": move_count_value,
        "history_depth": history_depth_value,
        "game_over": game_over_value,
        "running": running_value,
        "high_score_path": norm_path,
        "achievements": achievements_value,
        "twist_preview": twist_preview_value,
        "high_score_bytes": high_score_bytes,
    }


@pytest.fixture(name="snapshot")
def _snapshot_fixture():
    """Return the snapshot helper function."""
    return snapshot


def build_app(seed, high_score_path):
    """Build a headless, seeded App without initialize() or reset_run()."""
    rng = random.Random(seed)
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=rng)
    twist = Twist(rng=rng)
    achievements = Achievements()
    score = Score(0)
    history = History()
    app = App(board, achievements, twist, high_score_path, score=score, history=history)
    board.spawn_tile()
    board.spawn_tile()
    twist.apply(board)
    return app


@pytest.fixture
def seeded_app(tmp_path):
    """Function-scoped headless App with seed 12345 and tmp high-score path."""
    return build_app(DEFAULT_SEED, tmp_path / "high_score.json")


@pytest.fixture
def app_factory():
    """Factory building independent seeded Apps: factory(seed, path) -> App."""

    def _make(seed, path):
        return build_app(seed, path)

    return _make


@pytest.fixture
def seeded_port(seeded_app):
    """ModelPort wrapped around the seeded_app fixture."""
    from src.instrumentation.core.model_port import ModelPort

    return ModelPort(seeded_app)


class SpyDispatcher:
    """Record submit calls and delegate to the real dispatcher."""

    def __init__(self, real_dispatcher):
        """Store the wrapped dispatcher and init the entries log."""
        self.real = real_dispatcher
        self.entries = []
        self._lock = threading.Lock()

    def submit(self, name, params=None, *, timeout_s=None, kind="tool"):
        """Record the call then delegate unchanged."""
        record = {
            "name": name,
            "params": copy.deepcopy(params) if params is not None else None,
            "kind": kind,
            "timeout_s": timeout_s,
            "caller_ident": threading.get_ident(),
            "caller_thread_name": threading.current_thread().name,
        }
        with self._lock:
            self.entries.append(record)
        return self.real.submit(name, params, timeout_s=timeout_s, kind=kind)

    def __getattr__(self, attr):
        """Forward unknown attributes to the real dispatcher."""
        return getattr(self.real, attr)


class CoreExecSpy:
    """Record execution thread idents and delegate to the real core."""

    def __init__(self, core):
        """Store the wrapped core and init the executions log."""
        self._core = core
        self.executions = []
        self._lock = threading.Lock()

    def call(self, name, params=None):
        """Record the tool execution ident then delegate."""
        with self._lock:
            self.executions.append({"kind": "tool", "name": name, "ident": threading.get_ident()})
        return self._core.call(name, params)

    def read_resource(self, uri):
        """Record the resource execution ident then delegate."""
        with self._lock:
            self.executions.append(
                {"kind": "resource", "name": uri, "ident": threading.get_ident()}
            )
        return self._core.read_resource(uri)

    def __getattr__(self, attr):
        """Forward unknown attributes to the wrapped core."""
        return getattr(self._core, attr)


class FramePump:
    """Own App/port/core/spies/dispatcher/adapter and the main-thread pump loop."""

    def __init__(self, app, high_score_path):
        """Build port, core, spies and dispatcher on the calling thread."""
        from src.instrumentation.core.model_port import ModelPort
        from src.instrumentation.core.tools import CoreTools
        from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher

        self.app = app
        self.main_ident = threading.get_ident()
        self.port = ModelPort(app)
        self.core = CoreTools(self.port, frame_source=lambda: 0)
        self.core_spy = CoreExecSpy(self.core)
        self.dispatcher = MainThreadDispatcher(
            self.core_spy, default_timeout_s=5.0, max_items_per_frame=32
        )
        self.submit_spy = SpyDispatcher(self.dispatcher)
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.adapter = None
        self.bridge = None
        self.url = None
        self.worker_thread = None
        self._done = threading.Event()
        self.default_timeout_s = 20.0
        self.leaked_threads = []

    def start_adapter(self, port=0):
        """Start the adapter on loopback and return the bound port."""
        from src.instrumentation.adapters.mcp_server.server import McpServerAdapter

        self.adapter = McpServerAdapter(
            self.submit_spy,
            host="127.0.0.1",
            port=port,
            stdout=self.stdout,
            stderr=self.stderr,
            submit_timeout_s=5.0,
        )
        bound = self.adapter.start()
        self.url = "http://127.0.0.1:" + str(bound) + "/mcp"
        return bound

    def start_bridge(self, url, *, token, session_id, **kwargs):
        """Start the real TTIC bridge over the spy dispatcher."""
        from src.instrumentation.adapters.ttic_bridge import TticBridge

        self.bridge = TticBridge(
            self.submit_spy,
            url=url,
            token=token,
            session_id=session_id,
            stderr=self.stderr,
            **kwargs,
        )
        self.adapter = self.bridge
        self.url = url
        self.bridge.start()
        return self.bridge

    def run(self, coro_factory, timeout_s=None):
        """Run a client coroutine on a worker thread while pumping frames."""
        budget = timeout_s if timeout_s is not None else self.default_timeout_s
        result_box = {"value": None, "error": None}
        self._done.clear()

        def worker_body():
            try:
                result_box["value"] = asyncio.run(coro_factory(self))
            except BaseException as exc:  # noqa: BLE001 -- re-raised to caller
                result_box["error"] = exc
            finally:
                self._done.set()

        self.worker_thread = threading.Thread(
            target=worker_body, name="favur2048-test-client", daemon=True
        )
        self.worker_thread.start()
        deadline = time.monotonic() + budget
        while not self._done.is_set() and time.monotonic() < deadline:
            self.dispatcher.service_frame()
            self._done.wait(0.002)
        if not self._done.is_set():
            self.dispatcher.shutdown()
            self.worker_thread.join(2.0)
            raise TimeoutError("client coroutine did not finish within " + str(budget) + "s")
        self.worker_thread.join(2.0)
        if self.worker_thread.is_alive():
            raise TimeoutError("client worker thread did not exit after completion")
        if result_box["error"] is not None:
            raise result_box["error"]
        return result_box["value"]

    def close(self):
        """Stop the adapter, shut down the dispatcher, join the worker."""
        if self.adapter is not None:
            self.adapter.stop()
        self.dispatcher.shutdown()
        if self.worker_thread is not None and self.worker_thread.is_alive():
            self.worker_thread.join(2.0)
        leaked = [
            t.name
            for t in threading.enumerate()
            if t.name in ("favur2048-mcp", "favur2048-ttic")
            or (self.worker_thread is not None and t is self.worker_thread)
        ]
        alive = [
            n for n in leaked if any(t.name == n and t.is_alive() for t in threading.enumerate())
        ]
        # worker thread that already exited is not a leak
        if self.worker_thread is not None and not self.worker_thread.is_alive():
            alive = [n for n in alive if n != self.worker_thread.name]
        self.leaked_threads = alive


@pytest.fixture
def ttic_listener_factory():
    """Create loopback listener doubles, stopping each on teardown."""

    from ._ttic_listener_double import TticListenerDouble

    created = []

    def make(
        mode="accept", *, expected_session_id=None, expected_token=None, register_error_code=-32001
    ):
        """Start a listener double and track it for teardown."""
        listener = TticListenerDouble(
            mode,
            expected_session_id=expected_session_id,
            expected_token=expected_token,
            register_error_code=register_error_code,
        )
        listener.start()
        created.append(listener)
        return listener

    yield make
    for listener in created:
        listener.stop()


@pytest.fixture
def ttic_pump(seeded_app, tmp_path):
    """Function-scoped FramePump with leaked favur2048-ttic thread assertion."""
    pump = FramePump(seeded_app, tmp_path / "high_score.json")
    try:
        yield pump
    finally:
        pump.close()
        assert not pump.leaked_threads, "leaked threads: " + ", ".join(pump.leaked_threads)


@pytest.fixture
def frame_pump(seeded_app, tmp_path):
    """Function-scoped started FramePump with thread-leak assertion on teardown."""
    pump = FramePump(seeded_app, tmp_path / "high_score.json")
    try:
        pump.start_adapter(port=0)
        yield pump
    finally:
        pump.close()
        assert not pump.leaked_threads, "leaked threads: " + ", ".join(pump.leaked_threads)


class ParityRig:
    """Own one App, one dispatcher and both live adapters for parity tests."""

    def __init__(
        self,
        app,
        high_score_path,
        *,
        dispatcher_timeout_s=5.0,
        submit_timeout_s=5.0,
        core=None,
        game_over_source=None,
    ):
        """Build port, core, spies and dispatcher on the calling thread."""
        from src.instrumentation.core.model_port import ModelPort
        from src.instrumentation.core.tools import CoreTools
        from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher

        self.app = app
        self.main_ident = threading.get_ident()
        self.port = ModelPort(app)
        if core is None:
            core = CoreTools(self.port, frame_source=lambda: 0)
        self.core = core
        self.core_spy = CoreExecSpy(self.core)
        kwargs = {"default_timeout_s": dispatcher_timeout_s, "max_items_per_frame": 32}
        if game_over_source is not None:
            kwargs["game_over_source"] = game_over_source
        self.dispatcher = MainThreadDispatcher(self.core_spy, **kwargs)
        self.submit_spy = SpyDispatcher(self.dispatcher)
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.adapter = None
        self.bridge = None
        self.listener = None
        self.mcp_url = None
        self.ttic_url = None
        self.worker_thread = None
        self._done = threading.Event()
        self.default_timeout_s = 20.0
        self.leaked_threads = []
        self.dispatcher_timeout_s = dispatcher_timeout_s
        self.submit_timeout_s = submit_timeout_s

    def start_mcp(self, port=0):
        """Start the real McpServerAdapter on 127.0.0.1:0 over the shared spy."""
        from src.instrumentation.adapters.mcp_server.server import McpServerAdapter

        self.adapter = McpServerAdapter(
            self.submit_spy,
            host="127.0.0.1",
            port=port,
            stdout=self.stdout,
            stderr=self.stderr,
            submit_timeout_s=self.submit_timeout_s,
        )
        bound = self.adapter.start()
        self.mcp_url = "http://127.0.0.1:" + str(bound) + "/mcp"
        return bound

    def start_ttic(self, listener, *, token, session_id, **kwargs):
        """Start the real TticBridge against a started listener double."""
        from src.instrumentation.adapters.ttic_bridge import TticBridge

        self.bridge = TticBridge(
            self.submit_spy,
            url=listener.url,
            token=token,
            session_id=session_id,
            stderr=self.stderr,
            **kwargs,
        )
        self.listener = listener
        self.ttic_url = listener.url
        self.bridge.start()
        return self.bridge

    def run(self, coro_factory, timeout_s=None):
        """Run a client coroutine on a worker thread while pumping frames."""
        budget = timeout_s if timeout_s is not None else self.default_timeout_s
        result_box = {"value": None, "error": None}
        self._done.clear()

        def worker_body():
            try:
                result_box["value"] = asyncio.run(coro_factory(self))
            except BaseException as exc:  # noqa: BLE001 -- re-raised to caller
                result_box["error"] = exc
            finally:
                self._done.set()

        self.worker_thread = threading.Thread(
            target=worker_body, name="favur2048-test-client", daemon=True
        )
        self.worker_thread.start()
        deadline = time.monotonic() + budget
        while not self._done.is_set() and time.monotonic() < deadline:
            self.dispatcher.service_frame()
            self._done.wait(0.002)
        if not self._done.is_set():
            self.dispatcher.shutdown()
            self.worker_thread.join(2.0)
            raise TimeoutError("client coroutine did not finish within " + str(budget) + "s")
        self.worker_thread.join(2.0)
        if self.worker_thread.is_alive():
            raise TimeoutError("client worker thread did not exit after completion")
        if result_box["error"] is not None:
            raise result_box["error"]
        return result_box["value"]

    def run_without_pump(self, coro_factory, timeout_s=None):
        """Run a client coroutine with no frame pumping (TIMEOUT/SHUTTING_DOWN)."""
        budget = timeout_s if timeout_s is not None else self.default_timeout_s
        result_box = {"value": None, "error": None}

        def worker_body():
            try:
                result_box["value"] = asyncio.run(coro_factory(self))
            except BaseException as exc:  # noqa: BLE001 -- re-raised to caller
                result_box["error"] = exc

        self.worker_thread = threading.Thread(
            target=worker_body, name="favur2048-test-client", daemon=True
        )
        self.worker_thread.start()
        self.worker_thread.join(budget)
        if self.worker_thread.is_alive():
            raise TimeoutError("client coroutine did not finish within " + str(budget) + "s")
        if result_box["error"] is not None:
            raise result_box["error"]
        return result_box["value"]

    def close(self):
        """Stop both adapters, shut down the dispatcher, record leaks."""
        if self.adapter is not None:
            self.adapter.stop()
        if self.bridge is not None:
            self.bridge.stop()
        self.dispatcher.shutdown()
        if self.worker_thread is not None and self.worker_thread.is_alive():
            self.worker_thread.join(2.0)
        leaked = [
            t.name
            for t in threading.enumerate()
            if t.name in ("favur2048-mcp", "favur2048-ttic")
            or (self.worker_thread is not None and t is self.worker_thread)
        ]
        alive = [
            n for n in leaked if any(t.name == n and t.is_alive() for t in threading.enumerate())
        ]
        if self.worker_thread is not None and not self.worker_thread.is_alive():
            alive = [n for n in alive if n != self.worker_thread.name]
        self.leaked_threads = alive


@pytest.fixture
def parity_rig(seeded_app, tmp_path):
    """Function-scoped ParityRig with default 5 s dispatcher timeout."""
    rig = ParityRig(seeded_app, tmp_path / "high_score.json")
    try:
        yield rig
    finally:
        rig.close()
        assert not rig.leaked_threads, "leaked threads: " + ", ".join(rig.leaked_threads)


@pytest.fixture
def short_timeout_parity_rig(seeded_app, tmp_path):
    """ParityRig with 0.25 s dispatcher timeout for the TIMEOUT case."""
    rig = ParityRig(
        seeded_app,
        tmp_path / "high_score.json",
        dispatcher_timeout_s=0.25,
        submit_timeout_s=0.25,
    )
    try:
        yield rig
    finally:
        rig.close()
        assert not rig.leaked_threads, "leaked threads: " + ", ".join(rig.leaked_threads)
