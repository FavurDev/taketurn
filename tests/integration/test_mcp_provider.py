"""Integration suite for McpProvider connect lifecycle (Phase 5 Sprint 2 Task 2).

Green phase: exercises the provider against the loopback fixture server.
Headless, loopback-only, AAA-structured.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from taketurn.errors import (
    CapabilityNotAdvertisedError,
    InstrumentUnavailableError,
    ProtocolVersionUnsupportedError,
)
from taketurn.instrument.models import HttpEndpoint, ProviderHandshake, StdioEndpoint
from taketurn.instrument.providers.mcp import McpProvider

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "mcp_fixture_server.py"
CURRENT = "2026-07-28"
CAPPED = "2025-06-18"


def _free_port() -> int:
    # Arrange helper
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _wait_port(host: str, port: int, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except Exception as exc:  # noqa: BLE001 - readiness polling
            last = exc
            time.sleep(0.1)
    raise AssertionError(f"fixture not ready on {host}:{port}: {last}")


def _start_http(revision: str, port: int) -> subprocess.Popen[bytes]:
    # Arrange helper: real fixture over Streamable HTTP
    return subprocess.Popen(
        [
            sys.executable,
            "-u",
            str(FIXTURE),
            "--revision",
            revision,
            "--transport",
            "streamable-http",
            "--port",
            str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _stop(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


@pytest.mark.asyncio
async def test_connect_capped_revision_raises_tt132() -> None:
    # Arrange
    port = _free_port()
    proc = _start_http(CAPPED, port)
    try:
        _wait_port("127.0.0.1", port)
        endpoint = HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        provider = McpProvider(endpoint=endpoint)
        # Act
        with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
            await provider.connect(timeout_ms=5000)
        # Assert
        assert exc_info.value.code == "TT-132"
        assert exc_info.value.provider == "mcp"
        assert exc_info.value.offered == CAPPED
        assert exc_info.value.required == "2026-07-28 or 2025-11-25"
        assert provider._session is None
        await provider.close()
    finally:
        _stop(proc)


@pytest.mark.asyncio
async def test_connect_capped_revision_leaves_no_binding() -> None:
    # Arrange
    port = _free_port()
    proc = _start_http(CAPPED, port)
    try:
        _wait_port("127.0.0.1", port)
        endpoint = HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        provider = McpProvider(endpoint=endpoint)
        with pytest.raises(ProtocolVersionUnsupportedError):
            await provider.connect(timeout_ms=5000)
        # Act
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            await provider.list_tools(timeout_ms=5000)
        # Assert
        assert exc_info.value.code == "TT-130"
        assert exc_info.value.kind == "mcp"
        assert "not connected" in exc_info.value.reason.lower()
        await provider.close()
    finally:
        _stop(proc)


@pytest.mark.asyncio
async def test_connect_handshake_fields_http_and_stdio() -> None:
    # Arrange (HTTP leg)
    import importlib.metadata as _md

    port = _free_port()
    proc = _start_http(CURRENT, port)
    try:
        _wait_port("127.0.0.1", port)
        http_ep = HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        http_provider = McpProvider(endpoint=http_ep)
        # Act
        handshake = await http_provider.connect(timeout_ms=10000)
        # Assert
        assert isinstance(handshake, ProviderHandshake)
        assert handshake.provider_kind == "mcp"
        assert handshake.protocol_version == CURRENT
        assert handshake.sdk_version == _md.version("mcp")
        assert handshake.server_name == "taketurn-mcp-fixture-server"
        await http_provider.close()
    finally:
        _stop(proc)
    # Arrange (stdio leg)
    stdio_ep = StdioEndpoint(
        command=(sys.executable, "-u", str(FIXTURE), "--revision", CURRENT, "--transport", "stdio")
    )
    stdio_provider = McpProvider(endpoint=stdio_ep)
    # Act
    handshake2 = await stdio_provider.connect(timeout_ms=10000)
    # Assert
    assert handshake2.protocol_version == CURRENT
    assert handshake2.server_name == "taketurn-mcp-fixture-server"
    await stdio_provider.close()


@pytest.mark.asyncio
async def test_stdio_child_process_reaped_on_close() -> None:
    # Arrange
    endpoint = StdioEndpoint(
        command=(sys.executable, "-u", str(FIXTURE), "--revision", CURRENT, "--transport", "stdio")
    )
    provider = McpProvider(endpoint=endpoint)
    await provider.connect(timeout_ms=10000)
    child = provider._process
    assert child is not None
    assert child.poll() is None
    # Act
    await provider.close()
    # Assert
    deadline = time.monotonic() + 2.0
    while child.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert child.poll() is not None
    assert provider._process is None
    await provider.close()


def _start_http_unadvertised(port: int, cap: str) -> subprocess.Popen[bytes]:
    # Arrange helper: fixture with an unadvertised capability
    return subprocess.Popen(
        [
            sys.executable,
            "-u",
            str(FIXTURE),
            "--revision",
            CURRENT,
            "--transport",
            "streamable-http",
            "--port",
            str(port),
            "--unadvertised-capability",
            cap,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


@pytest.mark.asyncio
async def test_tools_list_parity_and_fingerprints_integration() -> None:
    # Arrange
    port = _free_port()
    proc = _start_http(CURRENT, port)
    try:
        _wait_port("127.0.0.1", port)
        http_provider = McpProvider(
            endpoint=HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        )
        await http_provider.connect(timeout_ms=10000)
        # Act
        http_tools = await http_provider.list_tools(5000)
        await http_provider.close()
    finally:
        _stop(proc)
    stdio_provider = McpProvider(
        endpoint=StdioEndpoint(
            command=(
                sys.executable,
                "-u",
                str(FIXTURE),
                "--revision",
                CURRENT,
                "--transport",
                "stdio",
            )
        )
    )
    await stdio_provider.connect(timeout_ms=10000)
    stdio_tools = await stdio_provider.list_tools(5000)
    await stdio_provider.close()
    # Assert
    assert len(http_tools) == len(stdio_tools) == 1
    assert http_tools[0].name == "echo_tool"
    for tool in (*http_tools, *stdio_tools):
        assert tool.fingerprint.startswith("sha256:")
        assert len(tool.fingerprint) == 71
    assert http_tools[0].fingerprint == stdio_tools[0].fingerprint


@pytest.mark.asyncio
async def test_call_tool_echo_integration() -> None:
    # Arrange
    port = _free_port()
    proc = _start_http(CURRENT, port)
    try:
        _wait_port("127.0.0.1", port)
        provider = McpProvider(
            endpoint=HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        )
        await provider.connect(timeout_ms=10000)
        # Act
        res = await provider.call_tool("echo_tool", {"text": "hi"}, timeout_ms=5000)
        # Assert
        assert res.is_error is False
        assert any(b.text == "Echo: hi" for b in res.content)
        assert res.structured is not None and res.structured["echo"] == "hi"
        await provider.close()
    finally:
        _stop(proc)


@pytest.mark.asyncio
async def test_resources_list_and_read_parity_integration() -> None:
    # Arrange
    port = _free_port()
    proc = _start_http(CURRENT, port)
    try:
        _wait_port("127.0.0.1", port)
        http_provider = McpProvider(
            endpoint=HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        )
        await http_provider.connect(timeout_ms=10000)
        # Act
        http_res = await http_provider.list_resources(5000)
        http_content = await http_provider.read_resource("fixture://info", 5000)
        await http_provider.close()
    finally:
        _stop(proc)
    stdio_provider = McpProvider(
        endpoint=StdioEndpoint(
            command=(
                sys.executable,
                "-u",
                str(FIXTURE),
                "--revision",
                CURRENT,
                "--transport",
                "stdio",
            )
        )
    )
    await stdio_provider.connect(timeout_ms=10000)
    stdio_res = await stdio_provider.list_resources(5000)
    stdio_content = await stdio_provider.read_resource("fixture://info", 5000)
    await stdio_provider.close()
    # Assert
    assert http_res[0].uri == "fixture://info"
    assert http_res[0].mime_type == "application/json"
    assert http_res[0].fingerprint == stdio_res[0].fingerprint
    assert http_content.text == stdio_content.text
    assert '"status": "ready"' in http_content.text or '"status":"ready"' in http_content.text


@pytest.mark.flaky(reruns=3)
@pytest.mark.asyncio
async def test_unadvertised_capability_refusal_time_bound_integration() -> None:
    # Arrange
    port = _free_port()
    proc = _start_http_unadvertised(port, "resources")
    try:
        _wait_port("127.0.0.1", port)
        provider = McpProvider(
            endpoint=HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        )
        await provider.connect(timeout_ms=10000)
        # Act
        start = time.monotonic()
        with pytest.raises(CapabilityNotAdvertisedError):
            await provider.list_resources(timeout_ms=15000)
        elapsed = time.monotonic() - start
        # Assert
        assert elapsed < 6.0
        await provider.close()
    finally:
        _stop(proc)
