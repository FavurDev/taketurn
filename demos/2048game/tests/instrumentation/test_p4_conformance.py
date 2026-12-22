"""Phase 4 Sprint 1 Task 4 conformance tests (ADR-405, ADR-413).

Verifies MCP 2026-07-28 and TTIC v1 wire conformance within the frozen error
table, lazy SDK import, and PyPI-bounded private-API dependency contracts.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import inspect
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from src.instrumentation.adapters.mcp_server.limits import TRANSPORT_MAX_BYTES
from src.instrumentation.adapters.ttic_bridge import frames as ttic_frames
from src.instrumentation.protocol.mapping import adapter_error

REVISION = "2026-07-28"
_VERSION_SPEC_RE = re.compile(r"^([a-zA-Z0-9_-]+)>=([0-9]+(?:\.[0-9]+)*),<([0-9]+(?:\.[0-9]+)*)$")


def _repo_root() -> Path:
    """Return the workspace repository root."""
    return Path(__file__).resolve().parents[4]


def _game_root() -> Path:
    """Return the demos/2048game directory."""
    return Path(__file__).resolve().parents[2]


def _parse_version_tuple(version_text: str) -> tuple[int, ...]:
    """Parse leading numeric version components into an integer tuple."""
    parts: list[int] = []
    for segment in version_text.split("."):
        match = re.match(r"^(\d+)", segment)
        if not match:
            break
        parts.append(int(match.group(1)))
    return tuple(parts)


def _schema_validator():
    """Return a Draft202012Validator for register_request, or None if unavailable."""
    schema_path = _repo_root() / "protocol" / "ttic-v1.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        return None
    register_schema = dict(schema)
    register_schema["$ref"] = "#/$defs/register_request"
    return Draft202012Validator(register_schema)


def _oversize_body(total_bytes: int) -> bytes:
    """Build a JSON-RPC tools/call body strictly exceeding total_bytes."""
    prefix = b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_state","arguments":{"pad":"'
    suffix = b'"}}}'
    pad_len = max(1, total_bytes - len(prefix) - len(suffix) + 1)
    return prefix + (b"a" * pad_len) + suffix


class _RecordingSubmit:
    """Recording submit callable for unit-level TTIC frame routing tests."""

    def __init__(self, outcome: dict | None = None) -> None:
        self.calls: list[tuple[object, object, object]] = []
        self.outcome = outcome if outcome is not None else {"ok": True, "result": {}}

    def __call__(self, name: object, params: object, kind: object) -> dict:
        self.calls.append((name, params, kind))
        return self.outcome


def test_oversize_post_returns_jsonrpc_envelope_with_null_id(frame_pump):
    """AC-1: oversize POST (>64 KiB and >1 MiB) returns JSON-RPC 2.0 envelope with id: null."""
    # Arrange
    pump = frame_pump
    tier_body = _oversize_body(70000)
    transport_body = _oversize_body(TRANSPORT_MAX_BYTES)
    expected_tier = {
        "jsonrpc": "2.0",
        "id": None,
        "error": adapter_error("invalid_request", "inbound message exceeds 65536 bytes"),
    }
    expected_transport = {
        "jsonrpc": "2.0",
        "id": None,
        "error": adapter_error("invalid_request", "inbound message too large"),
    }

    # Act
    async def body(_pump):
        import httpx2

        async with httpx2.AsyncClient() as http:
            r_tier = await http.post(
                pump.url,
                content=tier_body,
                headers={"content-type": "application/json"},
            )
            r_transport = await http.post(
                pump.url,
                content=transport_body,
                headers={"content-type": "application/json"},
            )
        return {
            "tier_status": r_tier.status_code,
            "tier_json": r_tier.json(),
            "tier_text": r_tier.text,
            "transport_status": r_transport.status_code,
            "transport_json": r_transport.json(),
            "transport_text": r_transport.text,
        }

    result = pump.run(body)

    # Assert
    assert result["tier_status"] == 200
    assert result["tier_json"] == expected_tier
    assert "traceback" not in result["tier_text"].lower()
    assert result["transport_status"] == 413
    assert result["transport_json"] == expected_transport
    assert "traceback" not in result["transport_text"].lower()


def test_initialize_with_unsupported_revision_is_refused(frame_pump):
    """AC-2: initialize with revision other than 2026-07-28 is refused and creates no session."""
    # Arrange
    pump = frame_pump
    raw = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        }
    ).encode("utf-8")
    expected = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": adapter_error("invalid_request", "unsupported protocol revision"),
    }

    # Act
    async def body(_pump):
        import httpx2

        async with httpx2.AsyncClient() as http:
            response = await http.post(
                pump.url,
                content=raw,
                headers={
                    "content-type": "application/json",
                    "accept": "application/json, text/event-stream",
                },
            )
        return {
            "status": response.status_code,
            "json": response.json(),
            "headers": {k.lower(): v for k, v in response.headers.items()},
        }

    result = pump.run(body)

    # Assert
    assert result["status"] == 200
    assert result["json"] == expected
    assert "mcp-session-id" not in result["headers"]


def test_post_with_mismatched_protocol_version_header_is_refused(frame_pump):
    """AC-2: post-initialize request with mismatched MCP-Protocol-Version header is refused."""
    # Arrange
    pump = frame_pump
    init_body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": REVISION,
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        }
    ).encode("utf-8")
    tools_list_body = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list"}).encode(
        "utf-8"
    )
    expected = {
        "jsonrpc": "2.0",
        "id": 7,
        "error": adapter_error("invalid_request", "unsupported MCP-Protocol-Version header"),
    }

    # Act
    async def body(_pump):
        import httpx2

        async with httpx2.AsyncClient() as http:
            init_resp = await http.post(
                pump.url,
                content=init_body,
                headers={
                    "content-type": "application/json",
                    "accept": "application/json, text/event-stream",
                },
            )
            session_id = init_resp.headers.get("mcp-session-id", "")
            headers = {
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "1999-01-01",
            }
            if session_id:
                headers["mcp-session-id"] = session_id
            resp = await http.post(pump.url, content=tools_list_body, headers=headers)
        return {"status": resp.status_code, "json": resp.json()}

    result = pump.run(body)

    # Assert
    assert result["status"] == 200
    assert result["json"] == expected


def test_register_frame_validates_against_ttic_v1_schema_with_scalar_protocol_version():
    """AC-3: register frame validates against protocol/ttic-v1.schema.json with scalar int 1."""
    # Arrange
    frame = ttic_frames.build_register_frame("sess-1", "tok-abc")
    validator = _schema_validator()

    # Act
    version = frame["params"]["protocolVersion"]

    # Assert
    assert version == 1
    assert type(version) is int
    if validator is not None:
        validator.validate(dict(frame))
    else:
        params = frame["params"]
        assert {"protocolVersion", "token", "sessionId", "application"} <= set(params)
        assert {"name", "version", "language"} <= set(params["application"])


def test_idless_notification_is_processed_and_no_frame_is_sent(ttic_listener_factory, ttic_pump):
    """AC-4: id-less notification is dispatched once and produces no response frame."""
    # Part A (unit: frames.route)
    # Arrange
    fake = _RecordingSubmit()
    known_raw = json.dumps(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "get_state", "arguments": {}},
        }
    )
    unknown_raw = json.dumps({"jsonrpc": "2.0", "method": "nope"})

    # Act
    known_response = ttic_frames.route(known_raw, fake)
    unknown_response = ttic_frames.route(unknown_raw, fake)

    # Assert
    assert known_response is None
    assert fake.calls == [("get_state", {}, "tool")]
    assert unknown_response is None

    # Part B (loopback: TticListenerDouble + ttic_pump)
    # Arrange
    from ._ttic_listener_double import build_tools_list

    listener = ttic_listener_factory(
        "accept", expected_session_id="sess-1", expected_token="tok-abc"
    )
    ttic_pump.start_bridge(listener.url, token="tok-abc", session_id="sess-1")

    # Act
    async def loopback_body(_pump):
        await asyncio.to_thread(listener.wait_registered, 1)
        before = len(listener.responses)
        listener.send_text(known_raw)
        timed_out = False
        try:
            await asyncio.to_thread(listener.wait_response_count, before + 1)
        except TimeoutError:
            timed_out = True
        after_notification = len(listener.responses)
        listener.send_text(build_tools_list(2))
        follow_up = await asyncio.to_thread(listener.wait_response, 2)
        return {
            "before": before,
            "after_notification": after_notification,
            "timed_out": timed_out,
            "follow_up": follow_up,
        }

    loopback = ttic_pump.run(loopback_body)

    # Assert
    assert loopback["timed_out"] is True
    assert loopback["after_notification"] == loopback["before"]
    assert loopback["follow_up"]["id"] == 2
    assert "result" in loopback["follow_up"]


def test_importing_mcp_server_package_loads_neither_mcp_nor_uvicorn():
    """AC-5: importing src.instrumentation.adapters.mcp_server leaves mcp and uvicorn out of sys.modules."""
    # Arrange
    game_root = _game_root()
    script = (
        "import json, sys; "
        "import src.instrumentation.adapters.mcp_server; "
        "print(json.dumps({'ok': True, 'mcp': 'mcp' in sys.modules, 'uvicorn': 'uvicorn' in sys.modules}))"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(game_root)

    # Act
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(game_root),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    # Assert
    assert completed.returncode == 0, completed.stderr
    parsed = json.loads(completed.stdout.strip().splitlines()[-1])
    assert parsed["ok"] is True
    assert parsed["mcp"] is False
    assert parsed["uvicorn"] is False


def test_relied_on_symbols_present():
    """AC-6: every relied-on uvicorn/mcp symbol exists and installed versions satisfy declared bounds."""
    # Arrange
    import mcp.server
    import mcp.types as mcp_types
    import uvicorn
    from mcp.server.lowlevel.helper_types import ReadResourceContents
    from mcp.server.mcpserver.resources.types import FunctionResource
    from mcp.shared.exceptions import MCPError

    req_path = _game_root() / "requirements-instrumentation.txt"
    req_lines = [
        ln.split(";", 1)[0].strip()
        for ln in req_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]

    # Act / Assert: uvicorn symbols
    assert hasattr(uvicorn, "Server")
    assert hasattr(uvicorn, "Config")
    probe_uvicorn = uvicorn.Server(uvicorn.Config(app=lambda *args: None))
    assert callable(getattr(probe_uvicorn, "_serve", None))
    for attr in ("should_exit", "force_exit", "run", "serve"):
        assert hasattr(probe_uvicorn, attr), f"uvicorn.Server missing {attr}"
    config_params = set(inspect.signature(uvicorn.Config.__init__).parameters)
    for param in (
        "log_config",
        "access_log",
        "lifespan",
        "timeout_graceful_shutdown",
        "limit_concurrency",
    ):
        assert param in config_params, f"uvicorn.Config missing param {param}"

    # Act / Assert: mcp symbols
    server_cls = getattr(mcp.server, "MCPServer", None) or getattr(mcp.server, "Server", None)
    assert server_cls is not None
    probe_server = server_cls("symbol-probe")
    assert hasattr(probe_server, "_tool_manager")
    assert callable(getattr(probe_server._tool_manager, "add_tool", None))
    assert hasattr(probe_server, "_resource_manager")
    assert callable(getattr(probe_server._resource_manager, "add_resource", None))
    assert callable(getattr(probe_server, "streamable_http_app", None))
    assert callable(getattr(FunctionResource, "from_function", None))
    assert ReadResourceContents is not None
    assert hasattr(mcp_types, "CallToolResult")
    assert hasattr(mcp_types, "TextContent")
    assert MCPError is not None

    # Act / Assert: requirements upper bounds satisfied by installed versions
    bounds: dict[str, tuple[tuple[int, ...], tuple[int, ...]]] = {}
    for line in req_lines:
        match = _VERSION_SPEC_RE.match(line)
        if match:
            pkg, lo, hi = match.groups()
            bounds[pkg.lower()] = (_parse_version_tuple(lo), _parse_version_tuple(hi))

    for pkg in ("mcp", "uvicorn"):
        assert pkg in bounds, f"{pkg} missing lower/upper bound in requirements-instrumentation.txt"
        lo_ver, hi_ver = bounds[pkg]
        installed = _parse_version_tuple(importlib.metadata.version(pkg))
        assert lo_ver <= installed < hi_ver, f"{pkg} {installed} outside [{lo_ver}, {hi_ver})"
