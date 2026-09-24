"""TTIC registration handshake: first-frame validation, token auth, version negotiation.

Stdlib-only message transformer consuming wire.py and SessionRegistry.
Never imports websockets; never logs or persists tokens.
"""

# CHANGELOG:
# - Phase 5 Sprint 3 Task 3: Created TticHandshake transformer with token
#   trust, integer version negotiation, and duplicate-binding refusal.
# - Phase 5 Sprint 4 Task 9: Hardened register length handling (TD-520).

from __future__ import annotations

import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from taketurn.errors import (
    PayloadTooLargeError,
    ProtocolVersionUnsupportedError,
    ProtocolViolationError,
    SessionNotFoundError,
    TticAuthRejectedError,
)
from taketurn.instrument.ttic import wire
from taketurn.models import SessionId, SessionStatus


@dataclass(frozen=True)
class HandshakeSuccess:
    """Structured result of a successful taketurn/register handshake."""

    session_id: SessionId
    protocol_version: int
    application_metadata: dict[str, Any] = field(default_factory=dict)
    wire_response: str = ""


def _attach_wire(exc: BaseException, wire_text: str) -> None:
    setattr(exc, "error_wire", wire_text)  # noqa: B010


def _request_id(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


class TticHandshake:
    """Validate the first TTIC frame and bind a session."""

    def __init__(
        self,
        registry: Any,
        active_bindings: set[SessionId] | set[str] | None = None,
        supported_versions: frozenset[int] = frozenset({1}),
    ) -> None:
        """Initialise with registry, default bindings, and supported versions.

        Args:
            registry: SessionRegistry owning session state.
            active_bindings: Sessions already bound to a live TTIC connection.
            supported_versions: Supported integer major protocol versions.
        """
        self._registry: Any = registry
        self._supported_versions: frozenset[int] = supported_versions
        self._active_bindings: set[str] = {str(s) for s in (active_bindings or set())}

    def handle_register(
        self,
        raw_frame: str | bytes,
        active_bindings: set[SessionId] | set[str] | None = None,
    ) -> tuple[HandshakeSuccess, str]:
        """Decode, authenticate, negotiate, and record a register frame.

        Args:
            raw_frame: Raw JSON-RPC frame text or bytes.
            active_bindings: Per-call bindings override; falls back to constructor set.

        Returns:
            Tuple of HandshakeSuccess and success wire string.

        Raises:
            PayloadTooLargeError: If the frame exceeds the size limit.
            ProtocolViolationError: On malformed or non-register frames.
            TticAuthRejectedError: On token, session, or conflict failures.
            ProtocolVersionUnsupportedError: On version mismatch.
        """
        try:
            parsed = wire.decode_frame(raw_frame)
        except PayloadTooLargeError as oversize_exc:
            err_wire = wire.encode_error(None, -32600, "Payload too large")
            _attach_wire(oversize_exc, err_wire)
            raise
        except ProtocolViolationError as exc:
            try:
                _text = raw_frame.decode("utf-8") if isinstance(raw_frame, bytes) else raw_frame
                _maybe = json.loads(_text) if isinstance(_text, str) else None
            except Exception:
                _maybe = None
            if isinstance(_maybe, dict) and "method" not in _maybe:
                _rid = _request_id(_maybe.get("id"))
                err_wire = wire.encode_error(_rid, -32600, "Invalid Request: missing method")
                fresh = ProtocolViolationError(operation="handshake", detail="Missing method")
            else:
                err_wire = wire.encode_error(None, -32700, "Parse error", {"details": exc.detail})
                fresh = ProtocolViolationError(operation="handshake", detail=str(exc.detail))
            _attach_wire(fresh, err_wire)
            raise fresh from exc

        raw_id = parsed.get("id")
        req_id = _request_id(raw_id)
        method = parsed.get("method")
        if method is None:
            err_wire = wire.encode_error(req_id, -32600, "Invalid Request: missing method")
            fresh = ProtocolViolationError(operation="handshake", detail="Missing method")
            _attach_wire(fresh, err_wire)
            raise fresh
        if method != "taketurn/register":
            err_wire = wire.encode_error(
                req_id,
                -32600,
                "Invalid Request: first frame must be taketurn/register",
                {"method": method},
            )
            fresh = ProtocolViolationError(
                operation="handshake", detail=f"Expected taketurn/register, got {method}"
            )
            _attach_wire(fresh, err_wire)
            raise fresh

        params = parsed.get("params")
        if not isinstance(params, Mapping):
            err_wire = wire.encode_error(
                req_id, -32600, "Invalid Request: params must be an object"
            )
            fresh = ProtocolViolationError(operation="handshake", detail="Params not a mapping")
            _attach_wire(fresh, err_wire)
            raise fresh

        session_id_raw = params.get("sessionId")
        token_presented = params.get("token")
        protocol_version_raw = params.get("protocolVersion")
        app_data = params.get("application")

        if not isinstance(session_id_raw, str) or not session_id_raw.strip():
            err_wire = wire.encode_error(
                req_id, -32000, "registration rejected: invalid token", {"reason": "invalid token"}
            )
            fresh_auth = TticAuthRejectedError(
                session_id=str(session_id_raw) if session_id_raw else "unknown",
                message="Missing or invalid sessionId",
            )
            _attach_wire(fresh_auth, err_wire)
            raise fresh_auth
        if not isinstance(token_presented, str) or not token_presented:
            err_wire = wire.encode_error(
                req_id, -32000, "registration rejected: invalid token", {"reason": "invalid token"}
            )
            fresh_auth = TticAuthRejectedError(
                session_id=session_id_raw, message="Missing or empty token"
            )
            _attach_wire(fresh_auth, err_wire)
            raise fresh_auth
        if isinstance(protocol_version_raw, bool) or not isinstance(protocol_version_raw, int):
            supported = min(self._supported_versions)
            err_wire = wire.encode_error(
                req_id,
                -32600,
                f"unsupported major version {protocol_version_raw}; supported version: {supported}",
                {"supported": supported},
            )
            fresh_ver = ProtocolVersionUnsupportedError(
                provider="ttic", offered=str(protocol_version_raw), required=str(supported)
            )
            _attach_wire(fresh_ver, err_wire)
            raise fresh_ver

        dummy = "0" * 32
        try:
            record = self._registry.get(SessionId(session_id_raw))
        except SessionNotFoundError:
            record = None
        session_valid = (
            record is not None
            and record.status == SessionStatus.ACTIVE
            and getattr(record, "token", None) is not None
        )
        real_str = str(record.token.unwrap()) if session_valid else dummy
        try:
            matched = secrets.compare_digest(token_presented, real_str)
        except Exception:
            matched = False
        if not session_valid or not matched:
            err_wire = wire.encode_error(
                req_id, -32000, "registration rejected: invalid token", {"reason": "invalid token"}
            )
            fresh_auth = TticAuthRejectedError(session_id=session_id_raw, message="invalid token")
            _attach_wire(fresh_auth, err_wire)
            raise fresh_auth

        bindings = (
            {str(s) for s in active_bindings}
            if active_bindings is not None
            else self._active_bindings
        )
        if session_id_raw in bindings:
            err_wire = wire.encode_error(
                req_id,
                -32001,
                "session conflict: credentials already bound",
                {"sessionId": session_id_raw},
            )
            fresh_conflict = TticAuthRejectedError(
                session_id=session_id_raw,
                message="session conflict: credentials already bound",
            )
            _attach_wire(fresh_conflict, err_wire)
            raise fresh_conflict

        if protocol_version_raw not in self._supported_versions:
            supported = min(self._supported_versions)
            err_wire = wire.encode_error(
                req_id,
                -32600,
                f"unsupported major version {protocol_version_raw}; supported version: {supported}",
                {"supported": supported},
            )
            fresh_ver = ProtocolVersionUnsupportedError(
                provider="ttic", offered=str(protocol_version_raw), required=str(supported)
            )
            _attach_wire(fresh_ver, err_wire)
            raise fresh_ver

        validated = self._validate_application(app_data)
        instrumentation: dict[str, Any] = {
            "ttic_version": protocol_version_raw,
            "ttic_application": validated,
        }
        for key, val in params.items():
            if key not in ("sessionId", "token", "protocolVersion", "application"):
                instrumentation[str(key)] = val
        for key, val in validated.items():
            if key not in ("name", "version") and key not in instrumentation:
                instrumentation[str(key)] = val
        self._registry.record_instrumentation(SessionId(session_id_raw), instrumentation)

        result: dict[str, Any] = {
            "status": "registered",
            "protocolVersion": protocol_version_raw,
            "capabilities": {"tools": True, "resources": True},
        }
        response_id = req_id if (req_id is not None and req_id > 0) else 1
        success_wire = wire.encode_response(response_id, result)
        success = HandshakeSuccess(
            session_id=SessionId(session_id_raw),
            protocol_version=protocol_version_raw,
            application_metadata=validated,
            wire_response=success_wire,
        )
        return (success, success_wire)

    def _validate_application(self, app_data: Any) -> dict[str, Any]:
        """Validate an application descriptor, applying defaults.

        Args:
            app_data: Raw application value from params.

        Returns:
            Validated mapping with name/version defaults and extras preserved.
        """
        if not isinstance(app_data, Mapping):
            return {"name": "unnamed", "version": "0.0.0"}
        name = app_data.get("name")
        version = app_data.get("version")
        if not isinstance(name, str) or not name.strip():
            name = "unnamed"
        if not isinstance(version, str) or not version.strip():
            version = "0.0.0"
        res: dict[str, Any] = dict(app_data)
        res["name"] = name
        res["version"] = version
        return res


__all__ = ["HandshakeSuccess", "TticHandshake"]
