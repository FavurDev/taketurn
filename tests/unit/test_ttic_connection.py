"""Unit tests for TticConnection correlator (TEST 10..17).

Covers src/taketurn/instrument/ttic/connection.py request correlation paths.
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from taketurn.errors import (
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    PayloadTooLargeError,
    ProtocolViolationError,
)
from taketurn.instrument.ttic.connection import TticConnection
from taketurn.session import ResourceLedger
from tests.fixtures.manual_clock import ManualClock


class FakeSocket:
    """In-process scriptable socket double with send/receive queues."""

    def __init__(self) -> None:
        """Initialize empty queues and open state."""
        self.sent_frames: list[str] = []
        self._incoming: asyncio.Queue[str | bytes | None] = asyncio.Queue()
        self.closed: bool = False
        self.close_code: int | None = None
        self.close_reason: str | None = None

    async def send_text(self, text: str) -> None:
        """Record an outbound text frame."""
        self.sent_frames.append(text)

    async def receive_text(self) -> str | bytes | None:
        """Return the next queued inbound frame."""
        return await self._incoming.get()

    async def close(self, code: int = 1000, reason: str = "") -> None:
        """Record close code and reason."""
        self.closed = True
        self.close_code = code
        self.close_reason = reason

    def inject(self, frame: str | bytes | None) -> None:
        """Queue an inbound frame for the receiver loop."""
        self._incoming.put_nowait(frame)


@pytest.mark.asyncio
async def test_correlator_matching_id_success() -> None:
    # Arrange
    fake_socket = FakeSocket()
    fake_socket.inject(
        '{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"ok"}]}}'
    )
    connection = TticConnection(session_id="ses_1", socket=fake_socket)  # type: ignore[arg-type]
    # Act
    res = await connection.request("tools/call", {"name": "test"})
    # Assert
    assert res == {"content": [{"type": "text", "text": "ok"}]}
    assert json.loads(fake_socket.sent_frames[0])["id"] == 1
    await connection.close()


@pytest.mark.asyncio
async def test_correlator_timeout_raises_tt137_and_drops_late_response() -> None:
    # Arrange
    fake_socket = FakeSocket()
    manual_clock = ManualClock()
    connection = TticConnection(session_id="ses_1", socket=fake_socket, clock=manual_clock)  # type: ignore[arg-type]
    # Act
    with pytest.raises(InstrumentTimeoutError) as exc_info:
        manual_clock.advance(100)
        await connection.request("tools/call", {"name": "test"}, timeout_ms=100)
    # Assert
    assert exc_info.value.code == "TT-137"
    assert exc_info.value.elapsed_ms >= 100
    assert exc_info.value.timeout_ms == 100
    # Act 2: late response dropped, next call succeeds
    fake_socket.inject('{"jsonrpc":"2.0","id":1,"result":{"content":[]}}')
    fake_socket.inject(
        '{"jsonrpc":"2.0","id":2,"result":{"content":[{"type":"text","text":"next"}]}}'
    )
    res = await connection.request("next_call")
    # Assert
    assert res == {"content": [{"type": "text", "text": "next"}]}
    assert json.loads(fake_socket.sent_frames[-1])["id"] == 2
    await connection.close()


@pytest.mark.asyncio
async def test_correlator_oversized_frame_closes_1009_and_raises_tt136() -> None:
    # Arrange
    fake_socket = FakeSocket()
    connection = TticConnection(session_id="ses_1", socket=fake_socket, max_message_bytes=500)  # type: ignore[arg-type]
    fake_socket.inject('{"jsonrpc":"2.0","id":1,"result":{"blob":"' + ("y" * 800) + '"}}')
    # Act & Assert
    with pytest.raises(PayloadTooLargeError) as exc_info:
        await connection.request("tools/call")
    assert exc_info.value.code == "TT-136"
    assert fake_socket.closed is True
    assert fake_socket.close_code == 1009


@pytest.mark.asyncio
async def test_correlator_protocol_violation_fails_only_pending_call() -> None:
    # Arrange
    fake_socket = FakeSocket()
    connection = TticConnection(session_id="ses_1", socket=fake_socket)  # type: ignore[arg-type]
    fake_socket.inject("not json {{{")
    # Act & Assert
    with pytest.raises(ProtocolViolationError) as exc_info:
        await connection.request("call_1")
    assert exc_info.value.code == "TT-135"
    assert connection.is_closed is False
    # Act: next call succeeds
    fake_socket.inject('{"jsonrpc":"2.0","id":2,"result":{"ok":true}}')
    res = await connection.request("call_2")
    # Assert
    assert res == {"ok": True}
    assert json.loads(fake_socket.sent_frames[-1])["id"] == 2
    await connection.close()


@pytest.mark.asyncio
async def test_correlator_socket_disconnect_mid_call_raises_tt130() -> None:
    # Arrange
    fake_socket = FakeSocket()
    connection = TticConnection(session_id="ses_1", socket=fake_socket)  # type: ignore[arg-type]
    fake_socket.inject(None)
    # Act & Assert
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await connection.request("tools/call")
    assert exc_info.value.code == "TT-130"
    assert connection.is_closed is True
    await connection.close()


@pytest.mark.asyncio
async def test_correlator_fifo_serialization() -> None:
    # Arrange
    fake_socket = FakeSocket()
    connection = TticConnection(session_id="ses_1", socket=fake_socket)  # type: ignore[arg-type]
    fake_socket.inject('{"jsonrpc":"2.0","id":1,"result":{"n":1}}')
    fake_socket.inject('{"jsonrpc":"2.0","id":2,"result":{"n":2}}')
    # Act
    task1 = asyncio.create_task(connection.request("call_1"))
    await asyncio.sleep(0)
    task2 = asyncio.create_task(connection.request("call_2"))
    res1 = await task1
    res2 = await task2
    # Assert
    assert res1 == {"n": 1}
    assert res2 == {"n": 2}
    assert json.loads(fake_socket.sent_frames[0])["id"] == 1
    assert json.loads(fake_socket.sent_frames[1])["id"] == 2
    await connection.close()


@pytest.mark.asyncio
async def test_correlator_resource_ledger_cleanup() -> None:
    # Arrange
    fake_socket = FakeSocket()
    ledger = ResourceLedger()
    connection = TticConnection(session_id="ses_1", socket=fake_socket, ledger=ledger)  # type: ignore[arg-type]
    # Act
    await ledger.release_all()
    # Assert
    assert connection.is_closed is True
    assert fake_socket.closed is True
    assert fake_socket.close_code == 1000


def test_no_websockets_imported_by_ttic_wire_or_connection() -> None:
    # Arrange
    root = Path(__file__).resolve().parents[2]
    paths = [
        root / "src" / "taketurn" / "instrument" / "ttic" / "wire.py",
        root / "src" / "taketurn" / "instrument" / "ttic" / "connection.py",
    ]
    # Act & Assert
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "websockets"
                    assert not alias.name.startswith("websockets.")
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "websockets"
                assert not (node.module or "").startswith("websockets.")
