"""Sub-suite 4 TTIC demo carrier (Phase 3 Sprint 3 Task 5).

Headless TTIC sequence against the real game subprocess: launches the game
via ``tests.conformance._launch.launch_game`` with the frozen I-6 TTIC names,
binds through the public ``taketurn`` facade only (``start_ttic_listener``,
``ttic_endpoint``, ``await_ttic``, ``list_tools``, ``call``,
``list_resources``, ``read``, ``detach``), prints a token-free transcript
and exits 0.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

DEMO_SEED = 7
REGISTER_TIMEOUT_MS = 15000


def _bootstrap_sys_path() -> None:
    """Insert the taketurn-demo root so ``tests.conformance`` imports resolve."""
    demo_root = Path(__file__).resolve().parents[1]
    if str(demo_root) not in sys.path:
        sys.path.insert(0, str(demo_root))


class _DemoSessionTarget:
    """Minimal SessionTarget double for ``tt.sessions.create``."""

    def __init__(self, target_key: str = "subsuite4-demo") -> None:
        self._target_key = target_key

    def target_key(self) -> str:
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: str, payload: Any = None) -> dict[str, Any]:
        return {}

    async def release(self) -> None:
        return None


def _format_board(board: Any) -> list[str]:
    """Format a 4x4 board as one ``BOARD`` line per row."""
    return ["BOARD " + " ".join(str(value) for value in row) for row in board]


def _read_payload(result: Any) -> dict[str, Any]:
    """Extract the structured payload from a ToolResult."""
    structured = getattr(result, "structured", None)
    if isinstance(structured, dict) and structured:
        return structured
    for block in getattr(result, "content", []):
        text = getattr(block, "text", "")
        if text:
            try:
                parsed = json.loads(text)
            except (ValueError, TypeError):
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}


def main() -> int:
    """Run the demo and print the transcript. Returns the exit code."""
    _bootstrap_sys_path()
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

    from taketurn import TakeTurn

    from tests.conformance._launch import EVIDENCE_ROOT, GAME_ROOT, launch_game

    storage = Path(tempfile.mkdtemp(prefix="favur2048-subsuite4-demo-"))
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
        }
        with launch_game(
            env,
            interpreter=sys.executable,
            timeout_s=60.0,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ) as handle:
            handshake = tt.instrument.await_ttic(session_id, timeout_ms=REGISTER_TIMEOUT_MS)
            tools = tt.instrument.list_tools(session_id, instrument="ttic")
            resources = tt.instrument.list_resources(session_id, instrument="ttic")
            tt.instrument.call(
                session_id, "reset", arguments={"seed": DEMO_SEED}, instrument="ttic"
            )
            state = tt.instrument.call(session_id, "get_state", arguments={}, instrument="ttic")
            payload = _read_payload(state)
            content = tt.instrument.read(session_id, "game://state", instrument="ttic")
            tt.instrument.detach(session_id, instrument="ttic")
            alive = handle.proc.poll() is None
            lines = [
                "TTIC_SESSION=" + session_id,
                "TTIC_REGISTERED protocolVersion=" + handshake.protocol_version,
                "TOOLS (" + str(len(tools)) + "): " + ", ".join(sorted(t.name for t in tools)),
                "RESOURCES ("
                + str(len(resources))
                + "): "
                + ", ".join(sorted(r.uri for r in resources)),
                "RESET seed=" + str(DEMO_SEED),
                *_format_board(payload.get("board", [])),
                "RESOURCE game://state chars=" + str(len(content.text)),
                "BRIDGE_STATE=DETACHED",
                "GAME_ALIVE_AFTER_DETACH=" + str(alive),
            ]
            if token in "\n".join(lines):
                raise ValueError("token leaked into transcript")
            if not alive:
                raise ValueError("game exited after detach")
            for line in lines:
                print(line)
            print("TOKEN_CHECK=pass")
            return 0
    except BaseException as exc:  # noqa: BLE001 -- demo reports and exits 1
        print("DEMO_ERROR: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        return 1
    finally:
        try:
            listener.stop()
        except Exception:  # noqa: BLE001, S110 -- best-effort teardown
            pass
        try:
            tt.shutdown()
        except Exception:  # noqa: BLE001, S110 -- best-effort teardown
            pass


if __name__ == "__main__":
    sys.exit(main())
