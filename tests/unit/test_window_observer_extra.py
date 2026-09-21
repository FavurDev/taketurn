"""Supplementary headless coverage for WindowObserver paths beyond UT-3.9..UT-3.16.

Covers crop/grid_cell helpers, explicit image_ref, adapter error wrapping,
and record-validation branches so observer.py line coverage reaches >= 85%.
FakeWindowAdapter only: no GUI, no sleeps, no wall-clock assertions.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import ObservationError, TakeTurnError, WindowNotFoundError
from taketurn.models import SessionId
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.management import WindowManagementService
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    DecorationDelta,
    GridSpec,
    MonitorInfo,
    Observation,
    Size,
    WindowInfo,
    WindowSelector,
)
from taketurn.window.observer import (
    WindowObserver,
    _compute_content_hash,
    _is_black_frame,
)
from taketurn.window.registry import WindowRegistry
from tests.fixtures.manual_clock import ManualClock

_HANDLE = "w-123"
_SESSION = SessionId("ses_" + "ab" * 16)


def _info() -> WindowInfo:
    # Arrange helper: visible, non-minimized window record.
    return WindowInfo(
        handle=_HANDLE,
        process_id=4242,
        process_name="app.exe",
        title="Demo",
        client_size=Size(width=784, height=562),
        is_visible=True,
        is_minimized=False,
    )


def _bounds_pair() -> BoundsPair:
    # Arrange helper: 784x562 client area inside an 800x600 window.
    return BoundsPair(
        client=Bounds(x=8, y=30, width=784, height=562, space=CoordinateSpace.CLIENT),
        window=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _monitor() -> MonitorInfo:
    # Arrange helper: primary 1080p monitor.
    return MonitorInfo(
        monitor_id="mon-0",
        bounds=Bounds(x=0, y=0, width=1920, height=1080, space=CoordinateSpace.SCREEN),
        dpi_scale=1.0,
        is_primary=True,
    )


def _decoration() -> DecorationDelta:
    # Arrange helper: canonical decoration record for Observation construction.
    return DecorationDelta(dx=16, dy=38, border_x=8, titlebar_y=30, derived_at_ms=1)


def _make_bound_observer(tmp_path):
    # Arrange helper: real adapter + registry + management + storage over tmp_path.
    adapter = FakeWindowAdapter()
    adapter.add_window(_info(), _bounds_pair(), 1.0, _monitor())
    registry = WindowRegistry(adapter)
    registry.bind(_SESSION, WindowSelector(handle=_HANDLE))
    management = WindowManagementService(registry=registry, adapter=adapter, clock=ManualClock())
    storage = StorageManager(tmp_path)
    observer = WindowObserver(
        registry=registry, management=management, adapter=adapter, storage_manager=storage
    )
    return adapter, observer, storage


def _vary_pixels(adapter: FakeWindowAdapter) -> None:
    # Arrange helper: mutate scripted client dims so the fake synthesizes a
    # fresh (non-stale) pixel buffer on the next capture.
    current = adapter.get_bounds(_HANDLE)
    delta = 1 if current.client.width % 2 == 0 else -1
    adapter.mutate_bounds(
        _HANDLE,
        BoundsPair(
            client=Bounds(
                x=current.client.x,
                y=current.client.y,
                width=current.client.width + delta,
                height=current.client.height,
                space=CoordinateSpace.CLIENT,
            ),
            window=current.window,
        ),
    )


def test_black_frame_helpers_edge_cases():
    # Arrange
    empty = b""
    zeroes = bytes(4)
    mixed = bytes([0, 0, 1, 0])
    # Act
    empty_result = _is_black_frame(empty)
    zero_result = _is_black_frame(zeroes)
    mixed_result = _is_black_frame(mixed)
    first_hash = _compute_content_hash(mixed)
    second_hash = _compute_content_hash(mixed)
    # Assert
    assert empty_result is False
    assert zero_result is True
    assert mixed_result is False
    assert first_hash == second_hash


def test_observation_record_validation():
    # Arrange
    bounds = _bounds_pair().client
    window = _bounds_pair().window
    # Act / Assert: neither image carrier present.
    with pytest.raises(ValueError):
        Observation(
            session_id=_SESSION,
            client_bounds=bounds,
            window_bounds=window,
            decoration=_decoration(),
            dpi_scale=1.0,
            monitor=_monitor(),
            backend="fake",
            captured_at_ms=1,
        )
    # Act / Assert: malformed observation id.
    with pytest.raises(ValueError):
        Observation(
            session_id=_SESSION,
            client_bounds=bounds,
            window_bounds=window,
            decoration=_decoration(),
            dpi_scale=1.0,
            monitor=_monitor(),
            backend="fake",
            captured_at_ms=1,
            image_bytes=b"png",
            observation_id="bad-id",
        )


def test_observer_requires_storage(tmp_path):
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter)
    management = WindowManagementService(registry=registry, adapter=adapter, clock=ManualClock())
    # Act / Assert
    with pytest.raises(TypeError):
        WindowObserver(registry=registry, management=management, adapter=adapter)  # type: ignore[call-arg]


@pytest.mark.asyncio
async def test_capture_region_wrong_space_refused_before_adapter(tmp_path):
    # Arrange
    adapter, observer, _ = _make_bound_observer(tmp_path)
    adapter.clear_dispatch_log()
    region = Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.SCREEN)
    # Act
    with pytest.raises(ObservationError):
        await observer.capture(_SESSION, region=region)
    # Assert: refused before the adapter capture call (renderability
    # probes may have dispatched, but no capture must have).
    assert all(r.operation != "capture_client_area" for r in adapter.dispatch_log())


@pytest.mark.asyncio
async def test_capture_adapter_runtime_error_wrapped(tmp_path, monkeypatch):
    # Arrange
    adapter, observer, _ = _make_bound_observer(tmp_path)

    def _boom(handle, region=None):
        raise RuntimeError("synthetic capture failure")

    monkeypatch.setattr(adapter, "capture_client_area", _boom)
    # Act
    with pytest.raises(ObservationError) as exc_info:
        await observer.capture(_SESSION)
    # Assert
    assert "synthetic capture failure" in exc_info.value.reason


@pytest.mark.asyncio
async def test_capture_adapter_typed_error_passes_through(tmp_path, monkeypatch):
    # Arrange
    adapter, observer, _ = _make_bound_observer(tmp_path)

    def _missing(handle, region=None):
        raise WindowNotFoundError(handle=handle)

    monkeypatch.setattr(adapter, "capture_client_area", _missing)
    # Act
    with pytest.raises(TakeTurnError):
        await observer.capture(_SESSION)


@pytest.mark.asyncio
async def test_capture_explicit_path_image_ref(tmp_path):
    # Arrange
    _, observer, storage = _make_bound_observer(tmp_path)
    custom = Path("custom") / "obs.png"
    # Act
    obs = await observer.capture(_SESSION, image_ref=custom)
    # Assert
    assert obs.image_ref == custom.as_posix()
    assert obs.image_bytes is None
    assert (storage.storage_root / custom).is_file()


@pytest.mark.asyncio
async def test_capture_timing_seam_applies_delays(tmp_path):
    # Arrange
    from taketurn.timing import OperationTiming

    adapter, observer, _ = _make_bound_observer(tmp_path)
    clock = ManualClock()
    observer._clock = clock
    # Act
    await observer.capture(
        _SESSION, inline_bytes=True, timing=OperationTiming(before_ms=5, after_ms=7)
    )
    # Assert: wait-execute-wait sleeps recorded on the injected clock.
    assert clock.sleeps == [5, 7]


@pytest.mark.asyncio
async def test_crop_success_and_refusals(tmp_path):
    # Arrange
    _, observer, _ = _make_bound_observer(tmp_path)
    obs = await observer.capture(_SESSION, inline_bytes=True)
    inside = Bounds(x=0, y=0, width=100, height=120, space=CoordinateSpace.CLIENT)
    # Act
    cropped = observer.crop(_SESSION, obs, inside)
    # Assert
    assert cropped.region == inside
    assert cropped.session_id == obs.session_id
    # Act / Assert: wrong space refused.
    with pytest.raises(ObservationError):
        observer.crop(
            _SESSION, obs, Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.SCREEN)
        )
    # Act / Assert: negative origin refused.
    with pytest.raises(ObservationError):
        observer.crop(
            _SESSION, obs, Bounds(x=-1, y=0, width=10, height=10, space=CoordinateSpace.CLIENT)
        )
    # Act / Assert: escaping bounds refused.
    with pytest.raises(ObservationError):
        observer.crop(
            _SESSION,
            obs,
            Bounds(x=700, y=500, width=100, height=100, space=CoordinateSpace.CLIENT),
        )


@pytest.mark.asyncio
async def test_grid_cell_success_and_refusals(tmp_path):
    # Arrange
    adapter, observer, _ = _make_bound_observer(tmp_path)
    grid = GridSpec(columns=2, rows=2)
    obs = await observer.capture(_SESSION, inline_bytes=True, grid=grid)
    # Act
    cell = observer.grid_cell(_SESSION, obs, "A1")
    # Assert
    assert cell.space is CoordinateSpace.CLIENT
    assert (cell.width, cell.height) == (392, 281)
    assert (cell.x, cell.y) == (0, 0)
    # Act / Assert: malformed identifier refused.
    with pytest.raises(ObservationError):
        observer.grid_cell(_SESSION, obs, "nope")
    # Act / Assert: out-of-range cell refused.
    with pytest.raises(ObservationError):
        observer.grid_cell(_SESSION, obs, "C1")
    # Act: observation without any grid available.
    _vary_pixels(adapter)
    plain = await observer.capture(_SESSION, inline_bytes=True)
    # Assert: missing grid refused.
    with pytest.raises(ObservationError):
        observer.grid_cell(_SESSION, plain, "A1")


@pytest.mark.asyncio
async def test_capture_string_image_ref_uses_verbatim_relative_path(tmp_path):
    # Arrange
    _, observer, storage = _make_bound_observer(tmp_path)
    # Act: inline_bytes=False so the string image_ref path is exercised.
    obs = await observer.capture(_SESSION, image_ref="custom/shot.png")
    # Assert
    assert obs.image_ref == "custom/shot.png"
    assert obs.image_bytes is None
    assert (storage.storage_root / "custom" / "shot.png").exists()


@pytest.mark.asyncio
async def test_crop_negative_y_refused(tmp_path):
    # Arrange
    _, observer, _ = _make_bound_observer(tmp_path)
    obs = await observer.capture(_SESSION, inline_bytes=True)
    bad = Bounds(x=0, y=-1, width=10, height=10, space=CoordinateSpace.CLIENT)
    # Act / Assert
    with pytest.raises(ObservationError):
        observer.crop(_SESSION, obs, bad)


@pytest.mark.asyncio
async def test_grid_cell_row_out_of_range_refused(tmp_path):
    # Arrange
    _, observer, _ = _make_bound_observer(tmp_path)
    grid = GridSpec(columns=2, rows=2)
    obs = await observer.capture(_SESSION, inline_bytes=True, grid=grid)
    # Act / Assert: A3 addresses row index 2 on a 2-row grid.
    with pytest.raises(ObservationError):
        observer.grid_cell(_SESSION, obs, "A3")
