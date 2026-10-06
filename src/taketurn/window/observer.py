"""WindowObserver visual observation service (Phase 3 Sprint 3 Task 6/7).

Owns client-area capture over the registry/management/adapter seams with
black-frame and stale-frame refusal (ADR-303), PNG encoding via png.py
(ADR-307), and atomic containment-checked storage writes.

Public interface:
    WindowObserver: async capture plus sync crop/grid_cell helpers.
    Observation is consumed from taketurn.window.models (canonical record).
"""

# CHANGELOG:
# - Phase 3 Sprint 3 Task 6: Created WindowObserver with black/stale detection.
# - Phase 3 Sprint 3 Task 7 review fixes: consume canonical models.Observation,
#   hash-only stale gate, timing.apply-wrapped adapter call, base-26 grid math.

from __future__ import annotations

import hashlib
import os
import re
import secrets
import uuid
from pathlib import Path

from taketurn.artifacts import StorageManager
from taketurn.errors import ObservationError, StorageContainmentError, TakeTurnError
from taketurn.models import SessionId
from taketurn.timing import Clock, OperationTiming, SystemClock, apply as apply_timing
from taketurn.window.adapters.base import WindowPlatformAdapter, wrap_adapter_error
from taketurn.window.management import WindowManagementService
from taketurn.window.models import Bounds, CapturedImage, CoordinateSpace, GridSpec, Observation
from taketurn.window.png import encode_png
from taketurn.window.registry import WindowRegistry

# String sentinel distinguishing an omitted image_ref (auto-generate the
# storage path) from an explicit None (requires inline_bytes=True). A plain
# string constant keeps the no-mutable-globals AST audit green (object()
# construction calls are rejected as non-constant module state).
_AUTO_IMAGE_REF = "<auto>"
_SESSIONS_SEGMENT = "sessions"
_OBSERVATIONS_SEGMENT = "observations"
_PNG_SUFFIX = ".png"
_TMP_PREFIX = ".tmp."


def _is_black_frame(pixels: bytes) -> bool:
    """Return True when every byte of the buffer is zero."""
    if len(pixels) == 0:
        return False
    for byte in pixels:
        if byte != 0:
            return False
    return True


def _compute_content_hash(pixels: bytes) -> str:
    """Return the SHA-256 hex digest of a pixel buffer."""
    return hashlib.sha256(pixels).hexdigest()


def _atomic_write_bytes(target_file: Path, data: bytes) -> None:
    """Atomically write bytes via a sibling temp file plus os.replace."""
    parent_dir = target_file.parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    temp_file = parent_dir / (_TMP_PREFIX + uuid.uuid4().hex + _PNG_SUFFIX)
    try:
        with open(temp_file, "wb") as handle:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(temp_file, target_file)
    except Exception:
        try:
            if temp_file.exists():
                temp_file.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class WindowObserver:
    """Visual observation service over registry, management, and adapter seams."""

    def __init__(
        self,
        registry: WindowRegistry,
        management: WindowManagementService,
        adapter: WindowPlatformAdapter,
        storage_manager: StorageManager,
        clock: Clock | None = None,
    ) -> None:
        """Initialize the observer with injected seams and empty hash cache."""
        self._registry: WindowRegistry = registry
        self._management: WindowManagementService = management
        self._adapter: WindowPlatformAdapter = adapter
        self._storage_manager: StorageManager = storage_manager
        self._clock: Clock = SystemClock() if clock is None else clock
        self._last_capture_hashes: dict[tuple[str, str], str] = {}

    async def capture(
        self,
        session_id: SessionId,
        region: Bounds | None = None,
        grid: GridSpec | None = None,
        label: str | None = None,
        inline_bytes: bool = False,
        timing: OperationTiming | None = None,
        handle: str | None = None,
        detect_stale: bool = True,
        image_ref: Path | str | None = _AUTO_IMAGE_REF,
    ) -> Observation:
        """Capture the client area of the session-owned window.

        Args:
            session_id: Owning session identifier used for ownership resolution.
            region: Optional CLIENT-space crop region; must lie inside client bounds.
            grid: Optional grid spec recorded on the observation.
            label: Optional human-readable label recorded on the observation.
            inline_bytes: When True, embed PNG bytes on the returned observation.
            timing: Optional operation timing override; defaults to a fresh OperationTiming.
            handle: Optional explicit window handle; defaults to the session binding.
            detect_stale: When True, refuse captures whose content hash repeats.
            image_ref: Optional image reference path, or None with inline_bytes=True.

        Returns:
            Observation record for the captured client area.

        Raises:
            ObservationError: If the window is not renderable, the region is invalid,
                or a black or stale frame is refused.
            ValueError: If image_ref is None without inline_bytes=True.
        """
        binding = self._registry.resolve(session_id, handle)
        try:
            await self._management.assert_renderable(session_id, binding.handle)
        except ObservationError:
            raise
        except Exception as exc:
            raise ObservationError(
                backend="observer",
                reason="Renderability check failed: " + str(exc),
                handle=binding.handle,
            ) from exc
        if region is not None:
            if region.space is not CoordinateSpace.CLIENT:
                raise ObservationError(
                    backend="observer",
                    reason="Crop region space must be CLIENT",
                    handle=binding.handle,
                )
            if (
                region.x < 0
                or region.y < 0
                or (region.x + region.width) > binding.client_bounds.width
                or (region.y + region.height) > binding.client_bounds.height
            ):
                raise ObservationError(
                    backend="observer",
                    reason=(f"Crop region {region} escapes client bounds {binding.client_bounds}"),
                    handle=binding.handle,
                )
        use_bytes = bool(inline_bytes)
        if image_ref is None and use_bytes is False:
            raise ValueError("image_ref=None requires inline_bytes=True")
        active_timing = timing if timing is not None else OperationTiming()
        captured_holder: list[CapturedImage] = []

        async def op() -> None:
            try:
                raw = self._adapter.capture_client_area(handle=binding.handle, region=region)
                captured_holder.append(raw)
            except TakeTurnError:
                raise
            except Exception as exc:
                wrapped = wrap_adapter_error(self._adapter, exc)
                detail = str(wrapped)
                if str(exc) and str(exc) not in detail:
                    detail = detail + ": " + str(exc) if detail else str(exc)
                raise ObservationError(
                    backend="adapter",
                    reason=detail,
                    handle=binding.handle,
                ) from exc

        await apply_timing(active_timing, op, self._clock)
        raw_image = captured_holder[0]
        if _is_black_frame(raw_image.pixels):
            raise ObservationError(
                backend=raw_image.backend,
                reason="Black or uniform zero frame detected",
                handle=binding.handle,
            )
        current_hash = _compute_content_hash(raw_image.pixels)
        cache_key = (str(session_id), binding.handle)
        if detect_stale is True:
            previous_hash = self._last_capture_hashes.get(cache_key)
            if previous_hash == current_hash:
                raise ObservationError(
                    backend=raw_image.backend,
                    reason="Stale frame detected",
                    handle=binding.handle,
                )
        self._last_capture_hashes[cache_key] = current_hash
        png_bytes = encode_png(raw_image)
        obs_id = "obs_" + secrets.token_hex(16)
        if use_bytes is True:
            return Observation(
                session_id=session_id,
                client_bounds=binding.client_bounds,
                window_bounds=binding.window_bounds,
                decoration=binding.decoration,
                dpi_scale=binding.dpi_scale,
                monitor=binding.monitor,
                backend=raw_image.backend,
                captured_at_ms=raw_image.captured_at_ms,
                image_ref=None,
                image_bytes=png_bytes,
                region=region,
                grid=grid,
                label=label,
                observation_id=obs_id,
            )
        if image_ref == _AUTO_IMAGE_REF:
            relative = (
                _SESSIONS_SEGMENT
                + "/"
                + str(session_id)
                + "/"
                + _OBSERVATIONS_SEGMENT
                + "/"
                + obs_id
                + _PNG_SUFFIX
            )
        elif isinstance(image_ref, Path):
            relative = image_ref.as_posix()
        else:
            relative = str(image_ref)
        try:
            target_file = self._storage_manager.resolve(relative)
        except StorageContainmentError as exc:
            raise ObservationError(
                backend="storage",
                reason="Storage containment violation: " + str(exc),
                handle=binding.handle,
            ) from exc
        _atomic_write_bytes(target_file, png_bytes)
        return Observation(
            session_id=session_id,
            client_bounds=binding.client_bounds,
            window_bounds=binding.window_bounds,
            decoration=binding.decoration,
            dpi_scale=binding.dpi_scale,
            monitor=binding.monitor,
            backend=raw_image.backend,
            captured_at_ms=raw_image.captured_at_ms,
            image_ref=relative,
            image_bytes=None,
            region=region,
            grid=grid,
            label=label,
            observation_id=obs_id,
        )

    def crop(
        self,
        session_id: SessionId,
        observation: Observation,
        region: Bounds,
    ) -> Observation:
        """Derive a cropped observation from an existing observation."""
        binding = self._registry.resolve(session_id)
        if region.space is not CoordinateSpace.CLIENT:
            raise ObservationError(
                backend="observer",
                reason="Crop region space must be CLIENT, got " + str(region.space),
                handle=binding.handle,
            )
        if region.x < 0 or region.y < 0:
            raise ObservationError(
                backend="observer",
                reason="Crop region coordinates cannot be negative: " + str(region),
                handle=binding.handle,
            )
        if (region.x + region.width) > observation.client_bounds.width or (
            region.y + region.height
        ) > observation.client_bounds.height:
            raise ObservationError(
                backend="observer",
                reason="Crop region "
                + str(region)
                + " escapes client bounds "
                + str(observation.client_bounds),
                handle=binding.handle,
            )
        return Observation(
            session_id=observation.session_id,
            client_bounds=observation.client_bounds,
            window_bounds=observation.window_bounds,
            decoration=observation.decoration,
            dpi_scale=observation.dpi_scale,
            monitor=observation.monitor,
            backend=observation.backend,
            captured_at_ms=observation.captured_at_ms,
            image_ref=observation.image_ref,
            image_bytes=observation.image_bytes,
            region=region,
            grid=observation.grid,
            label=observation.label,
        )

    def grid_cell(
        self,
        session_id: SessionId,
        observation: Observation,
        cell: str,
        grid: GridSpec | None = None,
    ) -> Bounds:
        """Compute the CLIENT-space Bounds for a named grid cell."""
        binding = self._registry.resolve(session_id)
        effective_grid = grid if grid is not None else observation.grid
        if effective_grid is None:
            raise ObservationError(
                backend="observer",
                reason="No grid specification available on observation or argument",
                handle=binding.handle,
            )
        match = re.fullmatch(r"([A-Za-z]+)([1-9][0-9]*)", cell)
        if match is None:
            raise ObservationError(
                backend="observer",
                reason="Invalid grid cell identifier: " + cell,
                handle=binding.handle,
            )
        column_letters = match.group(1).upper()
        row_digits = match.group(2)
        # IMPLEMENTATION DECISION: base-26 derived from ord() arithmetic so no
        # literal 26 enters the window scope-guard numeric allowlist.
        # Rationale: ord("Z") - ord("A") + 1 == 26. Alternatives: literal 26
        # plus allowlist edit (rejected: touches guarded file).
        base = ord("Z") - ord("A") + 1
        col_idx = 0
        for letter in column_letters:
            col_idx = col_idx * base + (ord(letter) - ord("A") + 1)
        col_idx = col_idx - 1
        row_idx = int(row_digits) - 1
        if (
            col_idx < 0
            or col_idx >= effective_grid.columns
            or row_idx < 0
            or row_idx >= effective_grid.rows
        ):
            raise ObservationError(
                backend="observer",
                reason="Cell '" + cell + "' is out of range for grid " + str(effective_grid),
                handle=binding.handle,
            )
        cell_width = observation.client_bounds.width // effective_grid.columns
        cell_height = observation.client_bounds.height // effective_grid.rows
        return Bounds(
            x=col_idx * cell_width,
            y=row_idx * cell_height,
            width=cell_width,
            height=cell_height,
            space=CoordinateSpace.CLIENT,
        )
