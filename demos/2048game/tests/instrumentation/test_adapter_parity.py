"""Sub-suite 2 byte-parity tests: live MCP adapter vs live TTIC bridge."""

from __future__ import annotations

import asyncio
import copy

import pytest

from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.protocol import resource_descriptors, tool_descriptors

_TOKEN = "tok-parity-7f3a9c"
_SESSION_ID = "sess-parity-1"
PARITY_SEED = 7
REVISION = "2026-07-28"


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


def _normalize_tool_payload(name, structured):
    """Clear entropy-seeded twist.preview for load_board only (deep copy)."""
    if name != "load_board":
        return structured
    payload = copy.deepcopy(structured)
    assert set(payload["twist"]) == {"name", "preview"}
    payload["twist"]["preview"] = None
    return payload


async def _mcp_session(rig, body):
    """Negotiate via discover(), run body, assert revision twice."""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url=rig.mcp_url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.discover()
            assert session.protocol_version == REVISION
            value = await body(session)
            assert session.protocol_version == REVISION
            return value


def _start_both(rig, ttic_listener_factory):
    """Start MCP and TTIC adapters on the rig; return the listener."""
    from ._ttic_listener_double import TticListenerDouble  # noqa: F401

    rig.start_mcp()
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    rig.start_ttic(listener, token=_TOKEN, session_id=_SESSION_ID)
    return listener


@pytest.mark.parametrize("tool_name", [d["name"] for d in tool_descriptors()])
def test_every_tool_bytes_identical_across_adapters(
    parity_rig, ttic_listener_factory, tmp_path, tool_name
):
    """AC-1: per-tool text bytes and encode_bounded(structured) bytes identical."""
    # Arrange
    from ._ttic_listener_double import build_tools_call

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    params = _tool_params(tool_name, tmp_path)

    # Act (MCP)
    async def mcp_body(session):
        reset_result = await session.call_tool("reset", {"seed": PARITY_SEED})
        assert reset_result.is_error is False
        return await session.call_tool(tool_name, params)

    mcp_result = rig.run(lambda r: _mcp_session(r, mcp_body))
    assert mcp_result.is_error is False

    # Act (TTIC)
    async def ttic_body(r):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(build_tools_call(100, "reset", {"seed": PARITY_SEED}))
        reset_response = await asyncio.to_thread(listener.wait_response, 100, 5.0)
        assert "error" not in reset_response
        listener.send_text(build_tools_call(101, tool_name, params))
        return await asyncio.to_thread(listener.wait_response, 101, 5.0)

    ttic_response = rig.run(ttic_body)
    assert "error" not in ttic_response

    # Assert
    assert mcp_result.content[0].type == "text"
    assert ttic_response["result"]["content"][0]["type"] == "text"
    mcp_text = mcp_result.content[0].text
    ttic_text = ttic_response["result"]["content"][0]["text"]
    if tool_name != "load_board":
        assert mcp_text.encode("utf-8") == ttic_text.encode("utf-8")
    mcp_structured = _normalize_tool_payload(tool_name, mcp_result.structured_content)
    ttic_structured = _normalize_tool_payload(
        tool_name, ttic_response["result"]["structuredContent"]
    )
    assert encode_bounded(mcp_structured) == encode_bounded(ttic_structured)
    assert mcp_text == encode_bounded(mcp_result.structured_content).decode("utf-8")
    assert ttic_text == encode_bounded(ttic_response["result"]["structuredContent"]).decode("utf-8")
    assert ttic_response["result"]["isError"] is False


def test_every_tool_bytes_covers_all_registry_tools():
    """Pin the parametrized tool set to the 10-tool registry."""
    # Arrange / Act
    names = [d["name"] for d in tool_descriptors()]
    # Assert
    assert names == [
        "get_state",
        "list_achievements",
        "get_ready",
        "reset",
        "load_board",
        "set_seed",
        "set_high_score_path",
        "get_capabilities",
        "simulate_move",
        "get_rules",
    ]


@pytest.mark.parametrize("uri", [d["uri"] for d in resource_descriptors()])
def test_resource_text_bytes_identical_across_adapters_and_match_tool(
    parity_rig, ttic_listener_factory, tmp_path, uri
):
    """AC-2: resource text bytes identical across adapters and equal to tool text."""
    # Arrange
    from ._ttic_listener_double import build_resources_read, build_tools_call
    from src.instrumentation.core.tools import RESOURCES

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    matching_tool = RESOURCES[uri]
    tool_params = _tool_params(matching_tool, tmp_path)

    # Act (MCP)
    async def mcp_body(session):
        await session.call_tool("reset", {"seed": PARITY_SEED})
        resource = await session.read_resource(uri)
        tool = await session.call_tool(matching_tool, tool_params)
        return {"resource": resource, "tool": tool}

    mcp = rig.run(lambda r: _mcp_session(r, mcp_body))

    # Act (TTIC)
    async def ttic_body(r):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(build_tools_call(200, "reset", {"seed": PARITY_SEED}))
        await asyncio.to_thread(listener.wait_response, 200, 5.0)
        listener.send_text(build_resources_read(201, uri))
        resource = await asyncio.to_thread(listener.wait_response, 201, 5.0)
        listener.send_text(build_tools_call(202, matching_tool, tool_params))
        tool = await asyncio.to_thread(listener.wait_response, 202, 5.0)
        return {"resource": resource, "tool": tool}

    ttic = rig.run(ttic_body)

    # Assert
    mcp_resource_text = mcp["resource"].contents[0].text
    ttic_resource_text = ttic["resource"]["result"]["contents"][0]["text"]
    mcp_tool_text = mcp["tool"].content[0].text
    ttic_tool_text = ttic["tool"]["result"]["content"][0]["text"]
    assert mcp_resource_text.encode("utf-8") == ttic_resource_text.encode("utf-8")
    assert mcp_resource_text.encode("utf-8") == mcp_tool_text.encode("utf-8")
    assert ttic_resource_text.encode("utf-8") == ttic_tool_text.encode("utf-8")
    assert mcp["resource"].contents[0].mime_type == "application/json"
    assert ttic["resource"]["result"]["contents"][0]["mimeType"] == "application/json"


def test_list_payloads_equal_and_registry_spy_shows_protocol_enumeration(
    parity_rig, ttic_listener_factory, monkeypatch
):
    """AC-3: tools/list and resources/list equal; both enumerate via protocol."""
    # Arrange
    from ._ttic_listener_double import build_resources_list, build_tools_list

    rig = parity_rig
    import src.instrumentation.adapters.mcp_server.server as server_mod
    import src.instrumentation.adapters.ttic_bridge.frames as frames_mod
    import src.instrumentation.protocol.mapping as mapping_mod

    assert server_mod.tool_descriptors is mapping_mod.tool_descriptors
    assert server_mod.resource_descriptors is mapping_mod.resource_descriptors
    assert frames_mod.tool_descriptors is mapping_mod.tool_descriptors
    assert frames_mod.resource_descriptors is mapping_mod.resource_descriptors
    counters = {"mcp_tools": 0, "mcp_resources": 0, "ttic_tools": 0, "ttic_resources": 0}

    def _wrap(real, key):
        def wrapper(*args, **kwargs):
            counters[key] += 1
            return real(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(
        server_mod, "tool_descriptors", _wrap(mapping_mod.tool_descriptors, "mcp_tools")
    )
    monkeypatch.setattr(
        server_mod, "resource_descriptors", _wrap(mapping_mod.resource_descriptors, "mcp_resources")
    )
    monkeypatch.setattr(
        frames_mod, "tool_descriptors", _wrap(mapping_mod.tool_descriptors, "ttic_tools")
    )
    monkeypatch.setattr(
        frames_mod,
        "resource_descriptors",
        _wrap(mapping_mod.resource_descriptors, "ttic_resources"),
    )
    listener = _start_both(rig, ttic_listener_factory)
    expected_tools = tool_descriptors()
    expected_resources = resource_descriptors()

    # Act (MCP)
    async def mcp_body(session):
        return {"tools": await session.list_tools(), "resources": await session.list_resources()}

    mcp = rig.run(lambda r: _mcp_session(r, mcp_body))

    # Act (TTIC)
    async def ttic_body(r):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(build_tools_list(300))
        listener.send_text(build_resources_list(301))
        return {
            "tools": await asyncio.to_thread(listener.wait_response, 300, 5.0),
            "resources": await asyncio.to_thread(listener.wait_response, 301, 5.0),
        }

    ttic = rig.run(ttic_body)

    # Assert
    mcp_tools_payload = [
        {"name": t.name, "description": t.description, "inputSchema": t.input_schema}
        for t in mcp["tools"].tools
    ]
    mcp_resources_payload = [
        {"uri": r.uri, "name": r.name, "description": r.description, "mimeType": r.mime_type}
        for r in mcp["resources"].resources
    ]
    assert mcp_tools_payload == expected_tools
    assert mcp_resources_payload == expected_resources
    assert ttic["tools"]["result"]["tools"] == expected_tools
    assert ttic["resources"]["result"]["resources"] == expected_resources
    assert mcp_tools_payload == ttic["tools"]["result"]["tools"]
    assert mcp_resources_payload == ttic["resources"]["result"]["resources"]
    assert counters["mcp_tools"] >= 1 and counters["mcp_resources"] >= 1
    assert counters["ttic_tools"] >= 1 and counters["ttic_resources"] >= 1
