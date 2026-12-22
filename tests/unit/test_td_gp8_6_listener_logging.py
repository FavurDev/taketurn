"""TD-GP8-6 regression: listener warning logging on error paths (red phase)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 5: Created TD-GP8-6 listener logging regression tests.
from __future__ import annotations

import asyncio
import json
import sys
import types
from typing import Any

import pytest

import taketurn._logging as logging_seam
from taketurn.instrument.ttic.listener import TticListener


def _capture() -> tuple[list[Any], int]:
    captured: list[Any] = []

    def _append(message: Any) -> None:
        captured.append(message.record)

    sink_id = logging_seam.add_sink(_append)
    return captured, sink_id


def _messages(captured: list[Any]) -> list[str]:
    return [str(record["message"]) for record in captured]


class _ReadOnlyService:
    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("read-only service handle")


class _FakeServer:
    def close(self) -> None:
        raise RuntimeError("underlying socket closed")

    async def wait_closed(self) -> None:
        return None


class _FailingWebsocket:
    async def recv(self) -> str:
        raise RuntimeError("corrupted frame")

    async def send(self, data: str) -> None:
        _ = data

    async def close(self, code: int = 1000, reason: str = "") -> None:
        _ = (code, reason)
        raise ConnectionResetError("peer aborted")

    async def wait_closed(self) -> None:
        return None


class _RegisteredWebsocket:
    def __init__(self, frame: str) -> None:
        self._frame = frame
        self.close_called = False
        self._recv_count = 0

    async def recv(self) -> str:
        self._recv_count += 1
        if self._recv_count == 1:
            return self._frame
        await asyncio.Future()
        return self._frame

    async def send(self, data: str) -> None:
        _ = data

    async def close(self, code: int = 1000, reason: str = "") -> None:
        _ = (code, reason)
        self.close_called = True

    async def wait_closed(self) -> None:
        raise RuntimeError("transport dropped during wait")


class _BoundSocket:
    def getsockname(self) -> tuple[str, int]:
        return ("127.0.0.1", 54321)


class _DummyServer:
    sockets: Any = [_BoundSocket()]


def _install_fake_serve(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_serve(*args: Any, **kwargs: Any) -> _DummyServer:
        _ = (args, kwargs)
        return _DummyServer()

    for mod_name in ("websockets.asyncio.server", "websockets.server"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            monkeypatch.setattr(mod, "serve", _fake_serve, raising=False)
    # Ensure lazy import inside start() resolves even without installed package.
    if "websockets" not in sys.modules:
        root = types.ModuleType("websockets")
        sys.modules["websockets"] = root
    if "websockets.asyncio.server" not in sys.modules:
        pkg_names = ["websockets.asyncio", "websockets.asyncio.server"]
        for pkg_name in pkg_names:
            if pkg_name not in sys.modules:
                sys.modules[pkg_name] = types.ModuleType(pkg_name)
        sys.modules["websockets.asyncio.server"].serve = _fake_serve  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_listener_start_logs_warning_on_setattr_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    _install_fake_serve(monkeypatch)
    listener = TticListener(service=_ReadOnlyService(), host="127.0.0.1", port=0)
    captured, sink_id = _capture()
    try:
        # Act
        await listener.start()
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    messages = _messages(captured)
    assert any("TTIC listener failed to register handle on service" in m for m in messages)
    assert any("read-only service handle" in m for m in messages)


@pytest.mark.asyncio
async def test_listener_stop_logs_warning_on_server_close_failure() -> None:
    # Arrange
    listener = TticListener(service=None)
    listener._server = _FakeServer()
    captured, sink_id = _capture()
    try:
        # Act
        await listener.stop()
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    assert listener._server is None
    messages = _messages(captured)
    assert any("TTIC listener server shutdown error" in m for m in messages)
    assert any("underlying socket closed" in m for m in messages)


@pytest.mark.asyncio
async def test_listener_handle_fault_isolation_logs_close_failure() -> None:
    # Arrange
    listener = TticListener(service=None)
    captured, sink_id = _capture()
    try:
        # Act
        await listener._handle(_FailingWebsocket())
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    messages = _messages(captured)
    assert any(
        "TTIC connection handler fault isolated" in m and "corrupted frame" in m for m in messages
    )
    assert any(
        "TTIC listener failed to close fault-isolated websocket" in m and "peer aborted" in m
        for m in messages
    )


@pytest.mark.asyncio
async def test_listener_register_wait_closed_logs_warning() -> None:
    # Arrange
    async def _verifier(session_id: Any, token: str) -> bool:
        _ = (session_id, token)
        await asyncio.sleep(0)
        return True

    async def _callback(session_id: Any, connection: Any) -> None:
        _ = (session_id, connection)
        await asyncio.sleep(0)

    frame = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "taketurn/register",
            "params": {"sessionId": "ses_test", "token": "tok_test", "protocolVersion": 1},
        }
    )
    listener = TticListener(service=None, token_verifier=_verifier, on_registered=_callback)
    websocket = _RegisteredWebsocket(frame)
    captured, sink_id = _capture()
    try:
        # Act
        await listener._handle(websocket)
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    messages = _messages(captured)
    assert any(
        "TTIC websocket wait_closed failed" in m and "transport dropped during wait" in m
        for m in messages
    )
    assert websocket.close_called


@pytest.mark.asyncio
async def test_sequential_listener_lifecycle_state_isolation() -> None:
    # Arrange
    listener_1 = TticListener(service=None)
    listener_2 = TticListener(service=None)
    # Act
    listener_1._tokens["test"] = "token1"
    listener_1._server = object()
    await listener_1.stop()
    # Assert
    assert listener_1._server is None
    assert listener_2._tokens == {}
    assert listener_2._server is None
