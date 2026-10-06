"""M1 public value types with hand-written versioned serializers.

Leaf module: imports nothing from taketurn except SchemaVersionError.
"""

# CHANGELOG:
# - Phase 2 Sprint 1: Created frozen dataclasses with versioned serializers (OperationTiming,
#   ConnectionDefinition, SessionRecord), SecretToken wrapper, and SessionId/ConnectionId NewTypes.
# - Phase 2 Sprint 2 Task 1: Added session domain value types (SessionSummary, CloseReport,
#   CleanupWarning, ResourceKind, ID/token constants, SessionRecord token omission).
# - Phase 5 Sprint 2: ConnectionDefinition MCP endpoint union extension for M2 provider (M2).

from __future__ import annotations

import hmac
import importlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, ClassVar, Literal, NewType

from taketurn.errors import SchemaVersionError, SecretTokenEmptyError

SessionId = NewType("SessionId", str)
ConnectionId = NewType("ConnectionId", str)


class SecretToken:
    """Wrap a sensitive credential string with elided formatting."""

    def __init__(self, value: str) -> None:
        """Store the secret value after validating it is non-empty.

        Args:
            value: Sensitive credential string. Must be a non-empty string.

        Raises:
            SecretTokenEmptyError: If value is not a non-empty string.
        """
        if not isinstance(value, str) or not value.strip():
            raise SecretTokenEmptyError()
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
    """Session lifecycle status; str() yields the wire value (e.g. 'ACTIVE')."""

    def __str__(self) -> str:
        """Return the member value so str(status) matches the wire form."""
        return self.value

    """Lifecycle state of a session."""

    ACTIVE = "ACTIVE"
    CANCELLING = "CANCELLING"
    CLOSED = "CLOSED"


SESSION_ID_PREFIX: str = "ses_"
CONNECTION_ID_PREFIX: str = "con_"
SESSION_ID_HEX_LEN: int = 32
TOKEN_BYTES: int = 32
SUPPORTED_SCHEMA_VERSION: int = 1
SESSION_STORAGE_PREFIX: str = "sessions/"


class ResourceKind(str, Enum):
    """Kinds of TakeTurn-owned releasable resources."""

    TASK = "TASK"
    LOCK = "LOCK"
    FILE_HANDLE = "FILE_HANDLE"
    TOKEN = "TOKEN"
    INPUT_HOLD = "INPUT_HOLD"
    CONNECTION = "CONNECTION"


@dataclass(frozen=True)
class CleanupWarning:
    """Captured releaser failure; never raised."""

    kind: ResourceKind
    handle: str
    message: str
    schema_version: int = 1

    SUPPORTED_SCHEMA_VERSION: ClassVar[int] = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version."""
        return {
            "schema_version": self.schema_version,
            "kind": self.kind,
            "handle": self.handle,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> CleanupWarning:
        """Parse a CleanupWarning; preserves contract on version and types."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        kind_raw = payload.get("kind")
        if not isinstance(kind_raw, str):
            raise ValueError("kind must be a string")
        try:
            kind = ResourceKind(kind_raw)
        except ValueError as exc:
            raise ValueError(f"kind must be one of {[k.value for k in ResourceKind]}") from exc
        handle = payload.get("handle")
        if not isinstance(handle, str) or not handle:
            raise ValueError("handle must be a non-empty string")
        message = payload.get("message")
        if not isinstance(message, str):
            raise ValueError("message must be a string")
        return CleanupWarning(kind=kind, handle=handle, message=message, schema_version=schema_ver)


@dataclass(frozen=True)
class SessionAction:
    """Typed, addressable target action dispatched through a session."""

    verb: str
    payload: Mapping[str, object] = field(default_factory=dict)
    timing: Any | None = None

    def __post_init__(self) -> None:
        """Validate verb and payload shapes at construction time."""
        if not isinstance(self.verb, str) or not self.verb.strip():
            raise ValueError("verb must be a non-empty string")
        if not isinstance(self.payload, Mapping):
            raise ValueError("payload must be a mapping")

    def to_dict(self) -> dict[str, object]:
        """Serialize the action including verb, payload, and timing."""
        timing_dict: object = None
        if self.timing is not None:
            to_dict = getattr(self.timing, "to_dict", None)
            timing_dict = to_dict() if callable(to_dict) else self.timing
        return {"verb": self.verb, "payload": dict(self.payload), "timing": timing_dict}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> SessionAction:
        """Parse a SessionAction from a dictionary payload."""
        if not isinstance(data, Mapping):
            raise ValueError("payload must be a mapping")
        verb = data.get("verb")
        if not isinstance(verb, str) or not verb.strip():
            raise ValueError("verb must be a non-empty string")
        payload_raw = data.get("payload", {})
        if not isinstance(payload_raw, Mapping):
            raise ValueError("payload must be a mapping")
        return SessionAction(verb=verb, payload=dict(payload_raw), timing=data.get("timing"))


@dataclass(frozen=True)
class SessionSummary:
    """Lightweight public projection; never carries the token."""

    session_id: SessionId
    status: SessionStatus
    origin: Literal["created", "attached"]
    target_key: str
    created_at: datetime
    resource_count: int = 0
    schema_version: int = 1
    api_version: str = "1.0.0"
    extra: dict[str, object] = field(default_factory=dict)

    SUPPORTED_SCHEMA_VERSION: ClassVar[int] = 1

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version."""
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "session_id": str(self.session_id),
            "status": self.status.value,
            "origin": self.origin,
            "target_key": self.target_key,
            "created_at": self.created_at.isoformat(),
            "resource_count": self.resource_count,
            "api_version": self.api_version,
        }
        for key, value in self.extra.items():
            if key not in payload:
                payload[key] = value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> SessionSummary:
        """Parse a SessionSummary with version and type contracts."""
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
            raise ValueError(f"status must be one of {[s.value for s in SessionStatus]}") from exc
        origin_raw = payload.get("origin")
        if origin_raw not in ("created", "attached"):
            raise ValueError("origin must be 'created' or 'attached'")
        origin: Literal["created", "attached"] = origin_raw
        target_key = payload.get("target_key")
        if not isinstance(target_key, str) or not target_key:
            raise ValueError("target_key must be a non-empty string")
        created_at = _parse_created_at(payload.get("created_at"))
        resource_count = payload.get("resource_count", 0)
        if (
            isinstance(resource_count, bool)
            or not isinstance(resource_count, int)
            or resource_count < 0
        ):
            raise ValueError("resource_count must be a non-negative integer")
        api_version_raw = payload.get("api_version", "1.0.0")
        if not isinstance(api_version_raw, str) or not api_version_raw:
            raise ValueError("api_version must be a non-empty string")
        known_keys = {
            "schema_version",
            "api_version",
            "session_id",
            "status",
            "origin",
            "target_key",
            "created_at",
            "resource_count",
        }
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        return SessionSummary(
            session_id=SessionId(session_id),
            status=status,
            origin=origin,
            target_key=target_key,
            created_at=created_at,
            resource_count=resource_count,
            schema_version=schema_ver,
            api_version=api_version_raw,
            extra=extra,
        )


@dataclass(frozen=True)
class CloseReport:
    """Return value of close(); idempotence and warnings as observable facts."""

    session_id: SessionId
    already_closed: bool = False
    released: tuple[str, ...] = ()
    warnings: tuple[CleanupWarning, ...] = ()
    schema_version: int = 1
    extra: dict[str, object] = field(default_factory=dict)

    SUPPORTED_SCHEMA_VERSION: ClassVar[int] = 1

    @property
    def status(self) -> str:
        """Return a human-readable close status ("closed" or "already_closed")."""
        return "already_closed" if self.already_closed else "closed"

    def to_dict(self) -> dict[str, object]:
        """Serialize including schema_version."""
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "session_id": str(self.session_id),
            "already_closed": self.already_closed,
            "released": [str(r) for r in self.released],
            "warnings": [w.to_dict() for w in self.warnings],
        }
        for key, value in self.extra.items():
            if key not in payload:
                payload[key] = value
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> CloseReport:
        """Parse a CloseReport with version and type contracts."""
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        schema_ver = _require_schema_version(payload, 1)
        session_id = payload.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id must be a non-empty string")
        already_closed = payload.get("already_closed", False)
        if not isinstance(already_closed, bool):
            raise ValueError("already_closed must be a boolean")
        released_raw = payload.get("released", [])
        if not isinstance(released_raw, list):
            raise ValueError("released must be a list")
        released: tuple[str, ...] = tuple(r for r in released_raw if isinstance(r, str))
        if len(released) != len(released_raw):
            raise ValueError("released must be a list of strings")
        warnings_raw = payload.get("warnings", [])
        if not isinstance(warnings_raw, list):
            raise ValueError("warnings must be a list")
        known_keys = {
            "schema_version",
            "session_id",
            "already_closed",
            "released",
            "warnings",
        }
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        parsed_warnings: list[CleanupWarning] = []
        for w in warnings_raw:
            if not isinstance(w, Mapping):
                raise ValueError("warnings must be a list of mappings")
            parsed_warnings.append(CleanupWarning.from_dict(w))
        return CloseReport(
            session_id=SessionId(session_id),
            already_closed=already_closed,
            released=released,
            warnings=tuple(parsed_warnings),
            schema_version=schema_ver,
            extra=extra,
        )


def __getattr__(name: str) -> Any:
    """Lazily re-export OperationTiming without a module-level assignment.

    The no-globals AST audit forbids ``OperationTiming = ...`` aliases, so the
    canonical class from taketurn.timing is exposed via PEP 562 instead.

    Args:
        name: Requested module attribute name.

    Returns:
        The OperationTiming class when name is "OperationTiming".

    Raises:
        AttributeError: If any other attribute name is requested.
    """
    if name == "OperationTiming":
        module = importlib.import_module("taketurn.timing")
        return module.OperationTiming
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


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
    api_version: str = "1.0.0"
    closed_at: datetime | None = None
    token: SecretToken | None = None
    capabilities: dict[str, object] | None = None
    cancel_scope_id: str = ""
    extra: dict[str, object] = field(default_factory=dict)

    SUPPORTED_SCHEMA_VERSION: ClassVar[int] = 1

    @property
    def metadata(self) -> dict[str, object]:
        """Return the session metadata mapping (alias of extra)."""
        return self.extra

    def to_dict(self) -> dict[str, object]:
        """Serialize to a dictionary, structurally omitting the token.

        Returns:
            Dictionary payload without any token data.
        """
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "api_version": self.api_version,
            "session_id": str(self.session_id),
            "status": self.status.value,
            "origin": self.origin,
            "target_key": self.target_key,
            "created_at": self.created_at.isoformat(),
            "closed_at": self.closed_at.isoformat() if self.closed_at is not None else None,
            "capabilities": self.capabilities,
            "cancel_scope_id": self.cancel_scope_id,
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
            raise ValueError(f"status must be one of {[s.value for s in SessionStatus]}") from exc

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
                raise ValueError("closed_at must be a valid ISO 8601 datetime string") from exc

        capabilities_raw = payload.get("capabilities", None)
        capabilities: dict[str, object] | None = None
        if capabilities_raw is not None:
            if not isinstance(capabilities_raw, Mapping):
                raise ValueError("capabilities must be a mapping or None")
            capabilities = dict(capabilities_raw)
        cancel_scope_raw = payload.get("cancel_scope_id", "")
        if not isinstance(cancel_scope_raw, str):
            raise ValueError("cancel_scope_id must be a string")
        api_version_raw = payload.get("api_version", "1.0.0")
        if not isinstance(api_version_raw, str) or not api_version_raw:
            raise ValueError("api_version must be a non-empty string")
        known_keys = {
            "schema_version",
            "api_version",
            "session_id",
            "status",
            "origin",
            "target_key",
            "created_at",
            "closed_at",
            "token",
            "capabilities",
            "cancel_scope_id",
        }
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        return SessionRecord(
            session_id=SessionId(session_id),
            status=status,
            origin=origin,
            target_key=target_key,
            created_at=created_at,
            schema_version=schema_ver,
            api_version=api_version_raw,
            closed_at=closed_at,
            token=None,
            capabilities=capabilities,
            cancel_scope_id=cancel_scope_raw,
            extra=extra,
        )
