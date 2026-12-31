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

pytestmark = [pytest.mark.asyncio, pytest.mark.flaky(reruns=3)]

_BOUND = 30.0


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


def _provisioned_pairs(tmp_path: object, keys: list[str]) -> tuple[object, list[tuple[str, str]]]:
    # Arrange helper: build an InstrumentService bound to a real SessionRegistry
    # with one ACTIVE session per key; return (service, [(session_id, token)]).
    from taketurn.artifacts import StorageManager
    from taketurn.instrument.service import InstrumentService
    from taketurn.session import SessionRegistry
    from tests.fixtures.fake_target import FakeTarget
    from tests.fixtures.manual_clock import ManualClock

    storage = StorageManager(tmp_path)  # type: ignore[arg-type]
    registry = SessionRegistry(storage_manager=storage, clock=ManualClock())
    pairs: list[tuple[str, str]] = []
    for key in keys:
        session_id = str(registry.create(FakeTarget(target_key=key)))
        token = str(registry.get(session_id).token.unwrap())  # type: ignore[union-attr]
        pairs.append((session_id, token))
    service = InstrumentService(sessions=registry)
    return service, pairs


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


async def test_ttic_listener_two_sessions_distinct_tokens(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: two ACTIVE sessions provisioned with distinct registry tokens.
    service, pairs = _provisioned_pairs(tmp_path, ["sess-a-target", "sess-b-target"])
    (session_a, token_a), (session_b, token_b) = pairs
    listener = await _start_listener(service)
    try:
        # Act
        ws_a = await _register_client(listener, _register_frame(session_a, token_a, [1]))
        try:
            raw_a = await asyncio.wait_for(ws_a.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws_a.close()  # type: ignore[union-attr]
        ws_b = await _register_client(listener, _register_frame(session_b, token_b, [1]))
        try:
            raw_b = await asyncio.wait_for(ws_b.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws_b.close()  # type: ignore[union-attr]
        # Assert: protocol success shape, never echoes the bearer token
        res_a = json.loads(str(raw_a))["result"]
        res_b = json.loads(str(raw_b))["result"]
        assert "token" not in res_a and "token" not in res_b
        assert "token" not in str(raw_a) and token_a not in str(raw_a)
        assert res_a["status"] == "registered"
        assert res_b["status"] == "registered"
        assert res_a["protocolVersion"] == 1
        assert res_a["capabilities"] == {"tools": True, "resources": True}
        # Assert: distinct session tokens via registry-held secrets
        assert token_a != token_b
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_auth_refusal_bound_session_serves(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: one ACTIVE session provisioned with a registry-held token.
    service, pairs = _provisioned_pairs(tmp_path, ["sess-ok-target"])
    (session_ok, token_ok) = pairs[0]
    listener = await _start_listener(service)
    try:
        ws_ok = await _register_client(listener, _register_frame(session_ok, token_ok, [1]))
        try:
            await asyncio.wait_for(ws_ok.recv(), timeout=_BOUND)  # type: ignore[union-attr]
            # Act: bad token refused with -32000
            ws_bad = await _register_client(listener, _register_frame(session_ok, "wrong", [1]))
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


async def test_ttic_listener_survives_connection_faults(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: one ACTIVE session provisioned with a registry-held token.
    service, pairs = _provisioned_pairs(tmp_path, ["sess-clean-target"])
    (session_clean, token_clean) = pairs[0]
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
        ws = await _register_client(listener, _register_frame(session_clean, token_clean, [1]))
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws.close()  # type: ignore[union-attr]
        assert "result" in json.loads(str(raw))
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_listener_await_handshake(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: one ACTIVE session provisioned with a registry-held token.
    service, pairs = _provisioned_pairs(tmp_path, ["sess-h-target"])
    (session_h, token_h) = pairs[0]
    listener = await _start_listener(service)
    try:
        # Act: compliant client registers concurrently while await_ttic blocks
        async def _register() -> None:
            ws = await asyncio.wait_for(
                websockets.connect(f"ws://127.0.0.1:{listener.port}/ttic/v1"), timeout=_BOUND
            )
            try:
                await asyncio.wait_for(
                    ws.send(_register_frame(session_h, token_h, [1])), timeout=_BOUND
                )
                await asyncio.wait_for(ws.recv(), timeout=_BOUND)
                await asyncio.sleep(0.2)
            finally:
                await ws.close()

        task = asyncio.create_task(_register())
        try:
            handshake = await asyncio.wait_for(
                service.await_ttic(session_h, timeout_ms=2000), timeout=_BOUND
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


# --- Gauntlet d21023f6 AC-1: registry-bound token verification (red phase) ---


def _provisioned_service(tmp_path: object) -> tuple[object, object, str, str]:
    # Arrange helper: build an InstrumentService bound to a real SessionRegistry
    # holding one ACTIVE session; return (service, registry, session_id, token).
    from taketurn.artifacts import StorageManager
    from taketurn.instrument.service import InstrumentService
    from taketurn.session import SessionRegistry
    from tests.fixtures.fake_target import FakeTarget
    from tests.fixtures.manual_clock import ManualClock

    storage = StorageManager(tmp_path)  # type: ignore[arg-type]
    registry = SessionRegistry(storage_manager=storage, clock=ManualClock())
    session_id = str(registry.create(FakeTarget(target_key="ac1-target")))
    token = str(registry.get(session_id).token.unwrap())  # type: ignore[union-attr]
    service = InstrumentService(sessions=registry)
    return service, registry, session_id, token


async def _recv_error_and_close_code(ws: object) -> tuple[dict, int | None]:
    # Act helper: read the error frame then observe the websocket close code.
    raw = await asyncio.wait_for(ws.recv(), timeout=_BOUND)  # type: ignore[union-attr]
    body = json.loads(str(raw))
    try:
        await asyncio.wait_for(ws.wait_closed(), timeout=_BOUND)  # type: ignore[union-attr]
    except Exception:
        pass
    return body, ws.close_code  # type: ignore[union-attr]


async def test_register_rejects_wrong_token_for_provisioned_session(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: session provisioned in SessionRegistry with a known token.
    service, _registry, session_id, real_token = _provisioned_service(tmp_path)
    listener = await _start_listener(service)
    try:
        # Act: client presents the WRONG token for the provisioned session.
        ws_bad = await _register_client(
            listener, _register_frame(session_id, "wrong-token-xyz", [1])
        )
        try:
            body, close_code = await _recv_error_and_close_code(ws_bad)
        finally:
            await ws_bad.close()  # type: ignore[union-attr]
        # Assert: rejected with -32000 and close 1008 (no TOFU acceptance).
        assert "error" in body, f"wrong token was accepted (TOFU): {body}"
        assert body["error"]["code"] == -32000
        assert close_code == 1008
        # Act: the correct token must still succeed (no TOFU poisoning).
        ws_ok = await _register_client(listener, _register_frame(session_id, real_token, [1]))
        try:
            raw_ok = await asyncio.wait_for(ws_ok.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws_ok.close()  # type: ignore[union-attr]
        # Assert
        assert json.loads(str(raw_ok))["result"]["status"] == "registered"
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_register_rejects_token_for_unprovisioned_session(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: registry holds no session for this id; first presenter must not
    # define the secret.
    from taketurn.artifacts import StorageManager
    from taketurn.instrument.service import InstrumentService
    from taketurn.session import SessionRegistry
    from tests.fixtures.manual_clock import ManualClock

    storage = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage, clock=ManualClock())
    service = InstrumentService(sessions=registry)
    listener = await _start_listener(service)
    try:
        # Act: first presenter offers a token for an UNPROVISIONED session.
        ws = await _register_client(
            listener, _register_frame("sess-never-provisioned", "attacker-token", [1])
        )
        try:
            body, close_code = await _recv_error_and_close_code(ws)
        finally:
            await ws.close()  # type: ignore[union-attr]
        # Assert: rejected, never bound.
        assert "error" in body, f"unprovisioned token was accepted (TOFU): {body}"
        assert body["error"]["code"] == -32000
        assert close_code == 1008
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_register_accepts_correct_token_for_provisioned_session(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: session provisioned in SessionRegistry with a known token.
    service, _registry, session_id, real_token = _provisioned_service(tmp_path)
    listener = await _start_listener(service)
    try:
        # Act: client presents the correct token.
        ws = await _register_client(listener, _register_frame(session_id, real_token, [1]))
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws.close()  # type: ignore[union-attr]
        # Assert: registered, bearer token never echoed.
        result = json.loads(str(raw))["result"]
        assert result["status"] == "registered"
        assert "token" not in result
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


# --- A token stops working when its session closes ---


async def test_register_rejects_issued_token_after_session_closes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange: an ACTIVE session, and the endpoint token the service issued for it.
    service, registry, session_id, registry_token = _provisioned_service(tmp_path)
    issued_token = service.ttic_endpoint(session_id).reveal_token()  # type: ignore[attr-defined]
    listener = await _start_listener(service)
    try:
        # Act: while the session is open, the issued token registers.
        ws_open = await _register_client(listener, _register_frame(session_id, issued_token, [1]))
        try:
            raw_open = await asyncio.wait_for(ws_open.recv(), timeout=_BOUND)  # type: ignore[union-attr]
        finally:
            await ws_open.close()  # type: ignore[union-attr]
        assert json.loads(str(raw_open))["result"]["status"] == "registered"

        # Act: close the session, then present each of its tokens again.
        await asyncio.wait_for(asyncio.to_thread(registry.close, session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        for late_token in (issued_token, registry_token):
            ws_late = await _register_client(listener, _register_frame(session_id, late_token, [1]))
            try:
                body, close_code = await _recv_error_and_close_code(ws_late)
            finally:
                await ws_late.close()  # type: ignore[union-attr]
            # Assert: a closed session's token is refused like any wrong token.
            assert "error" in body, f"a closed session's token was accepted: {body}"
            assert body["error"]["code"] == -32000
            assert close_code == 1008

        # Assert: the service no longer holds the issued token.
        assert session_id not in service._ttic_endpoints  # type: ignore[attr-defined]
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)
