"""Stage-gated TTIC bridge lifecycle stress suite (Phase 4 Sprint 1 Task 2, ADR-402/ADR-404).

Every racing point is forced with a threading.Event or an asyncio-native gate
(an asyncio.Event set via loop.call_soon_threadsafe); no time.sleep is used for
synchronisation and no product code is monkeypatched. The doubles are test-local
and copied in shape from test_ttic_bridge_unit.py (never imported from it).
"""

from __future__ import annotations

import ast
import asyncio
import concurrent.futures
import io
import json
import pathlib
import threading
import time

import pytest

from src.instrumentation.adapters.ttic_bridge import BridgeState, TticBridge

TOKEN = "tok-secret-9f3a"
SESSION_ID = "sess-p4-stress-1"
URL = "ws://127.0.0.1:9/ttic"
STDERR_PREFIX = "favur2048: instrumentation "
SEND_TIMED_OUT_LINE = STDERR_PREFIX + "ttic unavailable: send timed out"
GIVING_UP_LINE = STDERR_PREFIX + "ttic disconnected; giving up"


def _import_bridge():
    """Import the bridge module under test."""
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


class AsyncGate:
    """Asyncio-native gate: wait() on the bridge loop, release() from any thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self._event = None
        self._loop = None
        self._released = False

    @property
    def is_released(self):
        """Return True once release() has been called."""
        with self._lock:
            return self._released

    async def wait(self):
        """Await release; returns immediately when already released."""
        with self._lock:
            if self._released:
                return
            if self._event is None:
                self._event = asyncio.Event()
                self._loop = asyncio.get_running_loop()
            event = self._event
        await event.wait()

    def release(self):
        """Release the gate thread-safely; safe after the loop is closed."""
        with self._lock:
            self._released = True
            event = self._event
            loop = self._loop
        if event is not None and loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass


class FakeWebSocket:
    """Scripted fake websocket: recv queue, sent log, close log, blocking send mode."""

    def __init__(self, script=(), *, recv_gate=None, block_send_after=None):
        self._queue = list(script)
        self._recv_gate = recv_gate
        self._block_send_after = block_send_after
        self.sent: list = []
        self.close_calls: list = []
        self.send_started = threading.Event()
        self.send_blocked = threading.Event()
        self.closed_event = threading.Event()
        self._closed = False
        self._close_code = None
        self._wake = None

    def push(self, item):
        """Append one scripted frame or exception to the recv queue."""
        self._queue.append(item)

    async def send(self, message):
        """Record the frame; optionally block forever once the threshold is reached."""
        self.sent.append(message)
        self.send_started.set()
        if self._block_send_after is not None and len(self.sent) >= self._block_send_after:
            self.send_blocked.set()
            await asyncio.Event().wait()
        return None

    async def recv(self):
        """Pop the next scripted frame, await the recv gate, or block until closed."""
        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        if self._recv_gate is not None and not self._recv_gate.is_released:
            await self._recv_gate.wait()
            if self._queue:
                item = self._queue.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item
        if self._wake is None:
            self._wake = asyncio.Event()
        if self._closed:
            raise FakeConnectionClosed(rcvd_code=self._close_code)
        await self._wake.wait()
        raise FakeConnectionClosed(rcvd_code=self._close_code)

    async def close(self, code=1000):
        """Record the close code and wake a blocked recv."""
        self.close_calls.append(code)
        self._closed = True
        self._close_code = code
        self.closed_event.set()
        if self._wake is not None:
            self._wake.set()

    async def wait_closed(self):
        """No-op wait_closed for protocol compatibility."""
        return None


class FakeConnectionContext:
    """Async context manager returning a FakeWebSocket, with an optional enter gate."""

    def __init__(self, ws=None, *, enter_gate=None, enter_error=None):
        self._ws = ws
        self._enter_gate = enter_gate
        self._enter_error = enter_error
        self.enter_count = 0
        self.exit_count = 0

    async def __aenter__(self):
        self.enter_count += 1
        if self._enter_gate is not None:
            await self._enter_gate.wait()
        if self._enter_error is not None:
            raise self._enter_error
        return self._ws

    async def __aexit__(self, *args):
        self.exit_count += 1
        return False


class GatedConnector:
    """Connector double: optional enter gate, scripted contexts or a per-call factory."""

    def __init__(self, contexts=None, *, factory=None, enter_gate=None, sync_error=None):
        self._contexts = list(contexts) if contexts is not None else []
        self._factory = factory
        self._enter_gate = enter_gate
        self._sync_error = sync_error
        self.calls: list = []

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self._sync_error is not None:
            raise self._sync_error
        if self._factory is not None:
            ctx = self._factory(len(self.calls))
        else:
            if not self._contexts:
                raise AssertionError("connector called with no scripted context left")
            ctx = self._contexts.pop(0)
        if self._enter_gate is not None:
            ctx._enter_gate = self._enter_gate
        return ctx


class ManualClock:
    """Controllable monotonic clock."""

    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, dt):
        """Advance the clock by dt seconds."""
        self.now += dt


class RecordingSleep:
    """Async sleep that records delays and optionally advances a ManualClock."""

    def __init__(self, clock=None):
        self.delays: list = []
        self._clock = clock

    async def __call__(self, delay):
        self.delays.append(delay)
        if self._clock is not None:
            self._clock.advance(delay)


class GatedSleep:
    """Async sleep that signals entry then awaits a gate (RECONNECTING stage)."""

    def __init__(self, gate):
        self._gate = gate
        self.sleeping = threading.Event()
        self.delays: list = []

    async def __call__(self, delay):
        self.delays.append(delay)
        self.sleeping.set()
        await self._gate.wait()


class FakeDispatcher:
    """Minimal dispatcher returning a fixed successful CallOutcome."""

    def __init__(self, outcome=None):
        self.calls: list = []
        self._outcome = outcome if outcome is not None else {"ok": True, "result": {"value": 1}}

    def submit(self, name, params=None, *, timeout_s=None, kind="tool"):
        self.calls.append({"name": name, "params": params, "timeout_s": timeout_s, "kind": kind})
        return self._outcome


class GatedDispatcher:
    """Dispatcher that blocks on a threading.Event gate for selected tool names."""

    def __init__(self, *, gate_names=None, outcome=None):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls: list = []
        self._gate_names = gate_names
        self._outcome = outcome if outcome is not None else {"ok": True, "result": {"value": 1}}

    def submit(self, name, params=None, *, timeout_s=None, kind="tool"):
        self.calls.append({"name": name, "params": params, "timeout_s": timeout_s, "kind": kind})
        if self._gate_names is None or name in self._gate_names:
            self.entered.set()
            self.release.wait(10.0)
        return self._outcome


class ExecutorSpy:
    """Wrap a real bounded ThreadPoolExecutor and record shutdown details."""

    def __init__(self):
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="favur2048-ttic-dispatch"
        )
        self.records: list = []
        self.loop_probe = None
        self.loop_at_shutdown = None

    def submit(self, fn, *args, **kwargs):
        """Delegate submit to the wrapped executor."""
        return self._executor.submit(fn, *args, **kwargs)

    def shutdown(self, wait=True, *, cancel_futures=False):
        """Record loop-closed state at shutdown time, then delegate."""
        loop = self.loop_probe() if self.loop_probe is not None else None
        loop_closed = loop.is_closed() if loop is not None else None
        self.records.append(
            {"wait": wait, "cancel_futures": cancel_futures, "loop_closed_at_shutdown": loop_closed}
        )
        self.loop_at_shutdown = loop
        self._executor.shutdown(wait=wait, cancel_futures=cancel_futures)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.shutdown(wait=True)
        return False


class _StubThread:
    """Thread stub whose start() does nothing and is_alive() is False."""

    def __init__(self, *, target, name, daemon):
        self.target = target
        self.name = name
        self.daemon = daemon
        self.started = False

    def start(self):
        self.started = True

    def is_alive(self):
        return False

    def join(self, timeout=None):
        return None


def register_ok_reply():
    """Return the accepted register reply text."""
    return json.dumps(
        {"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": 1}}
    )


def _tools_list_frame(request_id):
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "method": "tools/list"})


def _tools_call_frame(request_id, name, arguments):
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )


def _wait_until(predicate, timeout_s=5.0, message="condition not reached"):
    """Bounded poll using threading.Event().wait(0.005); raises TimeoutError on expiry."""
    deadline = time.monotonic() + timeout_s
    while not predicate():
        if time.monotonic() >= deadline:
            raise TimeoutError(message + " within " + str(timeout_s) + " s")
        threading.Event().wait(0.005)


def _bridge_threads():
    """Return live bridge worker and dispatch threads (listener threads excluded)."""
    return [
        t
        for t in threading.enumerate()
        if t.is_alive()
        and (t.name == "favur2048-ttic" or t.name.startswith("favur2048-ttic-dispatch"))
    ]


def _wait_no_bridge_threads(timeout_s=5.0):
    """Poll until no bridge worker or dispatch thread is alive."""
    _wait_until(lambda: not _bridge_threads(), timeout_s, "bridge threads still alive")


def _make_bridge(
    connector,
    *,
    dispatcher=None,
    stderr=None,
    clock=None,
    sleep=None,
    thread_factory=None,
    dispatch_executor_factory=None,
):
    """Build a TticBridge with the given doubles; only non-None seams are passed."""
    bridge_mod = _import_bridge()
    stderr = stderr if stderr is not None else io.StringIO()
    dispatcher = dispatcher if dispatcher is not None else FakeDispatcher()
    kwargs = {
        "url": URL,
        "token": TOKEN,
        "session_id": SESSION_ID,
        "stderr": stderr,
        "connector": connector,
    }
    if clock is not None:
        kwargs["clock"] = clock
    if sleep is not None:
        kwargs["sleep"] = sleep
    if thread_factory is not None:
        kwargs["thread_factory"] = thread_factory
    if dispatch_executor_factory is not None:
        kwargs["dispatch_executor_factory"] = dispatch_executor_factory
    bridge = bridge_mod.TticBridge(dispatcher, **kwargs)
    return bridge, bridge_mod, stderr


# ---------------------------------------------------------------------------
# Group A - stage-gated stop tests (AC-1, QAC-1.1000006)
# ---------------------------------------------------------------------------


@pytest.mark.flaky(reruns=3)
def test_stop_during_connecting_ends_stopped():
    """T1: stop() while the connector __aenter__ is gated ends STOPPED with a refused write."""
    # Arrange
    gate = AsyncGate()
    ws = FakeWebSocket()
    connector = GatedConnector([FakeConnectionContext(ws, enter_gate=gate)])
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(
        connector, stderr=stderr, clock=ManualClock(), sleep=RecordingSleep()
    )
    try:
        # Act
        bridge.start()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.CONNECTING,
            5.0,
            "bridge did not reach CONNECTING",
        )
        before_stop = bridge.refused_writes
        t0 = time.monotonic()
        bridge.stop()
        elapsed = time.monotonic() - t0
        gate.release()
        _wait_no_bridge_threads(5.0)
        # Assert
        assert bridge.state is bridge_mod.BridgeState.STOPPED
        refused = getattr(bridge, "refused_writes", None)
        assert refused is not None, "TticBridge.refused_writes is missing"
        assert refused > before_stop
        assert refused >= 1
        assert elapsed < bridge_mod.AdapterLimits().ADAPTER_JOIN_TIMEOUT_S + 3.0
        assert TOKEN not in stderr.getvalue()
    finally:
        gate.release()
        bridge.stop()


@pytest.mark.flaky(reruns=3)
def test_stop_during_reconnecting_ends_stopped():
    """T2: stop() while the reconnect sleep is gated ends STOPPED with a refused write."""
    # Arrange
    gate = AsyncGate()
    ws = FakeWebSocket([register_ok_reply(), FakeConnectionClosed(rcvd_code=1006)])
    connector = GatedConnector([FakeConnectionContext(ws)])
    sleep = GatedSleep(gate)
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(connector, stderr=stderr, clock=ManualClock(), sleep=sleep)
    try:
        # Act
        bridge.start()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.RECONNECTING,
            5.0,
            "bridge did not reach RECONNECTING",
        )
        before_stop = bridge.refused_writes
        t0 = time.monotonic()
        bridge.stop()
        elapsed = time.monotonic() - t0
        gate.release()
        _wait_no_bridge_threads(5.0)
        # Assert
        assert bridge.state is bridge_mod.BridgeState.STOPPED
        refused = getattr(bridge, "refused_writes", None)
        assert refused is not None, "TticBridge.refused_writes is missing"
        assert refused > before_stop
        assert refused >= 1
        assert elapsed < bridge_mod.AdapterLimits().ADAPTER_JOIN_TIMEOUT_S + 3.0
        assert TOKEN not in stderr.getvalue()
    finally:
        gate.release()
        bridge.stop()


@pytest.mark.flaky(reruns=3)
def test_stop_during_registering_ends_stopped():
    """T3: stop() while the register reply recv is gated ends STOPPED and closes with 1001."""
    # Arrange
    gate = AsyncGate()
    ws = FakeWebSocket(recv_gate=gate)
    connector = GatedConnector([FakeConnectionContext(ws)])
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(
        connector, stderr=stderr, clock=ManualClock(), sleep=RecordingSleep()
    )
    try:
        # Act
        bridge.start()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.REGISTERING,
            5.0,
            "bridge did not reach REGISTERING",
        )
        before_stop = bridge.refused_writes
        t0 = time.monotonic()
        bridge.stop()
        elapsed = time.monotonic() - t0
        gate.release()
        _wait_no_bridge_threads(5.0)
        # Assert
        assert bridge.state is bridge_mod.BridgeState.STOPPED
        refused = getattr(bridge, "refused_writes", None)
        assert refused is not None, "TticBridge.refused_writes is missing"
        assert refused > before_stop
        assert refused >= 1
        assert 1001 in ws.close_calls
        assert elapsed < bridge_mod.AdapterLimits().ADAPTER_JOIN_TIMEOUT_S + 3.0
    finally:
        gate.release()
        bridge.stop()


@pytest.mark.flaky(reruns=3)
def test_stop_mid_dispatch_ends_stopped():
    """T4: stop() while a tool dispatch is gated ends STOPPED with no dispatch thread left."""
    # Arrange
    dispatcher = GatedDispatcher(gate_names={"get_state"})
    ws = FakeWebSocket([register_ok_reply(), _tools_call_frame(20, "get_state", {})])
    connector = GatedConnector([FakeConnectionContext(ws)])
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(
        connector, dispatcher=dispatcher, stderr=stderr, clock=ManualClock(), sleep=RecordingSleep()
    )
    try:
        # Act
        bridge.start()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.SERVING,
            5.0,
            "bridge did not reach SERVING",
        )
        assert dispatcher.entered.wait(5.0), "dispatch was not entered"
        before_stop = bridge.refused_writes
        t0 = time.monotonic()
        bridge.stop()
        elapsed = time.monotonic() - t0
        dispatcher.release.set()
        _wait_no_bridge_threads(5.0)
        # Assert
        assert bridge.state is bridge_mod.BridgeState.STOPPED
        refused = getattr(bridge, "refused_writes", None)
        assert refused is not None, "TticBridge.refused_writes is missing"
        assert refused > before_stop
        assert refused >= 1
        assert elapsed < bridge_mod.AdapterLimits().ADAPTER_JOIN_TIMEOUT_S + 3.0
    finally:
        dispatcher.release.set()
        bridge.stop()


# ---------------------------------------------------------------------------
# Group B - stop before the loop runs (AC-1, AC-2)
# ---------------------------------------------------------------------------


def test_stop_before_loop_runs_stub_thread_ends_stopped():
    """T5a: stop() before the loop runs with a stub thread ends STOPPED with no timeout line."""
    # Arrange
    stub = _StubThread(target=None, name="favur2048-ttic", daemon=False)
    connector = GatedConnector([])
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(connector, stderr=stderr, thread_factory=lambda **kw: stub)
    try:
        # Act
        bridge.start()
        bridge.stop()
        # Assert
        assert bridge.state is bridge_mod.BridgeState.STOPPED
        non_ready = [ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
        assert non_ready == []
        assert not _bridge_threads()
    finally:
        bridge.stop()


def test_stop_before_loop_runs_gated_real_thread_ends_stopped():
    """T5b: stop() before the loop runs with a real gated thread ends STOPPED and refuses the worker write."""
    # Arrange
    gate = threading.Event()

    def thread_factory(*, target, name, daemon):
        def gated_target():
            gate.wait(10.0)
            target()

        return threading.Thread(target=gated_target, name=name, daemon=daemon)

    connector = GatedConnector([])
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(connector, stderr=stderr, thread_factory=thread_factory)
    try:
        # Act
        bridge.start()
        bridge.stop()
        gate.set()
        _wait_no_bridge_threads(5.0)
        # Assert
        assert bridge.state is bridge_mod.BridgeState.STOPPED
        refused = getattr(bridge, "refused_writes", None)
        assert refused is not None, "TticBridge.refused_writes is missing"
        assert refused >= 1
        assert not _bridge_threads()
    finally:
        gate.set()
        bridge.stop()


# ---------------------------------------------------------------------------
# Group C - teardown ordering and executor shutdown (AC-2, QAC-1.1000007)
# ---------------------------------------------------------------------------


def test_teardown_order_executor_asyncgens_default_executor_then_loop_close():
    """T6: teardown shuts the dispatch executor down before asyncgens, default executor and loop close."""
    # Arrange
    spy = ExecutorSpy()
    ws = FakeWebSocket([register_ok_reply()])
    connector = GatedConnector([FakeConnectionContext(ws)])
    stderr = io.StringIO()
    bridge = None
    try:
        bridge, bridge_mod, _ = _make_bridge(
            connector,
            stderr=stderr,
            clock=ManualClock(),
            sleep=RecordingSleep(),
            dispatch_executor_factory=lambda: spy,
        )
        spy.loop_probe = lambda: bridge._loop
        # Act
        bridge.start()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.SERVING,
            5.0,
            "bridge did not reach SERVING",
        )
        bridge.stop()
        # Assert
        assert len(spy.records) == 1
        record = spy.records[0]
        assert record["wait"] is False
        assert record["cancel_futures"] is True
        assert record["loop_closed_at_shutdown"] is False
        assert bridge.teardown_steps == (
            "dispatch_executor_shutdown",
            "asyncgens_shutdown",
            "default_executor_shutdown",
            "loop_closed",
        )
        assert spy.loop_at_shutdown is not None
        assert spy.loop_at_shutdown.is_closed() is True
    finally:
        if bridge is not None:
            bridge.stop()


def test_stop_closes_socket_and_leaves_no_threads():
    """T7: stop() closes the socket with 1001, clears _ws and leaves no bridge thread."""
    # Arrange
    ws = FakeWebSocket([register_ok_reply()])
    connector = GatedConnector([FakeConnectionContext(ws)])
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(
        connector, stderr=stderr, clock=ManualClock(), sleep=RecordingSleep()
    )
    try:
        # Act
        bridge.start()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.SERVING,
            5.0,
            "bridge did not reach SERVING",
        )
        bridge.stop()
        _wait_no_bridge_threads(5.0)
        # Assert
        assert 1001 in ws.close_calls
        assert bridge._ws is None
        assert not _bridge_threads()
    finally:
        bridge.stop()


# ---------------------------------------------------------------------------
# Group D - bounded send (AC-4, QAC-1.1000009)
# ---------------------------------------------------------------------------


@pytest.mark.flaky(reruns=3)
def test_peer_that_never_reads_bounds_send_at_existing_constant_and_stops_cleanly():
    """T8: a peer that never reads bounds the response send at TTIC_CLOSE_TIMEOUT_S, reconnects once, gives up."""
    # Arrange
    bridge_mod = _import_bridge()
    limits = bridge_mod.AdapterLimits()
    ws1 = FakeWebSocket([register_ok_reply(), _tools_list_frame(30)], block_send_after=2)
    ws2 = FakeWebSocket([register_ok_reply(), _tools_list_frame(31)], block_send_after=2)
    connector = GatedConnector([FakeConnectionContext(ws1), FakeConnectionContext(ws2)])
    clock = ManualClock()
    sleep = RecordingSleep(clock)
    stderr = io.StringIO()
    bridge, _, _ = _make_bridge(connector, stderr=stderr, clock=clock, sleep=sleep)
    try:
        # Act
        bridge.start()
        assert ws1.send_blocked.wait(5.0), "first response send did not block"
        t0 = time.monotonic()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.GAVE_UP, 18.0, "bridge did not give up"
        )
        elapsed = time.monotonic() - t0
        bridge.stop()
        # Assert
        assert elapsed >= limits.TTIC_CLOSE_TIMEOUT_S * 0.9
        assert elapsed < 2 * limits.TTIC_CLOSE_TIMEOUT_S + limits.TTIC_RECONNECT_DELAY_S + 4.5
        lines = stderr.getvalue().splitlines()
        assert lines.count(SEND_TIMED_OUT_LINE) >= 1
        assert lines[-1] == GIVING_UP_LINE
        assert TOKEN not in stderr.getvalue()
        assert bridge.state is bridge_mod.BridgeState.STOPPED
        assert not _bridge_threads()
    finally:
        bridge.stop()


# ---------------------------------------------------------------------------
# Group E - register-reply validation (AC-3, QAC-1.1000008)
# ---------------------------------------------------------------------------

_MALFORMED_REGISTER_REPLIES = [
    (
        "wrong_jsonrpc",
        json.dumps(
            {"jsonrpc": "1.0", "id": 1, "result": {"status": "registered", "protocolVersion": 1}}
        ),
        "jsonrpc",
    ),
    (
        "mismatched_id",
        json.dumps(
            {"jsonrpc": "2.0", "id": 2, "result": {"status": "registered", "protocolVersion": 1}}
        ),
        "id",
    ),
    (
        "bool_id",
        json.dumps(
            {"jsonrpc": "2.0", "id": True, "result": {"status": "registered", "protocolVersion": 1}}
        ),
        "id",
    ),
    (
        "missing_status",
        json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}}),
        "status",
    ),
    (
        "version_two",
        json.dumps(
            {"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": 2}}
        ),
        "protocolVersion",
    ),
    (
        "version_list",
        json.dumps(
            {"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": [1]}}
        ),
        "protocolVersion",
    ),
    (
        "version_string",
        json.dumps(
            {"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": "1"}}
        ),
        "protocolVersion",
    ),
    (
        "version_bool",
        json.dumps(
            {"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": True}}
        ),
        "protocolVersion",
    ),
    (
        "error_member",
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "error": {"code": -32000, "message": "registration rejected"},
            }
        ),
        "-32000",
    ),
    ("non_json", "not json", "invalid"),
    ("json_list", "[]", "invalid"),
]


@pytest.mark.parametrize(
    "case_name,reply_text,expected_reason",
    _MALFORMED_REGISTER_REPLIES,
    ids=[case[0] for case in _MALFORMED_REGISTER_REPLIES],
)
def test_malformed_register_reply_fails_start_with_one_token_free_line_and_failed_state(
    case_name, reply_text, expected_reason
):
    """T9: a malformed or mismatched register reply ends in FAILED with one token-free stderr line."""
    # Arrange
    bridge_mod = _import_bridge()
    failed_state = getattr(bridge_mod.BridgeState, "FAILED", None)
    assert failed_state is not None, "BridgeState.FAILED is missing"
    ws = FakeWebSocket([reply_text])
    connector = GatedConnector([FakeConnectionContext(ws)])
    stderr = io.StringIO()
    bridge, _, _ = _make_bridge(
        connector, stderr=stderr, clock=ManualClock(), sleep=RecordingSleep()
    )
    try:
        # Act
        bridge.start()
        _wait_until(lambda: bridge.state is failed_state, 5.0, "bridge did not reach FAILED")
        # Assert
        assert bridge.state is failed_state
        lines = [ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
        assert len(lines) == 1
        expected_line = (
            STDERR_PREFIX + "ttic unavailable: registration rejected (" + expected_reason + ")"
        )
        assert lines[0] == expected_line
        assert TOKEN not in lines[0]
        assert ws.close_calls
        bridge.stop()
        assert bridge.state is failed_state
    finally:
        bridge.stop()


def test_valid_register_reply_reaches_serving():
    """T10: the accepted register reply reaches SERVING with empty stderr and stops to STOPPED."""
    # Arrange
    ws = FakeWebSocket([register_ok_reply()])
    connector = GatedConnector([FakeConnectionContext(ws)])
    stderr = io.StringIO()
    bridge, bridge_mod, _ = _make_bridge(
        connector, stderr=stderr, clock=ManualClock(), sleep=RecordingSleep()
    )
    try:
        # Act
        bridge.start()
        _wait_until(
            lambda: bridge.state is bridge_mod.BridgeState.SERVING,
            5.0,
            "bridge did not reach SERVING",
        )
        # Assert
        assert bridge.state is bridge_mod.BridgeState.SERVING
        non_ready = [ln for ln in stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
        assert non_ready == []
        bridge.stop()
        assert bridge.state is bridge_mod.BridgeState.STOPPED
    finally:
        bridge.stop()


# ---------------------------------------------------------------------------
# Group F - off-loop dispatch loopback integration (AC-5, QAC-1.1000010)
# ---------------------------------------------------------------------------


def test_slow_tool_dispatch_does_not_block_concurrent_frame(ttic_listener_factory):
    """T13: a concurrent tools/list frame is answered while a tools/call dispatch is blocked."""
    # Arrange
    from ._ttic_listener_double import build_tools_call, build_tools_list

    listener = ttic_listener_factory("accept")
    dispatcher = GatedDispatcher(gate_names={"get_state"})
    stderr = io.StringIO()
    bridge = TticBridge(
        dispatcher, url=listener.url, token=TOKEN, session_id=SESSION_ID, stderr=stderr
    )
    try:
        # Act
        bridge.start()
        listener.wait_registered(1, 5.0)
        listener.send_text(build_tools_call(20, "get_state", {}))
        assert dispatcher.entered.wait(5.0), "slow dispatch was not entered"
        listener.send_text(build_tools_list(21))
        tools_response = listener.wait_response(21, 2.0)
        gate_was_released = dispatcher.release.is_set()
        state_when_answered = bridge.state
        dispatcher.release.set()
        call_response = listener.wait_response(20, 5.0)
        # Assert
        assert gate_was_released is False
        assert state_when_answered is BridgeState.SERVING
        assert tools_response["id"] == 21
        assert "result" in tools_response
        assert call_response["id"] == 20
        assert "result" in call_response
        assert bridge.state is BridgeState.SERVING
    finally:
        dispatcher.release.set()
        bridge.stop()
        listener.stop()


# ---------------------------------------------------------------------------
# Group G - start->stop cycle regression (AC-2)
# ---------------------------------------------------------------------------


def test_fifty_start_stop_cycles_leak_no_thread_or_socket():
    """T14: 50 start->stop cycles leave the thread count unchanged and close every socket."""
    # Arrange
    bridge_mod = _import_bridge()
    baseline = len(threading.enumerate())
    created_sockets = []

    def make_context(_attempt_index):
        ws = FakeWebSocket([register_ok_reply()])
        created_sockets.append(ws)
        return FakeConnectionContext(ws)

    connector = GatedConnector(factory=make_context)
    stderr = io.StringIO()
    # Act
    for _ in range(50):
        bridge, _, _ = _make_bridge(
            connector, stderr=stderr, clock=ManualClock(), sleep=RecordingSleep()
        )
        try:
            bridge.start()
            _wait_until(
                lambda: bridge.state is bridge_mod.BridgeState.SERVING,
                5.0,
                "bridge did not reach SERVING",
            )
        finally:
            bridge.stop()
    _wait_until(lambda: len(threading.enumerate()) <= baseline, 2.0, "thread count did not settle")
    # Assert
    assert len(created_sockets) == 50
    assert all(ws.close_calls for ws in created_sockets)
    assert not _bridge_threads()
    assert len(threading.enumerate()) <= baseline


# ---------------------------------------------------------------------------
# Group H - must-not constraints
# ---------------------------------------------------------------------------


def test_no_timeout_constant_changed():
    """T11: the six frozen timeout constants are unchanged."""
    # Arrange
    bridge_mod = _import_bridge()
    # Act
    limits = bridge_mod.AdapterLimits()
    # Assert
    assert limits.TTIC_OPEN_TIMEOUT_S == 5.0
    assert limits.TTIC_REGISTER_TIMEOUT_S == 5.0
    assert limits.TTIC_CLOSE_TIMEOUT_S == 2.0
    assert limits.TTIC_RECONNECT_DELAY_S == 0.5
    assert limits.ADAPTER_JOIN_TIMEOUT_S == 3.0
    assert limits.TTIC_REGISTER_POLL_S == 0.1


def test_bridge_module_has_no_module_level_websockets_import():
    """T12: bridge.py has no module-level websockets import (lazy import only)."""
    # Arrange
    bridge_path = (
        pathlib.Path(__file__).resolve().parents[2]
        / "src"
        / "instrumentation"
        / "adapters"
        / "ttic_bridge"
        / "bridge.py"
    )
    tree = ast.parse(bridge_path.read_text(encoding="utf-8"))
    # Act
    module_level_imports = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            module_level_imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module_level_imports.append(node.module or "")
    # Assert
    assert not any(
        name == "websockets" or name.startswith("websockets.") for name in module_level_imports
    )


# ---------------------------------------------------------------------------
# Group I - Phase 4 Sprint 2 Task 9 regressions (RF-be092fa4, RF-a21a1b69)
# ---------------------------------------------------------------------------


def test_concurrent_start_creates_single_worker_thread():
    """RF-be092fa4: two concurrent start() calls behind a barrier create only one worker thread."""

    class _StubThread:
        def start(self) -> None:
            return None

        def is_alive(self) -> bool:
            return False

        def join(self, timeout: float | None = None) -> None:
            del timeout

    # Arrange
    connector = GatedConnector(
        factory=lambda _i: FakeConnectionContext(FakeWebSocket([register_ok_reply()]))
    )
    bridge, _, _ = _make_bridge(
        connector, stderr=io.StringIO(), clock=ManualClock(), sleep=RecordingSleep()
    )
    factory_lock = threading.Lock()
    created: list[_StubThread] = []
    pause = threading.Event()

    def _counting_factory(**_kwargs):
        # Widen the pre-fix check-then-act window without deadlocking when serialized.
        pause.wait(0.02)
        stub = _StubThread()
        with factory_lock:
            created.append(stub)
        return stub

    bridge.thread_factory = _counting_factory
    barrier = threading.Barrier(2)

    def _caller() -> None:
        barrier.wait(timeout=2.0)
        bridge.start()

    t1 = threading.Thread(target=_caller, daemon=True)
    t2 = threading.Thread(target=_caller, daemon=True)

    # Act
    t1.start()
    t2.start()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    # Assert
    assert not t1.is_alive()
    assert not t2.is_alive()
    assert len(created) == 1
    assert bridge._thread is created[0]


def test_second_stop_does_not_increment_refused_writes():
    """RF-a21a1b69: idempotent second stop() on a terminal bridge does not increment refused_writes."""
    # Arrange
    bridge_mod = _import_bridge()
    connector = GatedConnector(
        factory=lambda _i: FakeConnectionContext(FakeWebSocket([register_ok_reply()]))
    )
    bridge, _, _ = _make_bridge(
        connector, stderr=io.StringIO(), clock=ManualClock(), sleep=RecordingSleep()
    )
    bridge.stop()
    before = bridge.refused_writes

    # Act
    bridge.stop()

    # Assert
    assert bridge.refused_writes == before
    assert bridge.state is bridge_mod.BridgeState.STOPPED
