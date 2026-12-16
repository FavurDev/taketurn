"""Two-tier inbound size guard as a pure ASGI middleware (ADR-308). Stdlib only."""

from __future__ import annotations

import json
from typing import Any

from src.instrumentation.protocol import INBOUND_MAX_BYTES, adapter_error

TRANSPORT_MAX_BYTES = 1048576
MCP_PATH = "/mcp"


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
    """ASGI middleware enforcing the inbound size bound."""

    def __init__(self, app: Any, *, max_bytes: int = INBOUND_MAX_BYTES,
                 transport_max_bytes: int = TRANSPORT_MAX_BYTES) -> None:
        """Store the downstream app and the size bounds."""
        self._app = app
        self._max_bytes = max_bytes
        self._transport_max_bytes = transport_max_bytes

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        """Enforce the two-tier bound on POST /mcp bodies."""
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        if scope.get("method") != "POST" or scope.get("path") != MCP_PATH:
            await self._app(scope, receive, send)
            return
        chunks: list = []
        total = 0
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                break
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self._transport_max_bytes:
                status, headers, body = _json_response(
                    413, adapter_error("invalid_request", "inbound message too large"))
                await send({"type": "http.response.start", "status": status, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        if len(body) > self._max_bytes:
            status, headers, out = _json_response(
                200, adapter_error("invalid_request", "inbound message exceeds 65536 bytes"))
            await send({"type": "http.response.start", "status": status, "headers": headers})
            await send({"type": "http.response.body", "body": out})
            return
        replayed = False

        async def replay_receive() -> dict:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self._app(scope, replay_receive, send)
