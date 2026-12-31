"""Adapter supervisor lifecycle suite (Phase 3 Sprint 3 Task 1)."""

from __future__ import annotations

import gc
import io
import os
import subprocess
import sys
import threading
import time
import warnings
from pathlib import Path

import pytest


GAME_ROOT = Path(__file__).resolve().parents[2]
SENTINEL_TOKEN = "favur-sentinel-token-9f3a7c1d"


def _config(mcp_enabled, ttic_enabled, token=SENTINEL_TOKEN):
    from src.instrumentation.config.settings import InstrumentationConfig

    return InstrumentationConfig(
        ttic_enabled=ttic_enabled,
        ttic_url="ws://127.0.0.1:9/ttic" if ttic_enabled else None,
        ttic_token=token,
        ttic_session="sess-1",
        mcp_enabled=mcp_enabled,
        mcp_host="127.0.0.1",
        mcp_port=0,
    )


class RecordingAdapter:
    """Fake adapter recording start/stop calls."""

    def __init__(self, name, log, *, start_error=None, stop_blocker=None):
        self._name = name
        self._log = log
        self._start_error = start_error
        self._stop_blocker = stop_blocker

    def start(self):
        self._log.append(self._name + ".start")
        if self._start_error is not None:
            raise self._start_error

    def stop(self):
        self._log.append(self._name + ".stop")
        if self._stop_blocker is not None:
            self._stop_blocker.wait(30.0)


class FakeApp:
    """Fake app exposing request_exit and render_frame."""

    def __init__(self, log):
        self._log = log

    def request_exit(self):
        self._log.append("app.original_request_exit")

    def render_frame(self):
        self._log.append("app.render_frame")


class RecordingDispatcher:
    """Fake dispatcher recording shutdown."""

    def __init__(self, log):
        self._log = log

    def shutdown(self):
        self._log.append("dispatcher.shutdown")


class StuckAdapter:
    """Fake adapter whose stop blocks until released."""

    def __init__(self, log, blocker):
        self._log = log
        self._blocker = blocker

    def start(self):
        self._log.append("mcp.start")

    def stop(self):
        self._log.append("mcp.stop")
        self._blocker.wait(30.0)


def _import_supervisor():
    import src.instrumentation.adapters.supervisor as supervisor

    return supervisor


def test_mcp_start_failure_emits_one_token_free_line_and_ttic_still_starts(monkeypatch):
    # Arrange
    supervisor = _import_supervisor()
    from src.instrumentation.adapters._errors import AdapterStartError

    log = []
    config = _config(True, True)
    stderr = io.StringIO()
    mcp_factory = lambda: (_ for _ in ()).throw(AdapterStartError("port 0 unavailable"))  # noqa: E731
    ttic_adapter = RecordingAdapter("ttic", log)
    app = FakeApp(log)
    dispatcher = RecordingDispatcher(log)
    monkeypatch.setattr(supervisor.atexit, "register", lambda fn: fn)
    # Act
    adapter_set = supervisor.start_adapters(
        config,
        dispatcher,
        app,
        stdout=io.StringIO(),
        stderr=stderr,
        mcp_factory=mcp_factory,
        ttic_factory=lambda: ttic_adapter,
    )
    # Assert
    lines = stderr.getvalue().splitlines()
    assert len(lines) == 1, f"stderr: {stderr.getvalue()!r}"
    assert lines[0] == "favur2048: instrumentation mcp unavailable: port 0 unavailable"
    assert SENTINEL_TOKEN not in stderr.getvalue()
    assert log.count("ttic.start") == 1
    assert adapter_set.names == ("ttic",)
    assert "mcp" not in adapter_set.names


def test_ttic_start_failure_keeps_mcp_serving_and_emits_one_line(monkeypatch):
    # Arrange
    supervisor = _import_supervisor()
    from src.instrumentation.adapters._errors import AdapterStartError

    log = []
    config = _config(True, True)
    stderr = io.StringIO()
    mcp_adapter = RecordingAdapter("mcp", log)
    ttic_factory = lambda: (_ for _ in ()).throw(  # noqa: E731
        AdapterStartError("connect failed (ConnectionRefusedError)")
    )
    app = FakeApp(log)
    dispatcher = RecordingDispatcher(log)
    monkeypatch.setattr(supervisor.atexit, "register", lambda fn: fn)
    # Act
    adapter_set = supervisor.start_adapters(
        config,
        dispatcher,
        app,
        stdout=io.StringIO(),
        stderr=stderr,
        mcp_factory=lambda: mcp_adapter,
        ttic_factory=ttic_factory,
    )
    # Assert
    lines = stderr.getvalue().splitlines()
    assert len(lines) == 1, f"stderr: {stderr.getvalue()!r}"
    assert lines[0] == (
        "favur2048: instrumentation ttic unavailable: connect failed (ConnectionRefusedError)"
    )
    assert SENTINEL_TOKEN not in stderr.getvalue()
    assert adapter_set.names == ("mcp",)
    assert log.count("mcp.start") == 1
    assert "mcp.stop" not in log
    assert adapter_set.adapters[0][1] is mcp_adapter


def test_request_exit_stops_adapters_in_parallel_under_one_deadline_and_is_idempotent(monkeypatch):
    # Arrange
    supervisor = _import_supervisor()
    from src.instrumentation.dispatcher.hook import install

    log = []
    config = _config(True, True)
    stderr = io.StringIO()
    mcp_adapter = RecordingAdapter("mcp", log)
    ttic_adapter = RecordingAdapter("ttic", log)
    app = FakeApp(log)
    dispatcher = RecordingDispatcher(log)
    install(app, dispatcher)
    monkeypatch.setattr(supervisor.atexit, "register", lambda fn: fn)
    adapter_set = supervisor.start_adapters(
        config,
        dispatcher,
        app,
        stdout=io.StringIO(),
        stderr=stderr,
        mcp_factory=lambda: mcp_adapter,
        ttic_factory=lambda: ttic_adapter,
    )
    log.clear()
    # Act
    app.request_exit()
    first = list(log)
    log.clear()
    app.request_exit()
    second = list(log)
    # Assert
    assert first[0] == "dispatcher.shutdown"
    assert first[-1] == "app.original_request_exit"
    assert sorted(item for item in first[1:-1] if item != "dispatcher.shutdown") == [
        "mcp.stop",
        "ttic.stop",
    ]
    assert "ttic.stop" not in second
    assert "mcp.stop" not in second
    assert second[0] == "dispatcher.shutdown"
    assert second[-1] == "app.original_request_exit"
    assert adapter_set.stopped is True


@pytest.mark.flaky(reruns=3)
def test_stop_all_bounds_a_stuck_adapter_and_emits_one_line(monkeypatch):
    # Arrange
    supervisor = _import_supervisor()
    log = []
    blocker = threading.Event()
    config = _config(True, False)
    stderr = io.StringIO()
    monkeypatch.setattr(supervisor, "ADAPTER_JOIN_TIMEOUT_S", 0.2)
    monkeypatch.setattr(supervisor.atexit, "register", lambda fn: fn)
    stuck = StuckAdapter(log, blocker)
    try:
        adapter_set = supervisor.start_adapters(
            config,
            RecordingDispatcher(log),
            FakeApp(log),
            stdout=io.StringIO(),
            stderr=stderr,
            mcp_factory=lambda: stuck,
            ttic_factory=None,
        )
        # Act
        start = time.monotonic()
        adapter_set.stop_all()
        elapsed = time.monotonic() - start
        # Assert
        assert elapsed < 3.0, f"elapsed={elapsed}"
        assert stderr.getvalue().splitlines() == ["favur2048: instrumentation mcp stop timed out"]
        assert adapter_set.stopped is True
    finally:
        blocker.set()


def test_stop_all_real_adapters_leaves_no_threads_and_no_resource_warning(
    monkeypatch,
    seeded_app,
    ttic_listener_factory,
):
    # Arrange
    supervisor = _import_supervisor()
    from src.instrumentation.config.settings import InstrumentationConfig
    from src.instrumentation.core.model_port import ModelPort
    from src.instrumentation.core.tools import CoreTools
    from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher

    listener = ttic_listener_factory(
        "accept", expected_session_id="sess-1", expected_token=SENTINEL_TOKEN
    )
    config = InstrumentationConfig.from_env(
        {
            "FAVUR2048_MCP": "1",
            "TAKETURN_ENABLED": "1",
            "TAKETURN_TTIC_URL": listener.url,
            "TAKETURN_TTIC_TOKEN": SENTINEL_TOKEN,
            "TAKETURN_TTIC_SESSION": "sess-1",
        }
    )
    port = ModelPort(seeded_app)
    core = CoreTools(port, frame_source=lambda: 0)
    dispatcher = MainThreadDispatcher(core, owner_thread_id=threading.get_ident())
    app = FakeApp([])
    stdout = io.StringIO()
    stderr = io.StringIO()
    monkeypatch.setattr(supervisor.atexit, "register", lambda fn: fn)
    adapter_set = supervisor.start_adapters(config, dispatcher, app, stdout=stdout, stderr=stderr)
    try:
        listener.wait_registered(count=1, timeout_s=10.0)
        assert adapter_set.names == ("mcp", "ttic")
        assert stdout.getvalue().startswith("MCP_PORT=")
        # Act
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            adapter_set.stop_all()
            gc.collect()
        # Assert
        names = [t.name for t in threading.enumerate() if t.is_alive()]
        assert "favur2048-mcp" not in names
        assert "favur2048-ttic" not in names
        assert not [
            w
            for w in caught
            if issubclass(w.category, ResourceWarning)
            and ("socket" in str(w.message) or "unclosed" in str(w.message).lower())
        ]
        assert SENTINEL_TOKEN not in stderr.getvalue()
        assert SENTINEL_TOKEN not in stdout.getvalue()
        assert adapter_set.stopped is True
    finally:
        try:
            adapter_set.stop_all()
        except Exception:
            pass
        dispatcher.shutdown()


def _clean_env():
    env = dict(os.environ)
    for key in [k for k in env if k.startswith(("TAKETURN_", "FAVUR2048_"))]:
        del env[key]
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    return env


def _bootstrap_header():
    return "import sys\n" "sys.path.insert(0, " + repr(str(GAME_ROOT)) + ")\n"


def test_fresh_interpreter_import_of_bridge_and_errors_leaves_mcp_absent(tmp_path):
    # Arrange
    script = tmp_path / "import_check.py"
    script.write_text(
        _bootstrap_header() + "import src.instrumentation.adapters.ttic_bridge\n"
        "import src.instrumentation.adapters._errors\n"
        'print("MCP_PRESENT=" + str("mcp" in sys.modules))\n'
        'print("WS_PRESENT=" + str("websockets" in sys.modules))\n',
        encoding="utf-8",
    )
    # Act
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(GAME_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    # Assert
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert "MCP_PRESENT=False" in result.stdout


def test_activate_flags_off_does_not_import_adapters_or_supervisor(tmp_path):
    # Arrange
    script = tmp_path / "activate_off_check.py"
    script.write_text(
        _bootstrap_header() + "import types\n"
        "from src.instrumentation import activate\n"
        "app = types.SimpleNamespace(render_frame=lambda: None, request_exit=lambda: None)\n"
        "handle = activate(app, environ={})\n"
        'print("HANDLE=" + str(handle))\n'
        'print("SUPERVISOR=" + str("src.instrumentation.adapters.supervisor" in sys.modules))\n'
        'print("ADAPTERS=" + str("src.instrumentation.adapters" in sys.modules))\n',
        encoding="utf-8",
    )
    # Act
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(GAME_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    # Assert
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert "HANDLE=None" in result.stdout
    assert "SUPERVISOR=False" in result.stdout
    assert "ADAPTERS=False" in result.stdout


def test_adapters_package_import_leaves_third_party_absent(tmp_path):
    # Arrange
    script = tmp_path / "adapters_import_check.py"
    script.write_text(
        _bootstrap_header() + "import src.instrumentation.adapters as adapters\n"
        'print("HAS_START=" + str(callable(getattr(adapters, "start_adapters", None))))\n'
        'print("HAS_SET=" + str(hasattr(adapters, "AdapterSet")))\n'
        'for name in ("mcp", "websockets", "uvicorn"):\n'
        '    print(name.upper() + "_PRESENT=" + str(name in sys.modules))\n',
        encoding="utf-8",
    )
    # Act
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(GAME_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    # Assert
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert "HAS_START=True" in result.stdout
    assert "HAS_SET=True" in result.stdout
    assert "MCP_PRESENT=False" in result.stdout
    assert "WEBSOCKETS_PRESENT=False" in result.stdout
    assert "UVICORN_PRESENT=False" in result.stdout
