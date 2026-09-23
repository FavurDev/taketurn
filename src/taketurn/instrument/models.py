"""Provider-neutral normalized instrumentation models (Phase 5 Sprint 1 Task 2).

Leaf module: imports standard library and taketurn.errors only.

Exports ContentBlock, ToolDescriptor, ResourceDescriptor, ToolResult,
ResourceContent, and ProviderHandshake as frozen dataclasses with
hand-written versioned serializers.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Union

from taketurn.errors import SchemaVersionError

JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject = Union[dict[str, JsonValue]]


def _require_schema_version(payload: Mapping[str, object], supported: int) -> int:
    """Validate payload schema version against the supported version."""
    schema_ver: object = payload.get("schema_version", 1)
    if isinstance(schema_ver, bool) or not isinstance(schema_ver, int):
        raise ValueError("schema_version must be an integer")
    if schema_ver > supported:
        raise SchemaVersionError(schema_ver, supported)
    return schema_ver


@dataclass(frozen=True)
class ContentBlock:
    """Normalized text content block (v1 normalizes text only)."""

    text: str
    type: Literal["text"] = "text"
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version."""
        return {
            "schema_version": self.schema_version,
            "type": self.type,
            "text": self.text,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ContentBlock:
        """Parse a ContentBlock with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        type_raw = payload.get("type", "text")
        if type_raw != "text":
            raise ValueError("type must be 'text'")
        text_raw = payload.get("text")
        if not isinstance(text_raw, str):
            raise ValueError("text must be a string")
        return ContentBlock(type="text", text=text_raw, schema_version=schema_ver)


@dataclass(frozen=True)
class ToolDescriptor:
    """Normalized tool descriptor with extra preservation."""

    name: str
    input_schema: JsonObject
    fingerprint: str
    description: str | None = None
    extra: dict[str, JsonValue] = field(default_factory=dict)
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version and preserved extras."""
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "fingerprint": self.fingerprint,
        }
        for key, value in self.extra.items():
            if key not in payload:
                payload[key] = value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ToolDescriptor:
        """Parse a ToolDescriptor with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        name = payload.get("name")
        if not isinstance(name, str) or name == "":
            raise ValueError("name must be a non-empty string")
        description = payload.get("description")
        if description is not None and not isinstance(description, str):
            raise ValueError("description must be a string or None")
        input_schema = payload.get("input_schema")
        if not isinstance(input_schema, Mapping):
            raise ValueError("input_schema must be a mapping")
        fingerprint = payload.get("fingerprint")
        if not isinstance(fingerprint, str) or fingerprint == "":
            raise ValueError("fingerprint must be a non-empty string")
        known_keys = {"schema_version", "name", "description", "input_schema", "fingerprint"}
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        return ToolDescriptor(
            name=name,
            description=description,
            input_schema=dict(input_schema),
            fingerprint=fingerprint,
            extra=extra,  # type: ignore[arg-type]
            schema_version=schema_ver,
        )


@dataclass(frozen=True)
class ResourceDescriptor:
    """Normalized resource descriptor with extra preservation."""

    uri: str
    name: str
    fingerprint: str
    mime_type: str | None = None
    extra: dict[str, JsonValue] = field(default_factory=dict)
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version and preserved extras."""
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "uri": self.uri,
            "name": self.name,
            "mime_type": self.mime_type,
            "fingerprint": self.fingerprint,
        }
        for key, value in self.extra.items():
            if key not in payload:
                payload[key] = value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ResourceDescriptor:
        """Parse a ResourceDescriptor with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        uri = payload.get("uri")
        if not isinstance(uri, str) or uri == "":
            raise ValueError("uri must be a non-empty string")
        name = payload.get("name")
        if not isinstance(name, str) or name == "":
            raise ValueError("name must be a non-empty string")
        mime_type = payload.get("mime_type")
        if mime_type is not None and not isinstance(mime_type, str):
            raise ValueError("mime_type must be a string or None")
        fingerprint = payload.get("fingerprint")
        if not isinstance(fingerprint, str) or fingerprint == "":
            raise ValueError("fingerprint must be a non-empty string")
        known_keys = {"schema_version", "uri", "name", "mime_type", "fingerprint"}
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        return ResourceDescriptor(
            uri=uri,
            name=name,
            mime_type=mime_type,
            fingerprint=fingerprint,
            extra=extra,  # type: ignore[arg-type]
            schema_version=schema_ver,
        )


@dataclass(frozen=True)
class ToolResult:
    """Normalized tool result; structured=None is conformant (ADR-506)."""

    content: tuple[ContentBlock, ...] = ()
    structured: JsonObject | None = None
    is_error: bool = False
    extra: dict[str, JsonValue] = field(default_factory=dict)
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version and preserved extras."""
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "content": [block.to_dict() for block in self.content],
            "structured": self.structured,
            "is_error": self.is_error,
        }
        for key, value in self.extra.items():
            if key not in payload:
                payload[key] = value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ToolResult:
        """Parse a ToolResult with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        raw_content = payload.get("content", [])
        if not isinstance(raw_content, (list, tuple)):
            raise ValueError("content must be a list or tuple")
        blocks: list[ContentBlock] = []
        for item in raw_content:
            if not isinstance(item, Mapping):
                raise ValueError("each content block must be a mapping")
            blocks.append(ContentBlock.from_dict(item))
        structured_raw = payload.get("structured", None)
        if structured_raw is not None and not isinstance(structured_raw, Mapping):
            raise ValueError("structured must be a mapping or None")
        structured: JsonObject | None = dict(structured_raw) if structured_raw is not None else None
        is_error = payload.get("is_error", False)
        if not isinstance(is_error, bool):
            raise ValueError("is_error must be a boolean")
        known_keys = {"schema_version", "content", "structured", "is_error"}
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        return ToolResult(
            content=tuple(blocks),
            structured=structured,
            is_error=is_error,
            extra=extra,  # type: ignore[arg-type]
            schema_version=schema_ver,
        )


@dataclass(frozen=True)
class ResourceContent:
    """Normalized textual resource content."""

    uri: str
    text: str
    mime_type: str | None = None
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version."""
        return {
            "schema_version": self.schema_version,
            "uri": self.uri,
            "mime_type": self.mime_type,
            "text": self.text,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ResourceContent:
        """Parse a ResourceContent with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        uri = payload.get("uri")
        if not isinstance(uri, str) or uri == "":
            raise ValueError("uri must be a non-empty string")
        mime_type = payload.get("mime_type")
        if mime_type is not None and not isinstance(mime_type, str):
            raise ValueError("mime_type must be a string or None")
        text = payload.get("text")
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        return ResourceContent(uri=uri, mime_type=mime_type, text=text, schema_version=schema_ver)


@dataclass(frozen=True)
class ProviderHandshake:
    """Negotiated provider handshake record."""

    provider_kind: Literal["mcp", "ttic"]
    protocol_version: str
    server_name: str | None = None
    sdk_version: str | None = None
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version."""
        return {
            "schema_version": self.schema_version,
            "provider_kind": self.provider_kind,
            "protocol_version": self.protocol_version,
            "server_name": self.server_name,
            "sdk_version": self.sdk_version,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ProviderHandshake:
        """Parse a ProviderHandshake with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        provider_kind = payload.get("provider_kind")
        if provider_kind not in ("mcp", "ttic"):
            raise ValueError("provider_kind must be 'mcp' or 'ttic'")
        protocol_version = payload.get("protocol_version")
        if not isinstance(protocol_version, str) or protocol_version == "":
            raise ValueError("protocol_version must be a non-empty string")
        server_name = payload.get("server_name")
        if server_name is not None and not isinstance(server_name, str):
            raise ValueError("server_name must be a string or None")
        sdk_version = payload.get("sdk_version")
        if sdk_version is not None and not isinstance(sdk_version, str):
            raise ValueError("sdk_version must be a string or None")
        return ProviderHandshake(
            provider_kind=provider_kind,
            protocol_version=protocol_version,
            server_name=server_name,
            sdk_version=sdk_version,
            schema_version=schema_ver,
        )
