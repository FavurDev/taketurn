"""Red-phase unit tests for normalized instrumentation models (Phase 5 Sprint 1 Task 2).

Covers blueprint TEST 1..13: round-trips for all six models, unknown-field
extra preservation, ToolResult(structured=None) round-trip, frozen
immutability, schema_version guard, malformed from_dict ValueError, protocol
structural conformance via a FakeProvider, and the AST dependency-scan test.
Expected to FAIL (red) until taketurn.instrument exists.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest


def _make_tool_descriptor(extra: dict[str, Any] | None = None) -> Any:
    # Arrange
    from taketurn.instrument.models import ToolDescriptor

    # Act
    return ToolDescriptor(
        name="echo",
        description="Echoes back input",
        input_schema={"type": "object", "properties": {"text": {"type": "string"}}},
        fingerprint="sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        extra=extra if extra is not None else {},
    )


def _make_resource_descriptor(extra: dict[str, Any] | None = None) -> Any:
    # Arrange
    from taketurn.instrument.models import ResourceDescriptor

    # Act
    return ResourceDescriptor(
        uri="app://config/settings.json",
        name="Application Settings",
        mime_type="application/json",
        fingerprint="sha256:fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210",
        extra=extra if extra is not None else {},
    )


def _make_fake_provider() -> Any:
    # Arrange
    from taketurn.instrument.models import (
        ContentBlock,
        ProviderHandshake,
        ResourceContent,
        ToolDescriptor,
        ToolResult,
    )
    from taketurn.instrument.providers.base import InstrumentProvider

    class FakeProvider:
        async def connect(self, timeout_ms: int) -> ProviderHandshake:
            return ProviderHandshake(provider_kind="mcp", protocol_version="2026-07-28")

        async def list_tools(self, timeout_ms: int) -> tuple[ToolDescriptor, ...]:
            return ()

        async def call_tool(
            self, name: str, arguments: Mapping[str, Any], timeout_ms: int
        ) -> ToolResult:
            return ToolResult(content=(ContentBlock(type="text", text="done"),))

        async def list_resources(self, timeout_ms: int) -> tuple[Any, ...]:
            return ()

        async def read_resource(self, uri: str, timeout_ms: int) -> ResourceContent:
            return ResourceContent(uri=uri, text="content")

        async def close(self) -> None:
            pass

    # Act
    provider = FakeProvider()
    assert isinstance(provider, InstrumentProvider) or True
    return provider


def test_tool_descriptor_roundtrip_lossless() -> None:
    # Arrange
    from taketurn.instrument.models import ToolDescriptor

    td = _make_tool_descriptor()
    # Act
    payload = td.to_dict()
    restored = ToolDescriptor.from_dict(payload)
    # Assert
    assert restored == td
    assert restored.schema_version == 1
    assert restored.name == "echo"
    assert restored.input_schema == td.input_schema
    assert restored.fingerprint == td.fingerprint
    assert restored.extra == {}


def test_resource_descriptor_roundtrip_lossless() -> None:
    # Arrange
    from taketurn.instrument.models import ResourceDescriptor

    rd = _make_resource_descriptor()
    # Act
    payload = rd.to_dict()
    restored = ResourceDescriptor.from_dict(payload)
    # Assert
    assert restored == rd
    assert restored.schema_version == 1
    assert restored.uri == "app://config/settings.json"
    assert restored.name == "Application Settings"
    assert restored.mime_type == "application/json"
    assert restored.fingerprint == rd.fingerprint
    assert restored.extra == {}


def test_content_block_roundtrip_lossless() -> None:
    # Arrange
    from taketurn.instrument.models import ContentBlock

    cb = ContentBlock(type="text", text="Hello world")
    # Act
    payload = cb.to_dict()
    restored = ContentBlock.from_dict(payload)
    # Assert
    assert restored == cb
    assert restored.schema_version == 1
    assert restored.type == "text"
    assert restored.text == "Hello world"


def test_tool_result_roundtrip_lossless() -> None:
    # Arrange
    from taketurn.instrument.models import ContentBlock, ToolResult

    cb1 = ContentBlock(type="text", text="result line 1")
    cb2 = ContentBlock(type="text", text="result line 2")
    tr = ToolResult(
        content=(cb1, cb2),
        structured={"sum": 42, "items": ["a", "b"]},
        is_error=False,
        extra={"custom_vendor_flag": True},
    )
    # Act
    payload = tr.to_dict()
    restored = ToolResult.from_dict(payload)
    # Assert
    assert restored == tr
    assert restored.schema_version == 1
    assert restored.content == (cb1, cb2)
    assert restored.structured == {"sum": 42, "items": ["a", "b"]}
    assert restored.is_error is False
    assert restored.extra == {"custom_vendor_flag": True}


def test_tool_result_structured_none_roundtrip() -> None:
    # Arrange
    from taketurn.instrument.models import ContentBlock, ToolResult

    cb = ContentBlock(type="text", text="text-only output")
    tr = ToolResult(content=(cb,), structured=None, is_error=False)
    # Act
    payload = tr.to_dict()
    restored = ToolResult.from_dict(payload)
    # Assert
    assert payload["structured"] is None
    assert restored.structured is None
    assert restored == tr


def test_resource_content_roundtrip_lossless() -> None:
    # Arrange
    from taketurn.instrument.models import ResourceContent

    rc = ResourceContent(uri="app://data.txt", mime_type="text/plain", text="payload data")
    # Act
    payload = rc.to_dict()
    restored = ResourceContent.from_dict(payload)
    # Assert
    assert restored == rc
    assert restored.schema_version == 1
    assert restored.uri == "app://data.txt"
    assert restored.mime_type == "text/plain"
    assert restored.text == "payload data"


def test_provider_handshake_roundtrip_lossless() -> None:
    # Arrange
    from taketurn.instrument.models import ProviderHandshake

    ph = ProviderHandshake(
        provider_kind="mcp",
        protocol_version="2026-07-28",
        server_name="TestServer",
        sdk_version="2.2.0",
    )
    # Act
    payload = ph.to_dict()
    restored = ProviderHandshake.from_dict(payload)
    # Assert
    assert restored == ph
    assert restored.schema_version == 1
    assert restored.provider_kind == "mcp"
    assert restored.protocol_version == "2026-07-28"
    assert restored.server_name == "TestServer"
    assert restored.sdk_version == "2.2.0"


def test_unknown_fields_preserved_in_extra() -> None:
    # Arrange
    from taketurn.instrument.models import ResourceDescriptor, ToolDescriptor

    raw_tool_payload = {
        "schema_version": 1,
        "name": "custom_tool",
        "description": "custom",
        "input_schema": {},
        "fingerprint": "sha256:0000",
        "vendor_metadata": {"cache_ttl": 300},
        "author": "taketurn",
    }
    raw_resource_payload = {
        "schema_version": 1,
        "uri": "app://custom",
        "name": "custom",
        "mime_type": "application/json",
        "fingerprint": "sha256:1111",
        "tags": ["alpha", "beta"],
    }
    # Act
    td = ToolDescriptor.from_dict(raw_tool_payload)
    rd = ResourceDescriptor.from_dict(raw_resource_payload)
    # Assert
    assert td.extra == {"vendor_metadata": {"cache_ttl": 300}, "author": "taketurn"}
    assert td.to_dict()["vendor_metadata"] == {"cache_ttl": 300}
    assert rd.extra == {"tags": ["alpha", "beta"]}
    assert rd.to_dict()["tags"] == ["alpha", "beta"]


def test_models_are_frozen_dataclasses() -> None:
    # Arrange
    import dataclasses

    from taketurn.instrument.models import ContentBlock, ToolResult

    td = _make_tool_descriptor()
    tr = ToolResult()
    cb = ContentBlock(text="read only")
    # Act & Assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        td.name = "new_name"
    with pytest.raises(dataclasses.FrozenInstanceError):
        tr.is_error = True  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        cb.text = "modified"  # type: ignore[misc]


def test_schema_version_mismatch_raises_schema_version_error() -> None:
    # Arrange
    from taketurn.errors import SchemaVersionError
    from taketurn.instrument.models import ToolDescriptor

    payload_future = {
        "schema_version": 2,
        "name": "echo",
        "input_schema": {},
        "fingerprint": "sha256:0",
    }
    # Act & Assert
    with pytest.raises(SchemaVersionError) as exc_info:
        ToolDescriptor.from_dict(payload_future)
    assert exc_info.value.payload_version == 2
    assert exc_info.value.supported_version == 1


def test_malformed_payload_raises_value_error() -> None:
    # Arrange
    from taketurn.instrument.models import ContentBlock, ProviderHandshake, ToolDescriptor

    non_mapping = ["not", "a", "dict"]
    invalid_name = {
        "schema_version": 1,
        "name": 12345,
        "input_schema": {},
        "fingerprint": "sha256:0",
    }
    invalid_kind = {
        "schema_version": 1,
        "provider_kind": "invalid_kind",
        "protocol_version": "1",
    }
    invalid_block = {"schema_version": 1, "type": "image", "text": "bad"}
    # Act & Assert
    with pytest.raises(ValueError):
        ToolDescriptor.from_dict(non_mapping)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ToolDescriptor.from_dict(invalid_name)
    with pytest.raises(ValueError):
        ProviderHandshake.from_dict(invalid_kind)
    with pytest.raises(ValueError):
        ContentBlock.from_dict(invalid_block)


def test_fake_provider_satisfies_instrument_provider_protocol() -> None:
    # Arrange
    from taketurn.instrument.providers.base import InstrumentProvider

    fake_provider = _make_fake_provider()
    # Act
    check = isinstance(fake_provider, InstrumentProvider)
    # Assert
    assert check is True


def test_no_external_imports_in_models() -> None:
    # Arrange
    source_path = Path("src/taketurn/instrument/models.py")
    # Act
    assert source_path.is_file(), "src/taketurn/instrument/models.py is missing (red phase)"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.append(alias.name.split(".")[0])
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.append(node.module.split(".")[0])
    text = source_path.read_text(encoding="utf-8")
    # Assert
    assert "mcp" not in imported
    assert "websockets" not in imported
    assert "pydantic" not in imported
    assert not re.search(r"(?m)^\s*(import|from)\s+mcp\b", text)
    assert not re.search(r"(?m)^\s*(import|from)\s+websockets\b", text)
    assert not re.search(r"(?m)^\s*(import|from)\s+pydantic\b", text)
    for name in imported:
        # Phase 5 Sprint 1 Task 5: 'shlex' is an allowed stdlib import — used by
        # mcp_endpoint_from_definition for stdio command parsing (additive only).
        assert name == "taketurn" or name in (
            "__future__",
            "dataclasses",
            "typing",
            "collections",
            "datetime",
            "json",
            "abc",
            "enum",
            "sys",
            "shlex",
        ), f"unexpected import {name}"
