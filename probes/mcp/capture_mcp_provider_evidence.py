"""Live MCP provider evidence capture (Phase 5 Sprint 2 Task 3).

Drives the pinned mcp SDK directly against the loopback fixture server over
both transports (Streamable HTTP + stdio), verifies the four operations
(list_tools, call_tool, list_resources, read_resource), and writes the two
committed evidence JSONs consumed by TEST 7/8.

Standalone per ADR-013: imports only stdlib and the pinned mcp SDK; the
fixture server is spawned as a subprocess and never imported.

Usage: python probes/mcp/capture_mcp_provider_evidence.py
"""

# CHANGELOG:
# - Phase 5 Sprint 2 Task 3: Created live MCP provider evidence capture (M2).
# - Phase 6 Sprint 2 Task 10: TD-518 seam helper single-sourced from
#   probes/spikes/_contract; TD-519 semantic skip-guard added to the write path.

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any

import anyio

from mcp.client import stdio as _stdio
from mcp.client import streamable_http as _http
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters

if __name__ == "__main__" and __package__ in (None, ""):
    _probe_file = Path(__file__).resolve()
    _script_repo_root = _probe_file.parent.parent.parent
    if str(_script_repo_root) not in sys.path:
        sys.path.insert(0, str(_script_repo_root))

from probes.spikes._contract import get_evidence_timestamp  # noqa: E402

CURRENT_REVISION = "2026-07-28"
OPS = ["list_tools", "call_tool", "list_resources", "read_resource"]
ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "probes" / "mcp" / "fixture_server.py"
REPORTS = ROOT / "probes" / "spikes" / "reports"
HTTP_PATH = REPORTS / "mcp_provider_live_streamable_http.json"
STDIO_PATH = REPORTS / "mcp_provider_live_stdio.json"
_PROBE_TIMEOUT_S = 15.0


_SEAM_HTTP_ENDPOINT = "http://127.0.0.1:<port>/mcp"


def _seam_active() -> bool:
    val = os.environ.get("TAKETURN_EVIDENCE_TIMESTAMP")
    return val is not None and bool(val.strip())


def _normalize_command(command: list[str]) -> list[str]:
    """Normalize volatile command paths under the seam; live otherwise."""
    if not _seam_active():
        return list(command)
    normalized = list(command)
    if normalized:
        normalized[0] = "python"
    for index, part in enumerate(normalized):
        if "fixture_server.py" in str(part):
            normalized[index] = "probes/mcp/fixture_server.py"
    return normalized


def _normalize_endpoint(endpoint: str) -> str:
    """Normalize the ephemeral HTTP port under the seam; live otherwise."""
    if not _seam_active():
        return endpoint
    import re as _re

    return _re.sub(r"http://127\.0\.0\.1:\d+/mcp", _SEAM_HTTP_ENDPOINT, endpoint)


def _canonical(value: Any) -> str:
    """Render a value in canonical JSON form for fingerprinting."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _fingerprint_v1(payload: Any) -> str:
    """ADR-507 v1 fingerprint replica: sha256 over canonical JSON."""
    return "sha256:" + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _dump(value: Any) -> Any:
    """Convert SDK models to JSON-serializable structures."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _dump(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_dump(v) for v in value]
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return _dump(dump(mode="json"))
        except Exception:
            pass
    try:
        return str(value)
    except Exception:
        return repr(value)


def _session_revision(session: Any) -> str | None:
    """Read the negotiated revision from a live SDK session, defensively."""
    for attr in ("protocol_version", "_protocol_version", "revision", "_revision"):
        try:
            value = getattr(session, attr)
        except Exception:
            continue
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if isinstance(value, str) and value:
            return value
    return None


def _text_blocks(result: Any) -> str:
    """Join text content blocks from a call_tool result."""
    parts: list[str] = []
    content = getattr(result, "content", [])
    for block in content if isinstance(content, (list, tuple)) else []:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
    return " ".join(parts)


async def _verify_four_operations(session: ClientSession) -> dict[str, str]:
    """Run the four operations on a live session; return name->fingerprint map."""
    fingerprints: dict[str, str] = {}
    tools_result = await session.list_tools()
    tools = list(getattr(tools_result, "tools", []))
    assert tools, "expected at least one tool from fixture server"
    fingerprints["list_tools"] = ";".join(
        sorted(
            _fingerprint_v1({"name": t.name, "inputSchema": _dump(t.inputSchema)}) for t in tools
        )
    )
    call_result = await session.call_tool("echo_tool", {"message": "TakeTurn evidence"})
    text = _text_blocks(call_result)
    assert "TakeTurn evidence" in text, f"echo mismatch: {text!r}"
    fingerprints["call_tool"] = str(len(text))
    resources_result = await session.list_resources()
    resources = list(getattr(resources_result, "resources", []))
    assert resources, "expected at least one resource from fixture server"
    fingerprints["list_resources"] = ";".join(
        sorted(
            _fingerprint_v1({"uri": str(r.uri), "name": r.name, "mimeType": r.mimeType})
            for r in resources
        )
    )
    read_result = await session.read_resource("fixture://info")
    contents = list(getattr(read_result, "contents", []))
    assert contents, "expected resource contents from fixture server"
    resource_text = str(getattr(contents[0], "text", ""))
    assert "taketurn-mcp-fixture-server" in resource_text, f"resource mismatch: {resource_text!r}"
    fingerprints["read_resource"] = str(len(resource_text))
    return fingerprints


def _free_port() -> int:
    """Return an available loopback TCP port.

    Returns:
        Free port number bound momentarily on 127.0.0.1.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


async def _wait_http_ready(host: str, port: int, timeout_s: float = 10.0) -> bool:
    """Poll until the Streamable HTTP fixture accepts connections."""
    start = time.monotonic()
    while time.monotonic() - start < timeout_s:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except Exception:
            await asyncio.sleep(0.1)
    return False


async def _capture_http() -> dict[str, object]:
    """Capture live evidence over Streamable HTTP against the loopback fixture.

    Returns:
        Evidence mapping with provider, transport, endpoint, revision,
        verified operations, fingerprints, and timestamp.
    """
    subprocess = __import__("subprocess")
    port = _free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-u",
            str(FIXTURE),
            "--revision",
            CURRENT_REVISION,
            "--transport",
            "streamable-http",
            "--port",
            str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        ready = await _wait_http_ready("127.0.0.1", port)
        assert ready, "streamable-http fixture did not become ready"
        url = f"http://127.0.0.1:{port}/mcp"
        with anyio.fail_after(_PROBE_TIMEOUT_S):
            async with _http.streamable_http_client(url=url) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    revision = _session_revision(session)
                    assert revision == CURRENT_REVISION, f"revision mismatch: {revision!r}"
                    fps = await _verify_four_operations(session)
        return {
            "provider": "mcp",
            "transport": "streamable-http",
            "endpoint": _normalize_endpoint(url),
            "handshake_revision": CURRENT_REVISION,
            "operations_verified": list(OPS),
            "fingerprints_v1": fps,
            "timestamp": get_evidence_timestamp(),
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
    """Capture live evidence over stdio against the loopback fixture.

    Returns:
        Evidence mapping with provider, transport, command, revision,
        verified operations, fingerprints, and timestamp.
    """
    command = [
        sys.executable,
        "-u",
        str(FIXTURE),
        "--revision",
        CURRENT_REVISION,
        "--transport",
        "stdio",
    ]
    params = StdioServerParameters(command=command[0], args=command[1:])
    with anyio.fail_after(_PROBE_TIMEOUT_S * 2):
        async with _stdio.stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                revision = _session_revision(session)
                assert revision == CURRENT_REVISION, f"revision mismatch: {revision!r}"
                fps = await _verify_four_operations(session)
    return {
        "provider": "mcp",
        "transport": "stdio",
        "command": _normalize_command(list(command)),
        "handshake_revision": CURRENT_REVISION,
        "operations_verified": list(OPS),
        "fingerprints_v1": fps,
        "timestamp": get_evidence_timestamp(),
    }


def parse_arguments(args: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for the evidence capture probe."""
    parser = argparse.ArgumentParser(description="Capture live MCP provider evidence.")
    parser.add_argument(
        "--server-script",
        default=str(FIXTURE),
        help="Path to the loopback fixture server script",
    )
    return parser.parse_args(args)


def _write_if_changed(path: Path, data: dict[str, Any]) -> None:
    """Write evidence JSON only when content differs from the committed file.

    TD-519: semantic skip-guard matching the other three evidence writers.
    Compares the serialized payload while ignoring nothing — the timestamp
    seam already makes re-runs deterministic — so live re-runs with
    identical evidence do not churn committed bytes.

    Args:
        path: Destination evidence JSON file to create or update.
        data: Serializable evidence payload to compare and write.
    """
    new_text = json.dumps(data, indent=2) + "\n"
    if path.is_file() and path.read_text(encoding="utf-8") == new_text:
        print(f"unchanged, skipped {path}")
        return
    path.write_text(new_text, encoding="utf-8")
    print(f"wrote {path}")


async def _main_async() -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    http_data = await _capture_http()
    _write_if_changed(HTTP_PATH, http_data)
    stdio_data = await _capture_stdio()
    _write_if_changed(STDIO_PATH, stdio_data)
    assert http_data["handshake_revision"] == CURRENT_REVISION
    assert stdio_data["handshake_revision"] == CURRENT_REVISION
    return 0


def main(cli_args: list[str] | None = None) -> int:
    """Capture live evidence over both transports and write both JSONs."""
    _ = parse_arguments(cli_args)
    return asyncio.run(_main_async())


if __name__ == "__main__":
    raise SystemExit(main())
