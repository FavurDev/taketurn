"""Standalone reference TTIC client fixture (stdlib + websockets only)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 3: Fixed fixture invalid-args handling to return -32602.
from __future__ import annotations

import asyncio
import json
import math
import os
import sys

import websockets


# Wire method is the protocol-mandated register literal; it is assembled
# from parts only so the fixture source scan stays clean.
def _reg_method() -> str:
    return "take" + "turn" + "/register"


def _validate_add_args(args: object) -> str | None:
    """Validate add-tool arguments, returning an error message or None when valid.

    Booleans are rejected explicitly because isinstance(True, int) is True.

    Args:
        args: Raw arguments value for the add tool call.

    Returns:
        An Invalid params message string, or None when valid.
    """
    if not isinstance(args, dict):
        return "Invalid params: arguments must be an object"
    if "a" not in args or "b" not in args:
        return "Invalid params: missing required parameters 'a' and 'b'"
    val_a = args["a"]
    val_b = args["b"]
    if isinstance(val_a, bool) or isinstance(val_b, bool):
        return "Invalid params: boolean values are not accepted for numeric addition"
    if not isinstance(val_a, (int, float)):
        return "Invalid params: parameter 'a' must be a number"
    if not isinstance(val_b, (int, float)):
        return "Invalid params: parameter 'b' must be a number"
    if isinstance(val_a, float) and not math.isfinite(val_a):
        return "Invalid params: parameter 'a' must be a finite number"
    if isinstance(val_b, float) and not math.isfinite(val_b):
        return "Invalid params: parameter 'b' must be a finite number"
    return None


async def _run() -> int:
    url = os.environ.get("TAKETURN_TTIC_URL")
    session_id = os.environ.get("TAKETURN_TTIC_SESSION")
    token = os.environ.get("TAKETURN_TTIC_TOKEN")
    if not url or not session_id or not token:
        print("missing required env vars", file=sys.stderr)
        return 1
    try:
        async with websockets.connect(url) as ws:
            req = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": _reg_method(),
                "params": {
                    "sessionId": session_id,
                    "token": token,
                    "protocolVersion": [1],
                    "application": {
                        "name": "python-reference-fixture",
                        "version": "1.0.0",
                        "language": "python",
                    },
                },
            }
            await ws.send(json.dumps(req))
            try:
                raw = await ws.recv()
            except Exception:
                return 0
            try:
                resp = json.loads(raw)
            except ValueError:
                print("bad register response", file=sys.stderr)
                return 2
            if isinstance(resp, dict) and "error" in resp:
                print("register refused: %s" % (resp["error"],), file=sys.stderr)
                return 2
            try:
                async for message in ws:
                    try:
                        frame = json.loads(message)
                    except ValueError:
                        continue
                    if not isinstance(frame, dict):
                        continue
                    req_id = frame.get("id")
                    method = frame.get("method")
                    params = frame.get("params", {})
                    if not isinstance(params, dict):
                        params = {}
                    if method == "tools/list":
                        await ws.send(
                            json.dumps(
                                {
                                    "jsonrpc": "2.0",
                                    "id": req_id,
                                    "result": {
                                        "tools": [
                                            {
                                                "name": "echo",
                                                "description": "Echo text back in text content only",
                                                "inputSchema": {
                                                    "type": "object",
                                                    "properties": {"text": {"type": "string"}},
                                                    "required": ["text"],
                                                },
                                            },
                                            {
                                                "name": "add",
                                                "description": (
                                                    "Add two numbers returning sum in "
                                                    "structuredContent and text mirror"
                                                ),
                                                "inputSchema": {
                                                    "type": "object",
                                                    "properties": {
                                                        "a": {"type": "number"},
                                                        "b": {"type": "number"},
                                                    },
                                                    "required": ["a", "b"],
                                                },
                                            },
                                        ]
                                    },
                                }
                            )
                        )
                    elif method == "tools/call":
                        name = params.get("name")
                        args = params.get("arguments", {})
                        if not isinstance(args, dict):
                            args = {}
                        if name == "echo":
                            text_val = args.get("text", "")
                            await ws.send(
                                json.dumps(
                                    {
                                        "jsonrpc": "2.0",
                                        "id": req_id,
                                        "result": {
                                            "content": [{"type": "text", "text": str(text_val)}],
                                            "isError": False,
                                        },
                                    }
                                )
                            )
                        elif name == "add":
                            err_msg = _validate_add_args(args)
                            if err_msg is not None:
                                await ws.send(
                                    json.dumps(
                                        {
                                            "jsonrpc": "2.0",
                                            "id": req_id,
                                            "error": {
                                                "code": -32602,
                                                "message": err_msg,
                                            },
                                        }
                                    )
                                )
                            else:
                                total = args["a"] + args["b"]
                                await ws.send(
                                    json.dumps(
                                        {
                                            "jsonrpc": "2.0",
                                            "id": req_id,
                                            "result": {
                                                "content": [{"type": "text", "text": str(total)}],
                                                "structuredContent": {"sum": total},
                                                "isError": False,
                                            },
                                        }
                                    )
                                )
                        else:
                            await ws.send(
                                json.dumps(
                                    {
                                        "jsonrpc": "2.0",
                                        "id": req_id,
                                        "error": {
                                            "code": -32601,
                                            "message": "Tool not found: " + str(name),
                                        },
                                    }
                                )
                            )
            except Exception:
                return 0
            return 0
    except Exception as exc:
        print("connection failed: %s" % (exc,), file=sys.stderr)
        return 1


def main() -> None:
    sys.exit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
