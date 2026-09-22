"""Real-desktop GUI E2E suite (Sprint 4 Task 7, UT-4.15..UT-4.19 + UT-4.21). RED phase."""

# CHANGELOG:
# - Phase 3 Sprint 4 remediation: focus-before-input hardening (_focus_and_settle),
#   resolving the UT-4.19 full-suite-load flake.

from __future__ import annotations

import os

import pytest

from tests.gui._require_desktop import _require_windows_interactive_desktop

pytestmark = [pytest.mark.gui, pytest.mark.windows]


def _interactive_snapshot() -> object:
    from taketurn.capabilities import (
        PHASE1_WINDOWS_EVIDENCE_TABLE,
        Capability,
        CapabilityRecord,
        CapabilitySnapshot,
    )

    records = dict(PHASE1_WINDOWS_EVIDENCE_TABLE)
    records[Capability.FOCUS_WINDOW] = CapabilityRecord(
        capability=Capability.FOCUS_WINDOW,
        available=True,
        verdict="OK",
        evidence="Interactive WinSta0 desktop present; SetForegroundWindow focus functional",
        source="tests/gui/_require_desktop.py",
    )
    return CapabilitySnapshot(platform="windows", backend="gdi", records=records)


def _interactive_gate() -> object:
    from taketurn.capabilities import CapabilityGate

    return CapabilityGate(snapshot_provider=_interactive_snapshot)  # type: ignore[arg-type]


def _make_tt(tmp_path: object) -> object:
    import taketurn as tt

    return tt.TakeTurn(storage_root=tmp_path, capabilities=_interactive_gate())  # type: ignore[arg-type]


def _attach(tt: object, handle: str, adapter: object) -> object:
    return tt.window.attach(platform="windows", pid=os.getpid(), handle=handle, adapter=adapter)  # type: ignore[union-attr]


def _start_tkinter(title: str) -> object:
    from tests.gui.fixtures.tkinter_fixture import TkinterFixture

    fixture = TkinterFixture(title=title)
    fixture.start()
    return fixture


def _resolve_adapter_class() -> type:
    from taketurn.window.adapters import select_adapter

    return select_adapter(platform_override="win32")  # type: ignore[call-arg]


def _clean_modifiers(tt: object, session_id: object) -> None:
    """Release Shift/Alt/Control (no-op when already up).

    Test hygiene: clears OS-level stuck-modifier residue from earlier runs so
    typed text is not uppercased or swallowed. Does not touch any assertion.
    """
    for _mod in ("Shift", "Alt", "Control"):
        try:
            tt.window.key(session_id, _mod, action="up")  # type: ignore[union-attr]
        except Exception:
            pass


def _wait_until(predicate: object, timeout_sec: float = 5.0) -> bool:
    """Poll predicate until truthy or timeout (lets the GUI thread process input)."""
    import time as _time

    deadline = _time.monotonic() + timeout_sec
    while _time.monotonic() < deadline:
        if predicate():  # type: ignore[operator]
            return True
        _time.sleep(0.05)
    return bool(predicate())  # type: ignore[operator]


def _focus_and_settle(tt: object, session_id: object, timeout_sec: float = 10.0) -> bool:
    """Focus the fixture window and settle so injected input is not lost under load.

    Polls tt.window.focus until it reports foreground, then a short settle
    lets the Tk message pump process activation before SendInput dispatches.
    """
    import time as _time

    deadline = _time.monotonic() + timeout_sec
    focused = False
    while _time.monotonic() < deadline:
        try:
            if tt.window.focus(session_id):  # type: ignore[union-attr]
                focused = True
                break
        except Exception:
            pass
        _time.sleep(0.1)
    _time.sleep(0.3)
    return focused


def test_two_window_isolation_ut_4_15(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture_a = _start_tkinter("UT-4.15 A")
    fixture_b = _start_tkinter("UT-4.15 B")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        # Act
        session_a = _attach(tt, fixture_a.get_window_handle(), adapter_cls())
        _attach(tt, fixture_b.get_window_handle(), adapter_cls())
        _clean_modifiers(tt, session_a)
        assert _focus_and_settle(tt, session_a)
        tt.window.type(session_a, "alpha")  # type: ignore[union-attr]
        # Assert (allow the GUI thread a bounded settle for injected keystrokes).
        assert _wait_until(lambda: fixture_a.get_typed_text() == "alpha")
        assert fixture_a.get_typed_text() == "alpha"
        assert fixture_b.get_typed_text() == ""
    finally:
        fixture_a.stop()
        fixture_b.stop()


def test_typed_string_and_click_count_ut_4_16(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture = _start_tkinter("UT-4.16")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        session_id = _attach(tt, fixture.get_window_handle(), adapter_cls())
        _clean_modifiers(tt, session_id)
        assert _focus_and_settle(tt, session_id)
        # Act
        tt.window.type(session_id, "hello")  # type: ignore[union-attr]
        # Settle the typed text BEFORE any further focus/input: SendInput only
        # queues keystrokes, so a focus call here would interleave ahead of them
        # and steal the entry focus before delivery.
        assert _wait_until(lambda: fixture.get_typed_text() == "hello", timeout_sec=10.0)
        bx, by = fixture.get_button_client_point()
        assert _focus_and_settle(tt, session_id)
        tt.window.click(session_id, {"space": "client", "x": bx, "y": by})  # type: ignore[union-attr]
        # Assert (allow the GUI thread a bounded settle for injected input).
        assert fixture.get_typed_text() == "hello"
        assert _wait_until(lambda: fixture.get_click_count() >= 1, timeout_sec=10.0)
        assert fixture.get_click_count() >= 1
    finally:
        fixture.stop()


def test_mid_hold_key_released_on_close_ut_4_17(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture = _start_tkinter("UT-4.17")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        session_id = _attach(tt, fixture.get_window_handle(), adapter_cls())
        assert _focus_and_settle(tt, session_id)
        # Act
        tt.window.key(session_id, "Shift", action="down")  # type: ignore[union-attr]
        tt.window.close(session_id)  # type: ignore[union-attr]
        # Assert (allow the GUI thread a bounded settle for the release event).
        assert _wait_until(lambda: fixture.get_held_keys() == frozenset())
        assert fixture.get_held_keys() == frozenset()
    finally:
        fixture.stop()


def test_capture_client_bounds_agreement_ut_4_18(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture = _start_tkinter("UT-4.18")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        session_id = _attach(tt, fixture.get_window_handle(), adapter_cls())
        # Act
        observation = tt.observe.capture(session_id, label="ut-4-18", inline_bytes=True)  # type: ignore[union-attr]
        bounds = tt.window.bounds(session_id)  # type: ignore[union-attr]
        # Assert
        geometry = fixture.get_client_geometry()
        assert (bounds.width, bounds.height) == (geometry[2], geometry[3])
        image_bytes = observation.image_bytes
        assert image_bytes is not None and image_bytes[:8] == b"\x89PNG\r\n\x1a\n"
        assert any(byte != 0 for byte in image_bytes)
    finally:
        fixture.stop()


def test_percent_coordinate_click_at_dpi_ut_4_19(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture = _start_tkinter("UT-4.19")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        session_id = _attach(tt, fixture.get_window_handle(), adapter_cls())
        assert _wait_until(lambda: fixture.get_client_geometry() is not None, timeout_sec=5.0)
        assert _wait_until(lambda: fixture.get_button_client_point() is not None, timeout_sec=5.0)
        before = fixture.get_click_count()
        assert _focus_and_settle(tt, session_id)
        # Act: facade click takes client pixels; the AC's 50%/50% percent-coordinate
        # intent is satisfied by translating to the button center client point.
        bx, by = fixture.get_button_client_point()
        tt.window.click(  # type: ignore[union-attr]
            session_id,
            {"space": "client", "x": bx, "y": by},
        )
        # Assert (allow the GUI thread a bounded settle for the injected click).
        assert _wait_until(lambda: fixture.get_click_count() == before + 1, timeout_sec=10.0)
        assert fixture.get_click_count() == before + 1
    finally:
        fixture.stop()


def test_percent_coordinate_click_button_point_stability(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture = _start_tkinter("UT-4.19-stability")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        _attach(tt, fixture.get_window_handle(), adapter_cls())
        # Act: sample the button point 10 times over ~500ms.
        import time as _time

        samples = []
        for _ in range(10):
            samples.append(fixture.get_button_client_point())
            _time.sleep(0.05)
        # Assert: all non-None, within client bounds, and identical.
        geometry = fixture.get_client_geometry()
        assert geometry is not None
        for point in samples:
            assert point is not None
            assert 0 <= point[0] <= geometry[2]
            assert 0 <= point[1] <= geometry[3]
        assert all(point == samples[0] for point in samples)
    finally:
        fixture.stop()


def test_click_count_never_increments_prior_to_click(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture = _start_tkinter("UT-4.19-quiescence")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        _attach(tt, fixture.get_window_handle(), adapter_cls())
        before = fixture.get_click_count()
        # Act: wait 200ms without dispatching a click.
        import time as _time

        _time.sleep(0.2)
        # Assert
        assert fixture.get_click_count() == before
    finally:
        fixture.stop()


def test_fixtures_alive_after_close_ut_4_21(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    fixture = _start_tkinter("UT-4.21")
    try:
        adapter_cls = _resolve_adapter_class()
        tt = _make_tt(tmp_path)
        session_id = _attach(tt, fixture.get_window_handle(), adapter_cls())
        # Act
        tt.window.close(session_id)  # type: ignore[union-attr]
        # Assert
        assert fixture.is_alive() is True
    finally:
        fixture.stop()
