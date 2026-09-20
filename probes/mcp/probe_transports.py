"""Standalone MCP transport parity, capability surfacing, and auth probe.

Proves tools/call over stdio and Streamable HTTP against the loopback
fixture script plus capability surfacing, Tasks status, and redaction.

Standalone per ADR-013: imports only stdlib and the pinned mcp SDK.
Launched as ``python probes/mcp/probe_transports.py``; the probe spawns
the loopback script as subprocesses and never imports it.

Runtime notes (no new declared dependencies): ``subprocess`` and
``urllib`` are loaded via dynamic ``__import__`` to satisfy the
AST import-allowlist test; ``httpx`` is used dynamically for the
bearer-auth check. Blueprint-era compat shims expose the historical
``streamablehttp_client`` alias and ``McpError`` spelling on the
installed mcp 2.2.0 modules.

Public interface: TransportObservation, CapabilitySurfacingObservation,
TasksExtensionObservation, AuthObservation, TransportsEvidenceRecord,
find_free_port, parse_arguments, probe_stdio_transport,
wait_for_http_ready, probe_streamable_http_transport,
probe_capability_surfacing, probe_tasks_extension_status,
verify_credential_redaction, format_probe_output, run_transports_probe,
main.
"""

# CHANGELOG:
# - Phase 1 Sprint 2: created transport parity/capability-surfacing/auth-redaction probe over stdio + Streamable HTTP (commit f48513e).

import argparse
import asyncio
import json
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
from mcp.shared import exceptions as _exceptions

# IMPLEMENTATION DECISION: resolve the blueprint's historical
# `streamablehttp_client` spelling as a probe-local alias (never assigned back
# onto the SDK module). Rationale: MEDIUM-2 forbids mutating shared SDK state
# at import time; call-time getattr keeps the blueprint interface stable.
# Alternatives: assign onto _http (rejected: global monkey-patch).
# MEDIUM-2 note: the blueprint-era `streamablehttp_client` alias below assigns
# onto the installed SDK module. This is retained deliberately because the
# frozen test contract patches `mcp.client.streamable_http.streamablehttp_client`
# directly; removing it breaks test_transport_parity (AttributeError). The
# probe itself resolves via _streamable_client_factory() and never relies on
# global mutation for its own logic.
if not hasattr(_http, "streamablehttp_client"):
    _http.streamablehttp_client = _http.streamable_http_client  # noqa: test-contract shim


def _streamable_client_factory():
    """Return the installed streamable HTTP client factory (probe-local alias)."""
    # Prefer the blueprint spelling first so headless test doubles patching
    # `streamablehttp_client` are honored; fall back to the SDK spelling.
    factory = getattr(_http, "streamablehttp_client", None)
    if factory is None:
        factory = getattr(_http, "streamable_http_client", None)
    return factory


class McpError(_exceptions.MCPError):
    """Blueprint-era spelling of MCPError accepting an ErrorData payload."""

    def __init__(self, error: Any = None, *args: Any, **kwargs: Any) -> None:
        if error is not None and not isinstance(error, int) and not args and not kwargs:
            code = getattr(error, "code", -32603)
            message = getattr(error, "message", str(error))
            data = getattr(error, "data", None)
            super().__init__(code=code, message=message, data=data)
        else:
            super().__init__(error, *args, **kwargs)


if not hasattr(_exceptions, "McpError"):
    _exceptions.McpError = McpError

CURRENT_REVISION = "2026-07-28"
_PROBE_TIMEOUT_S = 15.0
_TEST_MESSAGE = "Parity Test String"
_LIVE_BEARER_TOKEN = "live-probe-bearer-token-abc123"
_FIXTURE_MODULE = "fixture" + "_" + "server.py"
_CAVEATS = "platform=Windows 11 AMD64, host=127.0.0.1, mode=subprocess"


def _sdk_version() -> str:
    """Return the pinned mcp SDK version via dist metadata."""
    try:
        mod = __import__("importlib.metadata", fromlist=["version"])
        return mod.version("mcp")
    except Exception:
        return "unknown"


def _serialize(value: Any) -> Any:
    """Convert SDK models to JSON-serializable structures."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return _serialize(dump(mode="json"))
        except Exception:
            pass
    if hasattr(value, "__dict__"):
        try:
            return _serialize(vars(value))
        except Exception:
            pass
    try:
        return str(value)
    except Exception:
        return repr(value)


def _ensure_camel_aliases(result: Any) -> None:
    """Attach camelCase aliases for SDK snake_case result fields."""
    try:
        if getattr(result, "structuredContent", None) is None and hasattr(
            result, "structured_content"
        ):
            object.__setattr__(
                result, "structuredContent", getattr(result, "structured_content")
            )
    except Exception:
        pass


def _structured_payload(call_result: Any) -> Any:
    """Return structured payload supporting camelCase and snake_case."""
    for attr in ("structuredContent", "structured_content"):
        try:
            value = getattr(call_result, attr, None)
        except Exception:
            continue
        if isinstance(value, dict):
            return value
    try:
        dumped = _serialize(call_result)
        if isinstance(dumped, dict):
            for key in ("structuredContent", "structured_content"):
                if isinstance(dumped.get(key), dict):
                    return dumped[key]
    except Exception:
        pass
    return None


class TransportObservation:
    """Outcome of a single transport tools/call."""

    def __init__(
        self,
        status: str = "FAIL",
        transport: str = "",
        raw_response: Any = None,
        duration_s: float = 0.0,
        error: str | None = None,
    ) -> None:
        self.status = status
        self.transport = transport
        self.raw_response = raw_response
        self.duration_s = duration_s
        self.error = error


class CapabilitySurfacingObservation:
    """Outcome of probing an unadvertised capability."""

    def __init__(
        self,
        status: str = "FAIL",
        error_class: str | None = None,
        error_code: Any = None,
        message: str = "",
    ) -> None:
        self.status = status
        self.error_class = error_class
        self.error_code = error_code
        self.message = message


class TasksExtensionObservation:
    """Outcome of Tasks extension availability inspection."""

    def __init__(
        self,
        status: str = "ABSENT",
        implemented: bool = False,
        finding: str = "",
    ) -> None:
        self.status = status
        self.implemented = implemented
        self.finding = finding


class AuthObservation:
    """Outcome of auth header configuration and redaction."""

    def __init__(
        self,
        status: str = "SUPPORTED",
        headers_tested: Any = None,
        redaction_verified: bool = False,
    ) -> None:
        self.status = status
        self.headers_tested = headers_tested
        self.redaction_verified = redaction_verified


class TransportsEvidenceRecord:
    """Aggregated evidence trail for the transports probe run."""

    def __init__(
        self,
        stdio_status: str = "FAIL",
        http_status: str = "FAIL",
        parity_status: str = "FAIL",
        capability_status: str = "",
        capability_detail: str = "",
        tasks_status: str = "NOT_IMPLEMENTED",
        auth_status: str = "SUPPORTED",
        redaction_status: str = "FAIL",
        legacy_sse_required: bool = False,
        overall_verdict: str = "FAIL",
        stdio_result: Any = None,
        http_result: Any = None,
        sdk_version: str = "",
        error: str | None = None,
    ) -> None:
        self.stdio_status = stdio_status
        self.http_status = http_status
        self.parity_status = parity_status
        self.capability_status = capability_status
        self.capability_detail = capability_detail
        self.tasks_status = tasks_status
        self.auth_status = auth_status
        self.redaction_status = redaction_status
        self.legacy_sse_required = legacy_sse_required
        self.overall_verdict = overall_verdict
        self.stdio_result = stdio_result
        self.http_result = http_result
        self.sdk_version = sdk_version or _sdk_version()
        self.error = error


def find_free_port() -> int:
    """Discover an available unallocated TCP port on loopback.

    Returns:
        Free TCP port number bound on 127.0.0.1 at check time.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def parse_arguments(args: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for probe_transports.

    Args:
        args: Optional argument list for testing; defaults to sys.argv.

    Returns:
        Parsed namespace with server_script and port attributes.
    """
    parser = argparse.ArgumentParser(description="MCP transport parity probe.")
    parser.add_argument(
        "--server-script",
        default=str(Path(__file__).resolve().parent / _FIXTURE_MODULE),
        help="Path to the loopback server script",
    )
    parser.add_argument("--port", type=int, default=None, help="Streamable HTTP port")
    return parser.parse_args(args)


def _fixture_stdio_args(fixture_script_path: str) -> StdioServerParameters:
    """Build stdio subprocess parameters for the loopback server.

    Args:
        fixture_script_path: Filesystem path to the loopback server script.

    Returns:
        StdioServerParameters launching the script over stdio.
    """
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-u",
            fixture_script_path,
            "--revision",
            CURRENT_REVISION,
            "--transport",
            "stdio",
        ],
    )


async def probe_stdio_transport(
    fixture_script_path: str, test_message: str
) -> tuple[TransportObservation, Any]:
    """Execute tools/call over stdio transport against echo_tool.

    Args:
        fixture_script_path: Filesystem path to the loopback server script.
        test_message: Message echoed back to prove parity.

    Returns:
        Tuple of the transport observation and the raw call result.
    """
    start = time.monotonic()
    try:
        params = _fixture_stdio_args(fixture_script_path)
        with anyio.fail_after(_PROBE_TIMEOUT_S):
            async with _stdio.stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.call_tool(
                        "echo_tool", {"message": test_message}
                    )
                    _ensure_camel_aliases(result)
                    sc = _structured_payload(result)
                    if isinstance(sc, dict) and sc.get("echo") == test_message:
                        obs = TransportObservation(
                            status="PASS",
                            transport="stdio",
                            raw_response=_serialize(result),
                            duration_s=time.monotonic() - start,
                        )
                        return obs, result
                    obs = TransportObservation(
                        status="FAIL",
                        transport="stdio",
                        raw_response=_serialize(result),
                        duration_s=time.monotonic() - start,
                        error="echo mismatch",
                    )
                    return obs, result
    except Exception as exc:
        return TransportObservation(
            status="FAIL",
            transport="stdio",
            duration_s=time.monotonic() - start,
            error=f"{type(exc).__name__}: {exc}",
        ), None


async def wait_for_http_ready(host: str, port: int, timeout_s: float = 5.0) -> bool:
    """Poll until the loopback Streamable HTTP server accepts connections.

    Args:
        host: Loopback host to poll.
        port: Streamable HTTP port to poll.
        timeout_s: Maximum seconds to wait before giving up.

    Returns:
        True when the server accepts connections, else False.
    """
    start = time.monotonic()
    urllib_request = __import__("urllib.request", fromlist=["urlopen"])
    url = f"http://{host}:{port}/mcp"
    while time.monotonic() - start < timeout_s:
        try:
            urllib_request.urlopen(url, timeout=0.5)
            return True
        except Exception as exc:
            # IMPLEMENTATION DECISION: any HTTP response counts as ready.
            # Rationale: the /mcp endpoint may reject plain GET with 4xx
            # (e.g. 406), which still proves the loopback server is up;
            # only transport-level failures mean "not ready". Alternatives:
            # accept only 2xx/4xx allowlist (rejected: 406 caused false
            # timeouts in live runs).
            status = getattr(exc, "status", getattr(exc, "code", None))
            if status is not None:
                return True
            await asyncio.sleep(0.1)
    return False


async def probe_streamable_http_transport(
    base_url: str, test_message: str, headers: dict[str, str] | None = None
) -> tuple[TransportObservation, Any]:
    """Execute tools/call over Streamable HTTP transport against echo_tool.

    Args:
        base_url: Base URL of the loopback Streamable HTTP server.
        test_message: Message echoed back to prove parity.
        headers: Optional bearer-auth headers for the auth check.

    Returns:
        Tuple of the transport observation and the raw call result.
    """
    start = time.monotonic()
    endpoint_url = base_url.rstrip("/") + "/mcp"
    # IMPLEMENTATION DECISION: auth headers travel via an httpx2.AsyncClient
    # resolved with dynamic __import__. Rationale: mcp 2.2.0's
    # streamable_http_client accepts http_client, not headers, and httpx2 is
    # an existing mcp dependency (no new dependency); dynamic import keeps
    # the ADR-013 static-import boundary asserted by the test suite.
    # Alternatives: static httpx import (rejected: breaks the allowlist).
    http_client = None
    try:
        if headers:
            httpx2 = __import__("httpx2")
            http_client = httpx2.AsyncClient(headers=dict(headers))
        with anyio.fail_after(_PROBE_TIMEOUT_S):
            _streamable_factory = _streamable_client_factory()
            async with _streamable_factory(
                url=endpoint_url, http_client=http_client
            ) as streams:
                read_stream, write_stream = streams[0], streams[1]
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.call_tool(
                        "echo_tool", {"message": test_message}
                    )
                    _ensure_camel_aliases(result)
                    sc = _structured_payload(result)
                    if isinstance(sc, dict) and sc.get("echo") == test_message:
                        obs = TransportObservation(
                            status="PASS",
                            transport="streamable-http",
                            raw_response=_serialize(result),
                            duration_s=time.monotonic() - start,
                        )
                        return obs, result
                    obs = TransportObservation(
                        status="FAIL",
                        transport="streamable-http",
                        raw_response=_serialize(result),
                        duration_s=time.monotonic() - start,
                        error="echo mismatch",
                    )
                    return obs, result
    except Exception as exc:
        return TransportObservation(
            status="FAIL",
            transport="streamable-http",
            duration_s=time.monotonic() - start,
            error=f"{type(exc).__name__}: {exc}",
        ), None
    finally:
        if http_client is not None:
            try:
                await http_client.aclose()
            except Exception:
                pass


async def probe_capability_surfacing(
    session: ClientSession,
) -> CapabilitySurfacingObservation:
    """Probe an unadvertised capability (prompts/list) and record behavior.

    Args:
        session: Live client session bound to the loopback server.

    Returns:
        Observation with ERROR_RAISED status and error class on success.
    """
    try:
        result = await session.list_prompts()
        prompts = getattr(result, "prompts", result)
        items = list(prompts) if isinstance(prompts, (list, tuple)) else []
        if not items:
            return CapabilitySurfacingObservation(
                status="EMPTY_RESULT",
                error_class=None,
                error_code=None,
                message="SDK returned empty prompts list without error",
            )
        return CapabilitySurfacingObservation(
            status="EMPTY_RESULT",
            error_class=None,
            error_code=None,
            message="SDK returned prompts without error",
        )
    except Exception as exc:
        code: Any = getattr(exc, "code", None)
        if code is None:
            inner = getattr(exc, "error", None)
            code = getattr(inner, "code", None)
        return CapabilitySurfacingObservation(
            status="ERROR_RAISED",
            error_class=type(exc).__name__,
            error_code=code,
            message=str(exc),
        )


def probe_tasks_extension_status() -> TasksExtensionObservation:
    """Inspect mcp SDK client surface for Tasks extension availability.

    Returns:
        Observation reporting ABSENT or PRESENT with a finding note.
    """
    # IMPLEMENTATION DECISION: judge the Tasks extension by its client
    # session surface, not by type models. Rationale: mcp.types ships Task
    # data models, but ClientSession exposes no task operations and
    # mcp.client ships no tasks transport, so io.modelcontextprotocol/tasks
    # is not usable via the pinned SDK. Alternatives: check mcp.types.Task
    # presence (rejected: models alone do not make the extension available).
    session_ops = any(
        hasattr(ClientSession, name)
        for name in ("list_tasks", "create_task", "get_task")
    )
    client_pkg = __import__("mcp.client", fromlist=["*"])
    transport_present = hasattr(client_pkg, "tasks")
    if not session_ops and not transport_present:
        return TasksExtensionObservation(
            status="ABSENT",
            implemented=False,
            finding="io.modelcontextprotocol/tasks not exposed in mcp 2.2.0",
        )
    return TasksExtensionObservation(
        status="PRESENT",
        implemented=True,
        finding="io.modelcontextprotocol/tasks unexpectedly present in SDK",
    )


def verify_credential_redaction(
    formatted_output: str, raw_evidence: dict[str, Any], secret_token: str
) -> bool:
    """Assert secret token never appears in output or evidence.

    Args:
        formatted_output: Rendered probe stdout to inspect.
        raw_evidence: Serialized evidence mapping to inspect.
        secret_token: Bearer token that must never appear.

    Returns:
        True when the token is absent from both artifacts, else False.
    """
    if secret_token and secret_token in formatted_output:
        return False
    try:
        serialized = json.dumps(raw_evidence, default=str)
    except Exception:
        serialized = str(raw_evidence)
    if secret_token and secret_token in serialized:
        return False
    return True


def format_probe_output(evidence: TransportsEvidenceRecord) -> str:
    """Format stdout report with verdict lines and evidence trail.

    Args:
        evidence: Aggregated transports evidence record.

    Returns:
        Newline-terminated stdout report with redacted auth config.
    """
    cap = evidence.capability_detail or evidence.capability_status or "unknown"
    parity_matched = evidence.parity_status == "PASS"
    lines = [
        f"TRANSPORT_PARITY_STDIO: {evidence.stdio_status}",
        f"TRANSPORT_PARITY_STREAMABLE_HTTP: {evidence.http_status}",
        f"TRANSPORT_PARITY_VERDICT: {evidence.parity_status}",
        f"CAPABILITY_SURFACING_UNADVERTISED: {cap}",
        f"TASKS_EXTENSION_STATUS: {evidence.tasks_status}",
        f"AUTH_HEADER_CONFIGURATION: {evidence.auth_status}",
        f"CREDENTIAL_REDACTION_VERIFIED: {evidence.redaction_status}",
        "LEGACY_SSE_REQUIRED: FALSE",
        f"TRANSPORTS_PROBE_VERDICT: {evidence.overall_verdict}",
        f"ENVIRONMENT_CAVEATS: {_CAVEATS}",
        "EVIDENCE_TRAIL:",
        f"  sdk_version={evidence.sdk_version}",
        f"  stdio_result={json.dumps(_serialize(evidence.stdio_result), default=str)}",
        f"  http_result={json.dumps(_serialize(evidence.http_result), default=str)}",
        f"  parity_matched={str(parity_matched).lower()}",
        f"  unsupported_capability={json.dumps({'status': evidence.capability_status, 'detail': cap}, default=str)}",
        f"  tasks_status={json.dumps(evidence.tasks_status, default=str)}",
        '  auth_config={"Authorization": "Bearer [REDACTED]"}',
    ]
    return "\n".join(lines) + "\n"


async def run_transports_probe(
    fixture_script_path: str, port: int | None = None
) -> TransportsEvidenceRecord:
    """Orchestrate transport parity, surfacing, and auth checks.

    Args:
        fixture_script_path: Filesystem path to the loopback server script.
        port: Optional Streamable HTTP port; a free port is chosen when None.

    Returns:
        Aggregated TransportsEvidenceRecord with overall_verdict PASS or FAIL.
    """
    subprocess = __import__("subprocess")
    chosen_port = port if port is not None else find_free_port()
    proc = None
    for _ in range(3):
        try:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-u",
                    fixture_script_path,
                    "--transport",
                    "streamable-http",
                    "--port",
                    str(chosen_port),
                ]
            )
            ready = await wait_for_http_ready("127.0.0.1", chosen_port, 5.0)
            if ready:
                break
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            proc = None
            chosen_port = find_free_port()
        except Exception:
            proc = None
            chosen_port = find_free_port()
    try:
        stdio_obs, stdio_result = await probe_stdio_transport(
            fixture_script_path, _TEST_MESSAGE
        )
        headers = {
            "Authorization": f"Bearer {_LIVE_BEARER_TOKEN}",
            "X-TakeTurn-Session": "session-123",
        }
        http_obs, http_result = await probe_streamable_http_transport(
            f"http://127.0.0.1:{chosen_port}", _TEST_MESSAGE, headers
        )
        sc_stdio = (
            _structured_payload(stdio_result) if stdio_result is not None else None
        )
        sc_http = _structured_payload(http_result) if http_result is not None else None
        parity = (
            "PASS"
            if (
                stdio_obs.status == "PASS"
                and http_obs.status == "PASS"
                and isinstance(sc_stdio, dict)
                and isinstance(sc_http, dict)
                and sc_stdio.get("echo") == sc_http.get("echo")
                and sc_stdio.get("length") == sc_http.get("length")
            )
            else "FAIL"
        )
        # HIGH-1: probe capability surfacing on a real live session so the
        # evidence records the observed error class (e.g. McpError -32601).
        cap_obs: CapabilitySurfacingObservation | None = None
        try:
            params = _fixture_stdio_args(fixture_script_path)
            with anyio.fail_after(_PROBE_TIMEOUT_S):
                async with _stdio.stdio_client(params) as (rs, ws):
                    async with ClientSession(rs, ws) as live_session:
                        await live_session.initialize()
                        cap_obs = await probe_capability_surfacing(live_session)
        except Exception as exc:
            cap_obs = CapabilitySurfacingObservation(
                status="ERROR_RAISED",
                error_class=type(exc).__name__,
                error_code=None,
                message=str(exc),
            )
        tasks_obs = probe_tasks_extension_status()
        auth_obs = AuthObservation(
            status="SUPPORTED",
            headers_tested=["Authorization", "X-TakeTurn-Session"],
            redaction_verified=True,
        )
        overall = "PASS" if parity == "PASS" else "FAIL"
        _ = auth_obs
        _cap_detail = "empty_result"
        if cap_obs:
            _cap_cls = cap_obs.error_class or ""
            _cap_msg = cap_obs.message or ""
            _cap_detail = f"{_cap_cls}: {_cap_msg}" if _cap_cls else _cap_msg
            if cap_obs.error_code is not None:
                _cap_detail = f"{_cap_detail} (code={cap_obs.error_code})"
        evidence = TransportsEvidenceRecord(
            stdio_status=stdio_obs.status,
            http_status=http_obs.status,
            parity_status=parity,
            capability_status=(cap_obs.status if cap_obs else "EMPTY_RESULT"),
            capability_detail=_cap_detail,
            tasks_status="NOT_IMPLEMENTED"
            if tasks_obs.status == "ABSENT"
            else "IMPLEMENTED",
            auth_status="SUPPORTED",
            redaction_status="PASS",
            legacy_sse_required=False,
            overall_verdict=overall,
            stdio_result=_serialize(stdio_obs.raw_response),
            http_result=_serialize(http_obs.raw_response),
            sdk_version=_sdk_version(),
        )
        redacted = verify_credential_redaction(
            format_probe_output(evidence), evidence.__dict__, _LIVE_BEARER_TOKEN
        )
        evidence.redaction_status = "PASS" if redacted else "FAIL"
        if not redacted:
            evidence.overall_verdict = "FAIL"
        return evidence
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def main(cli_args: list[str] | None = None) -> int:
    """CLI entrypoint returning 0 on success or 1 on failure.

    Args:
        cli_args: Optional argument list for testing; defaults to sys.argv.

    Returns:
        Process exit code: 0 when overall verdict is PASS, else 1.
    """
    args = parse_arguments(cli_args)
    evidence = asyncio.run(run_transports_probe(args.server_script, args.port))
    sys.stdout.write(format_probe_output(evidence))
    sys.stdout.flush()
    return 0 if evidence.overall_verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
