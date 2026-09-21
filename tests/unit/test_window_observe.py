"""Red-phase unit tests for WindowObserver (Phase 3 Sprint 3 Task 6/7).

Expected to FAIL (red) until src/taketurn/window/observer.py exists.
Headless: FakeWindowAdapter only, no GUI, no sleeps, no wall-clock assertions.
Covers UT-3.9..UT-3.16.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import ObservationError, StorageContainmentError
from taketurn.models import SessionId
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.management import WindowManagementService
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)
from taketurn.window.observer import WindowObserver
from taketurn.window.registry import WindowRegistry
from tests.fixtures.manual_clock import ManualClock

_HANDLE = "w-123"
_SESSION = SessionId("ses_" + "ab" * 16)


def _info(*, minimized: bool = False) -> WindowInfo:
    return WindowInfo(
        handle=_HANDLE,
        process_id=4242,
        process_name="app.exe",
        title="Demo",
        client_size=Size(width=784, height=562),
        is_visible=True,
        is_minimized=minimized,
    )


def _bounds_pair() -> BoundsPair:
    return BoundsPair(
        client=Bounds(x=8, y=30, width=784, height=562, space=CoordinateSpace.CLIENT),
        window=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _monitor() -> MonitorInfo:
    return MonitorInfo(
        monitor_id="mon-0",
        bounds=Bounds(x=0, y=0, width=1920, height=1080, space=CoordinateSpace.SCREEN),
        dpi_scale=1.0,
        is_primary=True,
    )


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


def _stored_files(storage: StorageManager):
    # Ignore StorageManager's own layout.json bookkeeping file; only
    # observation artifacts count here.
    return [p for p in storage.storage_root.rglob("*") if p.is_file() and p.name != "layout.json"]


@pytest.mark.asyncio
async def test_capture_record_completeness_and_obs_id_ut_3_9(tmp_path):
    # Arrange
    _, observer, _ = _make_bound_observer(tmp_path)
    # Act
    obs = await observer.capture(_SESSION)
    # Assert
    assert re.fullmatch(r"obs_[0-9a-f]{32}", obs.observation_id)
    assert obs.backend == "fake"
    assert obs.image_ref is not None or obs.image_bytes is not None


@pytest.mark.asyncio
async def test_capture_identifiers_differ_and_relative_image_ref_ut_3_10(tmp_path):
    # Arrange
    adapter, observer, storage = _make_bound_observer(tmp_path)
    # Act
    first = await observer.capture(_SESSION)
    _vary_pixels(adapter)
    second = await observer.capture(_SESSION)
    # Assert
    assert first.observation_id != second.observation_id
    assert first.image_ref is not None and second.image_ref is not None
    assert first.image_ref != second.image_ref
    assert not Path(first.image_ref).is_absolute()


@pytest.mark.asyncio
async def test_capture_path_vs_bytes_modes_ut_3_11(tmp_path):
    # Arrange
    adapter, observer, _ = _make_bound_observer(tmp_path)
    # Act
    via_path = await observer.capture(_SESSION, inline_bytes=False)
    _vary_pixels(adapter)
    via_bytes = await observer.capture(_SESSION, inline_bytes=True)
    # Assert
    assert via_path.image_ref is not None and via_path.image_bytes is None
    assert via_bytes.image_bytes is not None and via_bytes.image_ref is None
    with pytest.raises(ValueError):
        await observer.capture(_SESSION, inline_bytes=False, image_ref=None)


@pytest.mark.asyncio
async def test_capture_black_frame_refusal_leaves_no_file_ut_3_12(tmp_path):
    # Arrange
    adapter, observer, storage = _make_bound_observer(tmp_path)
    adapter.script_capture_mode(_HANDLE, "BLACK")
    # Act
    with pytest.raises(ObservationError) as exc_info:
        await observer.capture(_SESSION)
    # Assert
    assert "black" in exc_info.value.reason.lower() or "detection" in exc_info.value.reason.lower()
    assert exc_info.value.handle == _HANDLE
    assert exc_info.value.backend == "fake"
    assert _stored_files(storage) == []


@pytest.mark.asyncio
async def test_capture_stale_frame_refusal_and_disable_ut_3_13(tmp_path):
    # Arrange
    adapter, observer, storage = _make_bound_observer(tmp_path)
    _first = await observer.capture(_SESSION)
    adapter.script_capture_mode(_HANDLE, "STALE")
    # Act: stale refused by default
    with pytest.raises(ObservationError) as exc_info:
        await observer.capture(_SESSION)
    # Assert refusal diagnostics
    assert "stale" in exc_info.value.reason.lower()
    assert exc_info.value.handle == _HANDLE
    # Act: per-call opt-out succeeds
    ok = await observer.capture(_SESSION, detect_stale=False)
    # Assert
    assert ok.image_ref is not None or ok.image_bytes is not None


@pytest.mark.asyncio
async def test_crop_escaping_client_bounds_refused_ut_3_14(tmp_path):
    # Arrange
    adapter, observer, storage = _make_bound_observer(tmp_path)
    bad_region = Bounds(x=700, y=500, width=200, height=200, space=CoordinateSpace.CLIENT)
    # Act
    with pytest.raises(ObservationError) as exc_info:
        await observer.capture(_SESSION, region=bad_region)
    # Assert: reason names region AND client bounds
    assert "700" in exc_info.value.reason and "784" in exc_info.value.reason
    assert exc_info.value.handle == _HANDLE
    assert _stored_files(storage) == []


@pytest.mark.asyncio
async def test_capture_minimized_target_refused_zero_dispatches_ut_3_15(tmp_path):
    # Arrange
    adapter = FakeWindowAdapter()
    adapter.add_window(_info(minimized=True), _bounds_pair(), 1.0, _monitor())
    registry = WindowRegistry(adapter)
    registry.bind(_SESSION, WindowSelector(handle=_HANDLE))
    management = WindowManagementService(registry=registry, adapter=adapter, clock=ManualClock())
    storage = StorageManager(tmp_path)
    observer = WindowObserver(
        registry=registry, management=management, adapter=adapter, storage_manager=storage
    )
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(ObservationError) as exc_info:
        await observer.capture(_SESSION)
    # Assert
    assert "nrender" in exc_info.value.reason.lower() or "minimiz" in exc_info.value.reason.lower()
    assert exc_info.value.handle == _HANDLE
    dispatches = [r for r in adapter.dispatch_log() if r.operation == "capture_client_area"]
    assert dispatches == []
    assert _stored_files(storage) == []


@pytest.mark.asyncio
async def test_capture_containment_violation_preserves_reason_no_file_ut_3_16(
    tmp_path, monkeypatch
):
    # Arrange
    adapter, observer, storage = _make_bound_observer(tmp_path)

    def _boom(relative_path):
        # errors.StorageContainmentError takes no reason kwarg; embed the
        # traversal reason in the escaping-path message instead.
        raise StorageContainmentError(
            relative_path="traversal escaping storage root: " + str(relative_path),
            storage_root=storage.storage_root,
        )

    monkeypatch.setattr(storage, "resolve", _boom)
    # Act
    with pytest.raises(ObservationError) as exc_info:
        await observer.capture(_SESSION)
    # Assert
    assert "traversal escaping storage root" in exc_info.value.reason
    assert _stored_files(storage) == []
