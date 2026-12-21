"""Red-phase unit tests for the TTIC bridge state machine (Phase 3 Sprint 2 Task 1).

Fake connector, recording sleep, manual clock, fake dispatcher. Real bridge
thread with a real asyncio loop over the fake connector. Headless,
deterministic, stdlib + pytest only. No time.sleep, no websockets import.
"""

from __future__ import annotations

import ast
import asyncio
import io
import json
import pathlib
import sys
import threading

import pytest


def _import_bridge():
    import src.instrumentation.adapters.ttic_bridge.bridge as bridge_mod

    return bridge_mod


class _CloseFrame:
    def __init__(self, code):
        self.code = code


class FakeConnectionClosed(Exception):
    """Mirror the websockets 13.1 ConnectionClosed shape (.rcvd/.sent)."""

    def __init__(self, rcvd_code=None, sent_code=None):
        super().__init__("connection closed")
        self.rcvd = _CloseFrame(rcvd_code) if rcvd_code is not None else None
        self.sent = _CloseFrame(sent_code) if sent_code is not None else None


class FakeWebSocket:
    """Scripted fake websocket: recv queue, sent log, close log."""

    def __init__(self, script=()):
        self._queue = list(script)
        self.sent: list = []
        self.close_calls: list = []
        self.sent_event = threading.Event()
        self.closed_event = threading.Event()

    def push(self, item):
        self._queue.append(item)

    async def send(self, message):
        self.sent.append(message)
        self.sent_event.set()

    async def recv(self):
        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        await asyncio.sleep(3600)
        raise AssertionError("unreachable")

    async def close(self, code=1000):
        self.close_calls.append(code)
        self.closed_event.set()


class FakeConnectionContext:
    def __init__(self, ws=None, error=None):
        self._ws = ws
        self._error = error

    async def __aenter__(self):
        if self._error is not None:
            raise self._error
        return self._ws

    async def __aexit__(self, *args):
        return False


class FakeConnector:
    def __init__(self, contexts=(), sync_error=None):
        self._contexts = list(contexts)
        self._sync_error = sync_error
        self.calls: list = []

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self._sync_error is not None:
            raise self._sync_error
        if not self._contexts:
            raise AssertionError("connector called with no scripted context left")
        return self._contexts.pop(0)


class ManualClock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, dt):
        self.now += dt


class RecordingSleep:
    def __init__(self, clock):
        self.delays: list = []
        self._clock = clock

    async def __call__(self, delay):
        self.delays.append(delay)
        self._clock.advance(delay)


class FakeDispatcher:
    def __init__(self, outcome=None, error=None):
        self.calls: list = []
        self.outcome = outcome if outcome is not None else {"ok": True, "result": {"x": 1}}
        self.error = error

    def submit(self, name, params=None, *, timeout_s=None, kind="tool"):
        self.calls.append({"name": name, "params": params, "timeout_s": timeout_s, "kind": kind})
        if self.error is not None:
            raise self.error
        return self.outcome


def _register_ok(ws_id=1):
    return json.dumps(
        {"jsonrpc": "2.0", "id": ws_id, "result": {"status": "registered", "protocolVersion": 1}}
    )


def _wait_until(predicate, timeout_s=5.0):
    deadline = timeout_s
    waited = 0.0
    while not predicate():
        threading.Event().wait(0.005)
        waited += 0.005
        if waited >= deadline:
            raise TimeoutError("condition not reached within bound")


def _make_bridge(connector, stderr=None, dispatcher=None, clock=None, sleep=None):
    bridge_mod = _import_bridge()
    stderr = stderr if stderr is not None else io.StringIO()
    dispatcher = dispatcher if dispatcher is not None else FakeDispatcher()
    kwargs = {
        "url": "ws://127.0.0.1:9/ttic",
        "token": "tok-secret-9f3a",
        "session_id": "sess-1",
        "stderr": stderr,
        "connector": connector,
    }
    if clock is not None:
        kwargs["clock"] = clock
    if sleep is not None:
        kwargs["sleep"] = sleep
    bridge = bridge_mod.TticBridge(dispatcher, **kwargs)
    return bridge, bridge_mod, stderr


def test_no_module_level_websockets_import():
    # Arrange
    base = (
        pathlib.Path(__file__).resolve().parents[2]
        / "src"
        / "instrumentation"
        / "adapters"
        / "ttic_bridge"
    )
    had_key = "websockets" in sys.modules
    # Act
    for name in ("__init__.py", "frames.py", "bridge.py"):
        tree = ast.parse((base / name).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("websockets"), name
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "") != "websockets", name
                assert not (node.module or "").startswith("websockets."), name
    import src.instrumentation.adapters.ttic_bridge  # noqa: F401

    # Assert
    if not had_key:
        assert "websockets" not in sys.modules


def test_start_raises_adapter_start_error_when_websockets_missing(monkeypatch):
    # Arrange
    bridge_mod = _import_bridge()
    monkeypatch.setitem(sys.modules, "websockets", None)
    monkeypatch.setitem(sys.modules, "websockets.asyncio.client", None)
    stderr = io.StringIO()
    bridge = bridge_mod.TticBridge(
        FakeDispatcher(),
        url="ws://127.0.0.1:9/ttic",
        token="tok",
        session_id="sess",
        stderr=stderr,
        connector=None,
    )
    # Act / Assert
    with pytest.raises(bridge_mod.AdapterStartError) as exc_info:
        bridge.start()
    assert str(exc_info.value) == "websockets not installed"
    assert bridge.state is bridge_mod.BridgeState.IDLE
    assert [t for t in threading.enumerate() if t.name == "favur2048-ttic"] == []


def test_thread_factory_arguments():
    # Arrange
    bridge_mod = _import_bridge()
    recorded = {}

    def fake_factory(**kwargs):
        recorded.update(kwargs)

        class FakeThread:
            def start(self):
                pass

            def is_alive(self):
                return False

            def join(self, timeout=None):
                pass

        return FakeThread()

    connector = FakeConnector(contexts=[FakeConnectionContext(ws=FakeWebSocket())])
    bridge = bridge_mod.TticBridge(
        FakeDispatcher(),
        url="ws://127.0.0.1:9/ttic",
        token="tok",
        session_id="sess",
        stderr=io.StringIO(),
        connector=connector,
        thread_factory=fake_factory,
    )
    # Act
    result = bridge.start()
    # Assert
    assert recorded["name"] == "favur2048-ttic"
    assert recorded["daemon"] is False
    assert result is None


def test_connector_kwargs():
    # Arrange
    ws = FakeWebSocket(script=[_register_ok()])
    connector = FakeConnector(contexts=[FakeConnectionContext(ws=ws)])
    bridge, bridge_mod, _ = _make_bridge(connector)
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.SERVING)
        bridge.stop()
        # Assert
        assert connector.calls[0]["url"] == "ws://127.0.0.1:9/ttic"
        assert connector.calls[0]["open_timeout"] == 5.0
        assert connector.calls[0]["max_size"] == 1048576
        assert connector.calls[0]["close_timeout"] == 2.0
    finally:
        bridge.stop()


def test_connect_failure_ends_in_gave_up():
    # Arrange
    connector = FakeConnector(contexts=[FakeConnectionContext(error=OSError("refused"))])
    clock = ManualClock()
    sleep = RecordingSleep(clock)
    bridge, bridge_mod, stderr = _make_bridge(connector, clock=clock, sleep=sleep)
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.GAVE_UP)
        # Assert
        lines = [ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
        assert len(lines) == 1
        assert "ttic unavailable: connect failed (OSError)" in lines[0]
        assert len(connector.calls) == 1
        assert sleep.delays == []
    finally:
        bridge.stop()


def test_registration_rejected_ends_in_failed():
    # Arrange
    raw = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32000, "message": "registration rejected: invalid token"},
        }
    )
    ws = FakeWebSocket(script=[raw])
    connector = FakeConnector(contexts=[FakeConnectionContext(ws=ws)])
    bridge, bridge_mod, stderr = _make_bridge(connector)
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.FAILED)
        # Assert
        lines = [ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
        assert len(lines) == 1
        assert "ttic unavailable: registration rejected (-32000)" in lines[0]
        assert ws.close_calls != []
        assert len(connector.calls) == 1
    finally:
        bridge.stop()


def test_registration_timeout_ends_in_gave_up():
    # Arrange
    ws = FakeWebSocket()

    async def never_recv():
        raise TimeoutError

    ws.recv = never_recv
    connector = FakeConnector(contexts=[FakeConnectionContext(ws=ws)])
    clock = ManualClock(0.0)
    sleep = RecordingSleep(clock)
    bridge, bridge_mod, stderr = _make_bridge(connector, clock=clock, sleep=sleep)
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.GAVE_UP)
        # Assert
        assert clock.now >= 5.0
        lines = [ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
        assert len(lines) == 1
        assert "ttic unavailable: registration timed out" in lines[0]
        assert ws.close_calls != []
        assert len(connector.calls) == 1
    finally:
        bridge.stop()


def test_close_1000_while_serving_yields_detached():
    # Arrange
    ws = FakeWebSocket(script=[_register_ok(), FakeConnectionClosed(rcvd_code=1000)])
    connector = FakeConnector(contexts=[FakeConnectionContext(ws=ws)])
    clock = ManualClock()
    sleep = RecordingSleep(clock)
    bridge, bridge_mod, stderr = _make_bridge(connector, clock=clock, sleep=sleep)
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.DETACHED)
        # Assert
        non_startup = [
            ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln
        ]
        assert non_startup == []
        assert len(connector.calls) == 1
        assert sleep.delays == []
        assert ws.close_calls != []
    finally:
        bridge.stop()


def test_first_abnormal_close_reconnects_once_second_gives_up():
    # Arrange
    ws1 = FakeWebSocket(script=[_register_ok(), FakeConnectionClosed(rcvd_code=1006)])
    ws2 = FakeWebSocket(script=[_register_ok(), FakeConnectionClosed(rcvd_code=1006)])
    connector = FakeConnector(
        contexts=[FakeConnectionContext(ws=ws1), FakeConnectionContext(ws=ws2)]
    )
    clock = ManualClock()
    sleep = RecordingSleep(clock)
    bridge, bridge_mod, stderr = _make_bridge(connector, clock=clock, sleep=sleep)
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.GAVE_UP)
        # Assert
        assert sleep.delays.count(0.5) == 1
        assert len(connector.calls) == 2
        assert ws1.sent[0] == ws2.sent[0]
        first = json.loads(ws1.sent[0])
        assert first["params"]["sessionId"] == "sess-1"
        assert first["params"]["token"] == "tok-secret-9f3a"
        lines = [ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
        assert len(lines) == 1
        assert "ttic disconnected; giving up" in lines[0]
    finally:
        bridge.stop()


def test_stop_twice_yields_stopped_with_socket_closed_and_no_thread():
    # Arrange
    ws = FakeWebSocket(script=[_register_ok()])
    connector = FakeConnector(contexts=[FakeConnectionContext(ws=ws)])
    bridge, bridge_mod, _ = _make_bridge(connector)
    # Act
    bridge.start()
    _wait_until(lambda: bridge.state is bridge_mod.BridgeState.SERVING)
    bridge.stop()
    bridge.stop()
    # Assert
    assert bridge.state is bridge_mod.BridgeState.STOPPED
    assert 1001 in ws.close_calls
    assert [t for t in threading.enumerate() if t.name == "favur2048-ttic"] == []


def test_handler_exception_yields_internal_and_keeps_connection():
    # Arrange
    from src.instrumentation.protocol import tool_descriptors

    list_frame = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list"})
    call_frame = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "get_state", "arguments": {}},
        }
    )
    ws = FakeWebSocket(script=[_register_ok(), call_frame, list_frame])

    class FlakyDispatcher(FakeDispatcher):
        def __init__(self):
            super().__init__()
            self.n = 0

        def submit(self, name, params=None, *, timeout_s=None, kind="tool"):
            self.calls.append(
                {"name": name, "params": params, "timeout_s": timeout_s, "kind": kind}
            )
            self.n += 1
            if self.n == 1:
                raise RuntimeError("boom")
            return {"ok": True, "result": {"tools": tool_descriptors()}}

    dispatcher = FlakyDispatcher()
    bridge, bridge_mod, stderr = _make_bridge(
        connector=FakeConnector(contexts=[FakeConnectionContext(ws=ws)]), dispatcher=dispatcher
    )
    try:
        # Act
        bridge.start()
        _wait_until(lambda: len(ws.sent) >= 3, timeout_s=5.0)
        bridge.stop()
        # Assert
        raw_by_id = {json.loads(raw)["id"]: raw for raw in ws.sent[1:]}
        first = json.loads(raw_by_id[5])
        assert first["error"]["code"] == -32603
        assert first["error"]["data"]["code"] == "INTERNAL"
        assert "RuntimeError" in first["error"]["message"]
        assert "Traceback" not in raw_by_id[5]
        second = json.loads(raw_by_id[7])
        assert "result" in second
        assert bridge.state in (bridge_mod.BridgeState.SERVING, bridge_mod.BridgeState.STOPPED)
        lines = stderr.getvalue().splitlines()
        assert any(line.endswith("ttic internal error: RuntimeError") for line in lines)
    finally:
        bridge.stop()


def test_token_never_appears_in_output():
    # Arrange
    bridge_mod = _import_bridge()
    frames_mod = __import__("src.instrumentation.adapters.ttic_bridge.frames", fromlist=["x"])
    frame = frames_mod.build_register_frame("sess-1", "tok-secret-9f3a")
    ws = FakeWebSocket(script=[_register_ok(), FakeConnectionClosed(rcvd_code=1000)])
    connector = FakeConnector(contexts=[FakeConnectionContext(ws=ws)])
    stderr = io.StringIO()
    bridge = bridge_mod.TticBridge(
        FakeDispatcher(),
        url="ws://127.0.0.1:9/ttic",
        token="tok-secret-9f3a",
        session_id="sess-1",
        stderr=stderr,
        connector=connector,
    )
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.DETACHED)
        bridge.stop()
        # Assert
        assert "tok-secret-9f3a" not in repr(frame)
        assert "tok-secret-9f3a" not in repr(bridge)
        assert "tok-secret-9f3a" not in stderr.getvalue()
        assert "tok-secret-9f3a" in ws.sent[0]
    finally:
        bridge.stop()


def test_stop_before_loop_starts_still_ends_stopped():
    # Arrange
    bridge_mod = _import_bridge()
    recorded = {}

    def fake_factory(**kwargs):
        recorded.update(kwargs)

        class FakeThread:
            def start(self):
                pass

            def is_alive(self):
                return False

            def join(self, timeout=None):
                pass

        return FakeThread()

    bridge = bridge_mod.TticBridge(
        FakeDispatcher(),
        url="ws://127.0.0.1:9/ttic",
        token="tok",
        session_id="sess",
        stderr=io.StringIO(),
        connector=FakeConnector(contexts=[FakeConnectionContext(ws=FakeWebSocket())]),
        thread_factory=fake_factory,
    )
    # Act
    bridge.start()
    bridge.stop()
    # Assert
    assert bridge.state is bridge_mod.BridgeState.STOPPED


def test_start_twice_does_not_create_second_thread():
    # Arrange
    bridge_mod = _import_bridge()
    calls = []

    def fake_factory(**kwargs):
        calls.append(kwargs)

        class FakeThread:
            def start(self):
                pass

            def is_alive(self):
                return False

            def join(self, timeout=None):
                pass

        return FakeThread()

    bridge = bridge_mod.TticBridge(
        FakeDispatcher(),
        url="ws://127.0.0.1:9/ttic",
        token="tok",
        session_id="sess",
        stderr=io.StringIO(),
        connector=FakeConnector(contexts=[FakeConnectionContext(ws=FakeWebSocket())]),
        thread_factory=fake_factory,
    )
    # Act
    bridge.start()
    bridge.start()
    # Assert
    assert len(calls) == 1


def test_stop_join_timeout_emits_one_line():
    # Arrange
    bridge_mod = _import_bridge()
    stderr = io.StringIO()
    bridge = bridge_mod.TticBridge(
        FakeDispatcher(),
        url="ws://127.0.0.1:9/ttic",
        token="tok",
        session_id="sess",
        stderr=stderr,
        connector=FakeConnector(contexts=[FakeConnectionContext(ws=FakeWebSocket())]),
    )

    class StuckThread:
        def is_alive(self):
            return True

        def join(self, timeout=None):
            return None

    bridge._thread = StuckThread()
    # Act
    bridge.stop()
    # Assert
    assert "ttic stop timed out" in stderr.getvalue()
    assert bridge.state is bridge_mod.BridgeState.STOPPED


def test_non_close_exception_while_serving_is_transient():
    # Arrange
    ws1 = FakeWebSocket(script=[_register_ok(), OSError("reset")])
    ws2 = FakeWebSocket(script=[_register_ok(), FakeConnectionClosed(rcvd_code=1000)])
    connector = FakeConnector(
        contexts=[FakeConnectionContext(ws=ws1), FakeConnectionContext(ws=ws2)]
    )
    clock = ManualClock()
    sleep = RecordingSleep(clock)
    bridge, bridge_mod, stderr = _make_bridge(connector, clock=clock, sleep=sleep)
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.DETACHED)
        # Assert
        assert sleep.delays.count(0.5) == 1
        assert len(connector.calls) == 2
        non_startup = [
            ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln
        ]
        assert non_startup == []
    finally:
        bridge.stop()


def test_ttic_bridge_emits_started_line_before_connect():
    """GR-ace8aea2.2.2 (T10): TticBridge emits TTIC_BRIDGE=started before opening the websocket."""
    # Arrange
    stderr_at_connect: list[str] = []
    ws = FakeWebSocket(script=[_register_ok(), FakeConnectionClosed(rcvd_code=1000)])
    base_connector = FakeConnector(contexts=[FakeConnectionContext(ws=ws)])

    class ObservingConnector:
        def __init__(self, inner, stderr_buf):
            self._inner = inner
            self._stderr_buf = stderr_buf

        def __call__(self, uri, **kwargs):
            stderr_at_connect.append(self._stderr_buf.getvalue())
            return self._inner(uri, **kwargs)

    stderr = io.StringIO()
    connector = ObservingConnector(base_connector, stderr)
    bridge, bridge_mod, _ = _make_bridge(connector, stderr=stderr)

    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is bridge_mod.BridgeState.DETACHED)

        # Assert
        assert len(stderr_at_connect) == 1
        assert (
            "TTIC_BRIDGE=started" in stderr_at_connect[0]
        ), f"Expected TTIC_BRIDGE=started on stderr before connect(), got {stderr_at_connect[0]!r}"
        assert "tok-secret-9f3a" not in stderr_at_connect[0]
    finally:
        bridge.stop()
