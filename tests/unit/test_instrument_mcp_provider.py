"""Unit suite for McpProvider (Phase 5 Sprint 2 Task 2).

Uses an injected fake session factory; no subprocess, no sockets.
AAA-structured.
"""

from __future__ import annotations

import asyncio
from contextlib import AbstractAsyncContextManager
from types import TracebackType
from typing import Any, cast

import pytest

from mcp.shared.exceptions import MCPError as McpError

from taketurn.errors import (
    CapabilityNotAdvertisedError,
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    PayloadTooLargeError,
    ProtocolViolationError,
    TakeTurnError,
    ToolCallFailedError,
)
from taketurn.instrument.models import HttpEndpoint, McpEndpointUnion
from taketurn.instrument.providers.mcp import McpProvider

ENDPOINT = HttpEndpoint(url="http://127.0.0.1:9/mcp", allow_remote=False)


class _FakeSession:
    revision = "2026-07-28"


class _FakeContext(AbstractAsyncContextManager[tuple[Any, Any]]):
    def __init__(self, session: Any) -> None:
        self._session = session

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


class _OkContext(_FakeContext):
    async def __aenter__(self) -> tuple[Any, Any]:
        return (_FakeSession(), None)


@pytest.mark.asyncio
async def test_injected_session_factory_avoids_subprocess() -> None:
    # Arrange
    calls: list[McpEndpointUnion] = []

    def factory(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        calls.append(ep)
        return _OkContext(_FakeSession())

    provider = McpProvider(endpoint=ENDPOINT, session_factory=factory)
    # Act
    handshake = await provider.connect(timeout_ms=1000)
    # Assert
    assert calls == [ENDPOINT]
    assert handshake.protocol_version == "2026-07-28"
    await provider.close()


class MockSDKNetworkError(Exception):
    """Stand-in SDK exception that must never escape unwrapped."""


@pytest.mark.asyncio
async def test_sdk_exception_translation_boundary() -> None:
    # Arrange
    def raising(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        raise MockSDKNetworkError("Connection refused by peer")

    provider = McpProvider(endpoint=ENDPOINT, session_factory=raising)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.connect(timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-130"
    assert isinstance(exc_info.value, TakeTurnError)
    assert not isinstance(exc_info.value, MockSDKNetworkError)
    assert isinstance(exc_info.value.__cause__, MockSDKNetworkError)
    await provider.close()


@pytest.mark.asyncio
async def test_exception_cause_preservation() -> None:
    # Arrange
    boom = MockSDKNetworkError("boom")

    def raising(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        raise boom

    provider = McpProvider(endpoint=ENDPOINT, session_factory=raising)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.connect(timeout_ms=1000)
    # Assert
    assert exc_info.value.__cause__ is boom
    await provider.close()


@pytest.mark.asyncio
async def test_an_error_without_words_still_names_a_reason() -> None:
    # Arrange: a connection that breaks on Windows gives such an error
    def raising(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        raise MockSDKNetworkError()

    provider = McpProvider(endpoint=ENDPOINT, session_factory=raising)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.connect(timeout_ms=1000)
    # Assert
    assert "Failed to connect: MockSDKNetworkError" in str(exc_info.value)


class _SlowContext(AbstractAsyncContextManager[tuple[Any, Any]]):
    async def __aenter__(self) -> tuple[Any, Any]:
        await asyncio.sleep(5.0)
        return (_FakeSession(), None)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


@pytest.mark.asyncio
async def test_connect_timeout_raises_tt137() -> None:
    # Arrange
    def slow(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        return _SlowContext()

    provider = McpProvider(endpoint=ENDPOINT, session_factory=slow)
    # Act
    with pytest.raises(InstrumentTimeoutError) as exc_info:
        await provider.connect(timeout_ms=50)
    # Assert
    assert exc_info.value.code == "TT-137"
    assert exc_info.value.operation == "connect"
    assert exc_info.value.timeout_ms == 50
    assert exc_info.value.elapsed_ms >= 40.0
    assert isinstance(exc_info.value.__cause__, asyncio.TimeoutError)
    await provider.close()


@pytest.mark.asyncio
async def test_idempotent_close_never_raises() -> None:
    # Arrange
    provider = McpProvider(endpoint=ENDPOINT)
    # Act & Assert
    await provider.close()
    await provider.close()


class _DiscoverResult:
    def __init__(self, versions: list[str]) -> None:
        self.supported_versions = versions


class _FrameSession:
    """Frame-recording fake SDK session with configurable capabilities."""

    def __init__(self, capabilities: dict[str, Any] | None = None) -> None:
        self.call_log: list[str] = []
        self.capabilities = (
            capabilities if capabilities is not None else {"tools": {}, "resources": {}}
        )
        self.revision = "2026-07-28"
        self.protocol_version = "2026-07-28"
        self._call_tool_result: Any | None = None
        self._call_tool_error: Exception | None = None
        self._tools: Any | None = None
        self._resources: Any | None = None
        self._read_result: Any | None = None
        self._read_error: Exception | None = None
        self.captured_client_caps: dict[str, Any] = {}

    async def discover(self) -> _DiscoverResult:
        self.call_log.append("discover")
        return _DiscoverResult(["2026-07-28"])

    async def list_tools(self) -> Any:
        self.call_log.append("list_tools")
        return self._tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        self.call_log.append(f"call_tool:{name}")
        if self._call_tool_error is not None:
            raise self._call_tool_error
        return self._call_tool_result

    async def list_resources(self) -> Any:
        self.call_log.append("list_resources")
        return self._resources

    async def read_resource(self, uri: str) -> Any:
        self.call_log.append(f"read_resource:{uri}")
        if self._read_error is not None:
            raise self._read_error
        return self._read_result


class _FrameContext(_FakeContext):
    def __init__(self, session: _FrameSession) -> None:
        super().__init__(session)
        self._frame = session

    async def __aenter__(self) -> tuple[Any, Any]:
        return (self._frame, None)


def _connect_factory(session: _FrameSession) -> Any:
    def factory(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        session.captured_client_caps = dict(session.capabilities)
        return _FrameContext(session)

    return factory


class _SDKObj:
    def __init__(self, **kwargs: Any) -> None:
        self.__dict__.update(kwargs)

    def model_dump(self, **kwargs: Any) -> dict[str, Any]:
        return dict(self.__dict__)


def _call_result(
    content: list[dict[str, Any]],
    is_error: bool = False,
    structured: dict[str, Any] | None = None,
) -> _SDKObj:
    blocks = [_SDKObj(**item) for item in content]
    payload: dict[str, Any] = {"content": blocks, "isError": is_error}
    if structured is not None:
        payload["structuredContent"] = structured
    return _SDKObj(**payload)


@pytest.mark.asyncio
async def test_tasks_request_refused_pre_send_zero_frames() -> None:
    # Arrange
    session = _FrameSession(capabilities={"tools": {}})
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    session.call_log.clear()
    # Act
    with pytest.raises(CapabilityNotAdvertisedError) as exc_info:
        await provider.call_tool(
            name="tasks/execute", arguments={"task": "do_something"}, timeout_ms=1000
        )
    # Assert
    assert exc_info.value.code == "TT-139"
    assert exc_info.value.capability == "tasks"
    assert session.call_log == []
    await provider.close()


@pytest.mark.asyncio
async def test_unadvertised_resources_refused_pre_send_empty_log() -> None:
    # Arrange
    session = _FrameSession(capabilities={"tools": {}})
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    session.call_log.clear()
    # Act
    with pytest.raises(CapabilityNotAdvertisedError) as exc_info:
        await provider.list_resources(timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-139"
    assert exc_info.value.capability == "resources"
    assert session.call_log == []
    await provider.close()


@pytest.mark.asyncio
async def test_client_capabilities_contain_no_tasks_or_sampling() -> None:
    # Arrange
    session = _FrameSession()
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    # Act
    await provider.connect(timeout_ms=1000)
    # Assert
    caps = getattr(provider, "_server_capabilities", None)
    assert caps is not None, "provider must cache _server_capabilities at connect"
    client_caps = session.captured_client_caps
    for forbidden in ("tasks", "sampling", "elicitation", "roots"):
        assert forbidden not in client_caps
    assert "tasks" not in set(caps)
    await provider.close()


@pytest.mark.asyncio
async def test_call_tool_is_error_as_data() -> None:
    # Arrange
    session = _FrameSession()
    session._call_tool_result = _call_result(
        [{"type": "text", "text": "Something broke"}], is_error=True
    )
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    res = await provider.call_tool("failing_tool", {}, timeout_ms=1000)
    # Assert
    assert res.is_error is True
    assert res.content[0].text == "Something broke"
    await provider.close()


@pytest.mark.asyncio
async def test_call_tool_raise_on_error_bounded_2kib() -> None:
    # Arrange
    session = _FrameSession()
    session._call_tool_result = _call_result([{"type": "text", "text": "E" * 3000}], is_error=True)
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(ToolCallFailedError) as exc_info:
        await provider.call_tool(  # type: ignore[call-arg]
            "failing_tool", {}, timeout_ms=1000, raise_on_error=True
        )
    # Assert
    assert exc_info.value.code == "TT-138"
    assert exc_info.value.tool_name == "failing_tool"
    assert len(exc_info.value.content) <= 2048
    assert exc_info.value.content.endswith("...")
    await provider.close()


@pytest.mark.asyncio
async def test_call_tool_structured_content_omitted_conformant() -> None:
    # Arrange
    session = _FrameSession()
    session._call_tool_result = _call_result([{"type": "text", "text": "result text"}])
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    res = await provider.call_tool("text_tool", {}, timeout_ms=1000)
    # Assert
    assert res.structured is None
    assert res.content[0].text == "result text"
    assert res.is_error is False
    await provider.close()


@pytest.mark.asyncio
async def test_call_tool_preserves_non_text_content_blocks() -> None:
    # Arrange
    session = _FrameSession()
    session._call_tool_result = _call_result(
        [
            {"type": "text", "text": "heading"},
            {"type": "image", "data": "base64data", "mimeType": "image/png"},
        ]
    )
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    res = await provider.call_tool("image_tool", {}, timeout_ms=1000)
    # Assert
    assert len(res.content) == 1
    assert res.content[0].text == "heading"
    assert "unnormalized_content" in res.extra
    unnormalized = cast(list[Any], res.extra["unnormalized_content"])
    first_block = cast(dict[str, Any], unnormalized[0])
    assert first_block["type"] == "image"
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_unknown_uri_raises_tt138() -> None:
    # Arrange
    session = _FrameSession()
    session._read_error = RuntimeError(
        "Unknown resource URI: fixture://unknown (resource not found)"
    )
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(ToolCallFailedError) as exc_info:
        await provider.read_resource("fixture://unknown", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-138"
    assert exc_info.value.tool_name == "fixture://unknown"
    assert "fixture://unknown" in exc_info.value.content
    await provider.close()


@pytest.mark.asyncio
async def test_unadvertised_tools_refused_pre_send_empty_log() -> None:
    # Arrange
    session = _FrameSession(capabilities={"resources": {}})
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    session.call_log.clear()
    # Act
    with pytest.raises(CapabilityNotAdvertisedError) as exc_info:
        await provider.list_tools(timeout_ms=1000)
    # Assert
    assert exc_info.value.capability == "tools"
    assert session.call_log == []
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_blob_only_raises_tt139() -> None:
    # Arrange
    session = _FrameSession()
    session._read_result = _SDKObj(contents=[{"blob": "aGk=", "mimeType": "image/png"}])
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(CapabilityNotAdvertisedError) as exc_info:
        await provider.read_resource("fixture://blob", timeout_ms=1000)
    # Assert
    assert exc_info.value.capability == "resource_blob"
    await provider.close()


@pytest.mark.asyncio
async def test_tools_list_empty_returns_empty_tuple() -> None:
    # Arrange
    session = _FrameSession()
    session._tools = _SDKObj(tools=[])
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    tools = await provider.list_tools(timeout_ms=1000)
    # Assert
    assert tools == ()
    await provider.close()


@pytest.mark.asyncio
async def test_list_tools_invalid_schema_float() -> None:
    # Arrange
    session = _FrameSession()
    bad_schema: dict[str, Any] = {"type": "object", "threshold": float("nan")}
    session._tools = _SDKObj(tools=[_SDKObj(name="bad_tool", inputSchema=bad_schema)])
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.list_tools(timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-130"
    assert isinstance(exc_info.value.__cause__, Exception)
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_mcperror_unknown_resource_raises_tt138() -> None:
    # Arrange
    session = _FrameSession()
    session._read_error = McpError(-32602, "Resource not found")
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(ToolCallFailedError) as exc_info:
        await provider.read_resource("fixture://unknown", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-138"
    assert exc_info.value.tool_name == "fixture://unknown"
    assert "Resource not found" in exc_info.value.content
    assert isinstance(exc_info.value.__cause__, McpError)
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_mcperror_parse_error_raises_tt135() -> None:
    # Arrange
    session = _FrameSession()
    session._read_error = McpError(-32700, "Parse error in JSON payload")
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(ProtocolViolationError) as exc_info:
        await provider.read_resource("fixture://corrupt", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-135"
    assert exc_info.value.operation == "read_resource"
    assert "Parse error" in exc_info.value.detail
    assert isinstance(exc_info.value.__cause__, McpError)
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_mcperror_capability_raises_tt139() -> None:
    # Arrange
    session = _FrameSession()
    session._read_error = McpError(-32021, "Server does not support resources capability")
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(CapabilityNotAdvertisedError) as exc_info:
        await provider.read_resource("fixture://res", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-139"
    assert exc_info.value.capability == "resources"
    assert exc_info.value.provider == "mcp"
    assert exc_info.value.operation == "read_resource"
    assert isinstance(exc_info.value.__cause__, McpError)
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_mcperror_payload_too_large_raises_tt136() -> None:
    # Arrange
    session = _FrameSession()
    session._read_error = McpError(-32000, "Payload too large: exceeds maximum allowed size")
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(PayloadTooLargeError) as exc_info:
        await provider.read_resource("fixture://huge", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-136"
    assert exc_info.value.limit == 1048576
    assert "fixture://huge" in exc_info.value.context
    assert isinstance(exc_info.value.__cause__, McpError)
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_timeout_raises_tt137() -> None:
    # Arrange
    session = _FrameSession()
    session._read_error = asyncio.TimeoutError("deadline expired")
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(InstrumentTimeoutError) as exc_info:
        await provider.read_resource("fixture://timeout", timeout_ms=50)
    # Assert
    assert exc_info.value.code == "TT-137"
    assert exc_info.value.operation == "read_resource"
    assert exc_info.value.timeout_ms == 50
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_unexpected_exception_cause_preserved() -> None:
    # Arrange
    session = _FrameSession()
    session._read_error = RuntimeError("Unexpected transport socket failure")
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.read_resource("fixture://crash", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-130"
    assert exc_info.value.kind == "mcp"
    assert isinstance(exc_info.value.__cause__, RuntimeError)
    assert "Unexpected transport socket failure" in str(exc_info.value.__cause__)
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_mcperror_unmapped_code_raises_tt130() -> None:
    # Arrange
    session = _FrameSession()
    cause = McpError(-32000, "Transient upstream failure")
    session._read_error = cause
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.read_resource("fixture://unmapped", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-130"
    assert exc_info.value.kind == "mcp"
    assert exc_info.value.__cause__ is cause
    await provider.close()


def test_read_resource_diff_scope_guard() -> None:
    # Arrange
    import ast as _ast
    from pathlib import Path as _Path

    path = _Path("src/taketurn/instrument/providers/mcp.py")
    source = path.read_text(encoding="utf-8")
    tree = _ast.parse(source)
    cls = next(
        n for n in _ast.walk(tree) if isinstance(n, _ast.ClassDef) and n.name == "McpProvider"
    )
    fns = {n.name: n for n in cls.body if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef))}
    # Act
    connect_fn = fns["_connect_inner"]
    read_fn = fns["read_resource"]
    read_src = _ast.get_source_segment(source, read_fn) or ""
    # Assert: _connect_inner structure present with a real body (not a frozen snapshot)
    assert len(connect_fn.body) > 0
    assert len(connect_fn.args.args) >= 1
    # Assert: read_resource contains explicit SDK-error handling
    assert "_McpError" in read_src or "MCPError" in read_src
    assert "PayloadTooLargeError" in read_src
    assert "ProtocolViolationError" in read_src


@pytest.mark.asyncio
async def test_unmapped_mcp_error_fallthrough_to_tt130() -> None:
    # Arrange
    cause = McpError(-32000, "other")
    session = _FrameSession()
    session._read_error = cause
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.read_resource("fixture://other", timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-130"
    assert exc_info.value.__cause__ is cause
    await provider.close()


@pytest.mark.asyncio
async def test_stdio_endpoint_env_values_redacted_in_errors_and_logs() -> None:
    # Arrange
    from loguru import logger as loguru_logger

    from taketurn.instrument.models import StdioEndpoint

    secret_value = "tt-secret-env-token-998877"
    endpoint = StdioEndpoint(
        command=("fake-mcp",),
        env={"API_TOKEN": secret_value},
    )
    captured_logs: list[str] = []
    sink_id = loguru_logger.add(captured_logs.append, level="TRACE")

    def failing_factory(ep: McpEndpointUnion) -> AbstractAsyncContextManager[Any]:
        raise MockSDKNetworkError("connection failed")

    provider = McpProvider(endpoint=endpoint, session_factory=failing_factory)
    # Act
    try:
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            await provider.connect(timeout_ms=1000)
    finally:
        loguru_logger.remove(sink_id)
    # Assert
    assert secret_value not in str(exc_info.value)
    assert all(secret_value not in line for line in captured_logs)


@pytest.mark.asyncio
async def test_http_endpoint_url_and_headers_redacted_in_errors_and_logs() -> None:
    """MCP HTTP endpoint secret URL tokens and headers must not appear in errors or logs."""
    # Arrange
    from loguru import logger as loguru_logger

    from taketurn.instrument.models import HttpEndpoint

    url_secret = "tt-secret-url-token-112233"
    header_secret = "tt-secret-header-token-445566"
    endpoint = HttpEndpoint(
        url=f"http://127.0.0.1:9999/mcp?token={url_secret}",
        headers_ref=f"Bearer {header_secret}",
    )
    captured_logs: list[str] = []
    sink_id = loguru_logger.add(captured_logs.append, level="TRACE")

    def failing_factory(ep: McpEndpointUnion) -> AbstractAsyncContextManager[Any]:
        raise MockSDKNetworkError(
            f"connection failed for token={url_secret} auth={header_secret} header=Bearer {header_secret}"
        )

    provider = McpProvider(endpoint=endpoint, session_factory=failing_factory)

    # Act
    try:
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            await provider.connect(timeout_ms=1000)
    finally:
        loguru_logger.remove(sink_id)

    # Assert
    err_text = str(exc_info.value)
    assert url_secret not in err_text
    assert header_secret not in err_text
    assert all(url_secret not in line and header_secret not in line for line in captured_logs)


@pytest.mark.asyncio
async def test_stdio_endpoint_command_args_redacted_in_errors_and_logs() -> None:
    """MCP stdio endpoint command arguments must not leak into errors or logs."""
    # Arrange
    from loguru import logger as loguru_logger

    from taketurn.instrument.models import StdioEndpoint

    arg_secret = "tt-secret-stdio-arg-776655"
    flag_secret = "tt-secret-stdio-flag-443322"
    endpoint = StdioEndpoint(
        command=("fake-mcp", "--api-key", arg_secret, f"--token={flag_secret}"),
        env={},
    )
    captured_logs: list[str] = []
    sink_id = loguru_logger.add(captured_logs.append, level="TRACE")

    def failing_factory(ep: McpEndpointUnion) -> AbstractAsyncContextManager[Any]:
        raise MockSDKNetworkError(f"spawn failed with --api-key {arg_secret} --token={flag_secret}")

    provider = McpProvider(endpoint=endpoint, session_factory=failing_factory)

    # Act
    try:
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            await provider.connect(timeout_ms=1000)
    finally:
        loguru_logger.remove(sink_id)

    # Assert
    err_text = str(exc_info.value)
    assert arg_secret not in err_text
    assert flag_secret not in err_text
    assert all(arg_secret not in line and flag_secret not in line for line in captured_logs)


@pytest.mark.asyncio
async def test_http_endpoint_url_path_redacted_in_errors_and_logs() -> None:
    """MCP HTTP endpoint URL path secrets must not leak into errors or logs."""
    # Arrange
    from loguru import logger as loguru_logger

    from taketurn.instrument.models import HttpEndpoint

    path_secret = "tt-secret-path-token-889900"
    endpoint = HttpEndpoint(
        url=f"http://127.0.0.1:9999/mcp/{path_secret}/stream",
    )
    captured_logs: list[str] = []
    sink_id = loguru_logger.add(captured_logs.append, level="TRACE")

    def failing_factory(ep: McpEndpointUnion) -> AbstractAsyncContextManager[Any]:
        raise MockSDKNetworkError(f"POST /mcp/{path_secret}/stream failed")

    provider = McpProvider(endpoint=endpoint, session_factory=failing_factory)

    # Act
    try:
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            await provider.connect(timeout_ms=1000)
    finally:
        loguru_logger.remove(sink_id)

    # Assert
    err_text = str(exc_info.value)
    assert path_secret not in err_text
    assert all(path_secret not in line for line in captured_logs)


@pytest.mark.asyncio
async def test_require_session_redacts_stdio_endpoint_env_values() -> None:
    """Calling operations before connect() must redact StdioEndpoint env values."""
    # Arrange
    from taketurn.instrument.models import StdioEndpoint

    secret_value = "tt-secret-require-session-123456"
    endpoint = StdioEndpoint(
        command=("fake-mcp",),
        env={"API_TOKEN": secret_value},
    )
    provider = McpProvider(endpoint=endpoint)

    # Act & Assert
    for coro in (
        provider.list_tools(timeout_ms=1000),
        provider.call_tool("echo", {}, timeout_ms=1000),
        provider.list_resources(timeout_ms=1000),
        provider.read_resource("fixture://doc", timeout_ms=1000),
    ):
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            await coro
        assert secret_value not in str(exc_info.value)


def test_verify_mcp_available_redacts_stdio_endpoint_env_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing MCP SDK error must redact StdioEndpoint env values."""
    # Arrange
    import sys

    from taketurn.instrument.models import StdioEndpoint

    secret_value = "tt-secret-verify-mcp-789012"
    endpoint = StdioEndpoint(
        command=("fake-mcp",),
        env={"API_TOKEN": secret_value},
    )
    provider = McpProvider(endpoint=endpoint)
    monkeypatch.setitem(sys.modules, "mcp", None)

    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        provider._verify_mcp_available()

    # Assert
    assert secret_value not in str(exc_info.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation",
    ["list_tools", "call_tool", "list_resources"],
)
async def test_mcp_provider_operations_propagate_cancelled_error(operation: str) -> None:
    """External task cancellation must propagate CancelledError, not TT-130."""
    # Arrange
    entered = asyncio.Event()
    never = asyncio.Event()

    class _BlockingSession(_FrameSession):
        async def list_tools(self) -> Any:
            entered.set()
            await never.wait()

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
            entered.set()
            await never.wait()

        async def list_resources(self) -> Any:
            entered.set()
            await never.wait()

    session = _BlockingSession()
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)

    async def _invoke() -> Any:
        if operation == "list_tools":
            return await provider.list_tools(timeout_ms=5000)
        if operation == "call_tool":
            return await provider.call_tool("echo", {}, timeout_ms=5000)
        return await provider.list_resources(timeout_ms=5000)

    # Act
    task = asyncio.create_task(_invoke())
    await entered.wait()
    task.cancel()

    # Assert
    with pytest.raises(asyncio.CancelledError):
        await task
    await provider.close()


@pytest.mark.asyncio
async def test_read_resource_parsing_propagates_base_exception() -> None:
    """BaseException during read_resource result parsing must not be wrapped as TT-130."""

    # Arrange
    class _InterruptingResult:
        def model_dump(self, **kwargs: Any) -> dict[str, Any]:
            raise KeyboardInterrupt("simulated interrupt")

    session = _FrameSession()
    session._read_result = _InterruptingResult()
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    await provider.connect(timeout_ms=1000)

    # Act & Assert
    with pytest.raises(KeyboardInterrupt):
        await provider.read_resource("fixture://doc", timeout_ms=1000)
    await provider.close()


@pytest.mark.asyncio
async def test_connect_http_endpoint_without_mcp_names_taketurn_mcp_extra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """connect() on HttpEndpoint with mcp unavailable must name taketurn[mcp]."""
    # Arrange
    import sys

    endpoint = HttpEndpoint(url="http://127.0.0.1:9/mcp", allow_remote=False)
    provider = McpProvider(endpoint=endpoint)
    monkeypatch.setitem(sys.modules, "mcp", None)
    for mod_name in [k for k in sys.modules if k.startswith("mcp.")]:
        monkeypatch.setitem(sys.modules, mod_name, None)

    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.connect(timeout_ms=1000)

    # Assert
    message = str(exc_info.value)
    assert (
        "taketurn[mcp]" in message
    ), f"Expected 'taketurn[mcp]' in error message, got: {message!r}"
    assert (
        "Failed to connect: No module named" not in message
    ), f"Expected typed missing-extra guidance instead of wrapped ImportError, got: {message!r}"


@pytest.mark.asyncio
async def test_connect_stdio_endpoint_without_mcp_names_taketurn_mcp_extra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """connect() on StdioEndpoint with mcp unavailable must name taketurn[mcp]."""
    # Arrange
    import sys

    from taketurn.instrument.models import StdioEndpoint

    endpoint = StdioEndpoint(command=("fake-mcp",))
    provider = McpProvider(endpoint=endpoint)
    monkeypatch.setitem(sys.modules, "mcp", None)
    for mod_name in [k for k in sys.modules if k.startswith("mcp.")]:
        monkeypatch.setitem(sys.modules, mod_name, None)

    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.connect(timeout_ms=1000)

    # Assert
    message = str(exc_info.value)
    assert (
        "taketurn[mcp]" in message
    ), f"Expected 'taketurn[mcp]' in error message, got: {message!r}"
    assert (
        "Failed to connect: No module named" not in message
    ), f"Expected typed missing-extra guidance instead of wrapped ImportError, got: {message!r}"


@pytest.mark.asyncio
async def test_a_new_server_that_started_slowly_is_asked_again() -> None:
    """It refuses the older handshake by naming its version, and then answers the question."""

    class _SlowStart(_FrameSession):
        async def discover(self) -> _DiscoverResult:
            self.call_log.append("discover")
            if self.call_log.count("discover") == 1:
                raise McpError(code=-32601, message="Not ready")
            return _DiscoverResult(["2026-07-28"])

        async def initialize(self) -> None:
            self.call_log.append("initialize")
            raise McpError(code=-32022, message="no", data={"supported": ["2026-07-28"]})

    session = _SlowStart()
    provider = McpProvider(endpoint=ENDPOINT, session_factory=_connect_factory(session))
    assert (await provider.connect(timeout_ms=1000)).protocol_version == "2026-07-28"
    assert session.call_log == ["discover", "initialize", "discover"]
    await provider.close()


@pytest.mark.asyncio
async def test_a_silent_new_server_that_refuses_the_handshake_is_asked_again() -> None:
    """Over stdio, silence can be a slow start. This server has no older handshake at all."""

    class _Silent(_FrameSession):
        async def discover(self) -> _DiscoverResult:
            self.call_log.append("discover")
            if self.call_log.count("discover") == 1:
                raise TimeoutError
            return _DiscoverResult(["2026-07-28"])

        async def initialize(self) -> None:
            self.call_log.append("initialize")
            raise McpError(code=-32601, message="Method not found")

    session = _Silent()

    class _StdioProvider(McpProvider):
        async def _open(self, exit_stack: Any) -> tuple[Any, None]:
            return session, None

    provider = _StdioProvider(endpoint=ENDPOINT)
    assert (await provider.connect(timeout_ms=5000)).protocol_version == "2026-07-28"
    assert session.call_log == ["discover", "initialize", "discover"]
    await provider.close()
