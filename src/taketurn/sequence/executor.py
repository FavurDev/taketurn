"""SequenceExecutor: ordered local execution over the unchanged substrate (ADR-602/605/606).

Pre-flight step-limit check (TT-121) before any dispatch, interaction lock on
the existing coordinator with queue-wait bounding (TT-120), ordered loop with
timing applied once through timing.apply, instrumentation barrier by awaiting
each operation, stop-on-error with partial results (TT-125), and shielded
cleanup via HoldCompensator. Never calls SessionTarget.release() (C-11).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Created SequenceExecutor with pre-flight,
#   interaction-lock queue-wait bounding (TT-120), ordered loop, stop-on-error,
#   compensating cleanup, and result assembly.
# - Phase 6 Sprint 2 Task 1: Implemented interaction lock with TT-120
#   queue-wait semantics (_derive_lock_key + asyncio.timeout-bounded
#   coordinator.target_lock enclosing execution and shielded cleanup).
# - Phase 6 Sprint 2 Task 2: Narrowed asyncio.timeout to lock acquisition only
#   (LOW-3); added TT-123 runtime deadline boundary checks and timing-wait
#   budget refusal in _execute_locked (raised as itself with partial result).
# - Phase 6 Sprint 2 Task 3: pointer_down compensation preserves down x/y in
#   the compensating pointer_up (gap closure; key_down branch unchanged).
# - Phase 7 Sprint 2 Task 3: shielded every-exit-path RunPackage persist
#   (ADR-710) with TT-126 non-masking cleanup issue and TT-121 zero-write
#   pre-flight.
# - Phase 8 Sprint 1 Task 7: Added source_run_id linkage through run_async and persisted packages.
# - Phase 10 Sprint 2: Structural debt remediation; no public behavior change.

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from taketurn._logging import get_logger
from taketurn.artifacts import StorageManager
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.errors import (
    EvidenceWriteError,
    QueueWaitTimeoutError,
    SeatBusyError,
    RuntimeLimitExceededError,
    SequenceStepError,
    StepLimitExceededError,
    StorageContainmentError,
)
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.compensate import HoldCompensator
from taketurn.sequence.compensation_coordinator import SequenceCompensationCoordinator
from taketurn.sequence.dispatch import DispatchOutcome, OperationDispatcher, RunContext
from taketurn.sequence.lock_coordinator import SequenceLockCoordinator
from taketurn.sequence.package_persister import SequencePackagePersister
from taketurn.sequence.storage_resolver import SequenceStorageResolver
from taketurn.sequence.video_recorder import SequenceVideoRecorder
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.ids import IdAllocator
from taketurn.sequence.model import EvidencePolicy, Interaction, JsonValue, Operation
from taketurn.sequence.package import PackageBuilder, RunPackage
from taketurn.sequence.recording import FrameRecorder, NullVideoBackend
from taketurn.sequence.results import CleanupIssue, SequenceResult, StepResult, VideoOutcome
from taketurn.timing import Clock, OperationTiming, apply

if TYPE_CHECKING:
    from taketurn.instrument.service import InstrumentService
    from taketurn.models import SessionId, SessionRecord
    from taketurn.sequence.recording import VideoBackend
from taketurn.session import ResourceLedger, SessionRegistry
from taketurn.window.held_input import HeldInputTracker
from taketurn.window.models import HoldRecord


class SequenceExecutor:
    """Ordered, stop-on-error executor over the existing substrate.

    Constructed once by the facade and reused for every run; it owns no
    per-run state besides the tracker resolver. Each run keeps its hold
    records in a run-local list; the session tracker is the single owner.
    """

    def __init__(
        self,
        sessions: "SessionRegistry",
        coordinator: ConcurrencyCoordinator,
        clock: Clock,
        runtime: AsyncRuntime,
        instrument: "InstrumentService | None" = None,
        video_backend: "VideoBackend | None" = None,
        tracker_for: Callable[[SessionId], HeldInputTracker] | None = None,
        package_writer: RunPackageWriter | None = None,
        video_recorder: SequenceVideoRecorder | None = None,
        persister: SequencePackagePersister | None = None,
        compensator: SequenceCompensationCoordinator | None = None,
        lock_coordinator: SequenceLockCoordinator | None = None,
        storage_resolver: SequenceStorageResolver | None = None,
    ) -> None:
        """Store substrate handles and build the dispatcher.

        Args:
            sessions: SessionRegistry providing execute_async dispatch.
            coordinator: Shared coordinator providing the interaction lock.
            clock: Injected Clock for timing sleeps and run ids.
            runtime: Shared AsyncRuntime for the sync crossing.
            instrument: Optional InstrumentService for instrument operations.
            tracker_for: Optional resolver for the session's HeldInputTracker.
                Defaults to the session registry's ledger-bound tracker.
            package_writer: Optional RunPackageWriter persistence seam.
                Defaults to a writer bound to the sessions storage manager.
        """
        self._sessions = sessions
        self._coordinator = coordinator
        self._clock = clock
        self._runtime = runtime
        self._instrument = instrument
        if video_backend is None:
            self._video_backend: VideoBackend = NullVideoBackend()
        else:
            self._video_backend = video_backend
        self._allocator = IdAllocator()
        self._dispatcher = OperationDispatcher(
            sessions=sessions, instrument=instrument, clock=clock
        )
        if tracker_for is not None:
            self._tracker_for = tracker_for
        else:
            self._trackers: dict[SessionId, HeldInputTracker] = {}

            def _default_tracker_for(session_id: SessionId) -> HeldInputTracker:
                cached = self._trackers.get(session_id)
                if cached is not None:
                    return cached
                # ADR-706: resolve the session's existing ledger-bound tracker.
                ledger = self._sessions.get_ledger(session_id)
                if ledger is None:
                    ledger = ResourceLedger()
                tracker = HeldInputTracker(ledger)
                self._trackers[session_id] = tracker
                return tracker

            self._tracker_for = _default_tracker_for
        self._package_writer = package_writer
        self._video_recorder = video_recorder
        self._persister = persister
        self._compensator = compensator
        self._lock_coordinator = lock_coordinator
        self._storage_resolver = storage_resolver

    def run(self, interaction: "Interaction") -> SequenceResult:
        """Execute the interaction synchronously on the shared runtime.

        Args:
            interaction: Finalized interaction snapshot.

        Returns:
            SequenceResult with status "completed" on success.

        Raises:
            StepLimitExceededError: Before any dispatch (TT-121).
            QueueWaitTimeoutError: When the interaction lock wait exceeds
                max_runtime_ms (TT-120).
            RuntimeLimitExceededError: At an operation boundary when the
                runtime deadline is reached or a wait would exceed it (TT-123).
            SequenceStepError: On the first failing operation (TT-125).
        """
        return self._runtime.run(self.run_async(interaction))

    async def run_async(
        self,
        interaction: "Interaction",
        *,
        source_run_id: str | None = None,
        preflight: Callable[[], Awaitable[None]] | None = None,
    ) -> SequenceResult:
        """Execute interaction with optional preflight awaitable and source_run_id persist linkage.

        Args:
            interaction: Finalized interaction snapshot.
            source_run_id: Optional originating run id forwarded to the persisted package.
            preflight: Optional zero-side-effect check awaited after session
                validation and before lock acquisition.

        Returns:
            SequenceResult with status "completed" on success.

        Raises:
            StepLimitExceededError: Before any dispatch (TT-121).
            QueueWaitTimeoutError: When the interaction lock wait exceeds
                max_runtime_ms (TT-120).
            RuntimeLimitExceededError: At an operation boundary when the
                runtime deadline is reached or a wait would exceed it (TT-123).
            SequenceStepError: On the first failing operation (TT-125), with
                the original typed error as __cause__.
        """
        # --- Pre-flight: no side effects before this check (TT-121). ---
        if len(interaction.operations) > interaction.limits.max_steps:
            raise StepLimitExceededError(
                count=len(interaction.operations),
                max_steps=interaction.limits.max_steps,
            )
        started_utc = datetime.now(UTC)
        session_record = self._sessions.get(interaction.session_id)  # validates existence
        if preflight is not None:
            await preflight()
        run_id = self._allocator.new_run_id()
        start_ms = self._clock.monotonic_ms()
        deadline = start_ms + interaction.limits.max_runtime_ms
        lock_key = self._derive_lock_key(session_record)
        compensator = HoldCompensator(self._tracker_for, self._dispatcher)
        final_result: SequenceResult | None = None
        primary_exc: BaseException | None = None
        try:
            remaining_ms = deadline - self._clock.monotonic_ms()
            remaining_s = max(0.0, remaining_ms / 1000.0)
            lock_cm = self._coordinator.target_lock(lock_key)
            try:
                async with asyncio.timeout(remaining_s):
                    await lock_cm.__aenter__()
            except TimeoutError:
                raise self._queue_timeout(
                    interaction, run_id, start_ms, lock_key, source_run_id
                ) from None
            try:
                seat = self._shared_seat(interaction, deadline)
                async with contextlib.AsyncExitStack() as stack:
                    if seat is not None:
                        try:
                            await stack.enter_async_context(seat)
                        except SeatBusyError as exc:
                            raise self._queue_timeout(
                                interaction, run_id, start_ms, lock_key, source_run_id
                            ) from exc
                    final_result = await self._execute_locked(
                        interaction,
                        compensator,
                        run_id,
                        start_ms,
                        deadline,
                        source_run_id=source_run_id,
                    )
                return final_result
            finally:
                await lock_cm.__aexit__(None, None, None)
        except asyncio.CancelledError as exc:
            primary_exc = exc
            if final_result is None:
                final_result = self._terminal_result_from_error(interaction, run_id, exc)
            raise
        except BaseException as exc:
            primary_exc = exc
            if final_result is None:
                adopted = getattr(exc, "result", None)
                if isinstance(adopted, SequenceResult):
                    final_result = adopted
                else:
                    final_result = self._terminal_result_from_error(interaction, run_id, exc)
            raise
        finally:
            if final_result is not None:
                evidence_issue = await asyncio.shield(
                    self._persist_package(
                        interaction,
                        final_result,
                        started_utc,
                        primary_exc,
                        source_run_id=source_run_id,
                    )
                )
                if evidence_issue is not None:
                    object.__setattr__(
                        final_result,
                        "cleanup_issues",
                        (*final_result.cleanup_issues, evidence_issue),
                    )

    def _resolve_storage_root(self) -> Path | str | None:
        """Resolve the storage root guard-safely without touching frozen seams."""
        manager = getattr(self._sessions, "_storage_manager", None)
        root = getattr(manager, "storage_root", None)
        if root is None:
            config = getattr(manager, "config", None)
            root = getattr(config, "storage_root", None)
        if root is None or isinstance(root, (str, Path)):
            return root
        return None

    def _resolve_package_writer(self) -> RunPackageWriter | None:
        """Return the configured writer, lazily binding the sessions storage."""
        if self._package_writer is not None:
            return self._package_writer
        manager = getattr(self._sessions, "_storage_manager", None)
        if manager is None:
            return None
        if not isinstance(manager, StorageManager):
            return None
        writer = RunPackageWriter(manager)
        self._package_writer = writer
        return writer

    def _terminal_result_from_error(
        self,
        interaction: Interaction,
        run_id: str,
        exc: BaseException,
    ) -> SequenceResult:
        """Project a terminal failed SequenceResult for errors lacking one."""
        steps = tuple(
            StepResult(
                operation_id=op.operation_id,
                index=op.position - 1,
                family=op.family,
                verb=op.verb,
                status="not_executed",
            )
            for op in interaction.operations
        )
        return SequenceResult(
            interaction_id=interaction.interaction_id,
            run_id=run_id,
            session_id=interaction.session_id,
            status="failed",
            steps=steps,
            cleanup_issues=(),
        )

    async def _persist_package(
        self,
        interaction: Interaction,
        result: SequenceResult,
        started_utc: datetime,
        primary_exc: BaseException | None,
        source_run_id: str | None = None,
    ) -> CleanupIssue | None:
        """Build the terminal RunPackage and persist it without masking outcome."""
        writer = self._resolve_package_writer()
        if writer is None:
            return None
        policy: EvidencePolicy = interaction.evidence
        primary_code: str | None = None
        primary_class: str | None = None
        primary_message: str | None = None
        if primary_exc is not None:
            if isinstance(primary_exc, asyncio.CancelledError):
                primary_code = "TT-CANCELLED"
            else:
                primary_code = getattr(primary_exc, "code", None)
                if not isinstance(primary_code, str):
                    primary_code = None
            primary_class = type(primary_exc).__name__
            primary_message = str(primary_exc)
        pkg: RunPackage = PackageBuilder.build(
            interaction,
            result,
            started_utc,
            primary_code=primary_code,
            primary_class=primary_class,
            primary_message=primary_message,
            primary_exception=primary_exc,
            source_run_id=source_run_id,
        )
        return await self._write_package(writer, pkg, policy, result)

    async def _write_package(
        self,
        writer: RunPackageWriter,
        pkg: RunPackage,
        policy: EvidencePolicy,
        result: SequenceResult,
    ) -> CleanupIssue | None:
        """Persist one package, mapping failures to a TT-126 cleanup issue."""
        try:
            path = writer.write(pkg, policy)
        except (EvidenceWriteError, StorageContainmentError, OSError) as exc:
            get_logger().error(f"RunPackage persist failed for run {result.run_id}: {exc}")
            return CleanupIssue(stage="evidence", code="TT-126", message=str(exc))
        if path is not None:
            object.__setattr__(result, "evidence_dir", path)
        return None

    def _queue_timeout(
        self,
        interaction: "Interaction",
        run_id: str,
        start_ms: int,
        lock_key: str,
        source_run_id: str | None,
    ) -> QueueWaitTimeoutError:
        """Return the TT-120 error of a sequence that never got its turn."""
        steps = tuple(
            StepResult(
                operation_id=op.operation_id,
                index=op.position - 1,
                family=op.family,
                verb=op.verb,
                status="not_executed",
            )
            for op in interaction.operations
        )
        return QueueWaitTimeoutError(
            waited_ms=self._clock.monotonic_ms() - start_ms,
            limit_ms=interaction.limits.max_runtime_ms,
            target_key=lock_key,
            result=SequenceResult(
                interaction_id=interaction.interaction_id,
                run_id=run_id,
                session_id=interaction.session_id,
                status="failed",
                steps=steps,
                cleanup_issues=(),
                source_run_id=source_run_id,
            ),
        )

    def _shared_seat(
        self, interaction: "Interaction", deadline: int
    ) -> "contextlib.AbstractAsyncContextManager[None] | None":
        """Return a hold on the keyboard and pointer for the whole sequence, where one is needed.

        Windows that share one keyboard and pointer need it, so that no other session's input
        lands between two steps. Sequences without window steps do not.
        """
        if not any(op.family in ("window", "observe") for op in interaction.operations):
            return None
        target_of = getattr(type(self._sessions), "target_of", None)
        if target_of is None:
            return None
        target = target_of(self._sessions, interaction.session_id)
        hold = getattr(type(target), "hold_shared_seat", None)
        if hold is None:
            return None
        left_s = max(0.0, (deadline - self._clock.monotonic_ms()) / 1000.0)
        seat: "contextlib.AbstractAsyncContextManager[None] | None" = hold(
            target, "sequence", left_s
        )
        return seat

    def _derive_lock_key(self, session: "SessionRecord") -> str:
        """Derive the interaction lock key for a session record.

        Args:
            session: Session record carrying target_key and session_id.

        Returns:
            "interaction:<target_key>" for window-target sessions, else
            "interaction:session:<session_id>" for instrument-only sessions.
        """
        target_key = session.target_key
        if isinstance(target_key, str) and target_key.strip():
            return "interaction:" + target_key
        return "interaction:session:" + str(session.session_id)

    def _stop_video(self, session_id: SessionId, issues: list[CleanupIssue]) -> VideoOutcome:
        """End the recording, and note it in ``issues`` when that fails."""
        try:
            return self._video_backend.stop()
        except Exception as exc:
            get_logger(session_id).warning(f"Video stop failed: {exc}")
            issues.append(CleanupIssue(stage="video", code="TT-VIDEO-STOP", message=str(exc)))
            return VideoOutcome(
                status="unavailable",
                backend=str(getattr(self._video_backend, "name", "unknown")),
                reason=str(exc) or type(exc).__name__,
                path=None,
            )

    async def _execute_locked(
        self,
        interaction: "Interaction",
        compensator: HoldCompensator,
        run_id: str,
        start_ms: int,
        deadline: int,
        *,
        source_run_id: str | None = None,
    ) -> SequenceResult:
        """Ordered loop with deadline boundary checks, budget refusal, and cleanup."""
        executed: list[StepResult] = []
        results_by_op: dict[str, JsonValue] = {}
        ctx = RunContext(session_id=interaction.session_id, run_id=run_id, results=results_by_op)
        primary: BaseException | None = None
        failing_op: str | None = None
        failing_index: int | None = None
        failing_started: int | None = None
        cleanup_issues: tuple[CleanupIssue, ...] = ()
        run_holds: list[HoldRecord] = []
        op: "Operation | None" = None
        index = 0
        step_started = 0
        storage_root = self._resolve_storage_root()
        frame_recorder = FrameRecorder(
            dispatcher=self._dispatcher,
            run_context=ctx,
            policy=interaction.recording,
            clock=self._clock,
            storage_root=storage_root,
        )
        video_outcome = VideoOutcome(status="not_requested", backend=None, reason="", path=None)
        video_issues: list[CleanupIssue] = []
        if interaction.recording.video == "if_available":
            try:
                probe_res = self._video_backend.probe()
                if probe_res.available:
                    self._video_backend.start("runs/" + run_id)
                else:
                    video_outcome = VideoOutcome(
                        status="unavailable",
                        backend=probe_res.backend,
                        reason=probe_res.reason,
                        path=None,
                    )
            except Exception as exc:
                backend_name = getattr(self._video_backend, "name", "unknown")
                reason = str(exc) if str(exc) else type(exc).__name__
                video_outcome = VideoOutcome(
                    status="unavailable", backend=str(backend_name), reason=reason, path=None
                )
                video_issues.append(
                    CleanupIssue(stage="video", code="TT-VIDEO-START", message=str(exc))
                )

        try:
            for index, op in enumerate(interaction.operations):
                now = self._clock.monotonic_ms()
                if now >= deadline:
                    partial = self._build_partial_result(
                        interaction, run_id, executed, op.operation_id, index, source_run_id
                    )
                    raise RuntimeLimitExceededError(
                        operation_id=op.operation_id,
                        index=index,
                        elapsed_ms=now - start_ms,
                        limit_ms=interaction.limits.max_runtime_ms,
                        result=partial,
                    )
                if op.family == "timing" and op.verb == "wait":
                    raw_duration = op.args.get("duration_ms", 0)
                    duration_ms = raw_duration if isinstance(raw_duration, int) else 0
                    if (now + duration_ms) > deadline:
                        partial = self._build_partial_result(
                            interaction, run_id, executed, op.operation_id, index, source_run_id
                        )
                        raise RuntimeLimitExceededError(
                            operation_id=op.operation_id,
                            index=index,
                            elapsed_ms=now - start_ms,
                            limit_ms=interaction.limits.max_runtime_ms,
                            result=partial,
                        )
                hold_record = await self._register_compensation(
                    op, compensator, interaction.session_id
                )
                if hold_record is not None:
                    run_holds.append(hold_record)
                step_started = self._clock.monotonic_ms() - start_ms
                if op.family == "timing" and op.verb == "wait":
                    raw_wait = op.args.get("duration_ms", 0)
                    wait_ms = (
                        raw_wait
                        if isinstance(raw_wait, int) and not isinstance(raw_wait, bool)
                        else 0
                    )
                    interval = (
                        interaction.recording.frame_interval_ms
                        if interaction.recording.frame_interval_ms >= 100
                        else 100
                    )
                    elapsed = 0
                    while elapsed + interval <= wait_ms:
                        elapsed += interval
                        await frame_recorder.maybe_capture_interval(
                            self._clock.monotonic_ms() - start_ms
                        )
                dispatch_current = cast(
                    "Callable[[], Awaitable[DispatchOutcome]]",
                    lambda op=op: self._dispatcher.dispatch(op, ctx),
                )
                outcome = await apply(
                    op.timing,
                    dispatch_current,
                    self._clock,
                )
                executed.append(
                    StepResult(
                        operation_id=op.operation_id,
                        index=index,
                        family=op.family,
                        verb=op.verb,
                        status="ok",
                        started_ms=step_started,
                        ended_ms=self._clock.monotonic_ms() - start_ms,
                        value=outcome.value,
                        artifact_ref=outcome.artifact_ref,
                    )
                )
                results_by_op[op.operation_id] = outcome.value
                await self._deregister_compensation(op, compensator, interaction.session_id)
                if interaction.recording.frames:
                    await frame_recorder.capture_boundary(self._clock.monotonic_ms() - start_ms)
        except RuntimeLimitExceededError as limit_exc:
            primary = limit_exc
            failing_op = limit_exc.operation_id
            failing_index = limit_exc.index
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            primary = exc
            failing_op = op.operation_id if op is not None else None
            failing_index = index if op is not None else None
            failing_started = step_started if op is not None else None
            get_logger().error(f"Unexpected step error ({type(exc).__name__}): {exc}")
        finally:
            # --- Cleanup, always, shielded from caller cancellation. ---
            try:
                cleanup_issues = await asyncio.shield(
                    compensator.release_all(interaction.session_id, run_holds)
                )
            except Exception as exc:
                get_logger(interaction.session_id).warning(f"Compensator release failed: {exc}")
                cleanup_issues = (
                    CleanupIssue(stage="release_hold", code="TT-CLEANUP-RELEASE", message=str(exc)),
                )
            finally:
                # Also when a second cancellation ends the wait above: a camera must not run on.
                if (
                    interaction.recording.video == "if_available"
                    and video_outcome.status != "unavailable"
                ):
                    video_outcome = self._stop_video(interaction.session_id, video_issues)
            if interaction.recording.frames:
                frame_recorder.finalize_index()
            cleanup_issues = tuple(cleanup_issues) + tuple(video_issues)

        if primary is None:
            return SequenceResult(
                interaction_id=interaction.interaction_id,
                run_id=run_id,
                session_id=interaction.session_id,
                status="completed",
                steps=tuple(
                    self._project_steps(interaction, executed) + frame_recorder.frame_steps
                ),
                cleanup_issues=cleanup_issues,
                video=video_outcome,
                frames_captured=len(frame_recorder.recorded_frames),
                source_run_id=source_run_id,
            )
        if isinstance(primary, RuntimeLimitExceededError):
            carried = primary.result
            if isinstance(carried, SequenceResult):
                if carried.source_run_id is None and source_run_id is not None:
                    carried = replace(carried, source_run_id=source_run_id)
                primary.result = replace(carried, cleanup_issues=cleanup_issues)
            raise primary
        result = SequenceResult(
            interaction_id=interaction.interaction_id,
            run_id=run_id,
            session_id=interaction.session_id,
            status="failed",
            steps=tuple(
                self._project_steps(interaction, executed, failing_op, primary, failing_started)
            ),
            failing_operation_id=failing_op,
            failing_index=failing_index,
            cleanup_issues=cleanup_issues,
            source_run_id=source_run_id,
        )
        cause_code = getattr(primary, "code", None)
        raise SequenceStepError(
            operation_id=failing_op or "unknown",
            index=failing_index if failing_index is not None else 0,
            cause_code=str(cause_code) if cause_code else type(primary).__name__,
            message=str(primary),
            result=result,
            cleanup_issues=cleanup_issues,
        ) from primary

    def _build_partial_result(
        self,
        interaction: "Interaction",
        run_id: str,
        executed: list[StepResult],
        failing_op_id: str,
        failing_idx: int,
        source_run_id: str | None = None,
    ) -> SequenceResult:
        """Build the TT-123 partial: executed ok, failing and later not_executed."""
        by_id = {s.operation_id: s for s in executed}
        steps: list[StepResult] = []
        for idx, item in enumerate(interaction.operations):
            step = by_id.get(item.operation_id)
            if step is not None:
                steps.append(step)
            else:
                steps.append(
                    StepResult(
                        operation_id=item.operation_id,
                        index=idx,
                        family=item.family,
                        verb=item.verb,
                        status="not_executed",
                    )
                )
        return SequenceResult(
            interaction_id=interaction.interaction_id,
            run_id=run_id,
            session_id=interaction.session_id,
            status="failed",
            steps=tuple(steps),
            failing_operation_id=failing_op_id,
            failing_index=failing_idx,
            cleanup_issues=(),
            source_run_id=source_run_id,
        )

    def _project_steps(
        self,
        interaction: "Interaction",
        executed: list[StepResult],
        failing_op: str | None = None,
        failing_exc: BaseException | None = None,
        failing_started: int | None = None,
    ) -> list[StepResult]:
        """Project executed steps plus failed/not_executed markers in capture order."""
        by_id = {s.operation_id: s for s in executed}
        projected: list[StepResult] = []
        for index, op in enumerate(interaction.operations):
            step = by_id.get(op.operation_id)
            if step is not None:
                projected.append(step)
            elif failing_exc is not None and op.operation_id == failing_op:
                projected.append(
                    StepResult(
                        operation_id=op.operation_id,
                        index=index,
                        family=op.family,
                        verb=op.verb,
                        status="failed",
                        started_ms=failing_started,
                        error_code=str(getattr(failing_exc, "code", type(failing_exc).__name__)),
                    )
                )
            else:
                projected.append(
                    StepResult(
                        operation_id=op.operation_id,
                        index=index,
                        family=op.family,
                        verb=op.verb,
                        status="not_executed",
                    )
                )
        return projected

    async def _register_compensation(
        self, op: "Operation", compensator: HoldCompensator, session_id: "SessionId"
    ) -> HoldRecord | None:
        """Register the compensating up BEFORE dispatching a down (ADR-304)."""
        if op.family != "window":
            return None
        if op.verb == "key_down":
            key = op.args.get("key")
            if isinstance(key, str):
                return await compensator.register(
                    self._compensating_op(op, "key_up", {"key": key}), session_id
                )
        elif op.verb == "pointer_down":
            button = op.args.get("button")
            if isinstance(button, str):
                comp_args: dict[str, JsonValue] = {"button": button}
                if "x" in op.args and "y" in op.args:
                    comp_args["x"] = op.args["x"]
                    comp_args["y"] = op.args["y"]
                return await compensator.register(
                    self._compensating_op(op, "pointer_up", comp_args), session_id
                )
        return None

    async def _deregister_compensation(
        self, op: "Operation", compensator: HoldCompensator, session_id: "SessionId"
    ) -> None:
        """Remove the tracker hold after a successful matching up."""
        if op.family != "window":
            return
        if op.verb == "key_up":
            key = op.args.get("key")
            if isinstance(key, str):
                await compensator.deregister(session_id, key=key)
        elif op.verb == "pointer_up":
            button = op.args.get("button")
            if isinstance(button, str):
                await compensator.deregister(session_id, button=button)

    def _compensating_op(
        self, source: "Operation", verb: str, args: Mapping[str, JsonValue]
    ) -> "Operation":
        """Build the compensating up operation mirroring the down's identity."""
        return Operation(
            operation_id=source.operation_id,
            position=source.position,
            family="window",
            verb=verb,
            args=args,
            timing=OperationTiming(),
            label=None,
            origin="hold",
        )
