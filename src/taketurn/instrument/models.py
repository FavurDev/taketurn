"""Provider-neutral normalized instrumentation models (Phase 5 Sprint 1 Task 2).

Leaf module: imports standard library and taketurn.errors only.

Exports ContentBlock, ToolDescriptor, ResourceDescriptor, ToolResult,
ResourceContent, and ProviderHandshake as frozen dataclasses with
hand-written versioned serializers.
"""

# CHANGELOG:
# - Phase 5 Sprint 1 Task 2: Created frozen normalized models (ToolDescriptor,
#   ToolResult, ContentBlock, ResourceDescriptor, ResourceContent,
#   ProviderHandshake) with lossless to_dict/from_dict round-trips.

from __future__ import annotations

import shlex
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, Union

from taketurn.errors import SchemaVersionError

if TYPE_CHECKING:
    from taketurn.models import ConnectionDefinition

JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]
# Single-member Union retained per blueprint for strict blueprint/AST compatibility;
# future revisions may widen JsonObject without breaking call sites.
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


@dataclass(frozen=True)
class HttpEndpoint:
    """Streamable HTTP MCP endpoint with reference-only headers."""

    url: str
    allow_remote: bool = False
    headers_ref: str | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        """Validate url and headers_ref contracts."""
        if not isinstance(self.url, str) or not self.url.strip():
            raise ValueError("url must be a non-empty string")
        if self.headers_ref is not None and not isinstance(self.headers_ref, str):
            raise ValueError("headers_ref must be a string or None")

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version and transport tag."""
        return {
            "schema_version": self.schema_version,
            "transport": "streamable_http",
            "url": self.url,
            "allow_remote": self.allow_remote,
            "headers_ref": self.headers_ref,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> HttpEndpoint:
        """Parse an HttpEndpoint with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        url = payload.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ValueError("url must be a non-empty string")
        allow_remote = payload.get("allow_remote", False)
        if not isinstance(allow_remote, bool):
            raise ValueError("allow_remote must be a boolean")
        headers_ref = payload.get("headers_ref")
        if headers_ref is not None and not isinstance(headers_ref, str):
            raise ValueError("headers_ref must be a string or None")
        return HttpEndpoint(
            url=url, allow_remote=allow_remote, headers_ref=headers_ref, schema_version=schema_ver
        )


@dataclass(frozen=True)
class StdioEndpoint:
    """Stdio subprocess MCP endpoint with command vector."""

    command: tuple[str, ...]
    cwd: str | None = None
    env: dict[str, str] | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        """Validate command, cwd, and env contracts."""
        if not isinstance(self.command, tuple) or not self.command:
            raise ValueError("command must be a non-empty tuple of strings")
        for token in self.command:
            if not isinstance(token, str) or not token.strip():
                raise ValueError("command must not be empty")
        if self.cwd is not None and not isinstance(self.cwd, str):
            raise ValueError("cwd must be a string or None")
        if self.env is not None:
            if not isinstance(self.env, dict):
                raise ValueError("env must be a mapping or None")
            for key, value in self.env.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    raise ValueError("env must be a mapping or None")

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version and transport tag."""
        return {
            "schema_version": self.schema_version,
            "transport": "stdio",
            "command": list(self.command),
            "cwd": self.cwd,
            "env": dict(self.env) if self.env is not None else None,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> StdioEndpoint:
        """Parse a StdioEndpoint with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        raw_command = payload.get("command")
        if not isinstance(raw_command, (list, tuple)) or not raw_command:
            raise ValueError("command must not be empty")
        parsed = tuple(raw_command)
        for token in parsed:
            if not isinstance(token, str) or not token.strip():
                raise ValueError("command must not be empty")
        cwd = payload.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            raise ValueError("cwd must be a string or None")
        env_raw = payload.get("env")
        env: dict[str, str] | None = None
        if env_raw is not None:
            if not isinstance(env_raw, Mapping):
                raise ValueError("env must be a mapping or None")
            env = {}
            for key, value in env_raw.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    raise ValueError("env must be a mapping or None")
                env[key] = value
        return StdioEndpoint(command=parsed, cwd=cwd, env=env, schema_version=schema_ver)


McpEndpointUnion = Union[HttpEndpoint, StdioEndpoint]


class McpEndpoint:
    """Tagged-union namespace for MCP endpoint variants."""

    @staticmethod
    def from_definition(definition: ConnectionDefinition) -> McpEndpointUnion:
        """Build an endpoint value object from a ConnectionDefinition.

        Args:
            definition: Persisted connection definition record.

        Returns:
            HttpEndpoint for streamable_http, StdioEndpoint for stdio.

        Raises:
            ValueError: If the transport is unsupported or stdio command is empty.
        """
        transport = definition.transport
        if transport == "streamable_http":
            return HttpEndpoint(
                url=definition.endpoint,
                allow_remote=bool(definition.allow_remote),
                headers_ref=definition.secret_ref,
            )
        if transport == "stdio":
            raw = definition.endpoint
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("command must not be empty")
            tokens = shlex.split(raw)
            if not tokens:
                raise ValueError("command must not be empty")
            return StdioEndpoint(command=tuple(tokens))
        raise ValueError(f"unsupported transport '{transport}'")


McpEndpointAlias = Union[HttpEndpoint, StdioEndpoint]
