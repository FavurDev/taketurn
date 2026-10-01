"""Suite for the Task 6 MCP fixture server (probes/mcp/fixture_server.py).

Green phase: loads the fixture server via
importlib.util.spec_from_file_location.
Headless, loopback-only, no wall-clock timing dependencies.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created headless verification suite for the MCP fixture server.

from __future__ import annotations

import importlib.util
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TypeVar

import anyio
import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_PATH = ROOT / "probes" / "mcp" / "fixture_server.py"
README_PATH = ROOT / "probes" / "README.md"

CURRENT_REVISION = "2026-07-28"
OLDER_REVISION = "2024-11-05"

_T = TypeVar("_T")


def run_async(func: Callable[[], Awaitable[_T]]) -> _T:
    """Drive an async closure to completion via anyio.run (SDK is anyio-native)."""
    return anyio.run(func)


def _mcp_error_codes(exc: BaseException) -> list[int]:
    """Unwrap task-group ExceptionGroups to the leaf MCPError codes."""
    found: list[int] = []
    stack: list[BaseException] = [exc]
    while stack:
        current = stack.pop()
        if isinstance(current, BaseExceptionGroup):
            stack.extend(current.exceptions)
        elif getattr(current, "code", None) is not None:
            found.append(getattr(current, "code"))
    return found


def load_fixture_server():
    """Load probes/mcp/fixture_server.py; raises FileNotFoundError in red phase."""
    # Arrange
    assert FIXTURE_PATH.exists(), f"fixture server absent: {FIXTURE_PATH}"
    # Act
    spec = importlib.util.spec_from_file_location("fixture_server", FIXTURE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Assert
    return module


def test_current_revision_negotiation():
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION)
    from mcp import Client

    client = Client(server, mode="auto")

    # Act
    async def _body() -> str:
        async with client:
            return client.protocol_version

    revision = run_async(_body)
    # Assert
    assert revision == CURRENT_REVISION


def test_older_revision_presentation_legacy():
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(OLDER_REVISION)
    from mcp import Client

    client = Client(server, mode="legacy")

    # Act
    async def _body() -> str:
        async with client:
            return client.protocol_version

    revision = run_async(_body)
    # Assert
    assert revision == OLDER_REVISION


def test_older_revision_mode_auto_empirical():
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(OLDER_REVISION)
    from mcp import Client

    client = Client(server, mode="auto")
    # Act
    observed: dict = {}

    async def _body() -> None:
        async with client:
            observed["revision"] = client.protocol_version

    try:
        run_async(_body)
    except Exception as exc:  # noqa: BLE001 - empirical observation
        observed["error"] = exc
    # Assert
    if "error" in observed:
        codes = _mcp_error_codes(observed["error"])
        assert -32022 in codes or codes == [
            -32601
        ], f"expected era-lock -32022 (stdio) or in-process -32601, got {codes}"
    else:
        assert observed["revision"] is not None


def test_tool_call_echo_structured_content():
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION)
    from mcp import Client

    client = Client(server, mode="auto")

    # Act
    async def _body():
        async with client:
            return await client.call_tool("echo_tool", {"message": "hello taketurn"})

    result = run_async(_body)
    # Assert
    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content["echo"] == "hello taketurn"
    assert result.structured_content["length"] == 14
    assert result.content[0].text == "Echo: hello taketurn"


def test_tool_call_unknown():
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION)
    from mcp import Client

    client = Client(server, mode="auto")

    # Act
    async def _body():
        async with client:
            return await client.call_tool("no_such_tool", {})

    result = run_async(_body)
    # Assert
    assert result.is_error is True


def test_resource_read_fixture_info():
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION)
    from mcp import Client

    client = Client(server, mode="auto")

    # Act
    async def _body():
        async with client:
            return await client.read_resource("fixture://info")

    result = run_async(_body)
    # Assert
    assert len(result.contents) == 1
    payload = json.loads(result.contents[0].text)
    assert payload["server"] == "taketurn-mcp-fixture-server"
    assert payload["target_revision"] == CURRENT_REVISION
    assert payload["loopback_only"] is True


def test_cli_argument_parsing():
    # Arrange
    fs = load_fixture_server()
    argv = ["--revision", CURRENT_REVISION, "--transport", "stdio", "--port", "8000"]
    # Act
    ns = fs.parse_arguments(argv)
    # Assert
    assert ns.revision == CURRENT_REVISION
    assert ns.transport == "stdio"
    assert ns.port == 8000


def test_cli_invalid_revision_rejected(capsys):
    # Arrange
    fs = load_fixture_server()
    argv = ["--revision", "2020-01-01"]
    # Act
    with pytest.raises(SystemExit) as exc:
        fs.parse_arguments(argv)
    # Assert
    assert exc.value.code == 2


def test_streamable_http_loopback_enforced(monkeypatch):
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION)
    captured: dict = {}

    def fake_run(app, host, port, log_level="warning"):
        # Act helper: record bind parameters without binding
        captured.update({"host": host, "port": port})

    monkeypatch.setattr("uvicorn.run", fake_run)
    # Act
    fs.run_streamable_http_transport(server, CURRENT_REVISION, 8000)
    # Assert
    assert captured.get("host") == "127.0.0.1"
    assert captured.get("port") == 8000


def test_adr013_boundary_compliance():
    # Arrange
    assert FIXTURE_PATH.exists(), f"fixture server absent: {FIXTURE_PATH}"
    # Act
    source = FIXTURE_PATH.read_text(encoding="utf-8")
    # Assert
    assert "from src" not in source
    assert "import src" not in source
    assert "from taketurn" not in source
    assert "import taketurn" not in source
    assert "probe_revision_guard" not in source


def test_readme_commands_documented():
    # Arrange
    assert README_PATH.exists()
    # Act
    text = README_PATH.read_text(encoding="utf-8")
    # Assert
    assert "fixture_server.py --revision 2026-07-28 --transport stdio" in text
    assert "fixture_server.py --revision 2024-11-05 --transport stdio" in text


FIXED_TIMESTAMP = "2026-07-28T00:00:00Z"
CAPPED_REVISION = "2025-11-25"


def _find_free_port() -> int:
    """Discover a free loopback TCP port (socket bind trick)."""
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def test_current_revision_four_operations_in_process() -> None:
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION, fixed_timestamp=FIXED_TIMESTAMP)
    from mcp import Client

    client = Client(server, mode="auto")
    # Act
    observed: dict = {}

    async def _body() -> None:
        async with client:
            observed["tools"] = await client.list_tools()
            observed["call"] = await client.call_tool("echo_tool", {"text": "hello"})
            observed["resources"] = await client.list_resources()
            observed["read"] = await client.read_resource("fixture://info")

    run_async(_body)
    # Assert
    assert [t.name for t in observed["tools"].tools] == ["echo_tool"]
    call = observed["call"]
    assert call.is_error is False
    assert call.structured_content == {"echo": "hello", "length": 5, "timestamp": FIXED_TIMESTAMP}
    assert any("Echo: hello" in b.text for b in call.content)
    assert [str(r.uri) for r in observed["resources"].resources] == ["fixture://info"]
    payload = json.loads(observed["read"].contents[0].text)
    assert payload["server"] == "taketurn-mcp-fixture-server"
    assert payload["target_revision"] == CURRENT_REVISION


def test_echo_tool_call_dual_argument_support() -> None:
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION, fixed_timestamp=FIXED_TIMESTAMP)
    from mcp import Client

    client = Client(server, mode="auto")
    # Act
    observed: dict = {}

    async def _body() -> None:
        async with client:
            observed["via_text"] = await client.call_tool("echo_tool", {"text": "msg_via_text"})
            observed["via_message"] = await client.call_tool("echo", {"message": "msg_via_message"})

    run_async(_body)
    # Assert
    assert observed["via_text"].is_error is False
    assert observed["via_text"].structured_content["echo"] == "msg_via_text"
    assert observed["via_message"].is_error is False
    assert observed["via_message"].structured_content["echo"] == "msg_via_message"


def _wait_for_port(host: str, port: int, timeout_s: float = 10.0) -> None:
    """Poll until a loopback TCP port accepts connections (bounded, no fixed sleep)."""
    import socket
    import time

    deadline = time.monotonic() + timeout_s
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except Exception as exc:  # noqa: BLE001 - readiness polling retries any failure
            last_error = exc
            time.sleep(0.1)
    raise AssertionError(f"streamable-http fixture not ready on {host}:{port}: {last_error}")


def test_transport_parity_stdio_and_streamable_http() -> None:
    # Arrange
    import subprocess
    import sys

    fs = load_fixture_server()
    import inspect

    assert "fixed_timestamp" in inspect.signature(fs.create_fixture_server).parameters
    assert hasattr(fs, "parse_arguments")
    port = _find_free_port()
    script = str(FIXTURE_PATH)
    http_proc = None
    try:
        # Act
        http_proc = subprocess.Popen(
            [
                sys.executable,
                "-u",
                script,
                "--revision",
                CURRENT_REVISION,
                "--transport",
                "streamable-http",
                "--port",
                str(port),
                "--fixed-timestamp",
                FIXED_TIMESTAMP,
            ],
            # TD-604: DEVNULL avoids PIPE-buffer deadlock; early-exit output unavailable here.
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _wait_for_port("127.0.0.1", port, timeout_s=10.0)
        assert http_proc.poll() is None, "http fixture exited early (missing CLI flags?)"
        observed: dict = {}

        async def _body() -> None:
            from mcp.client.session import ClientSession
            from mcp.client.stdio import StdioServerParameters, stdio_client
            from mcp.client.streamable_http import streamable_http_client

            stdio_params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-u",
                    script,
                    "--revision",
                    CURRENT_REVISION,
                    "--transport",
                    "stdio",
                    "--fixed-timestamp",
                    FIXED_TIMESTAMP,
                ],
            )
            async with stdio_client(stdio_params) as (stdio_read, stdio_write):
                async with ClientSession(stdio_read, stdio_write) as stdio_session:
                    await stdio_session.initialize()
                    observed["stdio_tools"] = await stdio_session.list_tools()
                    observed["stdio_call"] = await stdio_session.call_tool(
                        "echo_tool", {"text": "parity"}
                    )
                    observed["stdio_resources"] = await stdio_session.list_resources()
                    observed["stdio_read"] = await stdio_session.read_resource("fixture://info")
            async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (
                http_read,
                http_write,
            ):
                async with ClientSession(http_read, http_write) as http_session:
                    await http_session.initialize()
                    observed["http_tools"] = await http_session.list_tools()
                    observed["http_call"] = await http_session.call_tool(
                        "echo_tool", {"text": "parity"}
                    )
                    observed["http_resources"] = await http_session.list_resources()
                    observed["http_read"] = await http_session.read_resource("fixture://info")

        run_async(_body)
        # Assert
        stdio_tools = observed["stdio_tools"].tools
        http_tools = observed["http_tools"].tools
        assert [t.name for t in stdio_tools] == [t.name for t in http_tools] == ["echo_tool"]
        assert [t.input_schema for t in stdio_tools] == [t.input_schema for t in http_tools]
        stdio_call = observed["stdio_call"]
        http_call = observed["http_call"]
        assert stdio_call.is_error is False and http_call.is_error is False
        assert [b.text for b in stdio_call.content] == [b.text for b in http_call.content]
        assert stdio_call.structured_content == http_call.structured_content
        assert stdio_call.structured_content == {
            "echo": "parity",
            "timestamp": FIXED_TIMESTAMP,
            "length": 6,
        }
        stdio_resources = observed["stdio_resources"].resources
        http_resources = observed["http_resources"].resources
        assert (
            [str(r.uri) for r in stdio_resources]
            == [str(r.uri) for r in http_resources]
            == ["fixture://info"]
        )
        assert [r.name for r in stdio_resources] == [r.name for r in http_resources]
        assert [c.text for c in observed["stdio_read"].contents] == [
            c.text for c in observed["http_read"].contents
        ]
        payload = json.loads(observed["stdio_read"].contents[0].text)
        assert payload["server"] == "taketurn-mcp-fixture-server"
        assert payload["target_revision"] == CURRENT_REVISION
    finally:
        for proc in (http_proc,):
            if proc is not None:
                try:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except Exception:  # noqa: BLE001 - terminate timed out; fall through to kill
                        proc.kill()
                        proc.wait(timeout=3.0)
                except Exception:  # noqa: BLE001 - teardown must never fail the suite
                    try:
                        proc.kill()
                        proc.wait(timeout=3.0)
                    except Exception:  # noqa: BLE001 - last-resort reap; process may be gone
                        pass


def test_unadvertised_capability_variant_resources_omitted() -> None:
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION, unadvertised_capability="resources")
    from mcp import Client

    client = Client(server, mode="auto")
    # Act
    observed: dict = {}

    async def _body() -> None:
        async with client:
            observed["resources"] = await client.list_resources()
            observed["tools"] = await client.list_tools()
            observed["call"] = await client.call_tool("echo_tool", {"text": "hi"})
            try:
                observed["read"] = await client.read_resource("fixture://info")
            except Exception as exc:  # noqa: BLE001 - red-phase expects refusal
                observed["read_error"] = exc

    run_async(_body)
    # Assert
    assert list(observed["resources"].resources) == []
    assert "read_error" in observed
    assert [t.name for t in observed["tools"].tools] == ["echo_tool"]
    assert observed["call"].is_error is False


def test_unadvertised_capability_variant_tools_omitted() -> None:
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION, unadvertised_capability="tools")
    from mcp import Client

    client = Client(server, mode="auto")
    # Act
    observed: dict = {}

    async def _body() -> None:
        async with client:
            observed["tools"] = await client.list_tools()
            observed["call"] = await client.call_tool("echo_tool", {})
            observed["resources"] = await client.list_resources()
            observed["read"] = await client.read_resource("fixture://info")

    run_async(_body)
    # Assert
    assert list(observed["tools"].tools) == []
    assert observed["call"].is_error is True
    assert [str(r.uri) for r in observed["resources"].resources] == ["fixture://info"]
    payload = json.loads(observed["read"].contents[0].text)
    assert payload["server"] == "taketurn-mcp-fixture-server"


def test_capped_revision_negotiation_2025_11_25() -> None:
    # Arrange
    fs = load_fixture_server()
    import inspect

    assert CAPPED_REVISION in fs.ALLOWED_REVISIONS
    assert "fixed_timestamp" in inspect.signature(fs.create_fixture_server).parameters
    server = fs.create_fixture_server(CAPPED_REVISION)
    from mcp import Client

    client = Client(server, mode="legacy")

    # Act
    async def _body() -> str:
        async with client:
            return client.protocol_version

    revision = run_async(_body)
    # Assert
    assert revision == CAPPED_REVISION


def test_unknown_resource_uri_raises_error() -> None:
    # Arrange
    fs = load_fixture_server()
    server = fs.create_fixture_server(CURRENT_REVISION)
    from mcp import Client

    client = Client(server, mode="auto")
    # Act
    observed: dict = {}

    async def _body() -> None:
        async with client:
            try:
                await client.read_resource("fixture://nonexistent")
            except Exception as exc:  # noqa: BLE001 - error surface varies
                observed["error"] = exc

    run_async(_body)
    # Assert
    assert "error" in observed
    assert "Unknown resource URI: fixture://nonexistent" in str(observed["error"])


def test_cli_argument_parsing_extended() -> None:
    # Arrange
    fs = load_fixture_server()
    argv = [
        "--revision",
        CURRENT_REVISION,
        "--unadvertised-capability",
        "resources",
        "--fixed-timestamp",
        "2026-07-28T12:00:00Z",
    ]
    # Act
    ns = fs.parse_arguments(argv)
    # Assert
    assert ns.unadvertised_capability == "resources"
    assert ns.fixed_timestamp == "2026-07-28T12:00:00Z"
