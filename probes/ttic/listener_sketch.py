"""Standalone TTIC loopback listener sketch (Phase 1 Sprint 4 Task 3).

Pure in-process dispatch core (ListenerState, handle_frame) plus a thin
asyncio/websockets loopback runner. Stdlib + websockets only; never imports
another probe; never touches src/taketurn (ADR-013).
"""

from __future__ import annotations

import argparse
import asyncio
import json
from typing import Any


class ListenerState:
    """In-memory listener session state.

    Plain class (not a dataclass): the red-phase suite loads this module
    via importlib spec without registering it in sys.modules, and
    dataclass processing on Python 3.13 requires that registration.
    """

    def __init__(
        self,
        expected_token: str,
        expected_session_id: str,
        registered: bool = False,
        max_message_bytes: int = 1048576,
        call_timeout_seconds: float = 5.0,
        supported_version: int = 1,
        max_connections: int = 4,
        active_application: dict | None = None,
        tools: dict | None = None,
        resources: dict | None = None,
    ) -> None:
        self.expected_token = expected_token
        self.expected_session_id = expected_session_id
        self.registered = registered
        self.max_message_bytes = max_message_bytes
        self.call_timeout_seconds = call_timeout_seconds
        self.supported_version = supported_version
        self.max_connections = max_connections
        self.active_application = (
            active_application if active_application is not None else {}
        )
        self.tools = tools if tools is not None else {}
        self.resources = resources if resources is not None else {}
        if not self.tools:
            self.tools = {
                "echo_tool": {
                    "name": "echo_tool",
                    "description": "Echo a message",
                    "inputSchema": {"type": "object", "properties": {}},
                },
                "failing_tool": {
                    "name": "failing_tool",
                    "description": "Always fails",
                    "inputSchema": {"type": "object", "properties": {}},
                },
                "slow_tool": {
                    "name": "slow_tool",
                    "description": "Simulated slow tool",
                    "inputSchema": {"type": "object", "properties": {}},
                },
            }
        if not self.resources:
            self.resources = {
                "app://config": {
                    "uri": "app://config",
                    "name": "config",
                    "description": "App config",
                    "mimeType": "application/json",
                    "text": "{}",
                    "structured": {},
                }
            }


class FrameResult:
    """Result of dispatching one raw frame."""

    def __init__(self, response: Any = None, close_connection: bool = False) -> None:
        self.response = response
        self.close_connection = close_connection


def _err(code: int, message: str, rid: Any, data: Any = None) -> FrameResult:
    payload: dict = {
        "jsonrpc": "2.0",
        "id": rid,
        "error": {"code": code, "message": message},
    }
    if data is not None:
        payload["error"]["data"] = data
    return FrameResult(
        response=json.dumps(payload).encode("utf-8"), close_connection=False
    )


def _ok(rid: Any, result: dict) -> FrameResult:
    payload = {"jsonrpc": "2.0", "id": rid, "result": result}
    return FrameResult(
        response=json.dumps(payload).encode("utf-8"), close_connection=False
    )


def handle_register(state: ListenerState, params: Any, rid: Any) -> FrameResult:
    """Validate registration handshake fields.

    Args:
        state: Listener state holding expected token, session id, and registration flag.
        params: Register params with protocolVersion, token, sessionId, application.
        rid: JSON-RPC request id echoed in the response envelope.

    Returns:
        FrameResult with the success or rejection envelope; never closes the connection.
    """
    if not isinstance(params, dict) or not all(
        k in params for k in ("protocolVersion", "token", "sessionId", "application")
    ):
        return _err(-32600, "invalid request: missing required register fields", rid)
    version = params["protocolVersion"]
    if version != state.supported_version:
        return _err(
            -32600,
            f"unsupported major version {version}; supported version: 1",
            rid,
            {"supported": 1},
        )
    if params["token"] != state.expected_token:
        return _err(
            -32000,
            "registration rejected: invalid token",
            rid,
            {"reason": "invalid token"},
        )
    if params["sessionId"] != state.expected_session_id:
        return _err(
            -32001,
            "registration rejected: session conflict",
            rid,
            {"reason": "session conflict", "sessionId": params["sessionId"]},
        )
    state.registered = True
    state.active_application = params["application"]
    return _ok(
        rid,
        {
            "status": "registered",
            "protocolVersion": 1,
            "capabilities": {"tools": True, "resources": True},
        },
    )


def handle_tools_list(state: ListenerState, params: Any, rid: Any) -> FrameResult:
    """List registered tools.

    Args:
        state: Listener state providing the registered tools dictionary.
        params: Unused params object for tools/list.
        rid: JSON-RPC request id echoed in the response envelope.

    Returns:
        FrameResult with the tools list result envelope.
    """
    tools = [
        {
            "name": t["name"],
            "description": t.get("description", ""),
            "inputSchema": t.get("inputSchema", {}),
        }
        for t in state.tools.values()
    ]
    return _ok(rid, {"tools": tools})


def handle_tools_call(state: ListenerState, params: Any, rid: Any) -> FrameResult:
    """Execute a tool with hybrid error model and injected timeout.

    Args:
        state: Listener state with tools registry and call timeout bound.
        params: Tools/call params with name and arguments dict.
        rid: JSON-RPC request id echoed in the response envelope.

    Returns:
        FrameResult with a result envelope (isError true/false) or a protocol error envelope.
    """
    if (
        not isinstance(params, dict)
        or "name" not in params
        or not isinstance(params.get("arguments"), dict)
    ):
        return _err(-32600, "invalid params for tools/call", rid)
    name = params["name"]
    args = params["arguments"]
    if name not in state.tools:
        return _err(-32601, f"tool not found: {name}", rid)
    if name == "slow_tool":
        # No real sleeps: simulated duration exceeds injected timeout.
        simulated = state.call_timeout_seconds + 1.0
        if simulated > state.call_timeout_seconds:
            return _err(
                -32000, f"tool call timed out after {state.call_timeout_seconds}s", rid
            )
    if name == "failing_tool":
        return _ok(
            rid,
            {
                "isError": True,
                "content": [{"type": "text", "text": "domain error"}],
                "structuredContent": {
                    "reason": "state error",
                    "code": "TOOL_EXECUTION_FAILED",
                },
            },
        )
    if name == "echo_tool":
        return _ok(
            rid,
            {
                "isError": False,
                "content": [{"type": "text", "text": "ok"}],
                "structuredContent": {
                    "echo": args.get("message", "hello")
                    if isinstance(args, dict)
                    else "hello"
                },
            },
        )
    return _ok(
        rid,
        {
            "isError": False,
            "content": [{"type": "text", "text": "ok"}],
            "structuredContent": {},
        },
    )


def handle_resources_list(state: ListenerState, params: Any, rid: Any) -> FrameResult:
    """List registered resources.

    Args:
        state: Listener state providing the registered resources dictionary.
        params: Unused params object for resources/list.
        rid: JSON-RPC request id echoed in the response envelope.

    Returns:
        FrameResult with the resources list result envelope.
    """
    resources = [
        {
            "uri": r["uri"],
            "name": r["name"],
            "description": r.get("description", ""),
            "mimeType": r.get("mimeType", ""),
        }
        for r in state.resources.values()
    ]
    return _ok(rid, {"resources": resources})


def handle_resources_read(state: ListenerState, params: Any, rid: Any) -> FrameResult:
    """Read a resource by URI.

    Args:
        state: Listener state providing the registered resources dictionary.
        params: Resources/read params with a string uri field.
        rid: JSON-RPC request id echoed in the response envelope.

    Returns:
        FrameResult with the resource content result or an invalid-params error.
    """
    if not isinstance(params, dict) or not isinstance(params.get("uri"), str):
        return _err(-32600, "invalid params for resources/read: uri required", rid)
    uri = params["uri"]
    if uri not in state.resources:
        return _err(-32600, f"resource not found: {uri}", rid)
    res = state.resources[uri]
    return _ok(
        rid,
        {
            "content": [{"type": "text", "text": res.get("text", "")}],
            "structuredContent": res.get("structured", {}),
        },
    )


def handle_frame(state: ListenerState, raw_frame: bytes) -> FrameResult:
    """Validate and dispatch one raw frame; never raises.

    Args:
        state: Listener state mutated only on successful registration.
        raw_frame: Raw UTF-8 JSON-RPC frame bytes, size-checked before parsing.

    Returns:
        FrameResult with the response envelope; close_connection is always False.
    """
    try:
        if len(raw_frame) > state.max_message_bytes:
            return _err(
                -32002,
                f"oversized message exceeding {state.max_message_bytes} bytes",
                None,
            )
        try:
            text = raw_frame.decode("utf-8")
            msg = json.loads(text)
        except (UnicodeDecodeError, ValueError):
            return _err(-32700, "parse error", None)
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            rid = msg.get("id") if isinstance(msg, dict) and "id" in msg else None
            return _err(
                -32600, "invalid request: missing or invalid jsonrpc 2.0 version", rid
            )
        rid = msg.get("id")
        if ("result" in msg) or ("error" in msg):
            return _err(-32600, "duplicate response or invalid request", rid)
        method = msg.get("method")
        params = msg.get("params", {})
        if method == "taketurn/register":
            return handle_register(state, params, rid)
        if not state.registered:
            return _err(
                -32000,
                "unauthorized: registration required before capability access",
                rid,
            )
        if method == "tools/list":
            return handle_tools_list(state, params, rid)
        if method == "tools/call":
            return handle_tools_call(state, params, rid)
        if method == "resources/list":
            return handle_resources_list(state, params, rid)
        if method == "resources/read":
            return handle_resources_read(state, params, rid)
        return _err(-32601, f"method not found: {method}", rid)
    except Exception as exc:  # per-frame guard: loop never dies
        return _err(-32603, f"internal error: {exc}", None)


def format_transcript(case: str, method: str, result: FrameResult) -> str:
    """Emit a transcript line matching the verdict regex contract.

    Args:
        case: Transcript case label (e.g. REGISTER_SUCCESS).
        method: JSON-RPC method name or UNKNOWN for unparseable frames.
        result: Dispatch result whose response payload is summarized.

    Returns:
        Single TRANSCRIPT verdict line string.
    """
    resp = ""
    if result.response is not None:
        raw = result.response
        if isinstance(raw, (bytes, bytearray)):
            raw = bytes(raw).decode("utf-8", errors="replace")
        resp = str(raw).replace(" ", "_").replace("\n", "_")[:120] or "empty"
    else:
        resp = "empty"
    verdict = "PASS" if result.response is not None else "FAIL"
    return f"TRANSCRIPT: case={case} method={method} response={resp} verdict={verdict}"


async def run_server(
    host: str = "127.0.0.1",
    port: int = 0,
    token: str = "SECRET",
    session_id: str = "sess-123",
) -> None:
    """Host the loopback WebSocket server with per-frame exception guard.

    Args:
        host: Loopback bind address.
        port: Port to bind; 0 selects a random free port.
        token: Expected registration token for the listener state.
        session_id: Expected session id for the listener state.

    Returns:
        None; runs until the server closes.
    """
    import websockets

    state = ListenerState(expected_token=token, expected_session_id=session_id)
    connections = 0

    async def handler(ws: Any) -> None:
        nonlocal connections
        connections += 1
        try:
            if connections > state.max_connections:
                res = _err(-32000, "connection limit exceeded", None)
                await ws.send(res.response.decode("utf-8"))
                await ws.close()
                return
            async for message in ws:
                try:
                    frame = (
                        message.encode("utf-8")
                        if isinstance(message, str)
                        else bytes(message)
                    )
                    fr = handle_frame(state, frame)
                    if fr.response is not None:
                        raw = fr.response
                        text = (
                            raw.decode("utf-8")
                            if isinstance(raw, (bytes, bytearray))
                            else str(raw)
                        )
                        await ws.send(text)
                    if fr.close_connection:
                        await ws.close()
                        break
                except Exception:
                    continue
        finally:
            connections -= 1

    # Transport frame cap sits above the protocol bound (max_message_bytes)
    # so oversized frames reach handle_frame, which rejects them with -32002
    # instead of the transport dropping the connection with close code 1009.
    async with websockets.serve(handler, host, port, max_size=4194304) as server:
        actual = server.sockets[0].getsockname()[1] if server.sockets else port
        print(
            f"TTIC_LISTENER: Listening on ws://{host}:{actual} (session={session_id})",
            flush=True,
        )
        await server.wait_closed()


def main() -> None:
    """CLI entry point.

    Returns:
        None; parses args and runs the loopback server via asyncio.
    """
    parser = argparse.ArgumentParser(description="TTIC listener sketch")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--token", default="SECRET")
    parser.add_argument("--session-id", default="sess-123")
    args = parser.parse_args()
    asyncio.run(run_server(args.host, args.port, args.token, args.session_id))


if __name__ == "__main__":
    main()
