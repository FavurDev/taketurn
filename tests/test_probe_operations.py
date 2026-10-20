"""Red-phase suite for the Task 4 MCP four-operation probe.

Loads probes/mcp/probe_operations.py via importlib
spec_from_file_location. Headless, no live subprocesses: stdio_client
and ClientSession are mocked per the blueprint. All tests FAIL while
the probe module is absent (red phase).
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TypeVar
from unittest import mock

import anyio
import pytest

mcp = pytest.importorskip(
    "mcp", reason="OPTIONAL_EXTRA:mcp - official mcp SDK required for probe operations"
)
from mcp import types  # noqa: E402  # guarded by pytest.importorskip above

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "probes" / "mcp" / "probe_operations.py"

_T = TypeVar("_T")


def run_async(func: Callable[[], Awaitable[_T]]) -> _T:
    """Drive an async closure to completion via anyio.run."""
    return anyio.run(func)


def load_probe():
    """Load probes/mcp/probe_operations.py; fails in red phase."""
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    # Act
    spec = importlib.util.spec_from_file_location("probe_operations", PROBE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Assert
    return module


def _make_stdio_ctx():
    """Build a fake stdio_client context manager yielding dummy streams."""

    @asynccontextmanager
    async def _ctx(_params):
        yield (object(), object())

    return _ctx


class FakeSession:
    """Async ClientSession stand-in with canned four-operation results."""

    def __init__(
        self,
        tools_result: Any = None,
        call_result: Any = None,
        resources_result: Any = None,
        read_result: Any = None,
    ) -> None:
        self._tools_result = tools_result
        self._call_result = call_result
        self._resources_result = resources_result
        self._read_result = read_result

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def initialize(self):
        return None

    async def list_tools(self):
        return self._tools_result

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        return self._call_result

    async def list_resources(self):
        return self._resources_result

    async def read_resource(self, uri: str):
        return self._read_result


def _run_probe_fn(probe, session: FakeSession, fn_name: str, *args):
    """Patch stdio_client + ClientSession, then drive a probe coroutine."""
    with mock.patch("mcp.client.stdio.stdio_client", _make_stdio_ctx()):
        try:
            with mock.patch(f"{probe.__name__}.ClientSession", return_value=session):
                return run_async(lambda: getattr(probe, fn_name)(*args))
        except (AttributeError, ModuleNotFoundError):
            pass
        with mock.patch.object(probe, "ClientSession", return_value=session, create=True):
            return run_async(lambda: getattr(probe, fn_name)(*args))


def _echo_call_result(msg: str) -> types.CallToolResult:
    # Arrange helper: canned CallToolResult matching fixture_server shapes.
    return types.CallToolResult(
        structuredContent={
            "echo": msg,
            "timestamp": "2026-09-18T08:00:00Z",
            "length": len(msg),
        },
        content=[types.TextContent(type="text", text=f"Echo: {msg}")],
    )


def test_probe_tools_list_returns_descriptors():
    # Arrange
    probe = load_probe()
    tools_result = types.ListToolsResult(
        tools=[
            types.Tool(
                name="echo_tool",
                description="Echoes input",
                inputSchema={"type": "object"},
            )
        ]
    )
    session = FakeSession(tools_result=tools_result)
    # Act
    obs, tools = _run_probe_fn(probe, session, "probe_tools_list", session)
    # Assert
    assert obs.status == "PASS"
    assert any(
        t["name"] == "echo_tool" if isinstance(t, dict) else t.name == "echo_tool"
        for t in obs.raw_response
    )
    assert len(tools) >= 1


def test_probe_tools_call_executes_echo_tool():
    # Arrange
    probe = load_probe()
    msg = "Hello TakeTurn Protocol"
    session = FakeSession(call_result=_echo_call_result(msg))
    # Act
    obs, call_result = _run_probe_fn(
        probe, session, "probe_tools_call", session, "echo_tool", {"message": msg}
    )
    # Assert
    assert obs.status == "PASS"
    assert call_result.structuredContent["echo"] == msg
    assert call_result.isError is not True


def test_probe_resources_list_returns_descriptors():
    # Arrange
    probe = load_probe()
    res_result = types.ListResourcesResult(
        resources=[
            types.Resource(
                uri="fixture://info",
                name="Fixture Server Info",
                mimeType="application/json",
            )
        ]
    )
    session = FakeSession(resources_result=res_result)
    # Act
    obs, resources = _run_probe_fn(probe, session, "probe_resources_list", session)
    # Assert
    assert obs.status == "PASS"
    assert any(
        "fixture://info" in str(r.get("uri", r) if isinstance(r, dict) else r.uri)
        for r in obs.raw_response
    )


def test_probe_resources_read_returns_contents():
    # Arrange
    probe = load_probe()
    payload = {
        "server": "taketurn-mcp-fixture-server",
        "target_revision": "2026-07-28",
        "status": "ready",
    }
    read_result = types.ReadResourceResult(
        contents=[
            types.TextResourceContents(
                uri="fixture://info",
                mimeType="application/json",
                text=json.dumps(payload),
            )
        ]
    )
    session = FakeSession(read_result=read_result)
    # Act
    obs, result = _run_probe_fn(probe, session, "probe_resources_read", session, "fixture://info")
    # Assert
    assert obs.status == "PASS"
    raw = json.dumps(obs.raw_response)
    assert "taketurn-mcp-fixture-server" in raw
    assert "2026-07-28" in raw


def test_structured_content_payload_preservation():
    # Arrange
    probe = load_probe()
    expected_msg = "PreserveThisString"
    call_result = types.CallToolResult(
        structuredContent={
            "echo": expected_msg,
            "timestamp": "2026-09-18T12:00:00Z",
            "length": len(expected_msg),
        },
        content=[types.TextContent(type="text", text=f"Echo: {expected_msg}")],
    )
    # Act
    preservation = probe.verify_structured_content(call_result, expected_msg)
    # Assert
    assert preservation.status == "PASS"
    assert preservation.error is None


def test_text_content_blocks_not_coerced_to_json():
    # Arrange
    probe = load_probe()
    tricky = '{"not": "parsed"}'
    call_result = types.CallToolResult(
        structuredContent={
            "echo": tricky,
            "timestamp": "2026-09-18T12:00:00Z",
            "length": len(tricky),
        },
        content=[
            types.TextContent(type="text", text=f"Echo: {tricky}"),
            types.TextContent(type="text", text="Timestamp: 2026-09-18T12:00:00Z"),
        ],
    )
    # Act
    preservation = probe.verify_structured_content(call_result, tricky)
    # Assert
    assert preservation.status == "PASS"
    for block in call_result.content:
        assert block.type == "text"
        assert isinstance(block.text, str)


def test_raw_responses_retained_in_evidence_trail():
    # Arrange
    probe = load_probe()
    evidence = probe.OperationsEvidenceRecord(
        tools_list={"tools": [{"name": "echo_tool"}]},
        tools_call={"structuredContent": {"echo": "x"}},
        resources_list={"resources": [{"uri": "fixture://info"}]},
        resources_read={"contents": [{"text": "{}"}]},
        structured_content={"echo": "x"},
        overall_verdict="PASS",
    )
    # Act
    output = probe.format_probe_output(evidence)
    # Assert
    assert "EVIDENCE_TRAIL:" in output
    assert "sdk_version=" in output
    assert "tools_list=" in output
    assert "tools_call=" in output
    assert "resources_list=" in output
    assert "resources_read=" in output


def test_probe_verdict_record_and_exit_zero():
    # Arrange
    probe = load_probe()
    msg = "Hello TakeTurn Protocol"
    session = FakeSession(
        tools_result=types.ListToolsResult(
            tools=[types.Tool(name="echo_tool", description="d", inputSchema={"type": "object"})]
        ),
        call_result=_echo_call_result(msg),
        resources_result=types.ListResourcesResult(
            resources=[
                types.Resource(
                    uri="fixture://info",
                    name="Fixture Server Info",
                    mimeType="application/json",
                )
            ]
        ),
        read_result=types.ReadResourceResult(
            contents=[
                types.TextResourceContents(
                    uri="fixture://info",
                    mimeType="application/json",
                    text=json.dumps(
                        {
                            "server": "taketurn-mcp-fixture-server",
                            "target_revision": "2026-07-28",
                        }
                    ),
                )
            ]
        ),
    )
    # Act
    with mock.patch("mcp.client.stdio.stdio_client", _make_stdio_ctx()):
        with mock.patch.object(probe, "ClientSession", return_value=session, create=True):
            evidence = run_async(lambda: probe.run_operations_probe("fake/path/fixture_server.py"))
    output = probe.format_probe_output(evidence)
    # Assert
    assert evidence.overall_verdict == "PASS"
    assert re.search(r"^OPERATION_TOOLS_LIST: PASS$", output, re.M)
    assert re.search(r"^OPERATION_TOOLS_CALL: PASS$", output, re.M)
    assert re.search(r"^OPERATION_RESOURCES_LIST: PASS$", output, re.M)
    assert re.search(r"^OPERATION_RESOURCES_READ: PASS$", output, re.M)
    assert re.search(r"^STRUCTURED_CONTENT_PRESERVATION: PASS$", output, re.M)
    assert re.search(r"^TEXT_CONTENT_TYPE_PRESERVED: PASS$", output, re.M)
    assert re.search(r"^OPERATIONS_VERDICT: PASS$", output, re.M)


def test_probe_adr013_clean_boundary():
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    # Act
    source = PROBE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imports.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
    # Assert
    assert "fixture_server" not in source
    assert "probe_revision_guard" not in source
    assert "src.taketurn" not in source and "from src" not in source
    for mod in imports:
        top = mod.split(".")[0]
        assert top in (
            "argparse",
            "asyncio",
            "anyio",
            "ast",
            "dataclasses",
            "datetime",
            "json",
            "mcp",
            "pathlib",
            "sys",
            "typing",
        ), f"forbidden import: {mod}"
