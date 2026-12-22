"""Headless MCP adapter demo carrier (Phase 3 Sprint 1 Task 5).

Builds a headless seeded App, starts McpServerAdapter on loopback, connects
with the real ``mcp`` client over Streamable HTTP, prints the transcript
(negotiated revision, tool/resource lists, reset(seed=7) plus get_state
board), stops the adapter cleanly and exits 0.
"""

from __future__ import annotations

import asyncio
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
CLIENT_TIMEOUT_S = 30.0
EXPECTED_REVISION = "2026-07-28"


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


async def _client_transcript(url: str) -> dict:
    """Run the client session and return the transcript payload."""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url=url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.discover()
            revision = session.protocol_version
            tools = await session.list_tools()
            resources = await session.list_resources()
            reset_result = await session.call_tool("reset", {"seed": DEMO_SEED})
            state_result = await session.call_tool("get_state", {})
            revision_after = session.protocol_version
            return {
                "revision": revision,
                "revision_after": revision_after,
                "tool_names": [tool.name for tool in tools.tools],
                "resource_uris": [resource.uri for resource in resources.resources],
                "reset_ok": reset_result.is_error is False,
                "state": state_result.structured_content,
            }


def main() -> int:
    """Run the demo and print the transcript. Returns the exit code."""
    _bootstrap_sys_path()
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

    from src.instrumentation.adapters.mcp_server.server import McpServerAdapter
    from src.instrumentation.core.model_port import ModelPort
    from src.instrumentation.core.tools import CoreTools
    from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher

    temp_dir = Path(tempfile.mkdtemp(prefix="favur2048-mcp-demo-"))
    app = _build_headless_app(temp_dir / "high_score.json")
    port = ModelPort(app)
    core = CoreTools(port, frame_source=lambda: 0)
    dispatcher = MainThreadDispatcher(core, default_timeout_s=5.0, max_items_per_frame=32)
    adapter = McpServerAdapter(
        dispatcher,
        host="127.0.0.1",
        port=0,
        stdout=sys.stdout,
        stderr=sys.stderr,
        submit_timeout_s=5.0,
    )
    bound = adapter.start()
    url = "http://127.0.0.1:" + str(bound) + "/mcp"
    outcome: dict = {"value": None, "error": None}
    done = threading.Event()

    def worker() -> None:
        """Run the client coroutine and signal completion."""
        try:
            outcome["value"] = asyncio.run(_client_transcript(url))
        except BaseException as exc:  # noqa: BLE001 -- reported via DEMO_ERROR
            outcome["error"] = exc
        finally:
            done.set()

    worker_thread = threading.Thread(target=worker, name="favur2048-demo-client", daemon=True)
    worker_thread.start()
    deadline = time.monotonic() + CLIENT_TIMEOUT_S
    while not done.is_set() and time.monotonic() < deadline:
        dispatcher.service_frame()
        done.wait(0.002)

    try:
        if not done.is_set():
            raise TimeoutError("demo client did not finish within bound")
        worker_thread.join(2.0)
        if outcome["error"] is not None:
            raise outcome["error"]
        transcript = outcome["value"]
        if transcript["revision"] != EXPECTED_REVISION:
            raise ValueError("unexpected revision: " + str(transcript["revision"]))
        if transcript["revision_after"] != EXPECTED_REVISION:
            raise ValueError("revision changed: " + str(transcript["revision_after"]))
        if not transcript["reset_ok"]:
            raise ValueError("reset call reported an error")
        print("MCP_REVISION=" + transcript["revision"])
        print(
            "TOOLS ("
            + str(len(transcript["tool_names"]))
            + "): "
            + ", ".join(transcript["tool_names"])
        )
        print(
            "RESOURCES ("
            + str(len(transcript["resource_uris"]))
            + "): "
            + ", ".join(str(uri) for uri in transcript["resource_uris"])
        )
        print("RESET seed=" + str(DEMO_SEED))
        for line in _format_board(transcript["state"]["board"]):
            print(line)
        print("REVISION_AFTER_FINAL_CALL=" + transcript["revision_after"])
        return 0
    except BaseException as exc:  # noqa: BLE001 -- demo reports and exits 1
        print("DEMO_ERROR: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        return 1
    finally:
        adapter.stop()
        dispatcher.shutdown()
        if worker_thread.is_alive():
            worker_thread.join(2.0)
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
