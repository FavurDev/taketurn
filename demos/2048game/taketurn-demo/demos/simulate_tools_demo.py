"""Headless simulate_move and get_rules demo carrier (Phase 6 Sprint 1 Task 7).

Lists tools over both MCP (in-process ``McpServerAdapter``) and TTIC
(public ``TakeTurn`` facade against a headless game subprocess), resets both
to the same seed, calls ``simulate_move`` and ``get_rules``, verifies
byte-identical ``encode_bounded`` payloads across providers, prints
``TOOLS_MCP=10``, ``TOOLS_TTIC=10``, ``PARITY=identical`` and one
``SIMULATE_MOVE`` summary line, and exits 0.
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
from typing import Any

DEMO_SEED = 7
DEMO_APP_SEED = 12345
CLIENT_TIMEOUT_S = 30.0
REGISTER_TIMEOUT_MS = 15000
EXPECTED_TOOL_COUNT = 10
SIMULATE_DIRECTION = "up"


def _bootstrap_sys_path() -> None:
    """Insert game root and taketurn-demo root so imports resolve from any cwd."""
    game_root = Path(__file__).resolve().parents[2]
    demo_root = Path(__file__).resolve().parents[1]
    for root in (game_root, demo_root):
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))


def _build_headless_app(high_score_path: Path) -> object:
    """Build a headless seeded App (mirrors ``mcp_adapter_demo._build_headless_app``)."""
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


async def _mcp_transcript(url: str, seed: int) -> dict[str, Any]:
    """Run the MCP client session and return tool list and call payloads."""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with (
        streamable_http_client(url=url) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.discover()
        tools = await session.list_tools()
        reset_result = await session.call_tool("reset", {"seed": seed})
        simulate_result = await session.call_tool(
            "simulate_move", {"direction": SIMULATE_DIRECTION}
        )
        rules_result = await session.call_tool("get_rules", {})
        return {
            "tool_names": [tool.name for tool in tools.tools],
            "reset_ok": reset_result.is_error is False,
            "simulate_ok": simulate_result.is_error is False,
            "simulate_structured": simulate_result.structured_content,
            "rules_ok": rules_result.is_error is False,
            "rules_structured": rules_result.structured_content,
        }


class _DemoSessionTarget:
    """Minimal SessionTarget double for ``tt.sessions.create``."""

    def __init__(self, target_key: str = "simulate-tools-demo") -> None:
        self._target_key = target_key

    def target_key(self) -> str:
        """Return the logical target key."""
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        """Return empty capability set for headless instrumentation demo."""
        return frozenset()

    async def execute(self, op: str, payload: Any = None) -> dict[str, Any]:
        """No-op target execute hook."""
        return {}

    async def release(self) -> None:
        """No-op target release hook."""


def _ttic_transcript(seed: int) -> dict[str, Any]:
    """Run the TTIC session via TakeTurn public facade against a headless game subprocess."""
    from taketurn import TakeTurn

    from tests.conformance._launch import EVIDENCE_ROOT, GAME_ROOT, launch_game

    storage = Path(tempfile.mkdtemp(prefix="favur2048-simulate-ttic-"))
    tt = TakeTurn(storage_root=storage / "tt")
    listener = tt.instrument.start_ttic_listener(host="127.0.0.1", port=0)
    try:
        session_id = str(tt.sessions.create(_DemoSessionTarget()))
        endpoint = tt.instrument.ttic_endpoint(session_id)
        token = endpoint.reveal_token()
        env = {
            "TAKETURN_ENABLED": "1",
            "TAKETURN_TTIC_URL": endpoint.url,
            "TAKETURN_TTIC_TOKEN": token,
            "TAKETURN_TTIC_SESSION": session_id,
            "FAVUR2048_MCP": "1",
            "FAVUR2048_MCP_HOST": "127.0.0.1",
            "FAVUR2048_MCP_PORT": "0",
            "SDL_VIDEODRIVER": "dummy",
            "SDL_AUDIODRIVER": "dummy",
        }
        with launch_game(
            env,
            interpreter=sys.executable,
            timeout_s=60.0,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ):
            tt.instrument.await_ttic(session_id, timeout_ms=REGISTER_TIMEOUT_MS)
            tools = tt.instrument.list_tools(session_id, instrument="ttic")
            reset_result = tt.instrument.call(
                session_id, "reset", arguments={"seed": seed}, instrument="ttic"
            )
            simulate_result = tt.instrument.call(
                session_id,
                "simulate_move",
                arguments={"direction": SIMULATE_DIRECTION},
                instrument="ttic",
            )
            rules_result = tt.instrument.call(
                session_id, "get_rules", arguments={}, instrument="ttic"
            )
            tt.instrument.detach(session_id, instrument="ttic")
        return {
            "tool_names": [tool.name for tool in tools],
            "reset_ok": reset_result.is_error is False,
            "simulate_ok": simulate_result.is_error is False,
            "simulate_structured": simulate_result.structured,
            "rules_ok": rules_result.is_error is False,
            "rules_structured": rules_result.structured,
        }
    finally:
        try:
            listener.stop()
        except Exception:  # noqa: BLE001, S110 -- best-effort teardown
            pass
        try:
            tt.shutdown()
        except Exception:  # noqa: BLE001, S110 -- best-effort teardown
            pass
        shutil.rmtree(storage, ignore_errors=True)


def main() -> int:
    """Run the dual-provider demo and print the parity summary.

    Returns:
        Process exit code (0 on success, 1 on any error or parity mismatch).
    """
    _bootstrap_sys_path()
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

    from src.instrumentation.adapters.mcp_server.server import McpServerAdapter
    from src.instrumentation.core.bound import encode_bounded
    from src.instrumentation.core.model_port import ModelPort
    from src.instrumentation.core.tools import CoreTools
    from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher

    temp_dir = Path(tempfile.mkdtemp(prefix="favur2048-simulate-demo-"))
    app = _build_headless_app(temp_dir / "high_score.json")
    core = CoreTools(ModelPort(app), frame_source=lambda: 0)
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
    outcome: dict[str, Any] = {"value": None, "error": None}
    done = threading.Event()

    def worker() -> None:
        """Run the MCP client coroutine and signal completion."""
        try:
            outcome["value"] = asyncio.run(_mcp_transcript(url, DEMO_SEED))
        except BaseException as exc:  # noqa: BLE001 -- reported via DEMO_ERROR
            outcome["error"] = exc
        finally:
            done.set()

    worker_thread = threading.Thread(target=worker, name="favur2048-simulate-demo-mcp", daemon=True)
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
        mcp = outcome["value"]
        ttic = _ttic_transcript(DEMO_SEED)

        if not (mcp["reset_ok"] and ttic["reset_ok"]):
            raise ValueError("reset reported an error")
        if not (mcp["simulate_ok"] and ttic["simulate_ok"]):
            raise ValueError("simulate_move reported an error")
        if not (mcp["rules_ok"] and ttic["rules_ok"]):
            raise ValueError("get_rules reported an error")
        if len(mcp["tool_names"]) != EXPECTED_TOOL_COUNT:
            raise ValueError("MCP tool count != 10: " + str(len(mcp["tool_names"])))
        if len(ttic["tool_names"]) != EXPECTED_TOOL_COUNT:
            raise ValueError("TTIC tool count != 10: " + str(len(ttic["tool_names"])))
        for required_tool in ("simulate_move", "get_rules"):
            if required_tool not in mcp["tool_names"]:
                raise ValueError("MCP missing tool: " + required_tool)
            if required_tool not in ttic["tool_names"]:
                raise ValueError("TTIC missing tool: " + required_tool)

        if encode_bounded(mcp["simulate_structured"]) != encode_bounded(
            ttic["simulate_structured"]
        ):
            raise ValueError("simulate_move bytes differ across providers")
        if encode_bounded(mcp["rules_structured"]) != encode_bounded(ttic["rules_structured"]):
            raise ValueError("get_rules bytes differ across providers")

        sim = mcp["simulate_structured"]
        print("TOOLS_MCP=" + str(len(mcp["tool_names"])))
        print("TOOLS_TTIC=" + str(len(ttic["tool_names"])))
        print("PARITY=identical")
        print(
            "SIMULATE_MOVE direction="
            + SIMULATE_DIRECTION
            + " legal="
            + str(sim["legal"])
            + " score_delta="
            + str(sim["score_delta"])
        )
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
