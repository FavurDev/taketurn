"""CutBuilder, PacingFitter, and WebpProbe for the Phase 7 clip-catalogue pipeline.

Implements ADR-704 and ADR-705 over the public TakeTurn facade without importing
``taketurn.media`` (which is forbidden by ``tests/harness/test_private_import_scan.py``).
``HarnessPacingPolicy`` reproduces the shipped ``PacingPolicy`` schedule arithmetic
exactly so ``turn.runs.export_animation`` accepts it by duck typing.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from taketurn.errors import (
    AnimationInputError,
    AnimationOutputError,
    AnimationSizeBudgetError,
    MediaDependencyMissingError,
)

from harness.errors import CatalogueError
from harness.rawcopy import copy_file, try_read_json, write_json_lf

if TYPE_CHECKING:
    from harness.catalogue import ClipSpec
    from harness.rawcopy import RawSource

# IMPLEMENTATION DECISION: Mirror shipped pacing floors and preset byte budgets as
# Final constants because taketurn.media is excluded from harness/ by the private
# import scan. Alternatives: widen PUBLIC_TAKETURN_MODULES (rejected; out of scope).
PACING_MIN_FRAME_MS: Final[int] = 40
PACING_MIN_START_HOLD_MS: Final[int] = 1500
PACING_MIN_END_HOLD_MS: Final[int] = 3000
PACING_DEFAULT_BASE_MS: Final[int] = 120
PACING_DEFAULT_RAMP_MOVES: Final[int] = 20
PACING_DEFAULT_SLOW_TAIL_MOVES: Final[int] = 10
PACING_REFITS: Final[int] = 1
SOCIAL_MAX_BYTES: Final[int] = 15 * 1024 * 1024
GITHUB_COMPAT_BYTES: Final[int] = 5 * 1024 * 1024
CAPTIONS_SCHEMA: Final[str] = "taketurn-demo/captions/1"
EXPORT_SIDECAR_SCHEMA: Final[str] = "taketurn-demo/animation-export/1"
EXPORT_DIR_TEMPLATE: Final[str] = "exports/phase-7/clip-{clip_id}"
CUT_WEBP_TEMPLATE: Final[str] = "clip-{clip_id}.webp"
CUT_POSTER_TEMPLATE: Final[str] = "clip-{clip_id}.poster.png"
CUT_SIDECAR_TEMPLATE: Final[str] = "clip-{clip_id}.export.json"
CUT_CAPTIONS_TEMPLATE: Final[str] = "clip-{clip_id}.captions.json"


@dataclass(frozen=True, slots=True)
class HarnessPacingPolicy:
    """Harness-owned frozen pacing policy mirroring ``taketurn.media.plan.PacingPolicy``.

    Attributes:
        start_hold_ms: First-frame hold duration in milliseconds (floor 1500).
        base_ms: Slowest move dwell in milliseconds; fitted parameter for >= 3 frames.
        fast_ms: Fastest move dwell in milliseconds (floor 40).
        ramp_moves: Opening acceleration ramp length in move frames.
        end_hold_ms: Final-frame hold duration in milliseconds (floor 3000).
        slow_tail_moves: Closing deceleration tail length in move frames.
    """

    start_hold_ms: int = PACING_MIN_START_HOLD_MS
    base_ms: int = PACING_DEFAULT_BASE_MS
    fast_ms: int = PACING_MIN_FRAME_MS
    ramp_moves: int = PACING_DEFAULT_RAMP_MOVES
    end_hold_ms: int = PACING_MIN_END_HOLD_MS
    slow_tail_moves: int = PACING_DEFAULT_SLOW_TAIL_MOVES

    def durations(self, frame_count: int) -> tuple[int, ...]:
        """Compute the per-frame duration schedule in integer milliseconds.

        Args:
            frame_count: Number of frames in the animation.

        Returns:
            Tuple of ``frame_count`` integer millisecond durations.
        """
        if frame_count <= 0:
            return ()
        if frame_count == 1:
            return (self.start_hold_ms,)
        moves = frame_count - 2
        return (self.start_hold_ms, *self._move_durations(moves), self.end_hold_ms)

    def plan(self, frame_count: int) -> tuple[int, ...]:
        """Return the planned per-frame durations (duck-typed for ``export_animation``).

        Args:
            frame_count: Number of frames in the animation.

        Returns:
            Tuple of ``frame_count`` integer millisecond durations.
        """
        return self.durations(frame_count)

    def _move_durations(self, moves: int) -> tuple[int, ...]:
        """Compute ramp, middle, and tail durations for ``moves`` interior frames."""
        if moves <= 0:
            return ()
        full = self.ramp_moves + self.slow_tail_moves
        if moves >= full:
            ramp_len = self.ramp_moves
            tail_len = self.slow_tail_moves
            mid_len = moves - full
        else:
            scale = moves / full
            ramp_len = max(1, round(self.ramp_moves * scale))
            tail_len = moves - ramp_len
            mid_len = 0

        ramp: list[int] = []
        for index in range(ramp_len):
            if ramp_len == 1:
                value = self.base_ms
            else:
                value = round(self.base_ms + (self.fast_ms - self.base_ms) * index / (ramp_len - 1))
            ramp.append(int(value))

        middle = [self.fast_ms] * mid_len

        tail: list[int] = []
        for index in range(tail_len):
            if tail_len == 1:
                value = self.fast_ms
            else:
                value = round(self.fast_ms + (self.base_ms - self.fast_ms) * index / (tail_len - 1))
            tail.append(int(value))

        return tuple(ramp + middle + tail)


@dataclass(frozen=True, slots=True)
class WebpProbeResult:
    """Measured metadata from decoding an animated WebP file with Pillow."""

    frames: int
    duration_ms: int
    bytes: int
    size: tuple[int, int]


@dataclass(frozen=True, slots=True)
class CutResult:
    """Published cut artifact paths, planned schedule, and authoritative probe metrics."""

    clip_id: str
    run_ids: tuple[str, ...]
    webp_path: Path
    poster_path: Path
    sidecar_path: Path
    captions_path: Path
    preset: str
    planned_ms: int
    planned_durations_ms: tuple[int, ...]
    probe: WebpProbeResult
    github_compatible: bool
    audio: str
    refits: int
    decimation: int
    quality: int


def fit_pacing(
    frame_count: int,
    *,
    min_s: float,
    max_s: float,
    target_s: float | None = None,
) -> HarnessPacingPolicy:
    """Fit a pacing policy whose planned total lands inside ``[min_s, max_s]`` seconds.

    Preserves the shipped readability floors (40 ms frames, 1.5 s start hold,
    3 s end hold). For ``frame_count >= 3``, fits ``base_ms`` via binary search.

    Args:
        frame_count: Positive integer number of frames to pace.
        min_s: Minimum allowed total duration in seconds.
        max_s: Maximum allowed total duration in seconds.
        target_s: Optional target duration in seconds (defaults to window midpoint).

    Returns:
        A :class:`HarnessPacingPolicy` whose ``plan(frame_count)`` sums inside
        ``[min_s, max_s]`` seconds.

    Raises:
        CatalogueError: With ``reason="unfittable_frame_count"`` if ``frame_count``
            is not a positive integer, the window is invalid, or no policy can fit
            within the window while respecting the floors.
    """
    if isinstance(frame_count, bool) or not isinstance(frame_count, int) or frame_count <= 0:
        raise CatalogueError(
            "frame_count must be a positive integer",
            reason="unfittable_frame_count",
        )

    min_ms = round(min_s * 1000)
    max_ms = round(max_s * 1000)
    if min_ms <= 0 or max_ms < min_ms:
        raise CatalogueError("invalid duration window", reason="unfittable_frame_count")

    if target_s is None:
        target_ms = (min_ms + max_ms) // 2
    else:
        target_ms = round(target_s * 1000)
    target_ms = min(max(target_ms, min_ms), max_ms)

    if frame_count == 1:
        lower = max(PACING_MIN_START_HOLD_MS, min_ms)
        if lower > max_ms:
            raise CatalogueError(
                "window cannot hold the 1.5 s start hold",
                reason="unfittable_frame_count",
            )
        start_hold = min(max(target_ms, lower), max_ms)
        return HarnessPacingPolicy(
            start_hold_ms=start_hold,
            base_ms=PACING_DEFAULT_BASE_MS,
            fast_ms=PACING_MIN_FRAME_MS,
            ramp_moves=PACING_DEFAULT_RAMP_MOVES,
            end_hold_ms=PACING_MIN_END_HOLD_MS,
            slow_tail_moves=PACING_DEFAULT_SLOW_TAIL_MOVES,
        )

    if frame_count == 2:
        hold_floor = PACING_MIN_START_HOLD_MS + PACING_MIN_END_HOLD_MS
        if hold_floor > max_ms:
            raise CatalogueError(
                "window cannot hold the 1.5 s + 3 s holds",
                reason="unfittable_frame_count",
            )
        total = min(max(target_ms, hold_floor), max_ms)
        return HarnessPacingPolicy(
            start_hold_ms=PACING_MIN_START_HOLD_MS,
            base_ms=PACING_DEFAULT_BASE_MS,
            fast_ms=PACING_MIN_FRAME_MS,
            ramp_moves=PACING_DEFAULT_RAMP_MOVES,
            end_hold_ms=total - PACING_MIN_START_HOLD_MS,
            slow_tail_moves=PACING_DEFAULT_SLOW_TAIL_MOVES,
        )

    moves = frame_count - 2
    hold_total = PACING_MIN_START_HOLD_MS + PACING_MIN_END_HOLD_MS
    min_total = hold_total + moves * PACING_MIN_FRAME_MS
    if min_total > max_ms:
        raise CatalogueError(
            "frame count cannot fit the window at 40 ms per frame",
            reason="unfittable_frame_count",
        )
    effective_target = max(target_ms, min_total)

    def _total_at(base_ms: int) -> int:
        candidate = HarnessPacingPolicy(
            start_hold_ms=PACING_MIN_START_HOLD_MS,
            base_ms=base_ms,
            fast_ms=PACING_MIN_FRAME_MS,
            ramp_moves=PACING_DEFAULT_RAMP_MOVES,
            end_hold_ms=PACING_MIN_END_HOLD_MS,
            slow_tail_moves=PACING_DEFAULT_SLOW_TAIL_MOVES,
        )
        return sum(candidate.plan(frame_count))

    low = PACING_MIN_FRAME_MS
    high = PACING_MIN_FRAME_MS
    while _total_at(high) <= effective_target and high < 10_000_000:
        high *= 2
    while low + 1 < high:
        middle = (low + high) // 2
        if _total_at(middle) <= effective_target:
            low = middle
        else:
            high = middle
    best = low
    best_total = _total_at(best)

    if best_total < min_ms:
        next_total = _total_at(best + 1)
        if next_total <= max_ms:
            best += 1
            best_total = next_total
        else:
            raise CatalogueError(
                "no integer base_ms lands inside the window",
                reason="unfittable_frame_count",
            )
    if best_total > max_ms:
        raise CatalogueError(
            "fitted total exceeds the window",
            reason="unfittable_frame_count",
        )

    return HarnessPacingPolicy(
        start_hold_ms=PACING_MIN_START_HOLD_MS,
        base_ms=best,
        fast_ms=PACING_MIN_FRAME_MS,
        ramp_moves=PACING_DEFAULT_RAMP_MOVES,
        end_hold_ms=PACING_MIN_END_HOLD_MS,
        slow_tail_moves=PACING_DEFAULT_SLOW_TAIL_MOVES,
    )


def probe_webp(path: Path, image_module: Any | None = None) -> WebpProbeResult:
    """Decode an animated WebP file with Pillow and measure its frames and duration.

    Args:
        path: Filesystem path to the WebP file to probe.
        image_module: Optional ``PIL.Image``-compatible module for dependency injection.

    Returns:
        A :class:`WebpProbeResult` with frame count, total duration in ms, byte size,
        and ``(width, height)`` dimensions.

    Raises:
        CatalogueError: With ``reason="probe_failed"`` if the file cannot be read,
            Pillow is unavailable, or decoding/seeking fails.
    """
    file_path = Path(path)
    try:
        byte_count = file_path.stat().st_size
    except OSError as exc:
        raise CatalogueError(
            f"WebP probe failed: file unreadable: {file_path.name}: {exc}",
            reason="probe_failed",
        ) from exc

    if image_module is None:
        try:
            from PIL import Image as pil_image
        except ImportError as exc:
            raise CatalogueError(
                "WebP probe failed: Pillow is not installed",
                reason="probe_failed",
            ) from exc
        image_module = pil_image

    try:
        with image_module.open(file_path) as image:
            frame_count = int(getattr(image, "n_frames", 1) or 1)
            width, height = image.size
            total_ms = 0
            for index in range(frame_count):
                image.seek(index)
                load = getattr(image, "load", None)
                if callable(load):
                    load()
                info = getattr(image, "info", None) or {}
                duration = info.get("duration", 0)
                total_ms += int(duration or 0)
    except CatalogueError:
        raise
    except Exception as exc:
        raise CatalogueError(
            f"WebP probe failed for {file_path.name}: {exc}",
            reason="probe_failed",
        ) from exc

    return WebpProbeResult(
        frames=frame_count,
        duration_ms=total_ms,
        bytes=byte_count,
        size=(int(width), int(height)),
    )


def _budget_for_preset(preset: str, clip_id: str) -> int:
    """Return the byte budget for a known export preset."""
    if preset == "social":
        return SOCIAL_MAX_BYTES
    if preset == "github":
        return GITHUB_COMPAT_BYTES
    raise CatalogueError(
        f"unknown preset {preset!r} for clip {clip_id}",
        reason="export_input",
        clip_id=clip_id,
        tt_code="TT-162",
    )


def _wrap_export_call(
    turn: Any,
    raw: RawSource,
    spec: ClipSpec,
    pacing: HarnessPacingPolicy,
    captions: Mapping[str, str],
    stop_reason: str,
    export_rel_dir: str,
    clip_id: str,
) -> Any:
    """Invoke ``turn.runs.export_animation`` and map TT-161..164 to ``CatalogueError``."""
    first_run_id = raw.run_ids[0] if raw.run_ids else None
    try:
        return turn.runs.export_animation(
            raw.run_ids,
            preset=spec.preset,
            pacing=pacing,
            captions=captions,
            stop_reason=stop_reason,
            output_dir=export_rel_dir,
        )
    except MediaDependencyMissingError as exc:
        raise CatalogueError(
            f"clip {clip_id}: Pillow missing (TT-161): {exc}",
            reason="media_dependency_missing",
            clip_id=clip_id,
            run_id=first_run_id,
            tt_code="TT-161",
        ) from exc
    except AnimationInputError as exc:
        raise CatalogueError(
            f"clip {clip_id}: export input rejected (TT-162 {exc.reason}): {exc}",
            reason="export_input",
            clip_id=clip_id,
            run_id=first_run_id,
            tt_code="TT-162",
        ) from exc
    except AnimationSizeBudgetError as exc:
        raise CatalogueError(
            f"clip {clip_id}: size budget exceeded (TT-163): {exc}",
            reason="size_budget",
            clip_id=clip_id,
            run_id=first_run_id,
            tt_code="TT-163",
        ) from exc
    except AnimationOutputError as exc:
        raise CatalogueError(
            f"clip {clip_id}: export output failed (TT-164): {exc}",
            reason="export_output",
            clip_id=clip_id,
            run_id=first_run_id,
            tt_code="TT-164",
        ) from exc


def _verify_caption_keys(
    sidecar_path: Path,
    captions: Mapping[str, str],
    clip_id: str,
) -> None:
    """Enforce the A-7 contract that caption keys cover every kept export frame label."""
    payload = try_read_json(sidecar_path)
    if not isinstance(payload, Mapping) or payload.get("schema") != EXPORT_SIDECAR_SCHEMA:
        raise CatalogueError(
            f"clip {clip_id}: export sidecar unreadable",
            reason="export_output",
            clip_id=clip_id,
            tt_code="TT-164",
        )
    labels = payload.get("labels")
    if not isinstance(labels, list) or any(not isinstance(item, str) for item in labels):
        raise CatalogueError(
            f"clip {clip_id}: export sidecar has no labels list",
            reason="export_output",
            clip_id=clip_id,
            tt_code="TT-164",
        )
    kept = set(labels)
    provided = set(captions.keys())
    missing = sorted(kept - provided)
    if missing:
        raise CatalogueError(
            f"clip {clip_id}: caption keys miss export frame labels: {missing}",
            reason="export_input",
            clip_id=clip_id,
            tt_code="TT-162",
        )
    decimation = payload.get("decimation", 1)
    if decimation == 1 and kept != provided:
        extra = sorted(provided - kept)
        raise CatalogueError(
            f"clip {clip_id}: caption keys do not equal export frame labels; extra: {extra}",
            reason="export_input",
            clip_id=clip_id,
            tt_code="TT-162",
        )


def _stage_and_publish(
    cuts_dir: Path,
    clip_id: str,
    export_result: Any,
    captions_payload: Mapping[str, object],
) -> tuple[Path, Path, Path, Path]:
    """Stage the four cut artifacts in a hidden temp dir and publish atomically."""
    cuts_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".clip-{clip_id}.staging-", dir=cuts_dir))
    published: list[Path] = []
    try:
        stage_webp = stage / CUT_WEBP_TEMPLATE.format(clip_id=clip_id)
        copy_file(export_result.webp_path, stage_webp)
        stage_poster = stage / CUT_POSTER_TEMPLATE.format(clip_id=clip_id)
        copy_file(export_result.poster_path, stage_poster)
        stage_sidecar = stage / CUT_SIDECAR_TEMPLATE.format(clip_id=clip_id)
        copy_file(export_result.sidecar_path, stage_sidecar)
        stage_captions = stage / CUT_CAPTIONS_TEMPLATE.format(clip_id=clip_id)
        write_json_lf(stage_captions, captions_payload)

        final_webp = cuts_dir / stage_webp.name
        final_poster = cuts_dir / stage_poster.name
        final_sidecar = cuts_dir / stage_sidecar.name
        final_captions = cuts_dir / stage_captions.name
        for stage_file, final_path in (
            (stage_webp, final_webp),
            (stage_poster, final_poster),
            (stage_sidecar, final_sidecar),
            (stage_captions, final_captions),
        ):
            os.replace(stage_file, final_path)
            published.append(final_path)
    except Exception:
        for target in published:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        shutil.rmtree(stage, ignore_errors=True)
        raise
    shutil.rmtree(stage, ignore_errors=True)
    return (final_webp, final_poster, final_sidecar, final_captions)


def build_cut(
    turn: Any,
    spec: ClipSpec,
    raw: RawSource,
    captions: Mapping[str, str],
    stop_reason: str,
    *,
    dest_root: Path,
    image_module: Any | None = None,
) -> CutResult:
    """Export, probe, optionally refit once, verify, and publish a catalogue cut.

    Exports into storage-relative ``exports/phase-7/clip-{clip_id}``, probes the
    resulting WebP before copying anything, applies at most one deterministic refit
    scaled by ``planned_ms / probe.duration_ms``, verifies size budget and A-7
    caption keys, and atomically publishes the four cut files under ``dest_root``.

    Args:
        turn: Public ``TakeTurn`` facade (or compatible test double exposing ``.runs``).
        spec: Catalogue :class:`ClipSpec` for this clip.
        raw: :class:`RawSource` produced by ``export_raw``.
        captions: Mapping from export frame label to caption text.
        stop_reason: Run stop-reason label recorded in the captions sidecar.
        dest_root: Target ``clips/cuts`` directory for published cut files.
        image_module: Optional ``PIL.Image``-compatible module for probing.

    Returns:
        A :class:`CutResult` describing the published cut artifacts and probe metrics.

    Raises:
        CatalogueError: On unfittable frame count, TT-161..164 export errors,
            probe failure, out-of-window duration after refit, size budget exceeded,
            or caption-key mismatch. Leaves ``dest_root`` unchanged on any failure.
    """
    clip_id = spec.clip_id
    cuts_dir = Path(dest_root)
    frame_count = int(raw.frame_count)
    min_ms = spec.min_seconds * 1000
    max_ms = spec.max_seconds * 1000
    budget = _budget_for_preset(spec.preset, clip_id)
    export_rel_dir = EXPORT_DIR_TEMPLATE.format(clip_id=clip_id)

    pacing = fit_pacing(frame_count, min_s=spec.min_seconds, max_s=spec.max_seconds)
    export_result = _wrap_export_call(
        turn,
        raw,
        spec,
        pacing,
        captions,
        stop_reason,
        export_rel_dir,
        clip_id,
    )
    planned_ms = sum(pacing.plan(frame_count))
    probe = probe_webp(export_result.webp_path, image_module=image_module)

    refits = 0
    while (probe.duration_ms < min_ms or probe.duration_ms > max_ms) and refits < PACING_REFITS:
        if probe.duration_ms <= 0:
            raise CatalogueError(
                f"clip {clip_id}: probed duration is zero; cannot refit",
                reason="duration_out_of_window",
                clip_id=clip_id,
            )
        scale = planned_ms / probe.duration_ms
        refit_target_ms = round(planned_ms * scale)
        refit_target_ms = min(max(refit_target_ms, min_ms), max_ms)
        pacing = fit_pacing(
            frame_count,
            min_s=spec.min_seconds,
            max_s=spec.max_seconds,
            target_s=refit_target_ms / 1000,
        )
        export_result = _wrap_export_call(
            turn,
            raw,
            spec,
            pacing,
            captions,
            stop_reason,
            export_rel_dir,
            clip_id,
        )
        planned_ms = sum(pacing.plan(frame_count))
        probe = probe_webp(export_result.webp_path, image_module=image_module)
        refits += 1

    if probe.duration_ms < min_ms or probe.duration_ms > max_ms:
        raise CatalogueError(
            (
                f"clip {clip_id}: probed duration {probe.duration_ms} ms "
                f"outside [{min_ms}, {max_ms}] after {refits} refit(s)"
            ),
            reason="duration_out_of_window",
            clip_id=clip_id,
        )

    if probe.bytes > budget:
        raise CatalogueError(
            f"clip {clip_id}: probed size {probe.bytes} exceeds budget {budget}",
            reason="size_budget",
            clip_id=clip_id,
            tt_code="TT-163",
        )

    _verify_caption_keys(export_result.sidecar_path, captions, clip_id)

    captions_payload: dict[str, object] = {
        "schema": CAPTIONS_SCHEMA,
        "clip_id": clip_id,
        "run_ids": list(raw.run_ids),
        "captions": dict(captions),
        "stop_reason": stop_reason,
    }
    final_webp, final_poster, final_sidecar, final_captions = _stage_and_publish(
        cuts_dir,
        clip_id,
        export_result,
        captions_payload,
    )

    sidecar_payload = try_read_json(export_result.sidecar_path)
    if not isinstance(sidecar_payload, Mapping):
        sidecar_payload = {}
    decimation = int(sidecar_payload.get("decimation", 1) or 1)
    quality = int(sidecar_payload.get("quality", 0) or 0)

    return CutResult(
        clip_id=clip_id,
        run_ids=tuple(raw.run_ids),
        webp_path=final_webp,
        poster_path=final_poster,
        sidecar_path=final_sidecar,
        captions_path=final_captions,
        preset=spec.preset,
        planned_ms=planned_ms,
        planned_durations_ms=pacing.plan(frame_count),
        probe=probe,
        github_compatible=probe.bytes <= GITHUB_COMPAT_BYTES,
        audio="none",
        refits=refits,
        decimation=decimation,
        quality=quality,
    )
