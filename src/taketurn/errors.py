"""TakeTurn typed exception taxonomy (TT-001, TT-010..TT-014, TT-070..TT-073, TT-080..TT-083, TT-090, TT-110..TT-111).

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
# - Phase 3 Sprint 1 Task 3: Added window errors (WindowNotFoundError TT-010,
#   WindowOwnershipError TT-011, InputRejectedError TT-013, ObservationError TT-014).
# - Phase 3 Sprint 2 Task 1: Added WindowFocusError TT-012 and extended
#   InputRejectedError TT-013 with optional safe client bounds.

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


class WindowNotFoundError(TakeTurnError):
    """Raised when a window selector matches nothing, ambiguously, or a bound window vanished."""

    code: ClassVar[str] = "TT-010"

    def __init__(
        self,
        selector: object = None,
        candidate_count: int = 0,
        pid: int | None = None,
        last_known_title: str | None = None,
        handle: str | None = None,
    ) -> None:
        """Initialise with selector diagnostics.

        Args:
            selector: Window selector descriptor that failed to resolve.
            candidate_count: Number of candidate windows matched.
            pid: Owning process ID when known.
            last_known_title: Last known window title when known.
            handle: Stale window handle when known.
        """
        self.selector: object = selector
        self.candidate_count: int = candidate_count
        self.pid: int | None = pid
        self.last_known_title: str | None = last_known_title
        self.handle: str | None = handle
        if handle is not None:
            diagnostic = f"Window handle '{handle}' not found or vanished"
        elif candidate_count == 0:
            diagnostic = f"No window found matching selector={selector}"
        elif candidate_count > 1:
            diagnostic = f"Ambiguous window selector matching {candidate_count} candidates; selector={selector}"
        else:
            diagnostic = f"Window matching selector={selector} not found or vanished"
        if pid is not None:
            diagnostic = f"{diagnostic} (pid={pid})"
        if last_known_title is not None:
            diagnostic = f"{diagnostic} (last_known_title='{last_known_title}')"
        self.message: str = diagnostic
        super().__init__(diagnostic)


class WindowOwnershipError(TakeTurnError):
    """Raised when an operation targets a window handle the session does not own."""

    code: ClassVar[str] = "TT-011"

    def __init__(self, requested_handle: object, owned_handle: object | None) -> None:
        """Initialise with requested and owned handles.

        Args:
            requested_handle: Window handle the operation requested.
            owned_handle: Window handle the session owns, if any.
        """
        self.requested_handle: object = requested_handle
        self.owned_handle: object | None = owned_handle
        diagnostic = (
            f"Operation requested handle '{requested_handle}' but session owns '{owned_handle}'"
        )
        self.message: str = diagnostic
        super().__init__(diagnostic)


class WindowFocusError(TakeTurnError):
    """Raised when window focus acquisition fails after retries."""

    code: ClassVar[str] = "TT-012"

    def __init__(self, attempts: int, interval_ms: int, handle: str | None = None) -> None:
        """Initialise with focus retry diagnostics.

        Args:
            attempts: Number of focus attempts made before giving up.
            interval_ms: Delay interval between attempts in milliseconds.
            handle: Observed foreground or target window handle for diagnostic triage.
        """
        self.attempts: int = attempts
        self.interval_ms: int = interval_ms
        self.handle: str | None = handle
        if handle is not None:
            diagnostic = (
                f"Window focus acquisition failed after {attempts} attempts at "
                f"{interval_ms} ms (observed foreground handle: '{handle}')"
            )
        else:
            diagnostic = (
                f"Window focus acquisition failed after {attempts} attempts at {interval_ms} ms"
            )
        self.message: str = diagnostic
        super().__init__(diagnostic)


class InputRejectedError(TakeTurnError):
    """Raised when an input operation is rejected by the platform backend."""

    code: ClassVar[str] = "TT-013"

    def __init__(self, key_repr: str = "", reason: str = "", bounds: object | None = None) -> None:
        """Initialise with key, reason, and optional safe bounds diagnostics.

        Args:
            key_repr: Key or coordinate representation that was rejected.
            reason: Explanation of the rejection.
            bounds: Safe client bounds rectangle for out-of-bounds pointer refusals.
        """
        self.key_repr: str = key_repr
        self.reason: str = reason
        self.bounds: object | None = bounds
        if bounds is not None and not reason:
            if key_repr:
                diagnostic = (
                    f"Input rejected for coordinate '{key_repr}': "
                    f"coordinate outside safe client bounds {bounds}"
                )
            else:
                diagnostic = f"Input rejected: coordinate outside safe client bounds {bounds}"
        elif bounds is not None:
            if key_repr:
                diagnostic = (
                    f"Input rejected for key '{key_repr}': {reason} (safe bounds: {bounds})"
                )
            else:
                diagnostic = f"Input rejected: {reason} (safe bounds: {bounds})"
        else:
            if key_repr:
                diagnostic = f"Input rejected for key '{key_repr}': {reason}"
            else:
                diagnostic = f"Input rejected: {reason}"
        self.message: str = diagnostic
        super().__init__(diagnostic)


class ObservationError(TakeTurnError):
    """Raised when a window observation operation fails."""

    code: ClassVar[str] = "TT-014"

    def __init__(
        self,
        backend: str = "",
        reason: str = "",
        handle: str | None = None,
    ) -> None:
        """Initialise with backend and reason diagnostics.

        Args:
            backend: Backend label that failed.
            reason: Explanation of the failure.
            handle: Window handle under observation, if any.
        """
        self.backend: str = backend
        self.reason: str = reason
        self.handle: str | None = handle
        diagnostic = f"Observation failed on backend '{backend}': {reason}"
        self.message: str = diagnostic
        super().__init__(diagnostic)
