"""TakeTurn public facade and composition root (Milestone M1).

Exposes the tt.sessions, tt.window, tt.observe, tt.instrument, and tt.runs
namespaces, including run replay (RunsFacade.replay) and run comparison
(RunsFacade.compare) over the sequence substrate.
"""

# CHANGELOG:
# - Phase 2 Sprint 1: Assembled TakeTurn facade shell wiring RuntimeConfig and StorageManager.
# - Phase 2 Sprint 2 Task 1: Extended re-exports for session value types and SessionTarget.
# - Phase 4 Sprint 3 Task 4: Added AC-7 selector-only discovery-and-attach path (55ea3a4).
# - Phase 5 Sprint 1 Tasks 5-6: Wired tt.instrument namespace and paid facade debt
#   (single adapter construction, loud TT-090 default-path refusal).
# - Phase 7 Sprint 1 (T1, 03cb10c, 2026-10-02): TakeTurn.shutdown ordering rework + ShutdownReport.
# - Phase 7 Sprint 2 Task 6: tt.runs list/load facade namespace (instance-scoped RunCatalog queries).
# - Phase 8 Sprint 1 Task 7: Extended RunsFacade.compare typing to accept SequenceResult replay refs.

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Self

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.config import RuntimeConfig
from taketurn.connections import ConnectionRegistry
from taketurn.errors import (
    ConnectionExistsError,
    ConnectionNotFoundError,
    RuntimeConflictError,
    SchemaVersionError,
    SessionClosedError,
    StorageContainmentError,
    StorageEntryNotFoundError,
    StorageRootError,
    TakeTurnError,
)
from taketurn.models import (
    CleanupWarning,
    CloseReport,
    ConnectionDefinition,
    ConnectionId,
    OperationTiming,
    ResourceKind,
    SecretToken,
    SessionAction,
    SessionId,
    SessionRecord,
    SessionStatus,
    SessionSummary,
)
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.capture_guard import CaptureGuard
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.catalog import RunSummary
from taketurn.sequence.package import RunPackage
from taketurn.sequence.recording import VideoBackend
from taketurn.sequence.replay import ReplayComparison, StepDifference
from taketurn.sequence.results import SequenceResult
from taketurn.facades.instrument_facade import InstrumentFacade
from taketurn.facades.observe_facade import ObserveFacade
from taketurn.facades.regression_facade import RegressionFacade
from taketurn.facades.runs_facade import RunsFacade
from taketurn.facades.sessions_facade import SessionsFacade
from taketurn.facades.window_facade import WindowFacade
from taketurn.regression import (
    Expectation,
    ExpectationSet,
    FactoryTarget,
    GenerationResult,
    InstrumentTarget,
    ObservationExpectation,
    StepStatusExpectation,
    StructuredFieldExpectation,
    TargetSpec,
    WindowTarget,
    failure_evidence,
    generate_regression,
    resolve_pointer,
    run_regression,
)
from taketurn.regression.generator import RegressionGenerator
from taketurn.session import SessionRegistry, SessionTarget
from taketurn.timing import Clock, SystemClock
from taketurn.window.launch import LaunchedApp, a11y_env


def get_library_version() -> str:
    """Resolve the library version from installed metadata or pyproject.toml.

    Returns:
        Version string from installed metadata or pyproject.toml.

    Raises:
        RuntimeError: If neither package metadata nor pyproject.toml resolves.
    """
    from taketurn.packaging import taketurn_version

    return taketurn_version()


__version__ = get_library_version()


def _as_int(value: object, field: str) -> int:
    """Coerce a payload value to int, rejecting bools and non-integers."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(field + " must be an integer")
    return value


@dataclass(frozen=True, slots=True)
class ShutdownReport:
    """Immutable result of TakeTurn.shutdown (ADR-707).

    Attributes:
        closed: Session ids closed cleanly during the close phase.
        failures: Cleanup warnings recorded for failed or malformed closes.
        timed_out: Session ids still open when the session budget expired.
        elapsed_ms: Wall-clock teardown time in milliseconds.
        runtime_stopped: True when the runtime loop stopped.
    """

    closed: tuple[SessionId, ...] = ()
    failures: tuple[CleanupWarning, ...] = ()
    timed_out: tuple[SessionId, ...] = ()
    elapsed_ms: int = 0
    runtime_stopped: bool = False

    def to_dict(self) -> dict[str, object]:
        """Serialize the shutdown report to plain types.

        Returns:
            Plain-types mapping of closed, failures, timed_out,
            elapsed_ms, and runtime_stopped.
        """
        return {
            "closed": [str(sid) for sid in self.closed],
            "failures": [failure.to_dict() for failure in self.failures],
            "timed_out": [str(sid) for sid in self.timed_out],
            "elapsed_ms": self.elapsed_ms,
            "runtime_stopped": self.runtime_stopped,
        }


@dataclass(frozen=True)
class TticListenerHandle:
    """Immutable handle to a running TTIC loopback listener (ADR-610)."""

    url: str
    port: int
    _stop_fn: Callable[[], None]

    def stop(self) -> None:
        """Stop the listener boundly and idempotently; never raises."""
        self._stop_fn()


class SessionHandle:
    """Fluent handle binding a TakeTurn facade to one session id."""

    def __init__(self, taketurn: TakeTurn, session_id: SessionId) -> None:
        """Bind the handle to its owning facade and session.

        Args:
            taketurn: Owning facade providing sessions and the executor.
            session_id: Session this handle operates on.
        """
        self._tt = taketurn
        self._session_id = session_id

    @property
    def session_id(self) -> SessionId:
        """Return the bound session id.

        Returns:
            The SessionId this handle operates on.
        """
        return self._session_id

    def interact(
        self,
        *,
        max_steps: int = 256,
        max_runtime_ms: int = 60000,
        evidence: EvidencePolicy | None = None,
        recording: RecordingPolicy | None = None,
    ) -> InteractionBuilder:
        """Open an inert interaction builder for the bound session.

        Args:
            max_steps: Maximum captured operations allowed.
            max_runtime_ms: Runtime budget covering queue wait and execution.
            evidence: Optional evidence retention policy override.
            recording: Optional frame/video recording policy override.

        Returns:
            A fresh InteractionBuilder bound to the session's capture guard.

        Raises:
            SessionClosedError: If the session is closed or cancelling (TT-081).
        """
        return self._tt.interact(
            self._session_id,
            max_steps=max_steps,
            max_runtime_ms=max_runtime_ms,
            evidence=evidence,
            recording=recording,
        )

    def execute(self, interaction: Interaction) -> SequenceResult:
        """Run a captured interaction through the sequence executor.

        Args:
            interaction: Frozen interaction snapshot from an InteractionBuilder.

        Returns:
            The SequenceResult with per-step outcomes and cleanup issues.
        """
        return self._tt.execute(interaction)

    def dispatch(self, action: SessionAction) -> Mapping[str, object]:
        """Dispatch a typed action through the bound session.

        Args:
            action: Typed action with verb, payload, and optional timing.

        Returns:
            Result mapping from the target.
        """
        return self._tt._sessions.dispatch(self._session_id, action)

    def get_record(self) -> SessionRecord:
        """Return the full stored record for the bound session.

        Returns:
            The stored SessionRecord.
        """
        return self._tt._sessions.get(self._session_id)

    def get_summary(self) -> SessionSummary:
        """Return a summary projection for the bound session.

        Returns:
            SessionSummary projection; never carries the token.
        """
        return self._tt._sessions.get_summary(self._session_id)

    def record_instrumentation(
        self, metadata: Mapping[str, object] | str, value: object = None
    ) -> None:
        """Merge instrumentation metadata into the bound session record.

        Args:
            metadata: Mapping of keys to merge, or a single key string.
            value: Value for the single-key form.
        """
        self._tt._sessions.record_instrumentation(self._session_id, metadata, value)

    def close(self) -> CloseReport:
        """Close the bound session idempotently without touching the process.

        Returns:
            CloseReport for the teardown.
        """
        return self._tt.sessions.close(self._session_id)

    def __enter__(self) -> Self:
        """Enter the context manager, returning this handle."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Close the bound session on context exit."""
        self.close()


class TakeTurn:
    """Public facade and composition root for Milestone M1."""

    def __init__(
        self,
        storage_root: Path | str,
        config: RuntimeConfig | None = None,
        runtime: AsyncRuntime | None = None,
        coordinator: ConcurrencyCoordinator | None = None,
        capabilities: CapabilityGate | None = None,
        clock: Clock | None = None,
        video_backend: VideoBackend | None = None,
    ) -> None:
        """Initialize the TakeTurn facade, validating storage root and creating layout.

        Args:
            storage_root: Candidate storage root as Path or str.
            config: Optional pre-built RuntimeConfig used directly when provided.
            runtime: Optional shared AsyncRuntime; constructs its own when None.
            coordinator: Optional ConcurrencyCoordinator; fresh instance when None.
            capabilities: Optional CapabilityGate; fresh instance when None.
            clock: Optional Clock; SystemClock when None.
            video_backend: Optional video backend for sequences that ask for a video. Without
                one a sequence reports its video as unavailable.

        Raises:
            ValueError: If config is not a RuntimeConfig or storage_root is not Path/str.
            StorageRootError: If the storage root is invalid.
        """
        if config is not None:
            if not isinstance(config, RuntimeConfig):
                raise ValueError("config must be a RuntimeConfig instance")
            self._config = config
        else:
            if not isinstance(storage_root, (str, Path)):
                raise ValueError("storage_root must be a Path or str")
            root = storage_root if isinstance(storage_root, Path) else Path(storage_root)
            self._config = RuntimeConfig(storage_root=root)
        self._storage = StorageManager(self._config)
        self._runtime = runtime if runtime is not None else AsyncRuntime()
        self._coordinator = coordinator if coordinator is not None else ConcurrencyCoordinator()
        self._capabilities = capabilities if capabilities is not None else CapabilityGate()
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._sessions = SessionRegistry(
            storage_manager=self._storage,
            runtime=self._runtime,
            coordinator=self._coordinator,
            capability_gate=self._capabilities,
            clock=self._clock,
        )
        self._connections = ConnectionRegistry(storage_manager=self._storage)
        self._window_registries: dict[SessionId, Any] = {}
        self._window = WindowFacade(self)
        self._observe = ObserveFacade(self)
        self._instrument = InstrumentFacade(self)
        self._sessions_facade = SessionsFacade(self)
        self._runs_facade = RunsFacade(self)
        from taketurn.regression.failures import FailureEvidenceRecorder
        from taketurn.sequence.catalog import RunCatalog as _RC

        _gen_catalog = _RC(self._storage)
        from taketurn.regression.generator import RegressionGenerator as _RG

        _generator = _RG(_gen_catalog)
        _recorder = FailureEvidenceRecorder()
        self._regression = RegressionFacade(_generator, _recorder)
        self._capture_guard = CaptureGuard()
        self._sequence_executor = SequenceExecutor(
            sessions=self._sessions,
            coordinator=self._coordinator,
            clock=self._clock,
            runtime=self._runtime,
            instrument=self._instrument._service,
            video_backend=video_backend,
        )
        self._shutdown_report: ShutdownReport | None = None

    @property
    def config(self) -> RuntimeConfig:
        """Return the immutable RuntimeConfig associated with this facade.

        Returns:
            The frozen RuntimeConfig held by this facade.
        """
        return self._config

    @property
    def connections(self) -> ConnectionRegistry:
        """Return the ConnectionRegistry held by this facade.

        Returns:
            The persistent ConnectionRegistry for MCP connections.
        """
        return self._connections

    @property
    def capabilities(self) -> CapabilityGate:
        """Return the CapabilityGate held by this facade.

        Returns:
            The CapabilityGate injected into the session registry.
        """
        return self._capabilities

    @property
    def window(self) -> WindowFacade:
        """Return the window control namespace for this facade.

        Returns:
            The WindowFacade routing through the session registry.
        """
        return self._window

    @property
    def observe(self) -> ObserveFacade:
        """Return the observation namespace for this facade.

        Returns:
            The ObserveFacade routing through the session registry.
        """
        return self._observe

    @property
    def instrument(self) -> InstrumentFacade:
        """Return the instrumentation namespace for this facade.

        Returns:
            The InstrumentFacade bridging to InstrumentService.
        """
        return self._instrument

    @property
    def sessions(self) -> SessionsFacade:
        """Return the public session surface for this facade (ADR-610, C-14).

        Returns:
            The SessionsFacade delegating 1:1 to the SessionRegistry.
        """
        return self._sessions_facade

    @property
    def runs(self) -> RunsFacade:
        """Return the run package inspection namespace for this facade.

        Returns:
            The RunsFacade delegating 1:1 to the instance-scoped RunCatalog.
        """
        return self._runs_facade

    @property
    def regression(self) -> RegressionFacade:
        """Return the regression generation namespace for this facade.

        Returns:
            The RegressionFacade wrapping generator and evidence recorder.
        """
        return self._regression

    def interact(
        self,
        session_id: SessionId | str,
        *,
        max_steps: int = 256,
        max_runtime_ms: int = 60000,
        evidence: EvidencePolicy | None = None,
        recording: RecordingPolicy | None = None,
    ) -> InteractionBuilder:
        """Open an inert interaction builder for the session (ADR-601).

        Args:
            session_id: Session the interaction targets.
            max_steps: Maximum captured operations allowed.
            max_runtime_ms: Runtime budget covering queue wait and execution.
            evidence: Optional evidence retention policy override.
            recording: Optional frame/video recording policy override.

        Returns:
            A fresh InteractionBuilder bound to the session's capture guard.

        Raises:
            SessionNotFoundError: If the session id is unknown (TT-080).
            SessionClosedError: If the session is closed or cancelling (TT-081).
            NestedCaptureError: If the session already has an open builder (TT-122).
            ValueError: For invalid limits or policies.
        """
        sid = SessionId(session_id) if isinstance(session_id, str) else session_id
        record = self._sessions.get(sid)
        if record.status in (SessionStatus.CLOSED, SessionStatus.CANCELLING):
            raise SessionClosedError(str(sid), record.status.value)
        limits = SequenceLimits(max_steps=max_steps, max_runtime_ms=max_runtime_ms)
        return InteractionBuilder(
            record.session_id,
            limits=limits,
            evidence=evidence,
            recording=recording,
            guard=self._capture_guard,
        )

    def execute(self, interaction: Interaction) -> SequenceResult:
        """Run a captured interaction through the sequence executor (ADR-602).

        Args:
            interaction: Frozen interaction snapshot from an InteractionBuilder.

        Returns:
            The SequenceResult with per-step outcomes and cleanup issues.

        Raises:
            TakeTurnError: TT-120 queue-wait timeout, TT-121 step limit,
                TT-123 runtime deadline, TT-125 step failure (with partial
                results attached), TT-124 invalid operation.
        """
        return self._sequence_executor.run(interaction)

    def open(self, target: SessionTarget, timing: OperationTiming | None = None) -> SessionHandle:
        """Create a session against the target and return a fluent handle.

        Args:
            target: SessionTarget to create the session against.
            timing: Optional operation timing contract.

        Returns:
            A SessionHandle bound to the new session id.
        """
        if timing is None:
            session_id = self._sessions.create(target)
        else:
            session_id = self._sessions.create(target, timing)
        return SessionHandle(self, session_id)

    def shutdown(self, timeout_s: float = 5.0) -> ShutdownReport:
        """Close active sessions, stop the runtime, and end the programs that launch() started.

        A program that was only attached keeps running.

        Args:
            timeout_s: Total bounded teardown budget in seconds. Must be > 0.

        Returns:
            Cached ShutdownReport describing closed, failed, and timed-out sessions.

        Raises:
            ValueError: If timeout_s is not strictly positive.
            RuntimeConflictError: If called from the runtime loop thread (TT-110).
        """
        if timeout_s <= 0.0:
            raise ValueError("timeout_s must be strictly positive")
        if self._shutdown_report is not None:
            return self._shutdown_report
        try:
            report = self._close_sessions(timeout_s)
        except RuntimeConflictError:  # nothing was closed, and the caller can try again
            raise
        except BaseException:
            self._window.close_apps()
            raise
        left = [pid for app in self._window.close_apps() for pid in app.left]
        if left:
            report = replace(
                report,
                failures=(
                    *report.failures,
                    *(
                        CleanupWarning(
                            kind=ResourceKind.TASK,
                            handle=str(pid),
                            message="a process that a launched program had started did not end",
                        )
                        for pid in left
                    ),
                ),
            )
            self._shutdown_report = report
        return report

    def _close_sessions(self, timeout_s: float) -> ShutdownReport:
        """Close active sessions concurrently, then stop the runtime (ADR-707)."""
        runtime = self._runtime
        thread = runtime._thread
        if thread is not None and threading.current_thread() is thread:
            raise RuntimeConflictError("Cannot call shutdown() from the runtime loop thread")
        try:
            if asyncio.get_running_loop() is runtime._loop:
                raise RuntimeConflictError("Cannot call shutdown() from the runtime loop thread")
        except RuntimeError:
            pass
        start = time.monotonic()
        try:
            active = self._sessions.list_active()
        except Exception as exc:  # noqa: BLE001 - shutdown never raises outside TT-110
            elapsed_ms = int((time.monotonic() - start) * 1000)
            report = ShutdownReport(
                closed=(),
                failures=(
                    CleanupWarning(kind=ResourceKind.TASK, handle="shutdown", message=str(exc)),
                ),
                timed_out=(),
                elapsed_ms=elapsed_ms,
                runtime_stopped=not runtime.is_running,
            )
            self._shutdown_report = report
            return report
        active_ids = [summary.session_id for summary in active]
        if not runtime.is_running:
            report = ShutdownReport(
                closed=(),
                failures=(),
                timed_out=tuple(active_ids),
                elapsed_ms=0,
                runtime_stopped=True,
            )
            self._shutdown_report = report
            return report
        session_budget = timeout_s * 0.8
        runtime_budget = max(0.5, timeout_s - session_budget)
        closed_ids: list[SessionId] = []
        failure_warnings: list[CleanupWarning] = []
        timed_out_ids: list[SessionId] = []
        if active_ids:
            results: dict[SessionId, object] = {}

            def _close_one(sid: SessionId) -> None:
                try:
                    results[sid] = self._sessions.close(sid)
                except Exception as exc:  # noqa: BLE001 - quarantined into report
                    results[sid] = exc

            workers: list[threading.Thread] = []
            for sid in active_ids:
                worker = threading.Thread(target=_close_one, args=(sid,), daemon=True)
                workers.append(worker)
                worker.start()
            deadline = time.monotonic() + session_budget
            for worker in workers:
                remaining = deadline - time.monotonic()
                worker.join(timeout=max(0.0, remaining))
            for sid in active_ids:
                outcome = results.get(sid)
                if outcome is None:
                    timed_out_ids.append(sid)
                elif isinstance(outcome, BaseException):
                    failure_warnings.append(
                        CleanupWarning(
                            kind=ResourceKind.TASK, handle=str(sid), message=str(outcome)
                        )
                    )
                else:
                    closed_ids.append(sid)
                    try:
                        warnings = getattr(outcome, "warnings", ())
                        if isinstance(warnings, (list, tuple)):
                            items = list(warnings)
                        else:
                            raise TypeError("malformed warnings")
                        for item in items:
                            if not isinstance(item, CleanupWarning):
                                raise TypeError("malformed warning item")
                        failure_warnings.extend(items)
                    except Exception as exc:  # noqa: BLE001 - never-raise quarantine
                        failure_warnings.append(
                            CleanupWarning(
                                kind=ResourceKind.TASK, handle=str(sid), message=str(exc)
                            )
                        )
        try:
            runtime.shutdown(timeout_s=runtime_budget)
        except Exception:  # noqa: BLE001 - shutdown never raises outside TT-110
            pass
        stopped = not runtime.is_running
        elapsed_ms = int((time.monotonic() - start) * 1000)
        report = ShutdownReport(
            closed=tuple(closed_ids),
            failures=tuple(failure_warnings),
            timed_out=tuple(timed_out_ids),
            elapsed_ms=elapsed_ms,
            runtime_stopped=stopped,
        )
        self._shutdown_report = report
        return report


__all__: list[str] = [
    "CleanupWarning",
    "CloseReport",
    "Expectation",
    "ExpectationSet",
    "FactoryTarget",
    "GenerationResult",
    "ShutdownReport",
    "ConnectionDefinition",
    "ConnectionExistsError",
    "ConnectionId",
    "ConnectionNotFoundError",
    "ConnectionRegistry",
    "InstrumentFacade",
    "InstrumentTarget",
    "LaunchedApp",
    "ObservationExpectation",
    "ObserveFacade",
    "OperationTiming",
    "RegressionGenerator",
    "ResourceKind",
    "RegressionFacade",
    "ReplayComparison",
    "RunPackage",
    "RunSummary",
    "RunsFacade",
    "RuntimeConfig",
    "SchemaVersionError",
    "SecretToken",
    "SessionAction",
    "SessionHandle",
    "SessionId",
    "SessionRecord",
    "SessionStatus",
    "SessionSummary",
    "SessionTarget",
    "StepDifference",
    "StepStatusExpectation",
    "StructuredFieldExpectation",
    "SessionsFacade",
    "StorageContainmentError",
    "StorageEntryNotFoundError",
    "StorageManager",
    "StorageRootError",
    "TakeTurn",
    "TakeTurnError",
    "TargetSpec",
    "TticListenerHandle",
    "WindowFacade",
    "WindowTarget",
    "VideoBackend",
    "a11y_env",
    "failure_evidence",
    "generate_regression",
    "resolve_pointer",
    "run_regression",
    "__version__",
]
