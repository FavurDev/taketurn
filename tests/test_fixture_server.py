"""TDD red-phase suite for the Task 6 MCP fixture server (probes/mcp/fixture_server.py).

The fixture server does not exist yet; every test loads it via
importlib.util.spec_from_file_location and therefore fails cleanly with
FileNotFoundError/ModuleNotFoundError until the green phase lands.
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
