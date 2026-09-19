"""M1 public value types with hand-written versioned serializers.

Leaf module: imports nothing from taketurn except SchemaVersionError.
"""

# CHANGELOG:
# - Phase 2 Sprint 1: Created frozen dataclasses with versioned serializers (OperationTiming,
#   ConnectionDefinition, SessionRecord), SecretToken wrapper, and SessionId/ConnectionId NewTypes.

from __future__ import annotations

import hmac
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import ClassVar, Literal, NewType

from taketurn.errors import SchemaVersionError

SessionId = NewType("SessionId", str)
ConnectionId = NewType("ConnectionId", str)


class SecretToken:
    """Wrap a sensitive credential string with elided formatting."""

    def __init__(self, value: str) -> None:
        """Store the secret value after validating it is non-empty.

        Args:
            value: Sensitive credential string. Must be a non-empty string.

        Raises:
            ValueError: If value is not a non-empty string.
        """
        if not isinstance(value, str) or not value:
            raise ValueError("value must be a non-empty string")
        self._value: str = value

    def __repr__(self) -> str:
        return "<SecretToken: [REDACTED]>"

    def __str__(self) -> str:
        return "<SecretToken: [REDACTED]>"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SecretToken):
            return hmac.compare_digest(self._value, other._value)
        return False

    def unwrap(self) -> str:
        """Return the wrapped secret value.

        Returns:
            The wrapped secret string.
        """
        return self._value


class SessionStatus(str, Enum):
    """Lifecycle state of a session."""

    ACTIVE = "ACTIVE"
    CANCELLING = "CANCELLING"
    CLOSED = "CLOSED"


@dataclass(frozen=True)
class OperationTiming:
    """Universal operation timing contract with construction validation."""

    before_ms: int = 0
    after_ms: int = 0
    timeout_ms: int | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.before_ms, bool)
            or not isinstance(self.before_ms, int)
            or self.before_ms < 0
        ):
            raise ValueError("before_ms must be a non-negative integer")
        if (
            isinstance(self.after_ms, bool)
            or not isinstance(self.after_ms, int)
            or self.after_ms < 0
        ):
            raise ValueError("after_ms must be a non-negative integer")
        if self.timeout_ms is not None:
            if (
                isinstance(self.timeout_ms, bool)
                or not isinstance(self.timeout_ms, int)
                or self.timeout_ms < 0
            ):
                raise ValueError("timeout_ms must be a non-negative integer or None")


def _require_schema_version(payload: Mapping[str, object], supported: int) -> int:
    schema_ver: object = payload.get("schema_version", 1)
    if not isinstance(schema_ver, int) or isinstance(schema_ver, bool):
        raise ValueError("schema_version must be an integer")
    if schema_ver > supported:
        raise SchemaVersionError(schema_ver, supported)
    return schema_ver


def _parse_created_at(raw: object) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("created_at must be an ISO 8601 string")
    try:
        return datetime.fromisoformat(raw)
    except Exception as exc:
        raise ValueError("created_at must be a valid ISO 8601 datetime string") from exc


@dataclass(frozen=True)
class ConnectionDefinition:
    """Persisted MCP connection definition without credential values."""

    connection_id: ConnectionId
    name: str
    provider_kind: Literal["mcp"]
    transport: Literal["streamable_http", "stdio"]
    endpoint: str
    created_at: datetime
    schema_version: int = 1
    allow_remote: bool = False
    secret_ref: str | None = None
    protocol_version: str | None = None
    extra: dict[str, object] = field(default_factory=dict)

    SUPPORTED_SCHEMA_VERSION: ClassVar[int] = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize to a dictionary including schema_version.

        Returns:
            Dictionary payload with ISO 8601 datetime and preserved extra keys.
        """
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "connection_id": str(self.connection_id),
            "name": self.name,
            "provider_kind": self.provider_kind,
            "transport": self.transport,
            "endpoint": self.endpoint,
            "created_at": self.created_at.isoformat(),
            "allow_remote": self.allow_remote,
            "secret_ref": self.secret_ref,
            "protocol_version": self.protocol_version,
        }
        for key, value in self.extra.items():
            if key not in payload:
                payload[key] = value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> ConnectionDefinition:
        """Parse a ConnectionDefinition from a dictionary payload.

        Args:
            payload: Mapping with connection fields and schema_version.

        Returns:
            Parsed ConnectionDefinition with unknown keys in extra.

        Raises:
            ValueError: If payload is not a mapping or a field is mistyped.
            SchemaVersionError: If the payload major version is unsupported.
        """
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)

        connection_id = payload.get("connection_id")
        if not isinstance(connection_id, str) or not connection_id:
            raise ValueError("connection_id must be a non-empty string")

        name = payload.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("name must be a non-empty string")

        provider_kind_raw = payload.get("provider_kind")
        if provider_kind_raw != "mcp":
            raise ValueError("provider_kind must be 'mcp'")
        provider_kind: Literal["mcp"] = provider_kind_raw

        transport_raw = payload.get("transport")
        if transport_raw not in ("streamable_http", "stdio"):
            raise ValueError("transport must be 'streamable_http' or 'stdio'")
        transport: Literal["streamable_http", "stdio"] = transport_raw

        endpoint = payload.get("endpoint")
        if not isinstance(endpoint, str) or not endpoint:
            raise ValueError("endpoint must be a non-empty string")

        created_at = _parse_created_at(payload.get("created_at"))

        allow_remote = payload.get("allow_remote", False)
        if not isinstance(allow_remote, bool):
            raise ValueError("allow_remote must be a boolean")

        secret_ref = payload.get("secret_ref", None)
        if secret_ref is not None and not isinstance(secret_ref, str):
            raise ValueError("secret_ref must be a string or None")

        protocol_version = payload.get("protocol_version", None)
        if protocol_version is not None and not isinstance(protocol_version, str):
            raise ValueError("protocol_version must be a string or None")

        known_keys = {
            "schema_version",
            "connection_id",
            "name",
            "provider_kind",
            "transport",
            "endpoint",
            "created_at",
            "allow_remote",
            "secret_ref",
            "protocol_version",
        }
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        return ConnectionDefinition(
            connection_id=ConnectionId(connection_id),
            name=name,
            provider_kind=provider_kind,
            transport=transport,
            endpoint=endpoint,
            created_at=created_at,
            schema_version=schema_ver,
            allow_remote=allow_remote,
            secret_ref=secret_ref,
            protocol_version=protocol_version,
            extra=extra,
        )


@dataclass(frozen=True)
class SessionRecord:
    """Persisted-form subset of a session record (M1)."""

    session_id: SessionId
    status: SessionStatus
    origin: Literal["created", "attached"]
    target_key: str
    created_at: datetime
    schema_version: int = 1
    closed_at: datetime | None = None
    token: SecretToken | None = None
    extra: dict[str, object] = field(default_factory=dict)

    SUPPORTED_SCHEMA_VERSION: ClassVar[int] = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize to a dictionary, structurally omitting the token.

        Returns:
            Dictionary payload without any token data.
        """
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "session_id": str(self.session_id),
            "status": self.status.value,
            "origin": self.origin,
            "target_key": self.target_key,
            "created_at": self.created_at.isoformat(),
            "closed_at": self.closed_at.isoformat()
            if self.closed_at is not None
            else None,
        }
        for key, value in self.extra.items():
            if key not in payload and key != "token":
                payload[key] = value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> SessionRecord:
        """Parse a SessionRecord from a dictionary payload.

        Args:
            payload: Mapping with session fields and schema_version.

        Returns:
            Parsed SessionRecord with token always None and unknown keys in extra.

        Raises:
            ValueError: If payload is not a mapping or a field is mistyped.
            SchemaVersionError: If the payload major version is unsupported.
        """
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)

        session_id = payload.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id must be a non-empty string")

        status_raw = payload.get("status")
        if not isinstance(status_raw, str):
            raise ValueError("status must be a string")
        try:
            status = SessionStatus(status_raw)
        except ValueError as exc:
            raise ValueError(
                f"status must be one of {[s.value for s in SessionStatus]}"
            ) from exc

        origin_raw = payload.get("origin")
        if origin_raw not in ("created", "attached"):
            raise ValueError("origin must be 'created' or 'attached'")
        origin: Literal["created", "attached"] = origin_raw

        target_key = payload.get("target_key")
        if not isinstance(target_key, str) or not target_key:
            raise ValueError("target_key must be a non-empty string")

        created_at = _parse_created_at(payload.get("created_at"))

        closed_at_raw = payload.get("closed_at", None)
        closed_at: datetime | None = None
        if closed_at_raw is not None:
            if not isinstance(closed_at_raw, str):
                raise ValueError("closed_at must be an ISO 8601 string or None")
            try:
                closed_at = datetime.fromisoformat(closed_at_raw)
            except Exception as exc:
                raise ValueError(
                    "closed_at must be a valid ISO 8601 datetime string"
                ) from exc

        known_keys = {
            "schema_version",
            "session_id",
            "status",
            "origin",
            "target_key",
            "created_at",
            "closed_at",
            "token",
        }
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        return SessionRecord(
            session_id=SessionId(session_id),
            status=status,
            origin=origin,
            target_key=target_key,
            created_at=created_at,
            schema_version=schema_ver,
            closed_at=closed_at,
            token=None,
            extra=extra,
        )
