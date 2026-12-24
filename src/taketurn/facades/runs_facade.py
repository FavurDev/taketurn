"""RunsFacade implementation (extracted from taketurn/__init__.py)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from taketurn.errors import (
    AnimationInputError,
    AnimationOutputError,
    RunNotFoundError,
    SessionClosedError,
    StorageContainmentError,
)
from taketurn.media import (
    AnimationExport,
    FrameRef,
    Mp4Export,
    PacingPolicy,
    build_captions,
    encode_webp,
    get_preset,
    select_frames,
    validate_layout,
)
from taketurn.media.encode_mp4 import encode_mp4
from taketurn.models import SessionId, SessionStatus
from taketurn.sequence.catalog import RunCatalog, RunSummary
from taketurn.sequence.compat import build_live_session_view
from taketurn.sequence.package import RunPackage, WindowTargetSnapshot
from taketurn.sequence.replay import ReplayComparison, ReplayOrchestrator, compare_runs
from taketurn.sequence.results import SequenceResult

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

    def _extract_frames(self, package: RunPackage) -> tuple[FrameRef, ...]:
        """Extract ordered screenshot frame descriptors from a loaded run package.

        Args:
            package: Validated RunPackage whose screenshot operations are inspected.

        Returns:
            Tuple of FrameRef descriptors ordered by operation position.

        Raises:
            AnimationInputError: If a frame artifact path escapes storage
                containment (TT-162).
        """
        step_by_op = {step.operation_id: step for step in package.steps}
        ordered_ops = sorted(package.operations, key=lambda op: op.position)
        frames: list[FrameRef] = []
        frame_index = 0
        for op in ordered_ops:
            if op.family != "observe" or op.verb != "screenshot":
                continue
            step = step_by_op.get(op.operation_id)
            artifact_ref = step.artifact_ref if step is not None else None
            if artifact_ref is None:
                artifact_ref = f"runs/{package.run_id}/observations/{op.operation_id}.png"
            try:
                resolved_path = self._tt._storage.resolve(artifact_ref)
            except StorageContainmentError as exc:
                raise AnimationInputError(
                    reason="unreadable_frame",
                    run_id=package.run_id,
                    path=artifact_ref,
                ) from exc
            raw_label = getattr(op, "label", None)
            if not raw_label and op.args:
                raw_label = op.args.get("label")
            label = str(raw_label) if raw_label else op.operation_id
            frames.append(
                FrameRef(
                    label=label,
                    path=resolved_path,
                    run_id=package.run_id,
                    index=frame_index,
                )
            )
            frame_index += 1
        return tuple(frames)

    def export_animation(
        self,
        run_ids: str | Sequence[str],
        *,
        preset: str = "social",
        labels: str | None = None,
        pacing: PacingPolicy | None = None,
        captions: Mapping[str, str] | Path | str | None = None,
        stop_reason: str | None = None,
        output_dir: Path | str | None = None,
    ) -> AnimationExport:
        """Export recorded run screenshots into an animated WebP bundle.

        Args:
            run_ids: Single run ID or ordered sequence of run IDs to export.
            preset: Export preset name (``"github"`` or ``"social"``).
            labels: Optional glob pattern filtering frame labels.
            pacing: Optional pacing policy controlling frame durations.
            captions: Optional caption mapping or JSONL file path.
            stop_reason: Optional stop reason rendered on the final frame.
            output_dir: Optional destination directory inside storage containment.
                Defaults to ``<storage_root>/runs/<first_run_id>/exports``.

        Returns:
            AnimationExport metadata describing the written WebP, poster, and sidecar.

        Raises:
            MediaDependencyMissingError: If Pillow is not installed (TT-161).
            AnimationInputError: If run_ids is empty, a run is unknown, no screenshots
                exist, a frame path escapes storage, preset/labels/captions are invalid
                (TT-162).
            AnimationSizeBudgetError: If the preset byte budget cannot be met (TT-163).
            AnimationOutputError: If output_dir escapes storage containment or writing
                fails (TT-164).
        """
        ordered_ids = (run_ids,) if isinstance(run_ids, str) else tuple(run_ids)
        if not ordered_ids:
            raise AnimationInputError(reason="no_frames")

        packages: list[tuple[str, RunPackage]] = []
        for run_id in ordered_ids:
            try:
                package = self._catalog.load(run_id)
            except RunNotFoundError as exc:
                raise AnimationInputError(reason="unknown_run", run_id=run_id) from exc
            packages.append((run_id, package))

        frames_by_run: list[tuple[str, tuple[FrameRef, ...]]] = [
            (run_id, self._extract_frames(package)) for run_id, package in packages
        ]
        if sum(len(frames) for _run_id, frames in frames_by_run) == 0:
            raise AnimationInputError(
                reason="run_has_no_screenshots",
                run_id=ordered_ids[0],
            )

        export_preset = get_preset(preset)
        if not export_preset.quality_ladder:
            raise AnimationInputError(reason="unknown_preset")
        selected = select_frames(frames_by_run, labels)
        policy = pacing if pacing is not None else PacingPolicy()
        durations = policy.plan(len(selected))
        caption_texts = build_captions(selected, captions)

        candidate: Path | str = (
            f"runs/{ordered_ids[0]}/exports" if output_dir is None else output_dir
        )
        try:
            resolved_output_dir = self._tt._storage.resolve(candidate)
        except StorageContainmentError as exc:
            raise AnimationOutputError(
                reason="outside_storage",
                path=str(candidate),
            ) from exc

        return encode_webp(
            frames=selected,
            durations=durations,
            captions=caption_texts,
            preset=export_preset,
            output_dir=resolved_output_dir,
            stem="animation",
            stop_reason=stop_reason,
            run_ids=ordered_ids,
        )

    def export_mp4(
        self,
        run_ids: str | Sequence[str],
        *,
        preset: str = "x",
        labels: str | None = None,
        pacing: PacingPolicy | None = None,
        captions: Mapping[str, str] | Path | str | None = None,
        layout: str = "single",
        output_path: Path | str | None = None,
    ) -> Mp4Export:
        """Export recorded run screenshots into an MP4 video via ffmpeg.

        Args:
            run_ids: Single run ID or ordered sequence of run IDs to export.
            preset: Export preset name (typically ``"x"``).
            labels: Optional glob pattern filtering frame labels.
            pacing: Optional pacing policy controlling frame durations.
            captions: Optional caption mapping or JSONL file path.
            layout: Layout name: ``"single"`` or ``"side-by-side"`` (exactly 2 runs).
            output_path: Optional destination MP4 path (may be outside storage
                root; parent directories are created automatically).

        Returns:
            :class:`Mp4Export` metadata describing the written MP4 file.

        Raises:
            MediaDependencyMissingError: If ffmpeg or Pillow is unavailable (TT-161).
            AnimationInputError: If layout/run_ids/preset/frames are invalid (TT-162).
            AnimationSizeBudgetError: If the preset byte budget cannot be met (TT-163).
            AnimationOutputError: If ffmpeg encoding or writing fails (TT-164).
        """
        ordered_ids = (run_ids,) if isinstance(run_ids, str) else tuple(run_ids)
        validate_layout(layout, len(ordered_ids))

        packages: list[tuple[str, RunPackage]] = []
        for run_id in ordered_ids:
            try:
                package = self._catalog.load(run_id)
            except RunNotFoundError as exc:
                raise AnimationInputError(reason="unknown_run", run_id=run_id) from exc
            packages.append((run_id, package))

        frames_by_run: list[tuple[str, tuple[FrameRef, ...]]] = [
            (run_id, self._extract_frames(package)) for run_id, package in packages
        ]
        if sum(len(frames) for _run_id, frames in frames_by_run) == 0:
            raise AnimationInputError(
                reason="run_has_no_screenshots",
                run_id=ordered_ids[0],
            )

        export_preset = get_preset(preset)
        policy = pacing if pacing is not None else PacingPolicy()
        dest: Path = (
            self._tt._storage.resolve(f"runs/{ordered_ids[0]}/exports/animation.mp4")
            if output_path is None
            else Path(output_path)
        )

        if layout == "side-by-side":
            for side, (side_run_id, side_frames) in (
                ("left", frames_by_run[0]),
                ("right", frames_by_run[1]),
            ):
                if not side_frames:
                    raise AnimationInputError(
                        reason=f"empty_{side}_side",
                        run_id=side_run_id,
                        hint=f"record at least one screenshot for the {side} side run '{side_run_id}'",
                    )
            left_selected = select_frames([frames_by_run[0]], labels)
            right_selected = select_frames([frames_by_run[1]], labels)
            for side, (side_run_id, _), selected_frames in (
                ("left", frames_by_run[0], left_selected),
                ("right", frames_by_run[1], right_selected),
            ):
                if not selected_frames:
                    raise AnimationInputError(
                        reason=f"empty_{side}_side",
                        run_id=side_run_id,
                        hint=f"provide at least one matching frame for the {side} side run '{side_run_id}'",
                    )
            left_captions = build_captions(left_selected, captions)
            right_captions = build_captions(right_selected, captions)
            pair_count = max(len(left_selected), len(right_selected))
            paired_frames = [
                (
                    left_selected[min(i, len(left_selected) - 1)],
                    right_selected[min(i, len(right_selected) - 1)],
                )
                for i in range(pair_count)
            ]
            paired_captions = [
                (
                    left_captions[min(i, len(left_captions) - 1)],
                    right_captions[min(i, len(right_captions) - 1)],
                )
                for i in range(pair_count)
            ]
            durations = policy.plan(pair_count)
            return encode_mp4(
                frames=(),
                durations=durations,
                captions=(),
                preset=export_preset,
                output_path=dest,
                paired_frames=paired_frames,
                paired_captions=paired_captions,
            )

        selected = select_frames(frames_by_run, labels)
        durations = policy.plan(len(selected))
        caption_texts = build_captions(selected, captions)
        return encode_mp4(
            frames=selected,
            durations=durations,
            captions=caption_texts,
            preset=export_preset,
            output_path=dest,
        )
