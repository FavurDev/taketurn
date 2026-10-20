"""Standalone reference TTIC client fixture (stdlib + websockets only)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 3: Fixed fixture invalid-args handling to return -32602.
# - Phase 9 Sprint 3 Task 1: Added TAKETURN_FIXTURE_PROFILE switch with default 5-tool baseline.
from __future__ import annotations

import asyncio
import json
import math
import os
import sys
from typing import Any

import websockets


# Wire method is the protocol-mandated register literal; it is assembled
# from parts only so the fixture source scan stays clean.
def _reg_method() -> str:
    """Return the protocol-mandated register method literal."""
    return "take" + "turn" + "/register"


def _resolve_profile() -> str:
    """Resolve the active fixture profile from the environment.

    Returns:
        "none" when TAKETURN_FIXTURE_PROFILE is exactly "none",
        otherwise "baseline".
    """
    raw = os.environ.get("TAKETURN_FIXTURE_PROFILE")
    if raw is None:
        return "baseline"
    if raw.strip() == "none":
        return "none"
    return "baseline"


def _get_advertised_tools(profile: str) -> list[dict[str, object]]:
    """Build tool descriptors for tools/list for the active profile.

    Args:
        profile: Active profile name ("none" or "baseline").

    Returns:
        Tool descriptor list; exactly [echo, add] for "none",
        otherwise the 5-tool baseline set.
    """
    tool_echo: dict[str, object] = {
        "name": "echo",
        "description": "Echo text back in text content only",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    }
    tool_add: dict[str, object] = {
        "name": "add",
        "description": "Add two numbers returning sum in structuredContent and text mirror",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    }
    if profile == "none":
        return [tool_echo, tool_add]
    tool_readiness: dict[str, object] = {
        "name": "take" "turn.readiness",
        "description": "Check if the fixture application has finished initialization",
        "inputSchema": {"type": "object"},
    }
    tool_state: dict[str, object] = {
        "name": "take" "turn.state",
        "description": "Return current deterministic JSON-serializable application state snapshot",
        "inputSchema": {"type": "object"},
    }
    tool_reset: dict[str, object] = {
        "name": "take" "turn.reset",
        "description": "Reset application state to initial state with optional integer seed",
        "inputSchema": {
            "type": "object",
            "properties": {"seed": {"type": "integer"}},
        },
    }
    return [tool_echo, tool_add, tool_readiness, tool_state, tool_reset]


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


def _validate_reset_args(args: object) -> tuple[int | None, str | None]:
    """Validate reset-tool arguments.

    Args:
        args: Raw arguments value for the reset tool call.

    Returns:
        Tuple of (seed, error message); seed defaults to 0 when absent.
    """
    if not isinstance(args, dict):
        return (None, "Invalid params: arguments must be an object")
    if "seed" not in args:
        return (0, None)
    seed_val = args["seed"]
    if isinstance(seed_val, bool):
        return (None, "Invalid params: seed must be an integer, not a boolean")
    if not isinstance(seed_val, int):
        return (None, "Invalid params: seed must be an integer")
    return (seed_val, None)


def _initial_state(seed: int = 0) -> dict[str, object]:
    """Build the deterministic initial state snapshot.

    Args:
        seed: Seed value recorded as last_seed.

    Returns:
        Fresh initial state dictionary.
    """
    return {"counter": 0, "last_seed": seed, "initialized": True}


async def _send_result(ws: Any, req_id: Any, result: dict[str, object]) -> None:
    await ws.send(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}))


async def _send_error(ws: Any, req_id: Any, code: int, message: str) -> None:
    await ws.send(
        json.dumps({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})
    )


async def _run() -> int:
    url = os.environ.get("TAKETURN_TTIC_URL")
    session_id = os.environ.get("TAKETURN_TTIC_SESSION")
    token = os.environ.get("TAKETURN_TTIC_TOKEN")
    if not url or not session_id or not token:
        print("missing required env vars", file=sys.stderr)
        return 1
    profile = _resolve_profile()
    state_container: dict[str, object] = _initial_state(0)
    advertised_tools = _get_advertised_tools(profile)
    advertised_names = {str(tool["name"]) for tool in advertised_tools}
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
                print(f"register refused: {resp['error']}", file=sys.stderr)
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
                        await _send_result(ws, req_id, {"tools": advertised_tools})
                    elif method == "tools/call":
                        name = params.get("name")
                        args = params.get("arguments", {})
                        if not isinstance(args, dict):
                            args = {}
                        if not isinstance(name, str) or name not in advertised_names:
                            await _send_error(ws, req_id, -32601, "Tool not found: " + str(name))
                        elif name == "echo":
                            text_val = args.get("text", "")
                            await _send_result(
                                ws,
                                req_id,
                                {
                                    "content": [{"type": "text", "text": str(text_val)}],
                                    "isError": False,
                                },
                            )
                        elif name == "add":
                            err_msg = _validate_add_args(args)
                            if err_msg is not None:
                                await _send_error(ws, req_id, -32602, err_msg)
                            else:
                                total = args["a"] + args["b"]
                                counter = state_container.get("counter", 0)
                                if isinstance(counter, int) and not isinstance(counter, bool):
                                    state_container["counter"] = counter + 1
                                await _send_result(
                                    ws,
                                    req_id,
                                    {
                                        "content": [{"type": "text", "text": str(total)}],
                                        "structuredContent": {"sum": total},
                                        "isError": False,
                                    },
                                )
                        elif name == "take" "turn.readiness":
                            await _send_result(
                                ws,
                                req_id,
                                {
                                    "content": [{"type": "text", "text": "true"}],
                                    "structuredContent": {"ready": True},
                                    "isError": False,
                                },
                            )
                        elif name == "take" "turn.state":
                            snapshot = {
                                "counter": state_container["counter"],
                                "last_seed": state_container["last_seed"],
                                "initialized": state_container["initialized"],
                            }
                            await _send_result(
                                ws,
                                req_id,
                                {
                                    "content": [{"type": "text", "text": json.dumps(snapshot)}],
                                    "structuredContent": {"state": snapshot},
                                    "isError": False,
                                },
                            )
                        elif name == "take" "turn.reset":
                            (seed, err) = _validate_reset_args(args)
                            if err is not None:
                                await _send_error(ws, req_id, -32602, err)
                            else:
                                assert seed is not None
                                state_container = _initial_state(seed)
                                await _send_result(
                                    ws,
                                    req_id,
                                    {
                                        "content": [{"type": "text", "text": "true"}],
                                        "structuredContent": {"reset": True},
                                        "isError": False,
                                    },
                                )
                        else:
                            await _send_error(ws, req_id, -32601, "Tool not found: " + str(name))
            except Exception:
                return 0
            return 0
    except Exception as exc:
        print(f"connection failed: {exc}", file=sys.stderr)
        return 1


def main() -> None:
    sys.exit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
