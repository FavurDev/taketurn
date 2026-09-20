"""Red-phase unit tests for FakeWindowAdapter (Phase 3 Sprint 1 Task 4)."""

from __future__ import annotations

import inspect

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    KeyAction,
    WindowAdapterError,
    WindowPlatformAdapter,
    fresh_error_type,
    wrap_adapter_error,
)
from taketurn.window.adapters.fake import FakeDispatchRecord, FakeWindowAdapter
from taketurn.window.models import Bounds, CoordinateSpace, MonitorInfo, Size, WindowInfo, WindowSelector


def _info(handle: str, title: str, pid: int) -> WindowInfo:
    return WindowInfo(
        handle=handle,
        process_id=pid,
        process_name="proc",
        title=title,
        client_size=Size(width=100, height=100),
        is_visible=True,
        is_minimized=False,
    )


def _bounds() -> object:
    from taketurn.window.adapters.base import BoundsPair

    client = Bounds(x=0, y=0, width=100, height=100, space=CoordinateSpace.CLIENT)
    window = Bounds(x=0, y=0, width=120, height=130, space=CoordinateSpace.SCREEN)
    return BoundsPair(client=client, window=window)


def _monitor() -> MonitorInfo:
    return MonitorInfo(
        monitor_id="m0",
        bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def test_protocol_structural_conformance() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    # Act
    conforms = isinstance(adapter, WindowPlatformAdapter)
    members = {name for name, _ in inspect.getmembers(WindowPlatformAdapter)}
    # Assert
    assert conforms is True
    for name in (
        "capability_profile", "enumerate_windows", "get_bounds", "is_alive",
        "is_renderable", "focus_once", "send_key", "send_pointer",
        "capture_client_area", "dpi_scale", "monitor_of",
        "desired_error_type", "spawn_error_type",
    ):
        assert name in members


def test_topology_scripting_and_enumeration() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    adapter.add_window(_info("h1", "Main", 1001), _bounds(), monitor=_monitor())  # type: ignore[arg-type]
    adapter.add_window(_info("h2", "Editor", 1002), _bounds(), monitor=_monitor())  # type: ignore[arg-type]
    # Act
    all_windows = adapter.enumerate_windows()
    filtered = adapter.enumerate_windows(WindowSelector(process_id=1001))
    adapter.rename_window("h1", "New Main")
    adapter.remove_window("h2")
    # Assert
    assert len(all_windows) == 2
    assert [w.handle for w in filtered] == ["h1"]
    assert adapter.enumerate_windows(WindowSelector(handle="h1"))[0].title == "New Main"
    assert len(adapter.enumerate_windows()) == 1


def test_dispatch_log_ordering_and_timestamps() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    adapter.add_window(_info("h1", "Main", 1001), _bounds(), monitor=_monitor())  # type: ignore[arg-type]
    # Act
    adapter.get_bounds("h1")
    adapter.is_alive("h1")
    adapter.send_key("h1", "Return", KeyAction.PRESS)
    # Assert
    log = adapter.dispatch_log()
    assert len(log) == 3
    assert [r.operation for r in log] == ["get_bounds", "is_alive", "send_key"]
    assert log[0].timestamp <= log[1].timestamp <= log[2].timestamp
    assert isinstance(log[0], FakeDispatchRecord)
    ops = {r.operation for r in log}
    assert "send_pointer" not in ops
    assert "capture_client_area" not in ops


def test_buffer_synthesis_normal_black_stale() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    adapter.add_window(_info("h1", "Main", 1001), _bounds(), monitor=_monitor())  # type: ignore[arg-type]
    # Act
    img_normal = adapter.capture_client_area("h1")
    adapter.script_capture_mode("h1", "BLACK")
    img_black = adapter.capture_client_area("h1")
    adapter.script_capture_mode("h1", "STALE")
    img_stale = adapter.capture_client_area("h1")
    # Assert
    assert len(img_normal.pixels) == 40000
    assert any(b != 0 for b in img_normal.pixels)
    assert img_normal.pixel_format == "BGRA32"
    assert img_black.pixels == b"\x00" * 40000
    assert img_stale.pixels == img_black.pixels


def test_focus_refusal_scripting() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    adapter.add_window(_info("h1", "Main", 1001), _bounds(), monitor=_monitor())  # type: ignore[arg-type]
    adapter.script_focus_refusal("h1", True)
    # Act
    refused = adapter.focus_once("h1")
    # Assert
    assert refused is False
    assert any(r.operation == "focus_once" for r in adapter.dispatch_log())
    adapter.script_focus_refusal("h1", False)
    assert adapter.focus_once("h1") is True


def test_capability_profile_configuration() -> None:
    # Arrange
    records = {Capability.ENUMERATE_WINDOWS: CapabilityRecord(Capability.ENUMERATE_WINDOWS, True, "OK", "ev", "src")}
    profile = AdapterCapabilityProfile(platform="windows", backend="fake", records=records)
    # Act
    adapter = FakeWindowAdapter(initial_profile=profile)
    # Assert
    assert adapter.capability_profile() is profile


def test_directive_24_exception_transparency() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    origin = ValueError("invalid dimension parameter")
    # Act
    exc = wrap_adapter_error(adapter, origin)
    # Assert
    assert isinstance(exc, WindowAdapterError) is True
    assert isinstance(exc, ValueError) is True
    assert issubclass(type(exc), WindowAdapterError) is True
    assert issubclass(type(exc), ValueError) is True
    assert str(exc).startswith("ValueError: invalid dimension parameter") or "ValueError: invalid dimension" in str(exc)


def test_directive_25_accessor_driven_derivation() -> None:
    # Arrange
    class CustomPlatformSubstitutedError(WindowAdapterError, KeyError):
        pass

    adapter = FakeWindowAdapter()
    orig = FakeWindowAdapter.spawn_error_type
    FakeWindowAdapter.spawn_error_type = lambda self, origin_type: CustomPlatformSubstitutedError  # type: ignore[method-assign]
    try:
        # Act
        cls = fresh_error_type(adapter, KeyError("missing"))
        # Assert
        assert cls is CustomPlatformSubstitutedError
    finally:
        FakeWindowAdapter.spawn_error_type = orig  # type: ignore[method-assign]
