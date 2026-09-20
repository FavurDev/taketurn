"""TakeTurn typed exception taxonomy (TT-001, TT-070..TT-073, TT-080..TT-083, TT-090, TT-110..TT-111).

Leaf module: imports standard library only; nothing from taketurn.
"""

# CHANGELOG:
# - Phase 2 Sprint 1: Created typed error taxonomy (TakeTurnError TT-001, StorageRootError TT-070,
#   StorageContainmentError TT-071, StorageEntryNotFoundError TT-072, SchemaVersionError TT-073).
# - Phase 2 Sprint 2 Tasks 2-6: Added session errors (SessionNotFoundError TT-080,
#   SessionClosedError TT-081, SessionTargetError TT-082, TargetOperationError TT-083).
# - Phase 2 Sprint 3 Task 1: Added runtime errors (RuntimeConflictError TT-110,
#   RuntimeShutdownError TT-111) alongside capability error (TT-090).
# - Phase 2 Sprint 4 Task 1: Added connection errors (ConnectionNotFoundError
#   TT-100, ConnectionExistsError TT-101).

from __future__ import annotations

from pathlib import Path
from typing import ClassVar


class TakeTurnError(Exception):
    """Base class for all TakeTurn exceptions."""

    code: ClassVar[str] = "TT-001"

    def __init__(self, message: str) -> None:
        """Store message and initialise with formatted string.

        Args:
            message: Human-readable explanation.
        """
        self.message: str = message
        super().__init__(f"[{self.code}] {message}")


class StorageRootError(TakeTurnError):
    """Raised when storage_root is invalid."""

    code: ClassVar[str] = "TT-070"

    def __init__(self, resolved_path: Path, reason: str = "") -> None:
        """Initialise with resolved path and optional reason.

        Args:
            resolved_path: Fully resolved absolute path that failed validation.
            reason: Optional explanation of the failure.
        """
        self.resolved_path: Path = resolved_path
        self.reason: str = reason
        if reason:
            msg = f"Invalid storage root '{resolved_path}': {reason}"
        else:
            msg = f"Invalid storage root '{resolved_path}'"
        super().__init__(msg)


class StorageContainmentError(TakeTurnError):
    """Raised when a path escapes the storage root."""

    code: ClassVar[str] = "TT-071"

    def __init__(self, relative_path: Path | str, storage_root: Path) -> None:
        """Initialise with escaping path and configured root.

        Args:
            relative_path: Relative path input that escaped the root.
            storage_root: Configured root path that was escaped.
        """
        self.relative_path: Path | str = relative_path
        self.storage_root: Path = storage_root
        msg = f"Path '{relative_path}' escapes storage root '{storage_root}'"
        super().__init__(msg)


class StorageEntryNotFoundError(TakeTurnError):
    """Raised when a JSON storage entry does not exist."""

    code: ClassVar[str] = "TT-072"

    def __init__(self, relative_path: Path | str) -> None:
        """Initialise with the missing entry path.

        Args:
            relative_path: Relative path of the missing entry.
        """
        self.relative_path: Path | str = relative_path
        msg = f"Storage entry not found at '{relative_path}'"
        super().__init__(msg)


class SessionTargetError(TakeTurnError):
    """Raised when a session target violates its contract."""

    code: ClassVar[str] = "TT-082"

    def __init__(self, contract_clause: str, message: str = "") -> None:
        """Initialise with the violated contract clause and optional detail.

        Args:
            contract_clause: Contract clause that was violated.
            message: Optional additional detail.
        """
        self.contract_clause: str = contract_clause
        if message:
            msg = f"Session target contract violation: {contract_clause} ({message})"
        else:
            msg = f"Session target contract violation: {contract_clause}"
        super().__init__(msg)


class SessionNotFoundError(TakeTurnError):
    """Raised when a session ID does not exist."""

    code: ClassVar[str] = "TT-080"

    def __init__(self, session_id: str) -> None:
        """Initialise with the missing session ID.

        Args:
            session_id: Requested session identifier that was not found.
        """
        self.session_id: str = session_id
        super().__init__(f"Session '{session_id}' not found")


class SessionClosedError(TakeTurnError):
    """Raised when an operation targets a closed/cancelling session."""

    code: ClassVar[str] = "TT-081"

    def __init__(self, session_id: str, status: str) -> None:
        """Initialise with session ID and lifecycle status.

        Args:
            session_id: Session identifier that is closed or cancelling.
            status: Lifecycle status string (e.g. "CLOSED", "CANCELLING").
        """
        self.session_id: str = session_id
        self.status: str = status
        super().__init__(f"Session '{session_id}' is {status}")


class TargetOperationError(TakeTurnError):
    """Raised when a target rejects an operation."""

    code: ClassVar[str] = "TT-083"

    def __init__(self, op: str, target_key: str, message: str) -> None:
        """Initialise with operation, target key, and detail.

        Args:
            op: Operation name that failed.
            target_key: Target key that rejected the operation.
            message: Human-readable failure detail.
        """
        self.op: str = op
        self.target_key: str = target_key
        super().__init__(f"Target '{target_key}' rejected op '{op}': {message}")
        self.message: str = message


class RuntimeConflictError(TakeTurnError):
    """Raised on re-entrant run() from the runtime loop thread."""

    code: ClassVar[str] = "TT-110"

    def __init__(
        self,
        message: str = "Cannot invoke run() re-entrantly from within the runtime event loop thread; dispatch via an executor or submit instead",
    ) -> None:
        """Initialise with actionable guidance.

        Args:
            message: Human-readable explanation.
        """
        super().__init__(message)


class RuntimeShutdownError(TakeTurnError):
    """Raised on run/submit after shutdown."""

    code: ClassVar[str] = "TT-111"

    def __init__(
        self,
        message: str = "AsyncRuntime is shut down; cannot submit or run new operations",
    ) -> None:
        """Initialise with shutdown explanation.

        Args:
            message: Human-readable explanation.
        """
        super().__init__(message)


class CapabilityUnavailableError(TakeTurnError):
    """Raised when a required capability is unavailable."""

    code: ClassVar[str] = "TT-090"

    def __init__(
        self,
        capability: object,
        platform: str,
        backend: str,
        operation: str,
        verdict: str,
        evidence: str,
    ) -> None:
        """Initialise with capability diagnostics.

        Args:
            capability: Capability token that is unavailable.
            platform: Host platform label.
            backend: Active backend label.
            operation: Operation label requiring the capability.
            verdict: Phase 1 verdict string.
            evidence: Verbatim evidence statement.
        """
        self.capability: object = capability
        self.platform: str = platform
        self.backend: str = backend
        self.operation: str = operation
        self.verdict: str = verdict
        self.evidence: str = evidence
        msg = (
            f"Capability '{capability}' is unavailable on platform '{platform}' "
            f"(backend '{backend}') for operation '{operation}'. "
            f"Verdict: {verdict}. Evidence: {evidence}"
        )
        super().__init__(msg)


class ConnectionNotFoundError(TakeTurnError):
    """Raised when a connection ID does not exist."""

    code: ClassVar[str] = "TT-100"

    def __init__(self, connection_id: str) -> None:
        """Initialise with the missing connection ID.

        Args:
            connection_id: Requested connection identifier that was not found.
        """
        self.connection_id: str = connection_id
        super().__init__(f"Connection '{connection_id}' not found")


class ConnectionExistsError(TakeTurnError):
    """Raised on duplicate connection name when replace is False."""

    code: ClassVar[str] = "TT-101"

    def __init__(self, name: str, existing_id: str) -> None:
        """Initialise with duplicate name and existing connection ID.

        Args:
            name: Duplicate connection name that was rejected.
            existing_id: Connection ID of the existing same-name record.
        """
        self.name: str = name
        self.existing_id: str = existing_id
        super().__init__(f"Connection '{name}' already exists as '{existing_id}'")


class SchemaVersionError(TakeTurnError):
    """Raised for unsupported persisted schema versions."""

    code: ClassVar[str] = "TT-073"

    def __init__(self, payload_version: int, supported_version: int) -> None:
        """Initialise with payload and supported versions.

        Args:
            payload_version: Schema version parsed from the payload.
            supported_version: Maximum supported major schema version.
        """
        self.payload_version: int = payload_version
        self.supported_version: int = supported_version
        msg = f"Unsupported schema version {payload_version} (supported major version is {supported_version})"
        super().__init__(msg)
