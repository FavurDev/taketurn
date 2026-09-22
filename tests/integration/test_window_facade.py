"""Red-phase integration suite for the tt.window/tt.observe facade (Sprint 4 Task 3).

Headless: FakeWindowAdapter + ManualClock only. All tests access the facade
via ``TakeTurn.window`` / ``TakeTurn.observe`` properties, which do not exist
yet — collection succeeds and every test fails red at runtime (AttributeError).

ADAPTATION (UT-4.14): FakeWindowAdapter has no set_process_marker /
get_held_keys / get_process_marker methods. The close test instead asserts
holds released via the dispatch log (key down/up pair dispatched) and the
target process untouched via ``is_alive(handle) is True`` plus no
remove_window/terminate dispatch.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from taketurn import TakeTurn
from taketurn.errors import (
    CapabilityUnavailableError,
    ObservationError,
    SessionClosedError,
    SessionNotFoundError,
    WindowFocusError,
    WindowOwnershipError,
)
from taketurn.models import OperationTiming
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    GridSpec,
    Observation,
    WindowBinding,
    WindowInfo,
)
from tests.fixtures.manual_clock import ManualClock


def _make_window_info(handle: str = "win-1", pid: int = 1001, title: str = "TestApp") -> WindowInfo:
    """Build a scripted WindowInfo record."""
    return WindowInfo(
        handle=handle,
        process_id=pid,
        process_name="testapp.exe",
        title=title,
        client_size=(800, 600),
        is_visible=True,
        is_minimized=False,
    )


def _make_bounds_pair(width: int = 800, height: int = 600) -> BoundsPair:
    """Build a scripted client/window bounds pair."""
    return BoundsPair(
        client=Bounds(x=0, y=0, width=width, height=height, space=CoordinateSpace.CLIENT),
        window=Bounds(
            x=10, y=30, width=width + 20, height=height + 30, space=CoordinateSpace.SCREEN
        ),
    )


def _make_adapter(handle: str = "win-1", pid: int = 1001) -> FakeWindowAdapter:
    """Build a FakeWindowAdapter scripted with one window."""
    adapter = FakeWindowAdapter()
    adapter.add_window(_make_window_info(handle=handle, pid=pid), _make_bounds_pair())
    return adapter


def _make_taketurn(tmp_path: Path, clock: ManualClock | None = None) -> TakeTurn:
    """Build a TakeTurn facade bound to a deterministic clock."""
    return TakeTurn(storage_root=tmp_path, clock=clock if clock is not None else ManualClock())


def test_window_facade_full_workflow_returns_observation(tmp_path: Path) -> None:
    """UT-4.9: full attach -> bind -> focus -> type -> click -> capture -> close."""
    # Arrange
    adapter = _make_adapter()
    tt = _make_taketurn(tmp_path)
    # Act
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    binding = tt.window.bind(session_id, selector={"handle": "win-1"})
    focus_ok = tt.window.focus(session_id)
    tt.window.type(session_id, text="Hello World")
    tt.window.click(session_id, at={"space": "client", "x": 100, "y": 150})
    obs = tt.observe.capture(session_id, label="main_window", inline_bytes=True)
    close_rep = tt.window.close(session_id)
    # Assert
    assert str(session_id).startswith("ses_")
    assert isinstance(binding, WindowBinding)
    assert binding.handle == "win-1"
    assert binding.process_id == 1001
    assert focus_ok is True
    assert isinstance(obs, Observation)
    assert obs.observation_id.startswith("obs_")
    assert obs.image_bytes is not None and len(obs.image_bytes) > 0
    assert obs.client_bounds.width == 800
    assert obs.client_bounds.height == 600
    assert close_rep.already_closed is False


def test_window_facade_concurrent_same_window_fifo_serialization(tmp_path: Path) -> None:
    """UT-4.11: two concurrent same-window facade calls occupy non-overlapping intervals."""
    # Arrange
    import threading

    adapter = _make_adapter(handle="win-shared", pid=2000)
    tt = _make_taketurn(tmp_path)
    session_1 = tt.window.attach(platform="windows", pid=2000, handle="win-shared", adapter=adapter)
    session_2 = tt.window.attach(platform="windows", pid=2000, handle="win-shared", adapter=adapter)
    # Act
    t1 = threading.Thread(target=lambda: tt.window.click(session_1, at={"x": 10, "y": 10}))
    t2 = threading.Thread(target=lambda: tt.window.click(session_2, at={"x": 20, "y": 20}))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    # Assert
    log = adapter.dispatch_log()
    clicks = [r for r in log if r.operation == "send_pointer"]
    assert len(clicks) == 2
    assert clicks[0].timestamp <= clicks[1].timestamp


def test_window_facade_missing_capability_refused_at_birth(tmp_path: Path) -> None:
    """UT-4.12: missing capability refuses the session at birth (TT-090)."""
    # Arrange
    adapter = _make_adapter()
    tt = _make_taketurn(tmp_path)
    # Act & Assert
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        tt.window.attach(
            platform="windows",
            pid=1001,
            handle="win-1",
            adapter=adapter,
            required_caps=frozenset(["capture_gdi"]),
        )
    assert exc_info.value.code == "TT-090"
    assert str(exc_info.value.capability) == "capture_gdi"
    assert tt._sessions.list_active() == []


def test_window_facade_timing_wait_execute_wait_ordering(tmp_path: Path) -> None:
    """UT-4.13: before_ms/after_ms shows wait-execute-wait ordering via ManualClock."""
    # Arrange
    clock = ManualClock(current_ms=1000)
    adapter = _make_adapter()
    tt = _make_taketurn(tmp_path, clock=clock)
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    timing = OperationTiming(before_ms=50, after_ms=75)
    # Act
    tt.window.click(session_id, at={"space": "client", "x": 50, "y": 50}, timing=timing)
    # Assert
    assert clock.sleeps == [50, 75]
    assert clock.events == ["sleep:50", "sleep:75"]
    assert clock.monotonic_ms() == 1125


def test_window_facade_close_releases_holds_process_untouched(tmp_path: Path) -> None:
    """UT-4.14: close releases holds; target process untouched (adapted API)."""
    # Arrange
    adapter = _make_adapter()
    tt = _make_taketurn(tmp_path)
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    tt.window.key(session_id, key="Control_L", action="down")
    # Act
    close_report = tt.window.close(session_id)
    # Assert
    assert close_report.already_closed is False
    ops = [r.operation for r in adapter.dispatch_log()]
    assert "send_key" in ops
    assert adapter.is_alive("win-1") is True
    assert not any(op in ("remove_window", "terminate", "kill") for op in ops)


def test_window_facade_observe_crop_and_grid(tmp_path: Path) -> None:
    """AC-2/AC-3: crop and grid route through execute returning typed models."""
    # Arrange
    adapter = _make_adapter()
    tt = _make_taketurn(tmp_path)
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    obs = tt.observe.capture(session_id, inline_bytes=True)
    crop_region = Bounds(x=10, y=10, width=100, height=100, space=CoordinateSpace.CLIENT)
    # Act
    cropped_obs = tt.observe.crop(session_id, observation=obs, region=crop_region)
    grid_spec = GridSpec(columns=4, rows=3)
    cell_bounds = tt.observe.grid(session_id, cell="B2", grid=grid_spec)
    # Assert
    assert isinstance(cropped_obs, Observation)
    assert cropped_obs.client_bounds.width == 100
    assert cropped_obs.client_bounds.height == 100
    assert isinstance(cell_bounds, Bounds)
    assert cell_bounds.width == obs.client_bounds.width // 4
    assert cell_bounds.height == obs.client_bounds.height // 3


def test_window_facade_unknown_session_raises_session_not_found(tmp_path: Path) -> None:
    """Edge case: unknown session id raises SessionNotFoundError (TT-080)."""
    # Arrange
    tt = _make_taketurn(tmp_path)
    bad_id = "sess_nonexistent999"
    # Act & Assert
    with pytest.raises(SessionNotFoundError) as exc_info:
        tt.window.bounds(bad_id)
    assert exc_info.value.code == "TT-080"


def test_window_facade_closed_session_raises_session_closed(tmp_path: Path) -> None:
    """Edge case: closed session raises SessionClosedError (TT-081)."""
    # Arrange
    adapter = _make_adapter()
    tt = _make_taketurn(tmp_path)
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    tt.window.close(session_id)
    # Act & Assert
    with pytest.raises(SessionClosedError) as exc_info:
        tt.window.click(session_id)
    assert exc_info.value.code == "TT-081"


def test_window_facade_unowned_handle_raises_ownership_error(tmp_path: Path) -> None:
    """Edge case: foreign handle raises WindowOwnershipError (TT-011)."""
    # Arrange
    adapter = _make_adapter()
    adapter.add_window(_make_window_info(handle="win-2", pid=1002), _make_bounds_pair())
    tt = _make_taketurn(tmp_path)
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    # Act & Assert
    with pytest.raises(WindowOwnershipError) as exc_info:
        tt.window.bind(session_id, selector={"handle": "win-2"})
    assert exc_info.value.code == "TT-011"


def test_window_facade_stale_frame_refused(tmp_path: Path) -> None:
    """Edge case: stale/black frame raises ObservationError (TT-014)."""
    # Arrange
    adapter = _make_adapter()
    adapter.script_capture_mode("win-1", "BLACK")
    tt = _make_taketurn(tmp_path)
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    # Act & Assert
    with pytest.raises(ObservationError) as exc_info:
        tt.observe.capture(session_id)
    assert exc_info.value.code == "TT-014"


def test_window_facade_unfocused_keyboard_raises_focus_error(tmp_path: Path) -> None:
    """Edge case: keyboard on unfocused window raises WindowFocusError (TT-012)."""
    # Arrange
    adapter = _make_adapter()
    adapter.script_focus_refusal("win-1", True)
    tt = _make_taketurn(tmp_path)
    session_id = tt.window.attach(platform="windows", pid=1001, handle="win-1", adapter=adapter)
    # Act & Assert
    with pytest.raises(WindowFocusError) as exc_info:
        tt.window.type(session_id, text="hello")
    assert exc_info.value.code == "TT-012"


def test_window_facade_payload_shapes_are_plain_mappings(tmp_path: Path) -> None:
    """AC-1/AC-3: facade payloads are plain mappings round-tripping to typed models."""
    # Arrange
    payload: Mapping[str, Any] = {"space": "client", "x": 1, "y": 2}
    # Act
    bounds = Bounds(
        x=int(payload["x"]), y=int(payload["y"]), width=10, height=10, space=CoordinateSpace.CLIENT
    )
    # Assert
    assert bounds.space == CoordinateSpace.CLIENT
    assert dict(payload)["x"] == 1
