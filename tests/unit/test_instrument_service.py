"""Red-phase unit suite for InstrumentService, binding registry, McpEndpoint (T5).

All tests are expected to FAIL (red) until service.py and McpEndpoint exist.
Headless, deterministic; FakeInstrumentProvider only — no network.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from taketurn.errors import (
    InstrumentUnavailableError,
    ProtocolVersionUnsupportedError,
    SessionClosedError,
    SessionNotFoundError,
)
from taketurn.instrument.models import (
    ContentBlock,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
)
from tests.fixtures.fake_target import FakeTarget


class FakeInstrumentProvider:
    """Scriptable InstrumentProvider double with configurable protocol_version."""

    def __init__(self, protocol_version: str = "2026-07-28") -> None:
        self.protocol_version = protocol_version
        self.connect_calls: list[int] = []
        self.list_tools_calls = 0
        self.call_tool_calls: list[tuple[str, dict[str, Any]]] = []
        self.list_resources_calls = 0
        self.read_resource_calls: list[str] = []
        self.close_calls = 0
        self.tools: tuple[ToolDescriptor, ...] = (
            ToolDescriptor(name="test_tool", input_schema={}, fingerprint="fp-1"),
        )
        self.resources: tuple[ResourceDescriptor, ...] = (
            ResourceDescriptor(uri="resource://test", name="test", fingerprint="fp-r"),
        )

    async def connect(self, timeout_ms: int) -> ProviderHandshake:
        self.connect_calls.append(timeout_ms)
        return ProviderHandshake(provider_kind="mcp", protocol_version=self.protocol_version)

    async def list_tools(self, timeout_ms: int) -> tuple[ToolDescriptor, ...]:
        self.list_tools_calls += 1
        return self.tools

    async def call_tool(
        self, name: str, arguments: Mapping[str, Any], timeout_ms: int
    ) -> ToolResult:
        self.call_tool_calls.append((name, dict(arguments)))
        return ToolResult(content=(ContentBlock(text="ok"),))

    async def list_resources(self, timeout_ms: int) -> tuple[ResourceDescriptor, ...]:
        self.list_resources_calls += 1
        return self.resources

    async def read_resource(self, uri: str, timeout_ms: int) -> ResourceContent:
        self.read_resource_calls.append(uri)
        return ResourceContent(uri=uri, text="body")

    async def close(self) -> None:
        self.close_calls += 1


def _make_session_id(tt: Any) -> Any:
    # Arrange helper: create an active session via the real SessionRegistry.
    return tt._sessions.create(FakeTarget())


def test_attach_mcp_unsupported_revision_raises_tt132(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    sid = _make_session_id(tt)
    svc = InstrumentService(sessions=tt._sessions, coordinator=tt._coordinator, runtime=tt._runtime)
    fake = FakeInstrumentProvider(protocol_version="2025-11-25")
    # Act & Assert
    with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
        tt._runtime.run(svc.attach_mcp(sid, provider=fake))
    err = exc_info.value
    assert err.code == "TT-132"
    assert err.provider == "mcp"
    assert err.offered == "2025-11-25"
    assert err.required == "2026-07-28"


def test_attach_mcp_refusal_leaves_no_binding_subsequent_tools_raises_tt130(
    tmp_path: Path,
) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    sid = _make_session_id(tt)
    svc = InstrumentService(sessions=tt._sessions, coordinator=tt._coordinator, runtime=tt._runtime)
    fake = FakeInstrumentProvider(protocol_version="2025-11-25")
    # Act
    with pytest.raises(ProtocolVersionUnsupportedError):
        tt._runtime.run(svc.attach_mcp(sid, provider=fake))
    # Assert
    assert svc.bindings.has_binding(sid, "mcp") is False
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        tt._runtime.run(svc.list_tools(sid))
    assert exc_info.value.code == "TT-130"


def test_attach_mcp_default_path_refusal_raises_tt132(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    sid = _make_session_id(tt)
    svc = InstrumentService(sessions=tt._sessions, coordinator=tt._coordinator, runtime=tt._runtime)
    # Act & Assert
    with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
        tt._runtime.run(svc.attach_mcp(sid))
    assert exc_info.value.code == "TT-132"
    assert exc_info.value.provider == "mcp"
    assert exc_info.value.required == "2026-07-28"


def test_attach_mcp_unknown_session_propagates_tt080(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    svc = InstrumentService(sessions=tt._sessions, coordinator=tt._coordinator, runtime=tt._runtime)
    fake = FakeInstrumentProvider()
    # Act & Assert
    with pytest.raises(SessionNotFoundError) as exc_info:
        tt._runtime.run(svc.attach_mcp("ses_nonexistent_12345", provider=fake))
    assert exc_info.value.code == "TT-080"


def test_attach_mcp_closed_session_propagates_tt081(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    sid = _make_session_id(tt)
    tt._sessions.close(sid)
    svc = InstrumentService(sessions=tt._sessions, coordinator=tt._coordinator, runtime=tt._runtime)
    fake = FakeInstrumentProvider()
    # Act & Assert
    with pytest.raises(SessionClosedError) as exc_info:
        tt._runtime.run(svc.attach_mcp(sid, provider=fake))
    assert exc_info.value.code == "TT-081"


def test_mcp_endpoint_models_and_from_definition() -> None:
    # Arrange
    from taketurn.instrument.models import HttpEndpoint, McpEndpoint, StdioEndpoint

    http = HttpEndpoint(
        url="http://127.0.0.1:8000/mcp", allow_remote=False, headers_ref="token_ref"
    )
    stdio = StdioEndpoint(command=("npx", "-y", "@modelcontextprotocol/server-everything"))
    # Act & Assert
    assert http.url == "http://127.0.0.1:8000/mcp"
    assert stdio.command[0] == "npx"
    with pytest.raises(Exception):
        http.url = "mutated"  # type: ignore[misc]
    from taketurn.models import ConnectionDefinition

    now = datetime.now(timezone.utc)
    defn = ConnectionDefinition(
        connection_id="conn_test",  # type: ignore[arg-type]
        name="test",
        provider_kind="mcp",
        transport="stdio",
        endpoint="python -m mcp_server",
        created_at=now,
        allow_remote=False,
        secret_ref=None,
    )
    # Act
    endpoint = McpEndpoint.from_definition(defn)
    # Assert
    assert isinstance(endpoint, StdioEndpoint)
    assert endpoint.command == ("python", "-m", "mcp_server")


def test_instrument_service_routing_and_detach_idempotence(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    sid = _make_session_id(tt)
    svc = InstrumentService(sessions=tt._sessions, coordinator=tt._coordinator, runtime=tt._runtime)
    fake = FakeInstrumentProvider()
    # Act
    tt._runtime.run(svc.attach_mcp(sid, provider=fake))
    tools = tt._runtime.run(svc.list_tools(sid))
    result = tt._runtime.run(svc.call(sid, "test_tool", {"x": 1}))
    res_list = tt._runtime.run(svc.list_resources(sid))
    content = tt._runtime.run(svc.read(sid, "resource://test"))
    tt._runtime.run(svc.detach(sid))
    tt._runtime.run(svc.detach(sid))
    # Assert
    assert len(tools) == 1
    assert result.content[0].text == "ok"
    assert len(res_list) == 1
    assert content.text == "body"
    assert fake.close_calls >= 1
    with pytest.raises(InstrumentUnavailableError):
        tt._runtime.run(svc.list_tools(sid))


def test_instrument_service_duplicate_mcp_attach_raises_value_error(
    tmp_path: Path,
) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    sid = _make_session_id(tt)
    svc = InstrumentService(sessions=tt._sessions, coordinator=tt._coordinator, runtime=tt._runtime)
    fake = FakeInstrumentProvider()
    # Act
    tt._runtime.run(svc.attach_mcp(sid, provider=fake))
    # Assert
    with pytest.raises(ValueError, match="already exists"):
        tt._runtime.run(svc.attach_mcp(sid, provider=FakeInstrumentProvider()))


def test_binding_registry_bind_get_remove() -> None:
    # Arrange
    from taketurn.instrument.service import InstrumentBindingRegistry

    reg = InstrumentBindingRegistry()
    fake: Any = FakeInstrumentProvider()
    hs = ProviderHandshake(provider_kind="mcp", protocol_version="2026-07-28")
    # Act
    binding = reg.bind("ses_00000000000000000000000000000001", "mcp", fake, hs)  # type: ignore[arg-type]
    # Assert
    assert reg.has_binding("ses_00000000000000000000000000000001", "mcp") is True  # type: ignore[arg-type]
    assert reg.get("ses_00000000000000000000000000000001", "mcp") is binding  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="already exists"):
        reg.bind("ses_00000000000000000000000000000001", "mcp", fake, hs)  # type: ignore[arg-type]
    removed = reg.remove("ses_00000000000000000000000000000001", "mcp")  # type: ignore[arg-type]
    assert len(removed) == 1
    assert reg.remove("ses_00000000000000000000000000000001", "mcp") == []  # type: ignore[arg-type]
