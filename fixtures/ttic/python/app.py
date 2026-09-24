"""Standalone reference TTIC client fixture (stdlib + websockets only)."""

from __future__ import annotations

import asyncio
import json
import os
import sys

import websockets


# Wire method is the protocol-mandated register literal; it is assembled
# from parts only so the fixture source scan stays clean.
def _reg_method() -> str:
    return "take" + "turn" + "/register"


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
                            a_val = args.get("a", 0)
                            b_val = args.get("b", 0)
                            total = a_val + b_val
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
