"""RunsFacade implementation (extracted from taketurn/__init__.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from taketurn.errors import SessionClosedError
from taketurn.models import SessionId, SessionStatus
from taketurn.sequence.catalog import RunCatalog, RunSummary
from taketurn.sequence.compat import build_live_session_view
from taketurn.sequence.package import RunPackage, WindowTargetSnapshot
from taketurn.sequence.replay import ReplayComparison, ReplayOrchestrator, compare_runs
from taketurn.sequence.results import SequenceResult
from typing import Any

if TYPE_CHECKING:
    from taketurn import TakeTurn


class RunsFacade:
    """Public run package inspection surface delegating 1:1 to RunCatalog."""

    def __init__(self, owner: TakeTurn) -> None:
        """Bind the facade to its owning TakeTurn composition root.

        Args:
            owner: Owning facade providing the storage manager.
        """
        self._tt = owner
        self._catalog = RunCatalog(owner._storage)

    def list(self) -> tuple[RunSummary, ...]:
        """Enumerate committed run packages as sorted summaries.

        Returns:
            RunSummary records sorted ascending by (started_utc, run_id).

        Raises:
            No error is raised for corrupt, foreign, or manifest-less
            directories; each is skipped with exactly one WARNING log.
        """
        return self._catalog.list()

    def load(self, run_id: str) -> RunPackage:
        """Load and validate a complete run package by unique run ID.

        Args:
            run_id: Run identifier matching RUN_ID_PATTERN.

        Returns:
            Fully validated RunPackage.

        Raises:
            RunNotFoundError: If run_id is invalid or directory absent (TT-145).
            RunPackageCorruptError: If manifest or parts are corrupt/missing (TT-144).
            SequenceVersionError: If package schema version is unsupported (TT-140).
        """
        return self._catalog.load(run_id)

    def _resolve_package(self, ref: str | RunPackage | SequenceResult) -> RunPackage:
        """Resolve a run reference to a fully validated RunPackage.

        Args:
            ref: Run id string, RunPackage instance, or SequenceResult whose
                run id identifies a persisted package.

        Returns:
            Fully validated RunPackage.
        """
        if isinstance(ref, RunPackage):
            return ref
        if isinstance(ref, SequenceResult):
            return self._catalog.load(ref.run_id)
        if isinstance(ref, str):
            return self._catalog.load(ref)
        raise TypeError("ref must be a string, RunPackage, or SequenceResult instance")

    async def _build_live_session_view(self, session_id: SessionId) -> Any:
        """Assemble a LiveSessionView from session, window, and instrument registries.

        Args:
            session_id: Validated active SessionId.

        Returns:
            LiveSessionView with target window and provider snapshots.
        """
        return await self._live_view_for(session_id)

    async def _live_view_for(self, session_id: SessionId) -> Any:
        """Assemble the LiveSessionView for a validated session.

        Args:
            session_id: Live session the replay targets (already validated).

        Returns:
            Frozen LiveSessionView built from the session record, its bound
            window (when any), and its bound instrument providers.
        """
        record = self._tt._sessions.get(session_id)
        registry = self._tt._window_registries.get(session_id)
        binding = None
        if registry is not None:
            try:
                binding = registry.resolve(session_id)
            except Exception:
                binding = None
        if binding is not None:
            bounds = binding.client_bounds
            window_target = WindowTargetSnapshot(
                target_key=record.target_key,
                title=binding.title_at_bind,
                process_name=binding.process_name,
                client_width=bounds.width if bounds is not None else None,
                client_height=bounds.height if bounds is not None else None,
            )
        else:
            window_target = WindowTargetSnapshot(target_key=record.target_key)
        providers: list[Any] = []
        service = self._tt._instrument._service
        for kind in ("mcp", "ttic"):
            if service.bindings.has_binding(session_id, kind):
                providers.append(service.bindings.get(session_id, kind).provider)
        return await build_live_session_view(
            str(session_id),
            session_state=record.status.value,
            window_target=window_target,
            providers=providers,
        )

    def replay(self, run_id: str | RunPackage, *, session_id: SessionId | str) -> SequenceResult:
        """Replay a recorded run package into a live session.

        Args:
            run_id: Run identifier or RunPackage instance to replay.
            session_id: Live session the replay targets (keyword-only).

        Returns:
            The SequenceResult of the replay execution, linked to the
            original run via source_run_id.

        Raises:
            TypeError: If run_id is neither a string nor a RunPackage instance.
            RunNotFoundError: If run_id is invalid or directory absent (TT-145).
            RunPackageCorruptError: If manifest or parts are corrupt/missing (TT-144).
            SessionNotFoundError: If the session id is unknown (TT-080).
            SessionClosedError: If the target session is closed or cancelling (TT-081).
            SequenceVersionError: If package schema is unsupported (TT-140).
            InstrumentationSchemaDriftError: If provider schemas drifted (TT-142).
            ReplayBindingError: If the target session lacks required bindings (TT-143).
            SequenceStepError: If replay execution fails during a step (TT-125).
        """
        if not isinstance(run_id, (str, RunPackage)):
            raise TypeError("run_id must be a string or RunPackage instance")
        package = self._resolve_package(run_id)
        sid = SessionId(str(session_id))
        record = self._tt._sessions.get(sid)
        if record.status in (SessionStatus.CLOSED, SessionStatus.CANCELLING):
            raise SessionClosedError(str(sid), record.status.value)

        async def _factory(live_session_id: str) -> Any:
            return await self._live_view_for(SessionId(live_session_id))

        orchestrator = ReplayOrchestrator(
            self._tt._sequence_executor,
            live_view_factory=_factory,
        )
        return self._tt._runtime.run(orchestrator.replay(package, session_id=str(sid)))

    def compare(
        self,
        original_id: str | RunPackage,
        replay_id: str | RunPackage | SequenceResult,
    ) -> ReplayComparison:
        """Compare an original run with a replay run for equivalence.

        Args:
            original_id: Original run id, package, or result.
            replay_id: Replay run id, package, or result.

        Returns:
            ReplayComparison describing equivalence and divergences.

        Raises:
            TypeError: If an argument is neither a string, RunPackage,
                nor (for replay_id) a SequenceResult instance.
            RunNotFoundError: If a string run ID is not found (TT-145).
            RunPackageCorruptError: If a package is corrupt at load (TT-144).
            ValueError: If the replay run does not link to the original
                run via source_run_id.
        """
        if not isinstance(original_id, (str, RunPackage)):
            raise TypeError("original_id must be a string or RunPackage instance")
        if not isinstance(replay_id, (str, RunPackage, SequenceResult)):
            raise TypeError("replay_id must be a string, RunPackage, or SequenceResult instance")
        if isinstance(original_id, RunPackage):
            original = original_id
        else:
            original = self._catalog.load(original_id)
        if isinstance(replay_id, (RunPackage, SequenceResult)):
            replay_target = replay_id
        else:
            replay_target = self._catalog.load(replay_id)
        return compare_runs(original, replay_target)
