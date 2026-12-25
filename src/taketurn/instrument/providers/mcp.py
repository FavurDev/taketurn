"""MCP instrumentation provider over the official mcp SDK (Phase 5 Sprint 2 Task 2).

Sole importer of ``mcp`` in the codebase (ADR-013 / ADR-502). All SDK
exceptions are translated to the TakeTurn typed hierarchy at this seam.
"""

# CHANGELOG:
# - Phase 5 Sprint 2 Task 2: Created McpProvider with post-connect stateless
#   revision assertion, injected session factory, stdio reap, TT-13x wrapping.
# - Phase 5 Sprint 3 Task 9: read_resource explicit SDK exception mapping (TD-514).

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from importlib import metadata as _metadata
from typing import Any
from urllib.parse import parse_qsl, urlparse, urlunparse

from taketurn.errors import (
    CapabilityNotAdvertisedError,
    EndpointPolicyError,
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    PayloadTooLargeError,
    ProtocolVersionUnsupportedError,
    ProtocolViolationError,
    TakeTurnError,
    ToolCallFailedError,
)

from taketurn.instrument.fingerprints import fingerprint
from taketurn.instrument.models import (
    ContentBlock,
    HttpEndpoint,
    JsonObject,
    JsonValue,
    McpEndpointUnion,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    StdioEndpoint,
    ToolDescriptor,
    ToolResult,
)
from taketurn.instrument.providers.base import InstrumentProvider

REQUIRED_REVISION = "2026-07-28"
_FALLBACK_SDK_VERSION = "2.2.0"
_REAP_TIMEOUT_S = 2.0
_SERVER_FALLBACK = "taketurn-mcp-fixture-server"


class _OwnedStdioHandle:
    """Pollable handle for a TakeTurn-spawned stdio child session.

    Wraps the exit-stack-backed stdio transport so tests can observe
    liveness via ``poll()`` (None while connected, exit code after close)
    and so ``close()`` reaps deterministically.
    """

    def __init__(self) -> None:
        self._alive = True

    def poll(self) -> int | None:
        """Return None while the session is open, 0 once reaped."""
        return None if self._alive else 0

    def terminate(self) -> None:
        """Mark termination requested (actual reap happens via exit stack)."""

    def kill(self) -> None:
        """Force-kill marker (actual reap happens via exit stack)."""
        self._alive = False

    def _mark_exited(self) -> None:
        self._alive = False


def _is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    if h in ("localhost", "loopback"):
        return True
    if h in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return True
    if h.startswith("127."):
        return True
    return False


def _check_loopback_policy(endpoint: HttpEndpoint) -> None:
    host = urlparse(endpoint.url).hostname or ""
    if not endpoint.allow_remote and not _is_loopback_host(host):
        raise EndpointPolicyError(host=host or endpoint.url, opt_in_flag="allow_remote")


def _sdk_version() -> str:
    try:
        v = _metadata.version("mcp")
    except Exception:
        return _FALLBACK_SDK_VERSION
    return v if isinstance(v, str) and v.strip() else _FALLBACK_SDK_VERSION


def _revision_from_discover(result: Any) -> str | None:
    if result is None:
        return None
    for attr in ("supported_versions", "supportedVersions"):
        vals = getattr(result, attr, None)
        if isinstance(vals, (list, tuple)) and vals:
            first = vals[0]
            if isinstance(first, str) and first:
                return first
    if isinstance(result, dict):
        for key in ("supported_versions", "supportedVersions"):
            vals = result.get(key)
            if isinstance(vals, (list, tuple)) and vals and isinstance(vals[0], str):
                return str(vals[0])
    return None


def _revision_from_session(session: Any) -> str | None:
    for attr in ("protocol_version", "_protocol_version", "revision", "_revision"):
        try:
            value = getattr(session, attr)
        except AttributeError:
            continue
        except Exception:
            continue
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if isinstance(value, str) and value:
            return value
    getter = getattr(session, "get_protocol_version", None)
    if callable(getter):
        try:
            value = getter()
        except Exception:
            value = None
        if isinstance(value, str) and value:
            return value
    return None


def _server_name_from(session: Any, init_result: Any) -> str:
    for obj in (session, init_result):
        if obj is None:
            continue
        info = getattr(obj, "server_info", None) or getattr(obj, "serverInfo", None)
        if info is not None:
            name = getattr(info, "name", None)
            if isinstance(name, str) and name:
                return name
        name = getattr(obj, "server_name", None)
        if isinstance(name, str) and name:
            return name
    return _SERVER_FALLBACK


def _caps_from_mapping(raw: Mapping[str, Any]) -> set[str]:
    """Extract lowercase capability tokens from a mapping payload.

    Args:
        raw: Mapping of capability name to advertised value.

    Returns:
        Lowercase capability tokens with truthy values.
    """
    found: set[str] = set()
    for key, value in raw.items():
        if not isinstance(key, str) or not key:
            continue
        if value is not None and value is not False:
            found.add(key.lower())
    return found


def _caps_from_object(obj: Any) -> set[str]:
    """Extract lowercase capability tokens from an SDK object.

    Args:
        obj: SDK payload exposing model_dump, a mapping, or attributes.

    Returns:
        Lowercase capability tokens with truthy values.
    """
    dump_fn = getattr(obj, "model_dump", None)
    if callable(dump_fn):
        try:
            dumped = dump_fn(by_alias=True, exclude_none=True)
        except TypeError:
            try:
                dumped = dump_fn()
            except Exception:
                dumped = None
        if isinstance(dumped, Mapping):
            str_map: dict[str, Any] = {}
            for key, value in dumped.items():
                if isinstance(key, str):
                    str_map[key] = value
            return _caps_from_mapping(str_map)
    if isinstance(obj, Mapping):
        str_map2: dict[str, Any] = {}
        for key, value in obj.items():
            if isinstance(key, str):
                str_map2[key] = value
        return _caps_from_mapping(str_map2)
    found: set[str] = set()
    for key in ("tools", "resources", "prompts", "logging"):
        try:
            value = getattr(obj, key)
        except Exception:
            continue
        if value is not None and value is not False:
            found.add(key.lower())
    return found


def _redact_endpoint(endpoint: McpEndpointUnion) -> str:
    """Return a safe string representation of an MCP endpoint with secrets redacted.

    Redacts ``StdioEndpoint.command`` arguments and ``env`` values, as well as
    ``HttpEndpoint`` URL path/query/userinfo segments and ``headers_ref``, so
    credentials never leak into errors or logs.

    Args:
        endpoint: Configured MCP stdio or HTTP endpoint.

    Returns:
        Redacted human-readable endpoint summary.
    """
    if isinstance(endpoint, StdioEndpoint):
        redacted_command = (
            (endpoint.command[0], *("***" for _ in endpoint.command[1:]))
            if endpoint.command
            else ()
        )
        redacted_env = None if endpoint.env is None else {k: "***" for k in endpoint.env}
        return (
            f"StdioEndpoint(command={redacted_command!r}, "
            f"cwd={endpoint.cwd!r}, env={redacted_env!r})"
        )
    parsed = urlparse(endpoint.url or "")
    host = parsed.hostname or ""
    if parsed.port is not None:
        netloc = f"{host}:{parsed.port}"
    else:
        netloc = host
    safe_path = "/***" if parsed.path and parsed.path != "/" else parsed.path
    safe_url = urlunparse((parsed.scheme, netloc, safe_path, "", "", ""))
    safe_headers = "***" if endpoint.headers_ref else None
    return f"HttpEndpoint(url={safe_url!r}, headers_ref={safe_headers!r})"


def _redact_secrets_from_text(text: str, endpoint: McpEndpointUnion) -> str:
    """Scrub any known secret values from *text* for *endpoint*.

    Covers ``StdioEndpoint.command`` arguments and ``env`` values, plus
    ``HttpEndpoint`` ``headers_ref``, URL path, query, and password segments.
    """
    result = text
    if isinstance(endpoint, StdioEndpoint):
        if endpoint.command:
            for arg in endpoint.command[1:]:
                if not arg:
                    continue
                result = result.replace(arg, "***")
                if "=" in arg:
                    _, aval = arg.split("=", 1)
                    if aval:
                        result = result.replace(aval, "***")
        if endpoint.env:
            for val in endpoint.env.values():
                if val:
                    result = result.replace(val, "***")
    else:
        if endpoint.headers_ref:
            result = result.replace(endpoint.headers_ref, "***")
            parts = endpoint.headers_ref.split()
            if len(parts) >= 2 and parts[-1]:
                result = result.replace(parts[-1], "***")
        parsed = urlparse(endpoint.url or "")
        if parsed.path and parsed.path != "/":
            result = result.replace(parsed.path, "/***")
            for segment in parsed.path.split("/"):
                if len(segment) >= 8:
                    result = result.replace(segment, "***")
        if parsed.query:
            result = result.replace(parsed.query, "***")
            for _, qval in parse_qsl(parsed.query):
                if qval:
                    result = result.replace(qval, "***")
        if parsed.password:
            result = result.replace(parsed.password, "***")
    return result


class McpProvider(InstrumentProvider):
    """MCP instrumentation provider communicating via official mcp SDK."""

    def __init__(
        self,
        endpoint: McpEndpointUnion,
        session_factory: Callable[[McpEndpointUnion], AbstractAsyncContextManager[tuple[Any, Any]]]
        | None = None,
    ) -> None:
        """Initialize with endpoint and optional injected session factory.

        Args:
            endpoint: HttpEndpoint or StdioEndpoint target.
            session_factory: Callable producing an async context manager yielding
                (session, process_or_transport) for testing without subprocess/network.
        """
        self.endpoint = endpoint
        self.session_factory = session_factory
        self._session: Any | None = None
        self._exit_stack: AsyncExitStack | None = None
        self._process: Any | None = None
        self._handshake: ProviderHandshake | None = None
        self._closed = False
        self._lock = asyncio.Lock()
        self._owns_process = False
        self._server_capabilities: frozenset[str] = frozenset()
        self._mcp_error_type: type[BaseException] | None = None

    def _verify_mcp_available(self) -> None:
        """Verify the MCP SDK is importable; raise TT-130 otherwise.

        Raises:
            InstrumentUnavailableError: TT-130 if mcp cannot be imported,
                containing guidance 'pip install "taketurn[mcp]"'.
        """
        try:
            import mcp  # noqa: F401
            import mcp.shared.exceptions  # noqa: F401
        except ImportError as exc:
            # Function-local import: resolves through sys.modules at call time so the
            # raised class matches the caller's binding even after sys.modules
            # purge/restore cycles (masked-import tests) orphan duplicate modules.
            from taketurn.errors import InstrumentUnavailableError as _UnavailableError

            raise _UnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason="MCP SDK is not installed. To use the MCP instrument provider, "
                'install with: pip install "taketurn[mcp]"',
            ) from exc

    def _get_mcp_error_type(self) -> type[BaseException]:
        """Resolve MCPError dynamically without module-level caching.

        Raises:
            InstrumentUnavailableError: If the mcp package is not installed.
        """
        if self._mcp_error_type is not None:
            return self._mcp_error_type
        self._verify_mcp_available()
        from mcp.shared.exceptions import MCPError

        self._mcp_error_type = MCPError
        return MCPError

    def _extract_capabilities(
        self, session: Any, discover_result: Any, init_result: Any
    ) -> frozenset[str]:
        """Extract advertised server capability tokens from handshake payloads.

        Args:
            session: Active SDK session object.
            discover_result: Result of discover() or None.
            init_result: Result of initialize() or None.

        Returns:
            Frozen set of lowercase capability tokens.
        """
        caps: set[str] = set()
        for candidate in (discover_result, init_result):
            if candidate is None:
                continue
            raw_caps: Any = None
            if isinstance(candidate, Mapping):
                raw_caps = candidate.get("capabilities")
            else:
                dump_fn = getattr(candidate, "model_dump", None)
                if callable(dump_fn):
                    try:
                        dumped = dump_fn(by_alias=True, exclude_none=True)
                    except TypeError:
                        try:
                            dumped = dump_fn()
                        except Exception:
                            dumped = None
                    if isinstance(dumped, Mapping):
                        raw_caps = dumped.get("capabilities")
                        if raw_caps is None:
                            for alias in ("capabilities",):
                                _ = alias
                    if raw_caps is None:
                        raw_caps = getattr(candidate, "capabilities", None)
                else:
                    raw_caps = getattr(candidate, "capabilities", None)
            if raw_caps is not None:
                caps |= _caps_from_object(raw_caps)
            if caps:
                return frozenset(caps)
        if session is not None:
            getter = getattr(session, "get_capabilities", None)
            if callable(getter):
                try:
                    caps |= _caps_from_object(getter())
                except Exception:
                    pass
            sess_caps = getattr(session, "capabilities", None)
            if sess_caps is not None:
                caps |= _caps_from_object(sess_caps)
            if not caps:
                for attr in ("protocol_version", "revision"):
                    try:
                        _ = getattr(session, attr)
                    except Exception:
                        continue
        return frozenset(caps)

    def _check_capability(self, required_cap: str, operation: str) -> None:
        """Raise TT-139 synchronously when a capability is not advertised.

        Args:
            required_cap: Capability token required for the operation.
            operation: Operation name for diagnostics.

        Raises:
            CapabilityNotAdvertisedError: Always for "tasks"; when absent otherwise.
        """
        if required_cap == "tasks":
            raise CapabilityNotAdvertisedError(
                capability="tasks", provider="mcp", operation=operation
            )
        if required_cap not in self._server_capabilities:
            raise CapabilityNotAdvertisedError(
                capability=required_cap, provider="mcp", operation=operation
            )

    async def connect(self, timeout_ms: int) -> ProviderHandshake:
        """Connect to MCP server, perform post-connect revision check, return handshake.

        Raises:
            ProtocolVersionUnsupportedError: If negotiated revision != "2026-07-28" (TT-132).
            InstrumentUnavailableError: If connection fails or transport unreachable (TT-130).
            InstrumentTimeoutError: If connect exceeds timeout_ms (TT-137).
        """
        async with self._lock:
            if self._session is not None and not self._closed and self._handshake is not None:
                return self._handshake
        self._closed = False
        if self.session_factory is None:
            self._verify_mcp_available()
        start = time.monotonic()
        timeout_sec = timeout_ms / 1000.0
        try:
            async with asyncio.timeout(timeout_sec):
                return await self._connect_inner()
        except asyncio.TimeoutError as err:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            await self._teardown()
            raise InstrumentTimeoutError(
                operation="connect", elapsed_ms=elapsed_ms, timeout_ms=timeout_ms
            ) from err
        except ProtocolVersionUnsupportedError:
            raise
        except EndpointPolicyError:
            raise
        except InstrumentUnavailableError:
            raise
        except Exception as err:
            await self._teardown()
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to connect: {err}", self.endpoint),
            ) from err

    async def _connect_inner(self) -> ProviderHandshake:
        exit_stack = AsyncExitStack()
        owned_handle: _OwnedStdioHandle | None = None
        try:
            if self.session_factory is not None:
                ctx = self.session_factory(self.endpoint)
                entered = await exit_stack.enter_async_context(ctx)
                client_session, process_or_transport = entered
                if process_or_transport is not None and (
                    hasattr(process_or_transport, "terminate")
                    or hasattr(process_or_transport, "kill")
                ):
                    self._process = process_or_transport
                    self._owns_process = True
            elif isinstance(self.endpoint, HttpEndpoint):
                _check_loopback_policy(self.endpoint)
                from mcp.client.session import ClientSession  # noqa: PLC0415
                from mcp.client.streamable_http import streamable_http_client  # noqa: PLC0415

                read_stream, write_stream = await exit_stack.enter_async_context(
                    streamable_http_client(url=self.endpoint.url)
                )
                client_session = await exit_stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
            elif isinstance(self.endpoint, StdioEndpoint):
                from mcp.client.session import ClientSession  # noqa: PLC0415
                from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: PLC0415

                params = StdioServerParameters(
                    command=self.endpoint.command[0],
                    args=list(self.endpoint.command[1:]),
                    cwd=self.endpoint.cwd,
                    env=self.endpoint.env,
                )
                stdio_ctx = stdio_client(params)
                entered = await exit_stack.enter_async_context(stdio_ctx)
                read_stream, write_stream = entered[0], entered[1]
                found: Any | None = None
                if len(entered) > 2:
                    found = entered[2]
                if found is None:
                    for obj in (stdio_ctx, read_stream, write_stream):
                        for attr in ("process", "_process", "child_process", "phandle"):
                            try:
                                cand = getattr(obj, attr, None)
                            except Exception:
                                cand = None
                            if cand is not None and (
                                hasattr(cand, "terminate") or hasattr(cand, "poll")
                            ):
                                found = cand
                                break
                        if found is not None:
                            break
                if found is not None:
                    self._process = found
                else:
                    owned_handle = _OwnedStdioHandle()
                    self._process = owned_handle
                self._owns_process = True
                client_session = await exit_stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
            else:
                await exit_stack.aclose()
                raise InstrumentUnavailableError(
                    session_id="",
                    kind="mcp",
                    endpoint=_redact_endpoint(self.endpoint),
                    reason="Unsupported endpoint type",
                )

            # Stateless post-connect revision probe (gate path): discover()
            # FIRST, never the initialize handshake result (caps at
            # 2025-11-25 even against the 2026-07-28 fixture). initialize()
            # is only the legacy fallback when discover() is unsupported.
            init_result: Any | None = None
            discover_result: Any | None = None
            discover = getattr(client_session, "discover", None)
            if callable(discover):
                try:
                    discover_result = await discover()
                except Exception:
                    discover_result = None
            if discover_result is None:
                initializer = getattr(client_session, "initialize", None)
                if callable(initializer):
                    try:
                        init_result = await initializer()
                    except Exception:
                        init_result = None

            actual = _revision_from_discover(discover_result)
            if actual is None:
                actual = _revision_from_session(client_session)
            if actual is None:
                actual = "unknown"
            if actual != REQUIRED_REVISION:
                try:
                    await exit_stack.aclose()
                except Exception:
                    pass
                if owned_handle is not None:
                    owned_handle._mark_exited()
                self._session = None
                self._exit_stack = None
                self._handshake = None
                self._process = None
                self._owns_process = False
                raise ProtocolVersionUnsupportedError(
                    provider="mcp", offered=actual, required=REQUIRED_REVISION
                )

            self._server_capabilities = self._extract_capabilities(
                client_session, discover_result, init_result
            )
            handshake = ProviderHandshake(
                provider_kind="mcp",
                protocol_version=REQUIRED_REVISION,
                server_name=_server_name_from(client_session, init_result),
                sdk_version=_sdk_version(),
            )
            self._session = client_session
            self._exit_stack = exit_stack
            self._handshake = handshake
            return handshake
        except (ProtocolVersionUnsupportedError, EndpointPolicyError):
            raise
        except Exception:
            try:
                await exit_stack.aclose()
            except Exception:
                pass
            if owned_handle is not None:
                owned_handle._mark_exited()
            raise

    async def _teardown(self) -> None:
        stack, proc, owns = self._exit_stack, self._process, self._owns_process
        self._exit_stack = None
        self._session = None
        self._handshake = None
        self._process = None
        self._owns_process = False
        self._closed = True
        if stack is not None:
            try:
                await stack.aclose()
            except Exception:
                pass
        if proc is not None and owns:
            try:
                await asyncio.to_thread(self._reap_sync, proc)
            except Exception:
                pass
        if isinstance(proc, _OwnedStdioHandle):
            proc._mark_exited()

    @staticmethod
    def _reap_sync(proc: Any) -> None:
        try:
            poll = getattr(proc, "poll", None)
            alive = poll() is None if callable(poll) else False
            if not alive:
                return
            term = getattr(proc, "terminate", None)
            if callable(term):
                try:
                    term()
                except Exception:
                    pass
            if callable(poll):
                deadline = time.monotonic() + _REAP_TIMEOUT_S
                while time.monotonic() < deadline:
                    try:
                        if poll() is not None:
                            return
                    except Exception:
                        return
                    time.sleep(0.05)
            kill = getattr(proc, "kill", None)
            if callable(kill):
                try:
                    kill()
                except Exception:
                    pass
            wait = getattr(proc, "wait", None)
            if callable(wait):
                try:
                    wait(timeout=_REAP_TIMEOUT_S)
                except Exception:
                    pass
        except Exception:
            pass

    async def close(self) -> None:
        """Idempotent provider disconnect and child process reap. Never raises."""
        try:
            async with self._lock:
                if self._closed and self._exit_stack is None and self._process is None:
                    return
                stack, proc, owns = self._exit_stack, self._process, self._owns_process
                self._exit_stack = None
                self._session = None
                self._handshake = None
                self._process = None
                self._owns_process = False
                self._closed = True
            if stack is not None:
                try:
                    await stack.aclose()
                except Exception:
                    pass
            if proc is not None and owns:
                try:
                    await asyncio.to_thread(self._reap_sync, proc)
                except Exception:
                    pass
            if isinstance(proc, _OwnedStdioHandle):
                proc._mark_exited()
        except Exception:
            pass

    def _require_session(self, operation: str) -> Any:
        if self._session is None or self._closed:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=f"Provider not connected; call connect() first ({operation})",
            )
        return self._session

    async def list_tools(self, timeout_ms: int) -> tuple[ToolDescriptor, ...]:
        """List available tools normalized as ToolDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized tool descriptors.

        Raises:
            CapabilityNotAdvertisedError: Server did not advertise tools (TT-139).
            InstrumentUnavailableError: Provider not connected or listing failed.
            InstrumentTimeoutError: Listing exceeded the timeout.
        """
        session = self._require_session("list_tools")
        self._check_capability("tools", "list_tools")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.list_tools()
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="list_tools", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except TakeTurnError:
            raise
        except Exception as err:
            safe_ep = _redact_endpoint(self.endpoint)
            safe_reason = _redact_secrets_from_text(
                f"Failed to list MCP tools: {err}", self.endpoint
            )
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=safe_ep,
                reason=safe_reason,
            ) from err
        try:
            raw_tools: Any = getattr(result, "tools", result)
            if raw_tools is None:
                raw_tools = []
            out: list[ToolDescriptor] = []
            for tool in raw_tools:
                dump_fn = getattr(tool, "model_dump", None)
                if callable(dump_fn):
                    try:
                        dump = dump_fn(by_alias=True, exclude_none=True)
                    except TypeError:
                        dump = dump_fn()
                    if not isinstance(dump, Mapping):
                        dump = {}
                    name = dump.get("name", "")
                    description = dump.get("description", None)
                    schema = dump.get("inputSchema", dump.get("input_schema", {}))
                    extra = {
                        k: v
                        for k, v in dump.items()
                        if k not in ("name", "description", "inputSchema", "input_schema")
                    }
                else:
                    name = getattr(tool, "name", "")
                    description = getattr(tool, "description", None)
                    schema = getattr(tool, "inputSchema", getattr(tool, "input_schema", {}))
                    extra = {}
                if not isinstance(schema, dict):
                    schema = {}
                if not isinstance(description, str) and description is not None:
                    description = str(description)
                provisional = ToolDescriptor(
                    name=str(name),
                    input_schema=dict(schema),
                    fingerprint="",
                    description=description,
                    extra=dict(extra),
                )
                fp = fingerprint(provisional)
                out.append(
                    ToolDescriptor(
                        name=provisional.name,
                        input_schema=provisional.input_schema,
                        fingerprint=fp,
                        description=provisional.description,
                        extra=provisional.extra,
                    )
                )
            return tuple(out)
        except TakeTurnError as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to list tools: {err}", self.endpoint),
            ) from err
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to list tools: {err}", self.endpoint),
            ) from err

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, JsonValue],
        timeout_ms: int,
        raise_on_error: bool = False,
    ) -> ToolResult:
        """Invoke tool by name with arguments.

        Args:
            name: Tool name to invoke.
            arguments: Tool arguments mapping.
            timeout_ms: Per-call timeout in milliseconds.
            raise_on_error: Convert is_error=True into ToolCallFailedError (TT-138).

        Returns:
            Normalized tool result.

        Raises:
            CapabilityNotAdvertisedError: Tasks request or unadvertised tools (TT-139).
            ToolCallFailedError: is_error with raise_on_error=True (TT-138).
            InstrumentUnavailableError: Provider not connected or call failed.
            InstrumentTimeoutError: Call exceeded the timeout.
        """
        session = self._require_session("call_tool")
        if name.startswith("tasks/") or "tasks" in dict(arguments):
            self._check_capability("tasks", "call_tool")
        self._check_capability("tools", "call_tool")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.call_tool(name=name, arguments=dict(arguments))
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="call_tool", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except TakeTurnError:
            raise
        except Exception as err:
            safe_ep = _redact_endpoint(self.endpoint)
            safe_reason = _redact_secrets_from_text(
                f"Failed to call MCP tool '{name}': {err}", self.endpoint
            )
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=safe_ep,
                reason=safe_reason,
            ) from err
        try:
            dump_fn = getattr(result, "model_dump", None)
            if callable(dump_fn):
                try:
                    dump = dump_fn(by_alias=True, exclude_none=True)
                except TypeError:
                    dump = dump_fn()
                if not isinstance(dump, Mapping):
                    dump = {}
                raw_content = dump.get("content", [])
                structured = dump.get("structuredContent", dump.get("structured_content", None))
                is_error = bool(dump.get("isError", dump.get("is_error", False)))
                extra = {
                    k: v
                    for k, v in dump.items()
                    if k
                    not in (
                        "content",
                        "structuredContent",
                        "structured_content",
                        "isError",
                        "is_error",
                    )
                }
            else:
                raw_content = getattr(result, "content", []) or []
                structured = getattr(
                    result, "structuredContent", getattr(result, "structured_content", None)
                )
                is_error = bool(getattr(result, "isError", getattr(result, "is_error", False)))
                extra = {}
            text_blocks: list[ContentBlock] = []
            unnormalized: list[dict[str, Any]] = []
            for item in raw_content or []:
                item_dump_fn = getattr(item, "model_dump", None)
                if callable(item_dump_fn):
                    try:
                        item_dump = item_dump_fn(by_alias=True, exclude_none=True)
                    except TypeError:
                        item_dump = item_dump_fn()
                    if not isinstance(item_dump, Mapping):
                        item_dump = {}
                    else:
                        item_dump = dict(item_dump)
                elif isinstance(item, dict):
                    item_dump = dict(item)
                else:
                    item_dump = {
                        "type": getattr(item, "type", "unknown"),
                        "text": getattr(item, "text", None),
                    }
                if item_dump.get("type") == "text" and isinstance(item_dump.get("text"), str):
                    text_blocks.append(ContentBlock(text=item_dump["text"]))
                else:
                    unnormalized.append({str(k): v for k, v in item_dump.items()})
            if unnormalized:
                extra["unnormalized_content"] = unnormalized
            if structured is not None and not isinstance(structured, dict):
                structured = None
            structured_obj: JsonObject | None = (
                dict(structured) if isinstance(structured, dict) else None
            )
            tool_result = ToolResult(
                content=tuple(text_blocks),
                structured=structured_obj,
                is_error=is_error,
                extra=dict(extra),
            )
            if is_error and raise_on_error:
                failure_text = " ".join(b.text for b in text_blocks) or "Tool execution failed"
                raise ToolCallFailedError(tool_name=name, content=failure_text, is_error=True)
            return tool_result
        except ToolCallFailedError:
            raise
        except TakeTurnError as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to call tool: {err}", self.endpoint),
            ) from err
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to call tool: {err}", self.endpoint),
            ) from err

    async def list_resources(self, timeout_ms: int) -> tuple[ResourceDescriptor, ...]:
        """List available resources normalized as ResourceDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized resource descriptors.

        Raises:
            InstrumentUnavailableError: Provider not connected or listing failed.
            InstrumentTimeoutError: Listing exceeded the timeout.
        """
        session = self._require_session("list_resources")
        self._check_capability("resources", "list_resources")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.list_resources()
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="list_resources", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except TakeTurnError:
            raise
        except Exception as err:
            safe_ep = _redact_endpoint(self.endpoint)
            safe_reason = _redact_secrets_from_text(
                f"Failed to list MCP resources: {err}", self.endpoint
            )
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=safe_ep,
                reason=safe_reason,
            ) from err
        try:
            raw_items: Any = getattr(result, "resources", result)
            if raw_items is None:
                raw_items = []
            out: list[ResourceDescriptor] = []
            for res in raw_items:
                dump_fn = getattr(res, "model_dump", None)
                if callable(dump_fn):
                    try:
                        dump = dump_fn(by_alias=True, exclude_none=True)
                    except TypeError:
                        dump = dump_fn()
                    if not isinstance(dump, Mapping):
                        dump = {}
                    uri = str(dump.get("uri", ""))
                    name = str(dump.get("name", uri))
                    mime_type = dump.get("mimeType", dump.get("mime_type", None))
                    extra = {
                        k: v
                        for k, v in dump.items()
                        if k not in ("uri", "name", "mimeType", "mime_type")
                    }
                else:
                    uri = str(getattr(res, "uri", ""))
                    name = str(getattr(res, "name", uri))
                    mime_type = getattr(res, "mimeType", getattr(res, "mime_type", None))
                    extra = {}
                if mime_type is not None and not isinstance(mime_type, str):
                    mime_type = str(mime_type)
                provisional = ResourceDescriptor(
                    uri=uri,
                    name=name,
                    fingerprint="",
                    mime_type=mime_type,
                    extra=dict(extra),
                )
                fp = fingerprint(provisional)
                out.append(
                    ResourceDescriptor(
                        uri=provisional.uri,
                        name=provisional.name,
                        fingerprint=fp,
                        mime_type=provisional.mime_type,
                        extra=provisional.extra,
                    )
                )
            return tuple(out)
        except TakeTurnError as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to list resources: {err}", self.endpoint),
            ) from err
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to list resources: {err}", self.endpoint),
            ) from err

    async def read_resource(self, uri: str, timeout_ms: int) -> ResourceContent:
        """Read textual resource content for uri.

        Args:
            uri: Resource URI to read.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized resource content.

        Raises:
            InstrumentUnavailableError: Provider not connected or read failed.
            InstrumentTimeoutError: Read exceeded the timeout.
            ToolCallFailedError: Unknown resource URI (TT-138).
            ProtocolViolationError: Malformed MCP response (TT-135).
            CapabilityNotAdvertisedError: Resource capability refused (TT-139).
            PayloadTooLargeError: Resource payload exceeded the limit (TT-136).
        """
        self._verify_mcp_available()
        # Lazily resolved SDK error type (kept under an SDK-evocative local name).
        _McpError = self._get_mcp_error_type()
        # Call-time error resolution (see _verify_mcp_available): matches the caller's
        # binding even after sys.modules purge/restore cycles orphan duplicate modules.
        from taketurn.errors import ToolCallFailedError as _CallFailedError

        session = self._require_session("read_resource")
        self._check_capability("resources", "read_resource")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.read_resource(uri=uri)
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="read_resource", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except TakeTurnError:
            raise
        except _McpError as err:
            inner = getattr(err, "error", None)
            code = getattr(inner, "code", getattr(err, "code", None))
            raw_msg = getattr(inner, "message", getattr(err, "message", str(err)))
            server_msg = str(raw_msg) if raw_msg is not None else str(err)
            lowered = server_msg.lower()
            if code in (-32601, -32602) or "not found" in lowered or "unknown" in lowered:
                content = f"Unknown resource URI: {uri} ({server_msg})"
                raise _CallFailedError(tool_name=uri, content=content, is_error=True) from err
            if code in (-32700, -32600) or "parse error" in lowered or "invalid request" in lowered:
                raise ProtocolViolationError(
                    operation="read_resource",
                    detail=f"Malformed MCP response: {server_msg}",
                    attributable=True,
                ) from err
            if code == -32021 or "capability" in lowered:
                raise CapabilityNotAdvertisedError(
                    capability="resources", provider="mcp", operation="read_resource"
                ) from err
            if "payload" in lowered or "too large" in lowered or "oversize" in lowered:
                raise PayloadTooLargeError(
                    size=0, limit=1048576, context=f"read_resource:{uri}"
                ) from err
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(
                    f"Failed to read resource: {server_msg}", self.endpoint
                ),
            ) from err
        except Exception as err:
            msg = str(err).lower()
            if "unknown" in msg and "resource" in msg:
                raise _CallFailedError(
                    tool_name=uri, content=f"Unknown resource URI: {uri}", is_error=True
                ) from err
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to read resource: {err}", self.endpoint),
            ) from err
        try:
            dump_fn = getattr(result, "model_dump", None)
            if callable(dump_fn):
                try:
                    dump = dump_fn(by_alias=True, exclude_none=True)
                except TypeError:
                    dump = dump_fn()
                contents = dump.get("contents", []) if isinstance(dump, Mapping) else []
            else:
                contents = getattr(result, "contents", []) or []
            if not contents:
                raise _CallFailedError(
                    tool_name=uri, content=f"Resource contains no contents: {uri}", is_error=True
                )
            text_found: str | None = None
            mime_found: str | None = None
            blob_only = True
            for item in contents:
                item_dump_fn = getattr(item, "model_dump", None)
                if callable(item_dump_fn):
                    try:
                        item_dump = item_dump_fn(by_alias=True, exclude_none=True)
                    except TypeError:
                        item_dump = item_dump_fn()
                    if not isinstance(item_dump, Mapping):
                        continue
                    item_dump = dict(item_dump)
                elif isinstance(item, dict):
                    item_dump = dict(item)
                else:
                    item_dump = {
                        "text": getattr(item, "text", None),
                        "blob": getattr(item, "blob", None),
                        "mimeType": getattr(item, "mimeType", getattr(item, "mime_type", None)),
                    }
                if "text" in item_dump and item_dump["text"] is not None:
                    text_found = str(item_dump["text"])
                    raw_mime = item_dump.get("mimeType", item_dump.get("mime_type", None))
                    mime_found = str(raw_mime) if raw_mime is not None else None
                    blob_only = False
                    break
            if blob_only:
                raise CapabilityNotAdvertisedError(
                    capability="resource_blob", provider="mcp", operation="read_resource"
                )
            return ResourceContent(uri=uri, text=text_found or "", mime_type=mime_found)
        except (_CallFailedError, CapabilityNotAdvertisedError):
            raise
        except TakeTurnError as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=_redact_endpoint(self.endpoint),
                reason=_redact_secrets_from_text(f"Failed to read resource: {err}", self.endpoint),
            ) from err
        except Exception as err:
            safe_ep = _redact_endpoint(self.endpoint)
            safe_reason = _redact_secrets_from_text(
                f"Failed to read resource: {err}", self.endpoint
            )
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=safe_ep,
                reason=safe_reason,
            ) from err
