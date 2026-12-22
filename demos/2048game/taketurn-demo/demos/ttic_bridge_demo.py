"""Headless TTIC bridge demo carrier (Phase 3 Sprint 2 Task 4).

Builds a headless seeded App, starts an in-process loopback
websockets listener on 127.0.0.1:0, runs the real TticBridge against it,
prints the registration-to-detach transcript and exits 0.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

DEMO_SEED = 7
DEMO_APP_SEED = 12345
DEMO_SESSION = "favur2048-ttic-demo-session"
DEMO_TOKEN = "favur2048-ttic-demo-token-4c1f9a"
LISTENER_HOST = "127.0.0.1"
LISTENER_READY_TIMEOUT_S = 10.0
SESSION_TIMEOUT_S = 30.0
RESPONSE_TIMEOUT_S = 10.0
REGISTER_TIMEOUT_S = 5.0
NORMAL_CLOSE_CODE = 1000


def _bootstrap_sys_path() -> None:
    """Insert the game root so ``src.*`` imports resolve from any cwd."""
    game_root = Path(__file__).resolve().parents[2]
    if str(game_root) not in sys.path:
        sys.path.insert(0, str(game_root))


def _build_headless_app(high_score_path: Path) -> object:
    """Build a headless seeded App (mirrors the test conftest construction)."""
    from src.game.achievements import Achievements
    from src.game.app import App
    from src.game.board import Board
    from src.game.history import History
    from src.game.score import Score
    from src.game.twist import Twist

    rng = random.Random(DEMO_APP_SEED)
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=rng)
    twist = Twist(rng=rng)
    achievements = Achievements()
    score = Score(0)
    history = History()
    app = App(board, achievements, twist, high_score_path, score=score, history=history)
    board.spawn_tile()
    board.spawn_tile()
    twist.apply(board)
    return app


def _format_board(board: object) -> list:
    """Format a 4x4 board as one ``BOARD`` line per row."""
    return ["BOARD " + " ".join(str(value) for value in row) for row in board]


async def _send_request(ws: object, request_id: int, method: str, params: object) -> dict:
    """Send one JSON-RPC request on the listener socket and return the response."""
    request: dict = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        request["params"] = params
    await ws.send(json.dumps(request))  # type: ignore[union-attr]
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=RESPONSE_TIMEOUT_S)  # type: ignore[union-attr]
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("id") == request_id:
            return parsed


async def _handle_connection(ws: object, transcript_box: dict) -> None:
    """Validate the register frame, drive the five requests, close with 1000."""
    raw = await asyncio.wait_for(ws.recv(), timeout=REGISTER_TIMEOUT_S)  # type: ignore[union-attr]
    frame = json.loads(raw)
    params = frame.get("params") if isinstance(frame, dict) else None
    if (
        not isinstance(frame, dict)
        or frame.get("method") != "taketurn/register"
        or not isinstance(params, dict)
        or params.get("sessionId") != DEMO_SESSION
        or params.get("token") != DEMO_TOKEN
        or params.get("protocolVersion") != 1
        or isinstance(params.get("protocolVersion"), bool)
    ):
        await ws.close(code=1008)  # type: ignore[union-attr]
        raise ValueError("register frame rejected")
    reply = {
        "jsonrpc": "2.0",
        "id": frame.get("id", 1),
        "result": {
            "status": "registered",
            "protocolVersion": 1,
            "capabilities": {"tools": True, "resources": True},
        },
    }
    await ws.send(json.dumps(reply))  # type: ignore[union-attr]
    tools_response = await _send_request(ws, 10, "tools/list", None)
    resources_response = await _send_request(ws, 11, "resources/list", None)
    reset_response = await _send_request(
        ws, 12, "tools/call", {"name": "reset", "arguments": {"seed": DEMO_SEED}}
    )
    state_response = await _send_request(
        ws, 13, "tools/call", {"name": "get_state", "arguments": {}}
    )
    read_response = await _send_request(ws, 14, "resources/read", {"uri": "game://state"})
    if "error" in tools_response:
        raise ValueError("tools/list failed")
    tool_names = [d["name"] for d in tools_response["result"]["tools"]]
    if "error" in resources_response:
        raise ValueError("resources/list failed")
    resource_uris = [d["uri"] for d in resources_response["result"]["resources"]]
    if "error" in reset_response or reset_response["result"].get("isError") is not False:
        raise ValueError("reset failed")
    if "error" in state_response:
        raise ValueError("get_state failed")
    state = state_response["result"]["structuredContent"]
    board = state["board"]
    if (
        not isinstance(board, list)
        or len(board) != 4
        or any(not isinstance(row, list) or len(row) != 4 for row in board)
    ):
        raise ValueError("get_state board is not 4x4")
    if "error" in read_response:
        raise ValueError("resources/read failed")
    resource_text = read_response["result"]["contents"][0]["text"]
    transcript_box["session_id"] = params["sessionId"]
    transcript_box["protocol_version"] = reply["result"]["protocolVersion"]
    transcript_box["tool_names"] = tool_names
    transcript_box["resource_uris"] = resource_uris
    transcript_box["reset_seed"] = DEMO_SEED
    transcript_box["board"] = board
    transcript_box["resource_uri"] = "game://state"
    transcript_box["resource_text"] = resource_text
    await ws.close(code=NORMAL_CLOSE_CODE)  # type: ignore[union-attr]


def _listener_main(
    ready_event: threading.Event,
    finished_event: threading.Event,
    port_box: dict,
    transcript_box: dict,
) -> None:
    """Own the listener thread's asyncio loop."""
    asyncio.run(_listener_coro(ready_event, finished_event, port_box, transcript_box))


async def _listener_coro(
    ready_event: threading.Event,
    finished_event: threading.Event,
    port_box: dict,
    transcript_box: dict,
) -> None:
    """Bind the loopback server on port 0, run one connection, shut down."""
    from websockets.asyncio.server import serve

    async def _wrapper(ws: object) -> None:
        try:
            await _handle_connection(ws, transcript_box)
        except BaseException as exc:  # noqa: BLE001 -- reported via transcript_box
            if transcript_box.get("error") is None:
                transcript_box["error"] = exc
        finally:
            finished_event.set()

    try:
        async with serve(_wrapper, LISTENER_HOST, 0) as server:
            port_box["port"] = server.sockets[0].getsockname()[1]
            ready_event.set()
            await asyncio.to_thread(finished_event.wait, SESSION_TIMEOUT_S)
    except BaseException as exc:  # noqa: BLE001 -- reported via port_box
        port_box["error"] = exc
        ready_event.set()
    finally:
        if transcript_box.get("error") is None and port_box.get("error") is not None:
            transcript_box["error"] = port_box["error"]
        finished_event.set()


def main() -> int:
    """Run the demo and print the transcript. Returns the exit code."""
    _bootstrap_sys_path()
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

    from src.instrumentation.adapters.ttic_bridge import BridgeState, TticBridge
    from src.instrumentation.core.model_port import ModelPort
    from src.instrumentation.core.tools import CoreTools
    from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher

    temp_dir = Path(tempfile.mkdtemp(prefix="favur2048-ttic-demo-"))
    app = _build_headless_app(temp_dir / "high_score.json")
    port = ModelPort(app)
    core = CoreTools(port, frame_source=lambda: 0)
    dispatcher = MainThreadDispatcher(core, default_timeout_s=5.0, max_items_per_frame=32)
    ready_event = threading.Event()
    finished_event = threading.Event()
    port_box: dict = {"port": None, "error": None}
    transcript_box: dict = {"error": None}
    listener_thread = threading.Thread(
        target=_listener_main,
        args=(ready_event, finished_event, port_box, transcript_box),
        name="favur2048-ttic-demo-listener",
        daemon=True,
    )
    bridge: object = None
    try:
        listener_thread.start()
        if not ready_event.wait(LISTENER_READY_TIMEOUT_S):
            raise TimeoutError("listener did not start within bound")
        if port_box["error"] is not None:
            raise port_box["error"]
        if port_box["port"] is None:
            raise RuntimeError("listener reported no port")
        url = "ws://" + LISTENER_HOST + ":" + str(port_box["port"]) + "/ttic"
        bridge = TticBridge(
            dispatcher, url=url, token=DEMO_TOKEN, session_id=DEMO_SESSION, stderr=sys.stderr
        )
        bridge.start()
        deadline = time.monotonic() + SESSION_TIMEOUT_S
        while time.monotonic() < deadline:
            dispatcher.service_frame()
            state = bridge.state
            if state is BridgeState.GAVE_UP or state is BridgeState.STOPPED:
                break
            if state is BridgeState.DETACHED and finished_event.is_set():
                break
            finished_event.wait(0.002)
        if not finished_event.is_set():
            raise TimeoutError("demo session did not finish within bound")
        if transcript_box["error"] is not None:
            raise transcript_box["error"]
        final_state = bridge.state
        if final_state is not BridgeState.DETACHED:
            raise ValueError("unexpected bridge state: " + final_state.name)
        print("TTIC_SESSION=" + transcript_box["session_id"])
        print("TTIC_REGISTERED protocolVersion=" + str(transcript_box["protocol_version"]))
        print(
            "TOOLS ("
            + str(len(transcript_box["tool_names"]))
            + "): "
            + ", ".join(transcript_box["tool_names"])
        )
        print(
            "RESOURCES ("
            + str(len(transcript_box["resource_uris"]))
            + "): "
            + ", ".join(str(uri) for uri in transcript_box["resource_uris"])
        )
        print("RESET seed=" + str(transcript_box["reset_seed"]))
        for line in _format_board(transcript_box["board"]):
            print(line)
        print("RESOURCE " + transcript_box["resource_uri"] + " " + transcript_box["resource_text"])
        print("BRIDGE_STATE=" + final_state.name)
        return 0
    except BaseException as exc:  # noqa: BLE001 -- demo reports and exits 1
        print("DEMO_ERROR: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        return 1
    finally:
        if bridge is not None:
            bridge.stop()
        dispatcher.shutdown()
        if listener_thread.is_alive():
            listener_thread.join(2.0)
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
