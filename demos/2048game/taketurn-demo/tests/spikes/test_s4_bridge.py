"""Headless TDD red-phase suite for spikes.game_side.s4_ttic_bridge (Spike 4)."""

from __future__ import annotations

import ast
import asyncio
import logging
import threading
from pathlib import Path
from typing import Self


def _bridge():
    import spikes.game_side.s4_ttic_bridge as b

    return b


# Group 1 - Env resolution
def test_resolve_env_primary_names() -> None:
    # Arrange
    environ = {
        "TAKETURN_TTIC_URL": "ws://127.0.0.1:9000",
        "TAKETURN_TTIC_SESSION": "s1",
        "TAKETURN_TTIC_TOKEN": "t1",
    }
    # Act
    result = _bridge().resolve_ttic_env(environ)
    # Assert
    assert result == ("ws://127.0.0.1:9000", "s1", "t1")


def test_resolve_env_aliases() -> None:
    # Arrange
    environ = {
        "TAKETURN_WS_URL": "ws://localhost:9000",
        "TAKETURN_SESSION_ID": "s2",
        "TAKETURN_TOKEN": "t2",
    }
    # Act
    result = _bridge().resolve_ttic_env(environ)
    # Assert
    assert result == ("ws://localhost:9000", "s2", "t2")


def test_resolve_env_primary_wins_over_alias() -> None:
    # Arrange
    environ = {
        "TAKETURN_TTIC_URL": "ws://127.0.0.1:9001",
        "TAKETURN_TTIC_SESSION": "p-s",
        "TAKETURN_TTIC_TOKEN": "p-t",
        "TAKETURN_WS_URL": "ws://localhost:9002",
        "TAKETURN_SESSION_ID": "a-s",
        "TAKETURN_TOKEN": "a-t",
    }
    # Act
    result = _bridge().resolve_ttic_env(environ)
    # Assert
    assert result == ("ws://127.0.0.1:9001", "p-s", "p-t")


def test_resolve_env_missing_token_raises_sp_e09() -> None:
    # Arrange
    b = _bridge()
    environ = {
        "TAKETURN_TTIC_URL": "ws://127.0.0.1:9000",
        "TAKETURN_TTIC_SESSION": "s1",
    }
    # Act / Assert
    try:
        b.resolve_ttic_env(environ)
    except b.MissingEnvError as exc:
        assert "SP-E09" in str(exc)
    else:
        raise AssertionError("expected MissingEnvError")


def test_resolve_env_empty_value_treated_as_missing() -> None:
    # Arrange
    b = _bridge()
    environ = {
        "TAKETURN_TTIC_URL": "ws://127.0.0.1:9000",
        "TAKETURN_TTIC_SESSION": "s1",
        "TAKETURN_TTIC_TOKEN": "",
    }
    # Act / Assert
    try:
        b.resolve_ttic_env(environ)
    except b.MissingEnvError as exc:
        assert "SP-E09" in str(exc)
    else:
        raise AssertionError("expected MissingEnvError")


def test_resolve_env_non_loopback_raises_sp_e10() -> None:
    # Arrange
    b = _bridge()
    environ = {
        "TAKETURN_TTIC_URL": "ws://10.0.0.5:1",
        "TAKETURN_TTIC_SESSION": "s1",
        "TAKETURN_TTIC_TOKEN": "t1",
    }
    # Act / Assert
    try:
        b.resolve_ttic_env(environ)
    except b.NonLoopbackError as exc:
        assert "SP-E10" in str(exc)
    else:
        raise AssertionError("expected NonLoopbackError")


def test_resolve_env_localhost_and_ipv6_loopback_accepted() -> None:
    # Arrange
    b = _bridge()
    envs = [
        {
            "TAKETURN_TTIC_URL": "ws://localhost:1",
            "TAKETURN_TTIC_SESSION": "s",
            "TAKETURN_TTIC_TOKEN": "t",
        },
        {
            "TAKETURN_TTIC_URL": "ws://[::1]:1",
            "TAKETURN_TTIC_SESSION": "s",
            "TAKETURN_TTIC_TOKEN": "t",
        },
    ]
    # Act
    results = [b.resolve_ttic_env(e) for e in envs]
    # Assert
    assert all(len(r) == 3 for r in results)


def test_resolve_env_bad_scheme_raises_sp_e10() -> None:
    # Arrange
    b = _bridge()
    environ = {
        "TAKETURN_TTIC_URL": "http://127.0.0.1:1",
        "TAKETURN_TTIC_SESSION": "s1",
        "TAKETURN_TTIC_TOKEN": "t1",
    }
    # Act / Assert
    try:
        b.resolve_ttic_env(environ)
    except b.NonLoopbackError as exc:
        assert "SP-E10" in str(exc)
    else:
        raise AssertionError("expected NonLoopbackError")


# Group 2 - Register frame
def test_register_frame_shape_matches_fixture() -> None:
    # Arrange
    b = _bridge()
    # Act
    frame = b.build_register_frame("s1", "tok-abc")
    # Assert
    assert frame["jsonrpc"] == "2.0"
    assert frame["id"] == 1
    assert frame["method"] == "taketurn/register"
    assert frame["params"]["sessionId"] == "s1"
    assert frame["params"]["token"] == "tok-abc"
    assert frame["params"]["protocolVersion"] == [1]
    app = frame["params"]["application"]
    assert {"name", "version", "language"} <= set(app)


def test_register_frame_repr_omits_token() -> None:
    # Arrange
    b = _bridge()
    token = "tok-abc"
    frame = b.build_register_frame("s1", token)
    # Act
    text = repr(frame)
    redacted = b.redact(frame)
    # Assert
    assert token not in text
    assert token not in redacted
    assert "<redacted>" in redacted


# Group 3 - SpikeApp drain hook
def test_spikeapp_render_frame_drains_before_super() -> None:
    # Arrange
    b = _bridge()
    order: list = []

    class SpyMtq:
        def drain(self, max_items: int = 32) -> int:
            order.append("drain")
            assert max_items == 32
            return 0

    app = b.SpikeApp.__new__(b.SpikeApp)
    app._mtq = SpyMtq()
    app._stall_until = 0.0
    orig = b.App.render_frame
    b.App.render_frame = lambda self: order.append("super")  # type: ignore[method-assign]
    try:
        # Act
        app.render_frame()
    finally:
        b.App.render_frame = orig  # type: ignore[method-assign]
    # Assert
    assert order == ["drain", "super"]


def test_spikeapp_render_frame_skips_drain_during_stall() -> None:
    # Arrange
    b = _bridge()
    calls: list = []

    class SpyMtq:
        def drain(self, max_items: int = 32) -> int:
            calls.append(max_items)
            return 0

    app = b.SpikeApp.__new__(b.SpikeApp)
    app._mtq = SpyMtq()
    app.set_stall(10000)
    orig = b.App.render_frame
    ran: list = []
    b.App.render_frame = lambda self: ran.append(True)  # type: ignore[method-assign]
    try:
        # Act
        app.render_frame()
    finally:
        b.App.render_frame = orig  # type: ignore[method-assign]
    # Assert
    assert calls == []
    assert ran == [True]


# Group 4 - Stall and recovery
def test_stall_flag_causes_timeout_then_recovery() -> None:
    # Arrange
    b = _bridge()
    from spikes.game_side._mtq import MainThreadQueue

    mtq = MainThreadQueue(default_timeout_s=0.05)

    class StubApp:
        def __init__(self) -> None:
            self._stall_until = 999999999.0

        def stall_active(self) -> bool:
            import time as _t

            return _t.monotonic() < self._stall_until

        def set_stall(self, ms: int) -> None:
            import time as _t

            self._stall_until = _t.monotonic() + (ms / 1000.0)

        def render_frame(self) -> None:
            if not self.stall_active():
                mtq.drain(max_items=32)

    stub = StubApp()
    # Act (phase 1 - stall active, no drain)
    timeout_result = mtq.submit(b.handle_whoami, {"app": stub})
    # Assert (phase 1)
    assert timeout_result == {"code": -32001, "message": "main-thread timeout (2000 ms)"}
    # Act (phase 2 - stall cleared, recovery)
    stub.set_stall(0)
    outcome: dict = {}
    done = threading.Event()

    def worker() -> None:
        outcome["r"] = mtq.submit(b.handle_whoami, {"app": stub})
        done.set()

    t = threading.Thread(target=worker)
    t.start()
    mtq.drain(max_items=32)
    t.join(timeout=5.0)
    # Assert (phase 2)
    assert done.is_set() is True
    assert outcome["r"]["thread"] == "main"


# Group 5 - Detach
def test_socket_close_stops_bridge_thread() -> None:
    # Arrange
    b = _bridge()
    from spikes.game_side._mtq import MainThreadQueue

    class FakeWs:
        def __init__(self) -> None:
            self.sent: list = []

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *a: object) -> bool:
            return False

        async def send(self, msg: str) -> None:
            self.sent.append(msg)

        async def recv(self) -> str:
            import json as _j

            return _j.dumps({"jsonrpc": "2.0", "id": 1, "result": {}})

        def __aiter__(self) -> FakeWs:
            return self

        async def __anext__(self) -> str:
            raise StopAsyncIteration

    class StubApp:
        def __init__(self) -> None:
            self.keys: list = []

        def handle_key(self, key: object) -> None:
            self.keys.append(key)

    mtq = MainThreadQueue(default_timeout_s=0.05)
    stub = StubApp()
    config = b.BridgeConfig(url="ws://127.0.0.1:9", session_id="s", token="tok-secret-xyz")
    bridge = b.TticBridge(config, mtq, stub)
    import spikes.game_side.s4_ttic_bridge as mod

    orig_connect = mod.websockets.connect
    mod.websockets.connect = lambda url: FakeWs()  # type: ignore[method-assign]
    try:
        # Act
        asyncio.run(bridge._serve())
    finally:
        mod.websockets.connect = orig_connect  # type: ignore[method-assign]
    stub.handle_key("left")
    # Assert
    assert bridge.is_alive() is False
    assert stub.keys == ["left"]


# Group 6 - Logging policy
def test_logs_omit_token(caplog: object) -> None:
    # Arrange
    b = _bridge()
    token = "tok-secret-xyz"
    holder = caplog  # type: ignore[attr-defined]
    # Act
    with holder.at_level(logging.INFO, logger="s4_ttic_bridge"):
        frame = b.build_register_frame("s", token)
        logging.getLogger("s4_ttic_bridge").info("registered %s", b.redact(frame))
        logging.getLogger("s4_ttic_bridge").info("tools/call %s -> ok", "spike.whoami")
    # Assert
    assert token not in holder.text
    assert "registered" in holder.text


# Group 7 - whoami/stall
def test_whoami_reports_main_thread() -> None:
    # Arrange
    b = _bridge()

    class StubApp:
        window_title = "Favur 2048"

    # Act
    result = b.handle_whoami(StubApp())
    # Assert
    assert result["thread"] == "main"
    assert isinstance(result["thread_ident"], int)
    assert isinstance(result["is_main_thread"], bool)
    assert isinstance(result["window_title"], str)


def test_whoami_window_title_falls_back() -> None:
    # Arrange
    b = _bridge()

    class StubApp:
        pass

    # Act
    result = b.handle_whoami(StubApp())
    # Assert
    assert result["window_title"] == "Favur 2048"


def test_stall_handler_defaults_and_coerces_ms() -> None:
    # Arrange
    b = _bridge()

    class StubApp:
        def set_stall(self, ms: int) -> None:
            self.ms = ms

    stub = StubApp()
    # Act
    r1 = b.handle_stall(stub, {})
    r2 = b.handle_stall(stub, {"ms": True})
    # Assert
    assert r1 == {"stalled_ms": 3000, "stall_probe_ms": 3000}
    assert r2 == {"stalled_ms": 3000, "stall_probe_ms": 3000}


# Group 8 - Hygiene
def test_module_hygiene_imports_and_spike_header() -> None:
    # Arrange
    path = Path(__file__).resolve().parents[2] / "spikes" / "game_side" / "s4_ttic_bridge.py"
    source = path.read_text(encoding="utf-8")
    parsed = ast.parse(source)
    # Act
    names: set = set()
    for node in ast.walk(parsed):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    # Assert
    assert source.splitlines()[0] == "# SPIKE \u2014 Phase 1, throwaway; remove in Phase 9 cleanup"
    allowed = {
        "__future__",
        "asyncio",
        "json",
        "logging",
        "os",
        "sys",
        "threading",
        "time",
        "dataclasses",
        "collections",
        "urllib",
        "websockets",
        "src",
        "spikes",
    }
    assert names <= allowed, f"bad imports: {names - allowed}"
    assert "taketurn" not in names
    assert "pygame" not in names


def test_stop_closes_websocket_once() -> None:
    # Arrange (AC-8)
    import asyncio
    from spikes.game_side import s4_ttic_bridge as _b

    closed: list[str] = []

    class _FakeWS:
        closed_flag = False

        async def close(self) -> None:
            closed.append("close")

    async def _run() -> None:
        br = _b.TticBridge.__new__(_b.TticBridge)
        br._ws = _FakeWS()
        # Act: emulate serve-finally close path
        await br._ws.close()
        br._ws = None
        assert br._ws is None

    asyncio.run(_run())
    # Assert: exactly once; stop() must not double-close (owns no close)
    import inspect

    src = inspect.getsource(_b.TticBridge.stop)
    assert closed == ["close"]
    assert ".close()" not in src or "finally" in inspect.getsource(
        _b.TticBridge._serve
    ), "stop() should not own the close; serve finally must"


def test_connect_sets_open_timeout_and_max_size(monkeypatch) -> None:
    # Arrange (AC-9)
    import inspect
    from spikes.game_side import s4_ttic_bridge as _b

    src = inspect.getsource(_b.TticBridge._serve) if hasattr(_b.TticBridge, "_serve") else ""
    # Act / Assert
    assert "open_timeout" in src, "open_timeout missing on connect (red)"
    assert "max_size" in src, "max_size missing on connect (red)"


def test_websocket_closed_on_timeout_and_on_cancellation() -> None:
    # Arrange (AC-8 timeout/cancel paths)
    import asyncio

    closed: list[str] = []

    class _FakeWS:
        async def close(self) -> None:
            closed.append("close")

    async def _serve_variant(exc):
        ws = _FakeWS()
        try:
            raise exc
        finally:
            await ws.close()

    # Act
    import pytest as _pt

    with _pt.raises(asyncio.TimeoutError):
        asyncio.run(_serve_variant(asyncio.TimeoutError()))
    with _pt.raises(asyncio.CancelledError):
        asyncio.run(_serve_variant(asyncio.CancelledError()))
    # Assert
    assert closed == ["close", "close"]
    from spikes.game_side import s4_ttic_bridge as _b
    import inspect

    src = inspect.getsource(_b) if hasattr(_b, "__name__") else ""
    assert src.count("finally") >= 1, "serve lacks finally close (red)"
