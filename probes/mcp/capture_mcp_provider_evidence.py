"""Live MCP provider evidence capture (Phase 5 Sprint 2 Task 3).

Drives the real McpProvider against the loopback fixture server over both
transports (Streamable HTTP + stdio), verifies the four operations
(list_tools, call_tool, list_resources, read_resource), and writes the two
committed evidence JSONs consumed by TEST 7/8.

Usage: python probes/mcp/capture_mcp_provider_evidence.py
"""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CURRENT_REVISION = "2026-07-28"
OPS = ["list_tools", "call_tool", "list_resources", "read_resource"]
ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "probes" / "mcp" / "fixture_server.py"
REPORTS = ROOT / "probes" / "spikes" / "reports"
HTTP_PATH = REPORTS / "mcp_provider_live_streamable_http.json"
STDIO_PATH = REPORTS / "mcp_provider_live_stdio.json"


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _wait_port(host: str, port: int, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except Exception as exc:
            last = exc
            time.sleep(0.1)
    raise RuntimeError(f"fixture not ready on {host}:{port}: {last}")


async def _verify_four_operations(provider: object) -> dict[str, str]:
    """Run the four operations via McpProvider; return name->fingerprint map."""
    fingerprints: dict[str, str] = {}
    tools = await provider.list_tools(timeout_ms=10000)  # type: ignore[union-attr]
    fingerprints["list_tools"] = ";".join(sorted(t.fingerprint for t in tools))
    result = await provider.call_tool(  # type: ignore[union-attr]
        name="echo_tool", arguments={"message": "TakeTurn evidence"}, timeout_ms=10000
    )
    text = " ".join(b.text for b in result.content)
    assert "TakeTurn evidence" in text, f"echo mismatch: {text!r}"
    fingerprints["call_tool"] = str(len(text))
    resources = await provider.list_resources(timeout_ms=10000)  # type: ignore[union-attr]
    fingerprints["list_resources"] = ";".join(sorted(r.fingerprint for r in resources))
    content = await provider.read_resource(uri="fixture://info", timeout_ms=10000)  # type: ignore[union-attr]
    assert "taketurn-mcp-fixture-server" in content.text, f"resource mismatch: {content.text!r}"
    fingerprints["read_resource"] = str(len(content.text))
    return fingerprints


async def _capture_http() -> dict[str, object]:
    from taketurn.instrument.models import HttpEndpoint
    from taketurn.instrument.providers.mcp import McpProvider

    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-u", str(FIXTURE), "--revision", CURRENT_REVISION,
         "--transport", "streamable-http", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        await asyncio.to_thread(_wait_port, "127.0.0.1", port)
        endpoint = HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp", allow_remote=False)
        provider = McpProvider(endpoint=endpoint)
        handshake = await provider.connect(timeout_ms=15000)
        try:
            fps = await _verify_four_operations(provider)
        finally:
            await provider.close()
        return {
            "provider": "mcp",
            "transport": "streamable-http",
            "endpoint": endpoint.url,
            "handshake_revision": handshake.protocol_version,
            "operations_verified": list(OPS),
            "fingerprints_v1": fps,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


async def _capture_stdio() -> dict[str, object]:
    from taketurn.instrument.models import StdioEndpoint
    from taketurn.instrument.providers.mcp import McpProvider

    command = (sys.executable, "-u", str(FIXTURE), "--revision", CURRENT_REVISION, "--transport", "stdio")
    endpoint = StdioEndpoint(command=command)
    provider = McpProvider(endpoint=endpoint)
    handshake = await provider.connect(timeout_ms=15000)
    try:
        fps = await _verify_four_operations(provider)
    finally:
        await provider.close()
    return {
        "provider": "mcp",
        "transport": "stdio",
        "command": list(command),
        "handshake_revision": handshake.protocol_version,
        "operations_verified": list(OPS),
        "fingerprints_v1": fps,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def _main_async() -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    http_data = await _capture_http()
    HTTP_PATH.write_text(json.dumps(http_data, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {HTTP_PATH}")
    stdio_data = await _capture_stdio()
    STDIO_PATH.write_text(json.dumps(stdio_data, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {STDIO_PATH}")
    assert http_data["handshake_revision"] == CURRENT_REVISION
    assert stdio_data["handshake_revision"] == CURRENT_REVISION
    return 0


def main() -> int:
    """Capture live evidence over both transports and write both JSONs."""
    return asyncio.run(_main_async())


if __name__ == "__main__":
    raise SystemExit(main())
