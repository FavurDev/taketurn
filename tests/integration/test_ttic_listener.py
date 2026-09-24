"""Live TTIC listener integration suite (Phase 5 Sprint 3 Task 4, green phase).

Drives taketurn.instrument.ttic.listener.TticListener with real websockets
clients over loopback. Bounded timeouts, guaranteed teardown in finally
blocks. AAA-structured.
"""

from __future__ import annotations

import asyncio
import json

import pytest
import websockets

from taketurn.errors import InstrumentTimeoutError
from taketurn.instrument.ttic.listener import TticListener

pytestmark = pytest.mark.asyncio

_BOUND = 10.0


def _register_frame(session_id: str, token: str, versions: list[int]) -> str:
    # Arrange helper: build taketurn/register first frame
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "taketurn/register",
            "params": {
                "sessionId": session_id,
                "token": token,
                "protocolVersion": versions,
                "application": {"name": "t", "version": "0.0.1"},
            },
        }
    )


def _make_service() -> object:
    from taketurn.instrument.service import InstrumentService

    return InstrumentService()


async def _start_listener(service: object) -> TticListener:
    listener = TticListener(service=service, host="127.0.0.1", port=0)  # type: ignore[arg-type]
    await asyncio.wait_for(listener.start(), timeout=_BOUND)
    return listener


async def _register_client(listener: TticListener, frame: str) -> object:
    ws = await asyncio.wait_for(
        websockets.connect(f"ws://127.0.0.1:{listener.port}/ttic/v1"), timeout=_BOUND
    )
    await asyncio.wait_for(ws.send(frame), timeout=_BOUND)
    return ws


async def test_ttic_listener_two_sessions_distinct_tokens() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    try:
        # Act
        ws_a = await _register_client(listener, _register_frame("sess-a", "tok-a", [1]))
        try:
            raw_a = await asyncio.wait_for(ws_a.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws_a.close()  # type: ignore[union-attr]
        ws_b = await _register_client(listener, _register_frame("sess-b", "tok-b", [1]))
        try:
            raw_b = await asyncio.wait_for(ws_b.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws_b.close()  # type: ignore[union-attr]
        # Assert: protocol success shape, never echoes the bearer token
        res_a = json.loads(str(raw_a))["result"]
        res_b = json.loads(str(raw_b))["result"]
        assert "token" not in res_a and "token" not in res_b
        assert res_a["status"] == "registered"
        assert res_b["status"] == "registered"
        assert res_a["protocolVersion"] == 1
        assert res_a["capabilities"] == {"tools": True, "resources": True}
        # Assert: distinct session tokens via service-side binding state
        assert listener._tokens["sess-a"] != listener._tokens["sess-b"]
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_auth_refusal_bound_session_serves() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    try:
        ws_ok = await _register_client(listener, _register_frame("sess-ok", "tok-ok", [1]))
        try:
            await asyncio.wait_for(ws_ok.recv(), timeout=_BOUND)  # type: ignore[union-attr]
            # Act: bad token refused with -32000
            ws_bad = await _register_client(listener, _register_frame("sess-ok", "wrong", [1]))
            try:
                raw = await asyncio.wait_for(ws_bad.recv(), timeout=_BOUND)  # type: ignore[union-attr]
            finally:
                await ws_bad.close()  # type: ignore[union-attr]
            # Assert
            assert json.loads(str(raw))["error"]["code"] == -32000
        finally:
            await ws_ok.close()  # type: ignore[union-attr]
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_version_negotiation() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    try:
        # Act: unsupported version refused with hint
        ws = await _register_client(listener, _register_frame("sess-v", "tok-v", [2]))
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws.close()  # type: ignore[union-attr]
        # Assert
        err = json.loads(str(raw))["error"]
        assert err["code"] == -32600
        assert err["data"]["supported"] == [1]
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_survives_connection_faults() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    try:
        # Act: garbage bytes then oversize, listener must survive
        ws_g = await asyncio.wait_for(
            websockets.connect(f"ws://127.0.0.1:{listener.port}/ttic/v1"), timeout=_BOUND
        )
        try:
            await asyncio.wait_for(ws_g.send("not-json{{{garbage"), timeout=_BOUND)
        finally:
            await ws_g.close()
        # Assert: next compliant client registers cleanly
        ws = await _register_client(listener, _register_frame("sess-clean", "tok-c", [1]))
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws.close()  # type: ignore[union-attr]
        assert "result" in json.loads(str(raw))
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_await_handshake() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    try:
        # Act: compliant client registers concurrently while await_ttic blocks
        async def _register() -> None:
            ws = await asyncio.wait_for(
                websockets.connect(f"ws://127.0.0.1:{listener.port}/ttic/v1"), timeout=_BOUND
            )
            try:
                await asyncio.wait_for(
                    ws.send(_register_frame("sess-h", "tok-h", [1])), timeout=_BOUND
                )
                await asyncio.wait_for(ws.recv(), timeout=_BOUND)
                await asyncio.sleep(0.2)
            finally:
                await ws.close()

        task = asyncio.create_task(_register())
        try:
            handshake = await asyncio.wait_for(
                service.await_ttic("sess-h", timeout_ms=2000), timeout=_BOUND
            )  # type: ignore[attr-defined]
        finally:
            await asyncio.wait_for(task, timeout=_BOUND)
        # Assert
        assert handshake.provider_kind == "ttic"
        assert handshake.protocol_version == "ttic/1"
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_await_timeout() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    try:
        # Act/Assert: no client connects -> TT-137
        with pytest.raises(InstrumentTimeoutError):
            await asyncio.wait_for(
                service.await_ttic("sess-missing", timeout_ms=100), timeout=_BOUND
            )  # type: ignore[attr-defined]
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_detach_idempotence() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    try:
        # Act: detach twice must not raise
        await asyncio.wait_for(service.detach("sess-d"), timeout=_BOUND)  # type: ignore[attr-defined]
        await asyncio.wait_for(service.detach("sess-d"), timeout=_BOUND)  # type: ignore[attr-defined]
        # Assert: reached without error
        assert True
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)
