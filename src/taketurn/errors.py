"""TakeTurn typed exception taxonomy (TT-001, TT-010..TT-014, TT-017..TT-018, TT-070..TT-073, TT-080..TT-083, TT-090, TT-100..TT-101, TT-110..TT-111, TT-120..TT-127, TT-130..TT-139, TT-140..TT-146, TT-150..TT-154, TT-160..TT-164).

Animation export error band: AnimationExportError (TT-160), MediaDependencyMissingError (TT-161),
AnimationInputError (TT-162), AnimationSizeBudgetError (TT-163), AnimationOutputError (TT-164).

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
# - Phase 8 Sprint 1 Task 1: Added regression generation band (RegressionGenerationError
#   TT-150, RunNotEligibleError TT-151, ExpectationStepMissingError TT-152,
#   UnsupportedOperationError TT-153, OutputPathRefusedError TT-154) and ADR-810
#   remediation hint lines on TT-140, TT-142, TT-143.
# - Phase 6 Sprint 4 Task 2: Documented animation export error band in the module docstring
#   (AnimationExportError TT-160, MediaDependencyMissingError TT-161, AnimationInputError TT-162,
#   AnimationSizeBudgetError TT-163, AnimationOutputError TT-164).
# - 1.1.0: Added InputDeliveryUncertainError TT-017 (input was sent, its arrival is not proven) and
#   SeatBusyError TT-018 (another session uses the shared keyboard and pointer).

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal, Protocol, Sequence


class TakeTurnError(Exception):
    """Base class for all TakeTurn exceptions."""

    code: ClassVar[str] = "TT-001"

    def __init__(self, message: str, recovery_hint: str = "") -> None:
        """Store message and initialise with formatted string.

        Args:
            message: Human-readable explanation.
            recovery_hint: Actionable next step for the caller.
        """
        self.message: str = message
        self.recovery_hint: str = recovery_hint or ""
        super().__init__(f"[{type(self).code}] {message}")

    def envelope(self) -> dict[str, str]:
        """Return standardized error payload dictionary with recovery hint.

        Returns:
            Dictionary with code and message keys, plus recovery_hint when a
            non-empty hint is present (empty default preserves the legacy
            two-key envelope shape).
        """
        payload: dict[str, str] = {"code": self.code, "message": self.message}
        if self.recovery_hint:
            payload["recovery_hint"] = self.recovery_hint
        return payload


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
        self.recovery_hint: str = (
            "Broaden selector criteria or call find_windows() to inspect available windows."
        )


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


class InputDeliveryUncertainError(TakeTurnError):
    """Raised when input was sent, but not all of it is known to have reached the target.

    This is not a refusal. Every other error of an input action means that nothing was sent.
    """

    code: ClassVar[str] = "TT-017"

    def __init__(
        self,
        operation: str,
        status: str,
        reason: str,
        handle: str | None = None,
        confirmed_steps: int = 0,
    ) -> None:
        """Initialise with what is known about the delivery.

        Args:
            operation: Action that was sent, such as ``"key_press"``.
            status: ``"uncertain"`` when nothing shows who received it, ``"misdelivered"`` when
                another program received it, ``"partial"`` when only the first steps arrived.
            reason: What was seen instead of a confirmed delivery.
            handle: Window that should have received the input.
            confirmed_steps: Number of steps that the target did receive.
        """
        self.operation: str = operation
        self.status: str = status
        self.reason: str = reason
        self.handle: str | None = handle
        self.confirmed_steps: int = confirmed_steps
        super().__init__(
            f"Input '{operation}' was sent, but its delivery is {status}: {reason}",
            recovery_hint=(
                "Do not send it again yet. Observe the window first, see what the action did, "
                "and go on from there."
            ),
        )

    def envelope(self) -> dict[str, str]:
        """Return the standard error payload with the delivery status added."""
        payload = super().envelope()
        payload["delivery"] = self.status
        payload["confirmed_steps"] = str(self.confirmed_steps)
        return payload


class SeatBusyError(TakeTurnError):
    """Raised when another session uses the keyboard and pointer that all windows share."""

    code: ClassVar[str] = "TT-018"

    def __init__(self, waited_s: float, reason: str = "another session is using them") -> None:
        """Initialise with how long the caller waited.

        Args:
            waited_s: Seconds spent waiting for the shared seat.
            reason: Why the seat was not free.
        """
        self.waited_s: float = waited_s
        self.reason: str = reason
        super().__init__(
            f"The shared keyboard and pointer were not free within {waited_s:.1f} s: {reason}. "
            "Nothing was sent.",
            recovery_hint=(
                "Try the action again. If it stays busy, let the other session finish, or let go "
                "of a key or button that it still holds down."
            ),
        )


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
        base = f"unsupported run package version {found}; supported: {supported_str}"
        hint = "re-record the run with the current TakeTurn version or load it with the matching package schema"
        super().__init__(f"{base}\nhint: {hint}")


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
        lines.append(
            "hint: the bound instrument's tool/resource schema changed since recording"
            " \u2014 re-bind the expected provider version or re-record the run"
        )
        super().__init__("\n".join(lines))


class ReplayBindingError(ReplayError):
    """Raised when a required instrument binding or window target is missing or ambiguous (TT-143)."""

    code: ClassVar[str] = "TT-143"

    def __init__(
        self,
        kind: Literal["instrument_binding", "window_target"],
        name: str = "",
        client_size: tuple[int, int] | None = None,
    ) -> None:
        """Initialise with binding kind and name.

        Args:
            kind: Missing resource category.
            name: Name or label of the missing binding.
            client_size: Recorded window client dimensions for the hint line.
        """
        self.kind: Literal["instrument_binding", "window_target"] = kind
        if kind == "window_target" and not name:
            self.name: str = "window_target"
        else:
            self.name = name
        self.client_size: tuple[int, int] | None = client_size
        if kind == "window_target":
            if name and name != "window_target":
                msg = f"Replay requires window target '{self.name}'"
            else:
                msg = "Replay requires window target"
            if client_size is not None:
                hint = (
                    "resize the target window to the recorded client size "
                    f"{client_size[0]}x{client_size[1]} or re-record at the current size"
                )
            else:
                hint = "resize the target window to the recorded client size or re-record at the current size"
        else:
            msg = f"Replay requires instrument binding '{self.name}'"
            hint = "re-bind the expected provider version or re-record the run"
        super().__init__(f"{msg}\nhint: {hint}")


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


class RegressionGenerationError(TakeTurnError):
    """Base class for regression generation refusals (TT-150)."""

    code: ClassVar[str] = "TT-150"

    def __init__(self, message: str = "", reason: str = "", hint: str = "") -> None:
        """Initialise with message, reason, and hint.

        Args:
            message: Human-readable explanation.
            reason: Machine-readable failure reason.
            hint: Remediation hint; defaults when empty.
        """
        self.reason: str = reason
        effective_hint = (
            hint
            if hint
            else "check generator eligibility, syntax validity, and output path permissions"
        )
        if message:
            base_message = message
        elif reason:
            base_message = f"Regression generation failed: {reason}"
        else:
            base_message = "Regression generation failed"
        super().__init__(f"{base_message}\nhint: {effective_hint}")


class RunNotEligibleError(RegressionGenerationError):
    """Raised when a run package cannot be used for regression generation (TT-151)."""

    code: ClassVar[str] = "TT-151"

    def __init__(self, reason: str, run_id: str = "", hint: str = "") -> None:
        """Initialise with eligibility diagnostics.

        Args:
            reason: Reason the run is ineligible.
            run_id: Run identifier when known.
            hint: Remediation hint; selected from reason when empty.
        """
        self.reason: str = reason
        self.run_id: str = run_id
        if hint:
            effective_hint = hint
        elif reason == "not_found":
            effective_hint = "verify the run exists in the catalog or record a new run"
        elif reason == "unloadable":
            effective_hint = "verify the run package schema version and manifest integrity"
        elif reason == "status":
            effective_hint = "only completed runs can be used for regression generation"
        elif reason == "no_steps":
            effective_hint = "the run contains zero operations; record a run with operations"
        elif reason == "empty_selection":
            effective_hint = "specify at least one expectation in the ExpectationSet"
        else:
            effective_hint = (
                "ensure the run is completed and has at least one valid step and expectation"
            )
        if run_id:
            base_message = f"Run '{run_id}' is not eligible for regression generation: {reason}"
        else:
            base_message = f"Run is not eligible for regression generation: {reason}"
        super().__init__(base_message, reason=reason, hint=effective_hint)


class ExpectationStepMissingError(RegressionGenerationError):
    """Raised when an expectation or binding does not resolve (TT-152)."""

    code: ClassVar[str] = "TT-152"

    def __init__(
        self,
        reason: str,
        step: int | None = None,
        pointer: str | None = None,
        binding_ref: str | None = None,
        hint: str = "",
    ) -> None:
        """Initialise with missing-step diagnostics.

        Args:
            reason: Reason describing the missing step or binding.
            step: Step index when known.
            pointer: Structured-field pointer when known.
            binding_ref: Required binding reference when known.
            hint: Remediation hint; defaults when empty.
        """
        self.reason: str = reason
        self.step: int | None = step
        self.pointer: str | None = pointer
        self.binding_ref: str | None = binding_ref
        effective_hint = (
            hint
            if hint
            else "verify expectation step index, pointer path, or target binding matches recorded run package"
        )
        base_message = f"Expectation step or binding missing: {reason}"
        if step is not None:
            base_message += f" at step {step}"
        if pointer is not None:
            base_message += f" pointer '{pointer}'"
        if binding_ref is not None:
            base_message += f" binding '{binding_ref}'"
        super().__init__(base_message, reason=reason, hint=effective_hint)


class UnsupportedOperationError(RegressionGenerationError):
    """Raised when an operation verb or literal cannot be emitted (TT-153)."""

    code: ClassVar[str] = "TT-153"

    def __init__(
        self,
        reason: str,
        position: int | None = None,
        verb: str | None = None,
        hint: str = "",
    ) -> None:
        """Initialise with unsupported-operation diagnostics.

        Args:
            reason: Reason naming the unsupported family/verb or literal.
            position: Operation position when known.
            verb: Operation verb when known.
            hint: Remediation hint; defaults when empty.
        """
        self.reason: str = reason
        self.position: int | None = position
        self.verb: str | None = verb
        effective_hint = (
            hint
            if hint
            else "only window, observe, instrument, and wait operations with JSON-serializable arguments can be emitted"
        )
        base_message = f"Unsupported operation for regression emission: {reason}"
        if position is not None:
            base_message += f" at position {position}"
        if verb is not None:
            base_message += f" verb '{verb}'"
        super().__init__(base_message, reason=reason, hint=effective_hint)


class OutputPathRefusedError(RegressionGenerationError):
    """Raised when the output path for generated tests is disallowed (TT-154)."""

    code: ClassVar[str] = "TT-154"

    def __init__(self, reason: str, path: Path | str | None = None, hint: str = "") -> None:
        """Initialise with output-path diagnostics.

        Args:
            reason: Reason the output path was rejected.
            path: Proposed destination path when known.
            hint: Remediation hint; selected from reason when empty.
        """
        self.reason: str = reason
        self.path: Path | str | None = path
        if hint:
            effective_hint = hint
        elif (
            "storage_root/runs" in reason
            or "inside_runs_root" in reason
            or "runs directory" in reason
        ):
            effective_hint = "choose an output path outside the TakeTurn run storage directory"
        elif "parent" in reason:
            effective_hint = "create the destination parent directory before generating tests"
        elif "suffix" in reason or ".py" in reason:
            effective_hint = "specify a target file path ending with the .py extension"
        else:
            effective_hint = "ensure output path has an existing parent directory, ends with .py, and is outside runs storage"
        if path is not None:
            base_message = f"Output path '{path}' refused: {reason}"
        else:
            base_message = f"Output path refused: {reason}"
        super().__init__(base_message, reason=reason, hint=effective_hint)


class AnimationExportError(TakeTurnError):
    """Base class for animated WebP export failures (TT-160)."""

    code: ClassVar[str] = "TT-160"

    def __init__(self, message: str = "", reason: str = "", hint: str = "") -> None:
        """Initialise with message, reason, and hint.

        Args:
            message: Human-readable explanation.
            reason: Machine-readable failure reason.
            hint: Remediation hint; defaults when empty.
        """
        self.reason: str = reason
        effective_hint = (
            hint if hint else "check the animation export inputs, preset and output directory"
        )
        if message:
            base_message = message
        elif reason:
            base_message = f"Animation export failed: {reason}"
        else:
            base_message = "Animation export failed"
        super().__init__(f"{base_message}\nhint: {effective_hint}")


class MediaDependencyMissingError(AnimationExportError):
    """Raised when Pillow is required for animated WebP export but not installed (TT-161)."""

    code: ClassVar[str] = "TT-161"

    def __init__(
        self,
        message: str = "",
        reason: str = "pillow_missing",
        hint: str = "",
    ) -> None:
        """Initialise with missing-dependency diagnostics.

        Args:
            message: Human-readable explanation.
            reason: Machine-readable failure reason.
            hint: Install hint; defaults to ``pip install "taketurn[media]"``.
        """
        effective_hint = hint if hint else 'pip install "taketurn[media]"'
        base_message = (
            message
            if message
            else "Pillow is required for animated WebP export but is not installed"
        )
        super().__init__(base_message, reason=reason, hint=effective_hint)


class AnimationInputError(AnimationExportError):
    """Raised when animation export inputs, labels, preset, or captions are invalid (TT-162)."""

    code: ClassVar[str] = "TT-162"

    def __init__(
        self,
        reason: str,
        run_id: str = "",
        label: str = "",
        path: Path | str | None = None,
        hint: str = "",
    ) -> None:
        """Initialise with input-validation diagnostics.

        Args:
            reason: Machine-readable validation failure reason.
            run_id: Run identifier when applicable.
            label: Screenshot label or glob pattern when applicable.
            path: Input file path when applicable.
            hint: Remediation hint; selected from reason when empty.
        """
        self.reason: str = reason
        self.run_id: str = run_id
        self.label: str = label
        self.path: Path | str | None = path
        if hint:
            effective_hint = hint
        elif reason == "empty_selection":
            effective_hint = "check the label glob against the recorded screenshot labels"
        elif reason == "unknown_preset":
            effective_hint = 'choose preset "github" or "social"'
        elif reason in {"no_frames", "run_has_no_screenshots"}:
            effective_hint = "pass at least one run id with screenshots"
        elif reason == "unreadable_captions":
            effective_hint = "verify the captions file is readable JSONL"
        else:
            effective_hint = "verify the run ids, screenshot labels and frame images"
        base_message = f"Animation export input invalid: {reason}"
        if run_id:
            base_message += f" run '{run_id}'"
        if label:
            base_message += f" label '{label}'"
        if path is not None:
            base_message += f" path '{path}'"
        super().__init__(base_message, reason=reason, hint=effective_hint)


__all__: list[str] = [
    "AnimationExportError",
    "AnimationInputError",
    "AnimationOutputError",
    "AnimationSizeBudgetError",
    "CapabilityNotAdvertisedError",
    "CapabilityUnavailableError",
    "ConnectionExistsError",
    "ConnectionNotFoundError",
    "EndpointPolicyError",
    "EvidenceWriteError",
    "ExpectationStepMissingError",
    "InputDeliveryUncertainError",
    "InputRejectedError",
    "InstrumentTimeoutError",
    "InstrumentUnavailableError",
    "InstrumentationError",
    "InstrumentationSchemaDriftError",
    "InvalidOperationError",
    "MediaDependencyMissingError",
    "NestedCaptureError",
    "ObservationError",
    "OutputPathRefusedError",
    "PayloadTooLargeError",
    "ProtocolVersionUnsupportedError",
    "ProtocolViolationError",
    "QueueWaitTimeoutError",
    "RegressionGenerationError",
    "ReplayBindingError",
    "ReplayError",
    "RunNotEligibleError",
    "RunNotFoundError",
    "RunPackageCorruptError",
    "RuntimeConflictError",
    "RuntimeLimitExceededError",
    "RuntimeShutdownError",
    "SchemaInvalidError",
    "SchemaVersionError",
    "SeatBusyError",
    "SecretTokenEmptyError",
    "SequenceError",
    "SequenceStepError",
    "SequenceVersionError",
    "SessionClosedError",
    "SessionNotFoundError",
    "SessionTargetError",
    "StaleFrameRefusalError",
    "StepLimitExceededError",
    "StorageContainmentError",
    "StorageEntryNotFoundError",
    "StorageRootError",
    "TakeTurnError",
    "TargetOperationError",
    "ToolCallFailedError",
    "TticAuthRejectedError",
    "UnsupportedOperationError",
    "WindowFocusError",
    "WindowNotFoundError",
    "WindowOwnershipError",
]


class AnimationSizeBudgetError(AnimationExportError):
    """Raised when the animation cannot fit the preset byte budget after decimation (TT-163)."""

    code: ClassVar[str] = "TT-163"

    def __init__(
        self,
        reason: str = "budget_exceeded",
        smallest_bytes: int | None = None,
        max_bytes: int | None = None,
        quality: int | None = None,
        decimation: int | None = None,
        hint: str = "",
    ) -> None:
        """Initialise with size-budget diagnostics.

        Args:
            reason: Machine-readable failure reason.
            smallest_bytes: Smallest encoded byte size achieved.
            max_bytes: Preset maximum byte budget.
            quality: Quality rung of the smallest attempt.
            decimation: Decimation step of the smallest attempt.
            hint: Remediation hint; defaults when empty.
        """
        self.reason: str = reason
        self.smallest_bytes: int | None = smallest_bytes
        self.max_bytes: int | None = max_bytes
        self.quality: int | None = quality
        self.decimation: int | None = decimation
        effective_hint = hint if hint else "use a larger preset or shorten the recording"
        base_message = f"Animation export cannot fit the size budget: {reason}"
        if smallest_bytes is not None:
            base_message += f" smallest={smallest_bytes}"
        if max_bytes is not None:
            base_message += f" max={max_bytes}"
        super().__init__(base_message, reason=reason, hint=effective_hint)


class AnimationOutputError(AnimationExportError):
    """Raised when writing, encoding, or verifying animation output fails (TT-164)."""

    code: ClassVar[str] = "TT-164"

    def __init__(
        self,
        reason: str,
        path: Path | str | None = None,
        hint: str = "",
    ) -> None:
        """Initialise with output-failure diagnostics.

        Args:
            reason: Machine-readable output failure reason.
            path: Target output or temp path when known.
            hint: Remediation hint; selected from reason when empty.
        """
        self.reason: str = reason
        self.path: Path | str | None = path
        if hint:
            effective_hint = hint
        elif reason == "outside_output_dir":
            effective_hint = "choose an output path inside the export output directory"
        elif reason == "write_failed":
            effective_hint = "check that the output directory is writable and has free space"
        elif reason == "encode_failed":
            effective_hint = "check the frame images and Pillow WebP support"
        elif reason == "decode_check":
            effective_hint = "the written WebP failed verification; inspect the encoder output"
        else:
            effective_hint = "check the output path and encoder state"
        base_message = f"Animation export output failed: {reason}"
        if path is not None:
            base_message += f" path '{path}'"
        super().__init__(base_message, reason=reason, hint=effective_hint)
