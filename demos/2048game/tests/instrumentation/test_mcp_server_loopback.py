"""Loopback integration suite for the MCP server adapter. Real socket + real client."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.tools import CoreTools
from src.instrumentation.protocol import resource_descriptors, tool_descriptors

REVISION = "2026-07-28"
TWIN_SEED = 12345


def _build_twin(seed, high_score_path):
    """Build a headless seeded twin App (mirrors conftest.build_app)."""
    import random

    from src.game.achievements import Achievements
    from src.game.app import App
    from src.game.board import Board
    from src.game.history import History
    from src.game.score import Score
    from src.game.twist import Twist

    rng = random.Random(seed)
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


async def _with_session(pump, body):
    """Negotiate via discover() with no fallback, run body, assert revision twice."""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url=pump.url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.discover()
            revision_after_connect = session.protocol_version
            assert revision_after_connect == REVISION
            value = await body(session)
            revision_after_final = session.protocol_version
            assert revision_after_final == REVISION
            return (value, revision_after_connect, revision_after_final)


def _tool_params(name, tmp_path):
    """Return params for each registry tool name."""
    table = {
        "get_state": {},
        "list_achievements": {},
        "get_ready": {},
        "reset": {"seed": 7},
        "load_board": {
            "board": [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
            "score": 0,
        },
        "set_seed": {"seed": 11},
        "set_high_score_path": {"path": str(tmp_path / "hs.json")},
        "get_capabilities": {},
        "simulate_move": {"direction": "up"},
        "get_rules": {},
    }
    return table[name]


def test_negotiated_revision_is_2026_07_28_after_negotiation_and_after_final_call(frame_pump):
    """AC-1: revision negotiated via discover(), asserted twice, no fallback."""
    # Arrange
    pump = frame_pump

    # Act
    async def body(session):
        tools = await session.list_tools()
        call = await session.call_tool("get_state", {})
        return {"tools": tools, "call": call}

    result, rev_connect, rev_final = pump.run(lambda p: _with_session(p, body))

    # Assert
    assert rev_connect == REVISION
    assert rev_final == REVISION
    assert len(result["tools"].tools) > 0
    assert result["call"].is_error is False


def test_tools_list_and_resources_list_match_core_registry(frame_pump):
    """AC-5: tools/list and resources/list match the registry enumeration."""
    # Arrange
    expected_tools = tool_descriptors()
    expected_resources = resource_descriptors()
    pump = frame_pump

    # Act
    async def body(session):
        tools = await session.list_tools()
        resources = await session.list_resources()
        return {"tools": tools, "resources": resources}

    result, _, _ = pump.run(lambda p: _with_session(p, body))

    # Assert
    assert [t.name for t in result["tools"].tools] == [d["name"] for d in expected_tools]
    for tool, descriptor in zip(result["tools"].tools, expected_tools):
        assert tool.description == descriptor["description"]
        assert tool.input_schema == descriptor["inputSchema"]
    assert [r.uri for r in result["resources"].resources] == [d["uri"] for d in expected_resources]
    for resource, descriptor in zip(result["resources"].resources, expected_resources):
        assert resource.mime_type == descriptor["mimeType"]


@pytest.mark.parametrize("tool_name", [d["name"] for d in tool_descriptors()])
def test_every_core_tool_returns_structured_content_equal_to_direct_core_result(
    frame_pump, tmp_path, tool_name
):
    """AC-2 tools: structuredContent equals direct core result via submit on main ident."""
    # Arrange
    pump = frame_pump
    twin_app = _build_twin(TWIN_SEED, tmp_path / "high_score.json")
    twin_core = CoreTools(ModelPort(twin_app))
    params = _tool_params(tool_name, tmp_path)
    direct = twin_core.call(tool_name, params)
    direct_bytes = encode_bounded(direct)
    pump.submit_spy.entries.clear()
    pump.core_spy.executions.clear()

    # Act
    async def body(session):
        return await session.call_tool(tool_name, params)

    result, _, _ = pump.run(lambda p: _with_session(p, body))

    # Assert
    assert result.is_error is False
    if tool_name == "load_board":
        # IMPLEMENTATION DECISION: load_board installs the run with seed None,
        # and frozen ModelPort.install_run draws that RNG from system entropy
        # (random.Random()), so the twist preview can never agree between two
        # independent calls. Compare everything else exactly and check the
        # preview shape on both sides instead of pinning entropy.
        assert set(result.structured_content) == set(direct)
        for key in result.structured_content:
            if key != "twist":
                assert result.structured_content[key] == direct[key]
        for payload in (result.structured_content, direct):
            assert set(payload["twist"]) == {"name", "preview"}
    else:
        assert result.structured_content == direct
        assert result.content[0].text == direct_bytes.decode("utf-8")
    assert len(pump.submit_spy.entries) == 1
    entry = pump.submit_spy.entries[0]
    assert entry["name"] == tool_name
    assert entry["kind"] == "tool"
    assert entry["caller_ident"] != pump.main_ident
    assert len(pump.core_spy.executions) == 1
    execution = pump.core_spy.executions[0]
    assert execution["kind"] == "tool"
    assert execution["name"] == tool_name
    assert execution["ident"] == pump.main_ident


@pytest.mark.parametrize("uri", [d["uri"] for d in resource_descriptors()])
def test_every_resource_read_matches_direct_core_result(frame_pump, tmp_path, uri):
    """AC-2 resources: resource text equals direct core read via submit on main ident."""
    # Arrange
    pump = frame_pump
    twin_app = _build_twin(TWIN_SEED, tmp_path / "high_score.json")
    twin_core = CoreTools(ModelPort(twin_app))
    direct = twin_core.read_resource(uri)
    pump.submit_spy.entries.clear()
    pump.core_spy.executions.clear()

    # Act
    async def body(session):
        return await session.read_resource(uri)

    result, _, _ = pump.run(lambda p: _with_session(p, body))

    # Assert
    assert result.contents[0].uri == uri
    assert result.contents[0].mime_type == "application/json"
    assert result.contents[0].text == direct["text"]
    assert len(pump.submit_spy.entries) == 1
    entry = pump.submit_spy.entries[0]
    assert entry["name"] == uri
    assert entry["kind"] == "resource"
    assert entry["caller_ident"] != pump.main_ident
    assert len(pump.core_spy.executions) == 1
    execution = pump.core_spy.executions[0]
    assert execution["kind"] == "resource"
    assert execution["name"] == uri
    assert execution["ident"] == pump.main_ident


def test_oversize_request_rejected_then_valid_call_succeeds_on_same_session(frame_pump):
    """AC-3: over-64-KiB POST returns JSON-RPC error, then a valid call succeeds."""
    # Arrange
    pump = frame_pump
    oversize_body = (
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call",'
        b'"params":{"name":"get_state","arguments":{"pad":"' + (b"a" * 70000) + b'"}}}'
    )
    pump.submit_spy.entries.clear()

    # Act
    async def body(session):
        import httpx2

        async with httpx2.AsyncClient() as http:
            response = await http.post(
                pump.url,
                content=oversize_body,
                headers={"content-type": "application/json"},
            )
        oversize_status = response.status_code
        oversize_text = response.text
        oversize_json = response.json()
        valid = await session.call_tool("get_state", {})
        return {
            "status": oversize_status,
            "text": oversize_text,
            "json": oversize_json,
            "valid": valid,
        }

    result, _, _ = pump.run(lambda p: _with_session(p, body))

    # Assert
    assert result["status"] == 200
    assert result["json"]["jsonrpc"] == "2.0"
    assert result["json"]["id"] is None
    assert result["json"]["error"]["code"] == -32600
    assert result["json"]["error"]["message"] == "inbound message exceeds 65536 bytes"
    assert result["json"]["error"]["data"]["code"] == "INVALID_REQUEST"
    assert "traceback" not in result["text"].lower()
    assert result["valid"].is_error is False
    assert result["valid"].structured_content["schema"] == "favur2048.state/1"
    assert len(pump.submit_spy.entries) == 1


def test_get_state_after_reset_seed_equals_core_bytes(frame_pump, tmp_path):
    """AC-6: get_state after reset(seed=N) equals the core get_state bytes."""
    # Arrange
    pump = frame_pump
    seed = 7
    twin_app = _build_twin(TWIN_SEED, tmp_path / "high_score.json")
    twin_core = CoreTools(ModelPort(twin_app))
    twin_core.call("reset", {"seed": seed})
    direct_state = twin_core.call("get_state", {})
    direct_bytes = encode_bounded(direct_state)

    # Act
    async def body(session):
        reset_result = await session.call_tool("reset", {"seed": seed})
        state_result = await session.call_tool("get_state", {})
        return {"reset": reset_result, "state": state_result}

    result, _, _ = pump.run(lambda p: _with_session(p, body))

    # Assert
    assert result["reset"].is_error is False
    assert result["state"].is_error is False
    assert result["state"].structured_content == direct_state
    assert result["state"].content[0].text == direct_bytes.decode("utf-8")
    board = result["state"].structured_content["board"]
    assert len(board) == 4
    for row in board:
        assert len(row) == 4


def test_demo_script_exits_zero_and_prints_transcript():
    """AC-4 functional: demo script exits 0 and prints the transcript, else skip-or-fail."""
    # Arrange
    game_root = Path(__file__).resolve().parents[2]
    demo_path = game_root / "taketurn-demo" / "demos" / "mcp_adapter_demo.py"
    if not demo_path.exists():
        pytest.skip("demo not yet implemented (test-authoring red phase)")
    env = dict(os.environ)
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    expected_tools = [d["name"] for d in tool_descriptors()]
    expected_resources = [d["uri"] for d in resource_descriptors()]

    # Act
    completed = subprocess.run(
        [sys.executable, str(demo_path)],
        cwd=str(game_root),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    # Assert
    assert completed.returncode == 0, completed.stderr[-2000:]
    stdout = completed.stdout
    assert "MCP_REVISION=2026-07-28" in stdout
    for name in expected_tools:
        assert name in stdout
    for uri in expected_resources:
        assert uri in stdout
    assert "Traceback" not in completed.stderr
    board_lines = [line for line in stdout.splitlines() if line.startswith("BOARD ")]
    assert len(board_lines) == 4
    for line in board_lines:
        assert len(line.split()[1:]) == 4
