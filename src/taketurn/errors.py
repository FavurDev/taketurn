"""TakeTurn typed exception taxonomy (TT-001, TT-010..TT-014, TT-070..TT-073, TT-080..TT-083, TT-090, TT-100..TT-101, TT-110..TT-111, TT-120..TT-127, TT-130..TT-139, TT-140..TT-146).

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
# - Phase 5 Sprint 1 Task 4: Added instrumentation error band (InstrumentationError base,
#   InstrumentUnavailableError TT-130, EndpointPolicyError TT-131,
#   ProtocolVersionUnsupportedError TT-132, SchemaInvalidError TT-133,
#   TticAuthRejectedError TT-134, ProtocolViolationError TT-135,
#   PayloadTooLargeError TT-136, InstrumentTimeoutError TT-137,
#   ToolCallFailedError TT-138, CapabilityNotAdvertisedError TT-139).
# - Phase 6 Sprint 1 Task 4: Added sequence error band (SequenceError base,
#   QueueWaitTimeoutError TT-120, StepLimitExceededError TT-121,
#   NestedCaptureError TT-122, RuntimeLimitExceededError TT-123,
#   InvalidOperationError TT-124, SequenceStepError TT-125,
#   EvidenceWriteError TT-126; TT-127..TT-129 reserved for Phase 7).
# - Phase 6 Sprint 3 Task 9: Added StaleFrameRefusalError TT-127
#   (consuming the first reserved slot; TT-128..TT-129 remain reserved).
# - Phase 7 Sprint 1 Task 4: Added replay and package error band (ReplayError base TT-141,
#   SequenceVersionError TT-140, InstrumentationSchemaDriftError TT-142,
#   ReplayBindingError TT-143, RunPackageCorruptError TT-144, RunNotFoundError TT-145;
#   TT-128..TT-129 remain reserved).

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal, Protocol, Sequence


class TakeTurnError(Exception):
    """Base class for all TakeTurn exceptions."""

    code: ClassVar[str] = "TT-001"

    def __init__(self, message: str) -> None:
        """Store message and initialise with formatted string.

        Args:
            message: Human-readable explanation.
        """
        self.message: str = message
        super().__init__(f"[{type(self).code}] {message}")

    def envelope(self) -> dict[str, str]:
        """Return a machine-readable error envelope.

        Returns:
            Dictionary with code and message keys.
        """
        return {"code": self.code, "message": self.message}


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
        diagnostic = f"Target '{target_key}' rejected op '{op}': {message} (TT-083)"
        self.message: str = diagnostic
        super().__init__(diagnostic)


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
            f"Verdict: {verdict}. Evidence: {evidence} (TT-090)"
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


class InstrumentationError(TakeTurnError):
    """Shared intermediate base for the TT-130..TT-139 instrumentation band."""

    def __init__(self, message: str = "Instrumentation error occurred") -> None:
        """Initialise with a diagnostic message.

        Args:
            message: Human-readable explanation.
        """
        super().__init__(message)


class InstrumentUnavailableError(InstrumentationError):
    """Raised when no binding exists or the endpoint is unreachable."""

    code: ClassVar[str] = "TT-130"

    def __init__(self, session_id: str, kind: str, endpoint: str = "", reason: str = "") -> None:
        """Initialise with session, kind, endpoint, and optional reason.

        Args:
            session_id: Session identifier.
            kind: Instrument provider kind.
            endpoint: Endpoint address (redact credentials before passing).
            reason: Optional hint (e.g. missing extra).
        """
        self.session_id: str = session_id
        self.kind: str = kind
        self.endpoint: str = endpoint
        self.reason: str = reason
        if reason and endpoint:
            msg = f"Instrument '{kind}' unavailable for session '{session_id}' at endpoint '{endpoint}': {reason}"
        elif reason:
            msg = f"Instrument '{kind}' unavailable for session '{session_id}': {reason}"
        elif endpoint:
            msg = f"Instrument '{kind}' unavailable for session '{session_id}' at endpoint '{endpoint}'"
        else:
            msg = f"Instrument '{kind}' unavailable for session '{session_id}'"
        super().__init__(msg)


class EndpointPolicyError(InstrumentationError):
    """Raised when a non-loopback host is rejected before any socket opens."""

    code: ClassVar[str] = "TT-131"

    def __init__(self, host: str, opt_in_flag: str = "allow_remote", message: str = "") -> None:
        """Initialise with host diagnostics.

        Args:
            host: Rejected host.
            opt_in_flag: Opt-in flag name required to permit remote hosts.
            message: Optional additional detail.
        """
        self.host: str = host
        self.opt_in_flag: str = opt_in_flag
        if message:
            msg = f"Endpoint policy rejected host '{host}' (requires {opt_in_flag}=True): {message}"
        else:
            msg = f"Endpoint policy rejected non-loopback host '{host}' (set {opt_in_flag}=True to permit remote connections)"
        super().__init__(msg)


class ProtocolVersionUnsupportedError(InstrumentationError):
    """Raised on protocol revision/version mismatch."""

    code: ClassVar[str] = "TT-132"

    def __init__(
        self,
        provider: str,
        offered: str | list[int] | list[str],
        required: str | set[int] | list[int],
    ) -> None:
        """Initialise with provider and version diagnostics.

        Args:
            provider: Provider kind.
            offered: Offered revision(s).
            required: Required revision(s).
        """
        self.provider: str = provider
        self.offered: str | list[int] | list[str] = offered
        self.required: str | set[int] | list[int] = required
        msg = f"Unsupported protocol version for provider '{provider}': offered {offered}, required {required}"
        super().__init__(msg)


class SchemaInvalidError(InstrumentationError):
    """Raised when a tool/resource schema cannot be canonicalized."""

    code: ClassVar[str] = "TT-133"

    def __init__(self, subject_name: str, json_path: str, reason: str = "") -> None:
        """Initialise with schema diagnostics.

        Args:
            subject_name: Tool/resource subject name.
            json_path: JSON path of the failure.
            reason: Optional explanation.
        """
        self.subject_name: str = subject_name
        self.json_path: str = json_path
        self.reason: str = reason
        if reason:
            msg = f"Invalid schema for subject '{subject_name}' at path '{json_path}': {reason}"
        else:
            msg = f"Invalid schema for subject '{subject_name}' at path '{json_path}'"
        super().__init__(msg)


class TticAuthRejectedError(InstrumentationError):
    """Raised on TTIC authentication rejection; never carries a token."""

    code: ClassVar[str] = "TT-134"

    def __init__(self, session_id: str, attempt_count: int = 1, message: str = "") -> None:
        """Initialise with session and attempt diagnostics.

        Args:
            session_id: Session identifier.
            attempt_count: Authentication attempt number.
            message: Optional additional detail.
        """
        self.session_id: str = session_id
        self.attempt_count: int = attempt_count
        if message:
            msg = f"TTIC authentication rejected for session '{session_id}' (attempt {attempt_count}): {message}"
        else:
            msg = (
                f"TTIC authentication rejected for session '{session_id}' (attempt {attempt_count})"
            )
        super().__init__(msg)


class ProtocolViolationError(InstrumentationError):
    """Raised on protocol envelope violations or mismatched call IDs."""

    code: ClassVar[str] = "TT-135"

    def __init__(
        self,
        operation: str,
        detail: str,
        attributable: bool = True,
        call_info: str | None = None,
    ) -> None:
        """Initialise with violation diagnostics.

        Args:
            operation: Operation name.
            detail: Violation detail.
            attributable: Whether the violation is attributable.
            call_info: Optional call identifier info.
        """
        self.operation: str = operation
        self.detail: str = detail
        self.attributable: bool = attributable
        self.call_info: str | None = call_info
        if call_info is not None:
            msg = f"Protocol violation in operation '{operation}' ({call_info}): {detail}"
        else:
            msg = f"Protocol violation in operation '{operation}': {detail}"
        super().__init__(msg)


class PayloadTooLargeError(InstrumentationError):
    """Raised when a payload exceeds the byte size threshold."""

    code: ClassVar[str] = "TT-136"

    def __init__(self, size: int, limit: int, context: str = "") -> None:
        """Initialise with size diagnostics.

        Args:
            size: Payload size in bytes.
            limit: Limit in bytes.
            context: Optional context label.
        """
        self.size: int = size
        self.limit: int = limit
        self.context: str = context
        if context:
            msg = f"Payload size {size} bytes exceeds limit of {limit} bytes ({context})"
        else:
            msg = f"Payload size {size} bytes exceeds limit of {limit} bytes"
        super().__init__(msg)


class InstrumentTimeoutError(InstrumentationError):
    """Raised when a response-wait timeout expires."""

    code: ClassVar[str] = "TT-137"

    def __init__(self, operation: str, elapsed_ms: float, timeout_ms: int) -> None:
        """Initialise with timeout diagnostics.

        Args:
            operation: Operation name.
            elapsed_ms: Elapsed response wait time in milliseconds.
            timeout_ms: Timeout threshold in milliseconds.
        """
        self.operation: str = operation
        self.elapsed_ms: float = elapsed_ms
        self.timeout_ms: int = timeout_ms
        msg = f"Operation '{operation}' timed out after {elapsed_ms:.1f} ms (threshold: {timeout_ms} ms)"
        super().__init__(msg)


class ToolCallFailedError(InstrumentationError):
    """Raised on application tool failure; content bounded to 2 KiB."""

    code: ClassVar[str] = "TT-138"

    def __init__(self, tool_name: str, content: str, is_error: bool = True) -> None:
        """Initialise with tool failure diagnostics.

        Args:
            tool_name: Tool name.
            content: Application error text (bounded to 2048 chars).
            is_error: Whether the result is an error.
        """
        self.tool_name: str = tool_name
        self.is_error: bool = is_error
        if len(content) > 2048:
            self.content: str = content[:2045] + "..."
        else:
            self.content = content
        msg = f"Tool '{tool_name}' execution failed: {self.content}"
        super().__init__(msg)


class CapabilityNotAdvertisedError(InstrumentationError):
    """Raised when an operation requires an unadvertised capability."""

    code: ClassVar[str] = "TT-139"

    def __init__(self, capability: str, provider: str, operation: str = "") -> None:
        """Initialise with capability diagnostics.

        Args:
            capability: Capability token.
            provider: Provider kind.
            operation: Optional requested operation.
        """
        self.capability: str = capability
        self.provider: str = provider
        self.operation: str = operation
        if operation:
            msg = f"Capability '{capability}' not advertised by provider '{provider}' for operation '{operation}'"
        else:
            msg = f"Capability '{capability}' not advertised by provider '{provider}'"
        super().__init__(msg)


class SequenceError(TakeTurnError):
    """Shared intermediate base for the sequence band, including the TT-140..TT-145 replay/run-package errors."""

    def __init__(self, message: str = "Sequence error occurred") -> None:
        """Initialise with a diagnostic message.

        Args:
            message: Human-readable explanation.
        """
        super().__init__(message)


class QueueWaitTimeoutError(SequenceError):
    """Raised when an interaction wait on the target lock exceeds the deadline."""

    code: ClassVar[str] = "TT-120"

    def __init__(
        self,
        waited_ms: float | int,
        limit_ms: int,
        target_key: str,
        result: object | None = None,
    ) -> None:
        """Initialise with queue-wait timeout diagnostics.

        Args:
            waited_ms: Time waited in milliseconds.
            limit_ms: Wait limit in milliseconds.
            target_key: Interaction target lock key.
            result: Optional partial result.
        """
        self.waited_ms: float | int = waited_ms
        self.limit_ms: int = limit_ms
        self.target_key: str = target_key
        self.result: object | None = result
        msg = f"Queue wait timed out after {waited_ms} ms (limit: {limit_ms} ms) for target key '{target_key}'"
        super().__init__(msg)


class StepLimitExceededError(SequenceError):
    """Raised when the operation count exceeds the interaction limit."""

    code: ClassVar[str] = "TT-121"

    def __init__(self, count: int, max_steps: int) -> None:
        """Initialise with step-count diagnostics.

        Args:
            count: Number of captured operations.
            max_steps: Maximum allowed steps.
        """
        self.count: int = count
        self.max_steps: int = max_steps
        msg = f"Interaction step count {count} exceeds maximum allowed steps {max_steps}"
        super().__init__(msg)


class NestedCaptureError(SequenceError):
    """Raised when a second builder is opened on a session with an active builder."""

    code: ClassVar[str] = "TT-122"

    def __init__(self, session_id: str) -> None:
        """Initialise with the session identifier.

        Args:
            session_id: Session identifier with an active builder.
        """
        self.session_id: str = session_id
        msg = f"Nested capture rejected: session '{session_id}' already has an active interaction builder open"
        super().__init__(msg)


class RuntimeLimitExceededError(SequenceError):
    """Raised at an operation boundary when the execution deadline has passed."""

    code: ClassVar[str] = "TT-123"

    def __init__(
        self,
        operation_id: str,
        index: int,
        elapsed_ms: float | int,
        limit_ms: int,
        result: object | None = None,
    ) -> None:
        """Initialise with runtime-limit diagnostics.

        Args:
            operation_id: Operation identifier at the boundary.
            index: Operation index.
            elapsed_ms: Elapsed time in milliseconds.
            limit_ms: Runtime limit in milliseconds.
            result: Optional partial result.
        """
        self.operation_id: str = operation_id
        self.index: int = index
        self.elapsed_ms: float | int = elapsed_ms
        self.limit_ms: int = limit_ms
        self.result: object | None = result
        msg = (
            f"Runtime limit exceeded at operation '{operation_id}' (index {index}): "
            f"elapsed {elapsed_ms} ms reached limit {limit_ms} ms"
        )
        super().__init__(msg)


class InvalidOperationError(SequenceError):
    """Raised when an operation definition is invalid or unmapped."""

    code: ClassVar[str] = "TT-124"

    def __init__(
        self,
        message: str,
        operation_id: str | None = None,
        family: str | None = None,
        verb: str | None = None,
        details: object | None = None,
    ) -> None:
        """Initialise with operation diagnostics.

        Args:
            message: Human-readable explanation.
            operation_id: Operation identifier when known.
            family: Operation family when known.
            verb: Operation verb when known.
            details: Optional raw detail payload.
        """
        self.operation_id: str | None = operation_id
        self.family: str | None = family
        self.verb: str | None = verb
        self.details: object | None = details
        if operation_id is not None and verb is not None:
            msg = f"Invalid operation '{operation_id}' ({verb}): {message}"
        elif verb is not None:
            msg = f"Invalid operation for verb '{verb}': {message}"
        else:
            msg = f"Invalid operation: {message}"
        super().__init__(msg)


class SequenceStepError(SequenceError):
    """Raised on step failure during interaction execution."""

    code: ClassVar[str] = "TT-125"

    def __init__(
        self,
        operation_id: str,
        index: int,
        cause_code: str,
        message: str = "",
        result: object | None = None,
        cleanup_issues: tuple[object, ...] | list[object] | None = None,
    ) -> None:
        """Initialise with step-failure diagnostics.

        Args:
            operation_id: Failing operation identifier.
            index: Operation index.
            cause_code: Error code of the underlying cause.
            message: Optional failure detail.
            result: Optional partial result.
            cleanup_issues: Optional cleanup issue collection, normalized to tuple.
        """
        self.operation_id: str = operation_id
        self.index: int = index
        self.cause_code: str = cause_code
        self.result: object | None = result
        if cleanup_issues is None:
            self.cleanup_issues: tuple[object, ...] = ()
        else:
            self.cleanup_issues = tuple(cleanup_issues)
        if message:
            msg = (
                f"Sequence execution failed at operation '{operation_id}' "
                f"(index {index}) with code {cause_code}: {message}"
            )
        else:
            msg = (
                f"Sequence execution failed at operation '{operation_id}' "
                f"(index {index}) with code {cause_code}"
            )
        super().__init__(msg)


class EvidenceWriteError(SequenceError):
    """Diagnostic error for storage write failures when persisting evidence."""

    code: ClassVar[str] = "TT-126"

    def __init__(
        self,
        reason: str,
        run_id: str | None = None,
        path: Path | str | None = None,
    ) -> None:
        """Initialise with evidence-write diagnostics.

        Args:
            reason: Explanation of the write failure.
            run_id: Run identifier when known.
            path: Evidence path when known.
        """
        self.reason: str = reason
        self.run_id: str | None = run_id
        self.path: Path | str | None = path
        if run_id is not None and path is not None:
            msg = f"Evidence write failed for run '{run_id}' at path '{path}': {reason}"
        elif run_id is not None:
            msg = f"Evidence write failed for run '{run_id}': {reason}"
        else:
            msg = f"Evidence write failed: {reason}"
        super().__init__(msg)


class StaleFrameRefusalError(ObservationError):
    """Raised when a frame capture is refused as stale (TT-127)."""

    code: ClassVar[str] = "TT-127"


class DriftItemProtocol(Protocol):
    """Structural drift item record for TT-142 diagnostics."""

    provider_type: str
    subject_kind: str
    subject_name: str
    expected: str
    actual: str


class ReplayError(SequenceError):
    """Base class for replay refusals (TT-141). Shared intermediate base for the TT-140..TT-143 replay error band. Never raised directly."""

    code: ClassVar[str] = "TT-141"


class SequenceVersionError(ReplayError):
    """Raised when run package schema version is unsupported (TT-140)."""

    code: ClassVar[str] = "TT-140"

    def __init__(self, found: int, supported: tuple[int, ...] | Sequence[int]) -> None:
        """Initialise with found and supported versions.

        Args:
            found: Unrecognized package schema version encountered.
            supported: Supported package versions, normalized to a sorted tuple.
        """
        sorted_tuple = tuple(sorted(supported))
        self.found: int = found
        self.supported: tuple[int, ...] = sorted_tuple
        if sorted_tuple:
            supported_str = ", ".join(str(v) for v in sorted_tuple)
        else:
            supported_str = "none"
        super().__init__(f"unsupported run package version {found}; supported: {supported_str}")


class InstrumentationSchemaDriftError(ReplayError):
    """Raised when live provider schema fingerprints drift from recorded package (TT-142)."""

    code: ClassVar[str] = "TT-142"

    def __init__(
        self, drift_items: tuple[DriftItemProtocol, ...] | Sequence[DriftItemProtocol]
    ) -> None:
        """Initialise with drift item diagnostics.

        Args:
            drift_items: Schema drift records, normalized to a sorted tuple.
        """
        sorted_items = tuple(
            sorted(
                drift_items,
                key=lambda item: (item.provider_type, item.subject_kind, item.subject_name),
            )
        )
        self.drift_items: tuple[DriftItemProtocol, ...] = sorted_items
        lines = ["instrumentation schema drift:"]
        for item in sorted_items:
            lines.append(
                f"  {item.provider_type} {item.subject_kind} '{item.subject_name}'"
                f" expected {item.expected} actual {item.actual}"
            )
        super().__init__("\n".join(lines))


class ReplayBindingError(ReplayError):
    """Raised when a required instrument binding or window target is missing or ambiguous (TT-143)."""

    code: ClassVar[str] = "TT-143"

    def __init__(
        self, kind: Literal["instrument_binding", "window_target"], name: str = ""
    ) -> None:
        """Initialise with binding kind and name.

        Args:
            kind: Missing resource category.
            name: Name or label of the missing binding.
        """
        self.kind: Literal["instrument_binding", "window_target"] = kind
        if kind == "window_target" and not name:
            self.name: str = "window_target"
        else:
            self.name = name
        if kind == "window_target":
            if name and name != "window_target":
                msg = f"Replay requires window target '{self.name}'"
            else:
                msg = "Replay requires window target"
        else:
            msg = f"Replay requires instrument binding '{self.name}'"
        super().__init__(msg)


class RunPackageCorruptError(SequenceError):
    """Raised when a run package contains malformed, truncated, or foreign content (TT-144). Follows normative resolution: assigned when run directory is present on disk but manifest.json is missing (e.g. interrupted write, orphan parts with reason='manifest_missing'), or any part file is corrupt, malformed, or fails validation. Contrasts with TT-145 where run directory itself is missing."""

    code: ClassVar[str] = "TT-144"

    def __init__(self, run_id: str, part: str, reason: str) -> None:
        """Initialise with corrupt package diagnostics.

        Args:
            run_id: Identifier of the corrupt run package.
            part: Package part or file that is corrupt or missing.
            reason: Specific corruption cause.
        """
        self.run_id: str = run_id
        self.part: str = part
        self.reason: str = reason
        super().__init__(f"Run package '{run_id}' part '{part}' is corrupt: {reason}")


class RunNotFoundError(SequenceError):
    """Raised when a run package is not found (TT-145). Follows normative resolution: assigned when the run directory 'runs/<run_id>/' does not exist on disk, or the run_id fails the syntactic regex pattern ^run_[0-9a-f]{12,32}$. Contrasts with TT-144 where run directory exists but manifest.json is absent."""

    code: ClassVar[str] = "TT-145"

    def __init__(self, run_id: str) -> None:
        """Initialise with the missing run identifier.

        Args:
            run_id: Identifier of the missing run package.
        """
        self.run_id: str = run_id
        super().__init__(f"Run package '{run_id}' not found")


class SecretTokenEmptyError(TakeTurnError, ValueError):
    """Raised when a SecretToken is created with an empty or non-string value (TT-146)."""

    code: ClassVar[str] = "TT-146"

    def __init__(self, message: str = "value must be a non-empty string") -> None:
        """Initialise with the validation message.

        Args:
            message: Human-readable explanation.
        """
        super().__init__(message)
