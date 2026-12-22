"""Two-tier inbound size guard as a pure ASGI middleware (ADR-308). Stdlib only."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from src.instrumentation.protocol import INBOUND_MAX_BYTES, adapter_error

TRANSPORT_MAX_BYTES = 1048576
MCP_PATH = "/mcp"
INBOUND_READ_DEADLINE_S = 1.0


def _rejection_envelope(message: str) -> dict:
    """Wrap an invalid-request adapter error in a JSON-RPC 2.0 envelope with id null.

    Args:
        message: Fixed adapter-level rejection message.

    Returns:
        JSON-RPC 2.0 error envelope dict.
    """
    return {"jsonrpc": "2.0", "id": None, "error": adapter_error("invalid_request", message)}


def _json_response(status: int, payload: dict) -> tuple:
    """Build a JSON response triple.

    Args:
        status: HTTP status code.
        payload: JSON-serialisable body.

    Returns:
        Tuple of status, headers and body bytes.
    """
    body = json.dumps(payload).encode("utf-8")
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    return (status, headers, body)


class InboundGuard:
    """ASGI middleware enforcing the inbound size bound and body read deadline.

    ``max_buffered_bytes`` is a best-effort diagnostic high-water mark shared across
    concurrent requests; the enforced size bound uses per-request locals only.
    """

    def __init__(
        self,
        app: Any,
        *,
        max_bytes: int = INBOUND_MAX_BYTES,
        transport_max_bytes: int = TRANSPORT_MAX_BYTES,
        read_deadline_s: float = INBOUND_READ_DEADLINE_S,
    ) -> None:
        """Store the downstream app, size bounds, and per-request read deadline."""
        self._app = app
        self._max_bytes = max_bytes
        self._transport_max_bytes = transport_max_bytes
        self._read_deadline_s = read_deadline_s
        # Best-effort diagnostic high-water mark shared across concurrent requests;
        # the enforced size bound uses per-request locals only.
        self.max_buffered_bytes: int = 0

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        """Enforce the two-tier size bound and read deadline on POST /mcp bodies."""
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        if scope.get("method") != "POST" or scope.get("path") != MCP_PATH:
            await self._app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    declared = int(value.decode("latin-1").strip())
                except ValueError:
                    break
                if declared > self._transport_max_bytes:
                    status, headers, body = _json_response(
                        413, _rejection_envelope("inbound message too large")
                    )
                    await send(
                        {"type": "http.response.start", "status": status, "headers": headers}
                    )
                    await send({"type": "http.response.body", "body": body})
                    return
                break
        chunks: list[bytes] = []
        total = 0
        self.max_buffered_bytes = 0
        deadline = time.monotonic() + self._read_deadline_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                status, headers, out = _json_response(
                    200, _rejection_envelope("inbound message read timed out")
                )
                await send({"type": "http.response.start", "status": status, "headers": headers})
                await send({"type": "http.response.body", "body": out})
                return
            try:
                message = await asyncio.wait_for(receive(), timeout=remaining)
            except TimeoutError:
                status, headers, out = _json_response(
                    200, _rejection_envelope("inbound message read timed out")
                )
                await send({"type": "http.response.start", "status": status, "headers": headers})
                await send({"type": "http.response.body", "body": out})
                return
            if message.get("type") != "http.request":
                break
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self._transport_max_bytes:
                status, headers, body = _json_response(
                    413, _rejection_envelope("inbound message too large")
                )
                await send({"type": "http.response.start", "status": status, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            if total > self._max_bytes:
                status, headers, out = _json_response(
                    200, _rejection_envelope("inbound message exceeds 65536 bytes")
                )
                await send({"type": "http.response.start", "status": status, "headers": headers})
                await send({"type": "http.response.body", "body": out})
                return
            chunks.append(chunk)
            self.max_buffered_bytes = max(self.max_buffered_bytes, total)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        replayed = False

        async def replay_receive() -> dict:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self._app(scope, replay_receive, send)
