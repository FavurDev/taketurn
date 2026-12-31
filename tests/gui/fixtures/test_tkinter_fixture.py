"""Red-phase self-tests for TkinterFixture (Sprint 4 Task 5, TEST 1..6 + edges)."""

from __future__ import annotations

import importlib
import sys

import pytest


def _require_display():
    if sys.platform == "darwin":
        pytest.skip("macOS allows Tk in the main thread alone, and the fixture has one of its own")
    try:
        tkinter = importlib.import_module("tkinter")
    except Exception as exc:
        pytest.skip(f"tkinter unavailable on this host: {exc}")
    try:
        root = tkinter.Tk()
        root.withdraw()
        root.update_idletasks()
        root.destroy()
    except Exception as exc:
        pytest.skip(f"No interactive display available (WinSta0/X11 required): {exc}")


def _load_fixture_class():
    mod = importlib.import_module("tests.gui.fixtures.tkinter_fixture")
    return mod.TkinterFixture


def test_headless_import_and_graceful_display_absence():
    # Arrange: target module path (import must not raise at collection).
    # Act: import the fixture module lazily.
    mod = importlib.import_module("tests.gui.fixtures.tkinter_fixture")
    # Assert: class resolves.
    assert hasattr(mod, "TkinterFixture")
    assert hasattr(mod, "RenderedPattern")


def test_typed_text_query_returns_exact_string():
    # Arrange
    _require_display()
    cls = _load_fixture_class()
    fixture = cls(title="Test Fixture AC-1")
    fixture.start()
    try:
        # Act
        test_string = "TakeTurn Hello World 123!"
        fixture.set_typed_text(test_string)
        queried_text = fixture.get_typed_text()
        # Assert
        assert queried_text == test_string
    finally:
        fixture.stop()


def test_typed_empty_string_returns_empty():
    # Arrange
    _require_display()
    cls = _load_fixture_class()
    fixture = cls(title="Test Fixture empty")
    fixture.start()
    try:
        # Act
        fixture.set_typed_text("")
        queried_text = fixture.get_typed_text()
        # Assert
        assert queried_text == ""
    finally:
        fixture.stop()


def test_control_click_increments_click_count():
    # Arrange
    _require_display()
    cls = _load_fixture_class()
    fixture = cls(title="Test Fixture AC-2")
    fixture.start()
    try:
        c0 = fixture.get_click_count()
        # Act: simulate 3 button invokes.
        fixture.simulate_click()
        fixture.simulate_click()
        fixture.simulate_click()
        c1 = fixture.get_click_count()
        # Assert
        assert c0 == 0
        assert c1 == 3
    finally:
        fixture.stop()


def test_held_key_state_tracks_press_and_release():
    # Arrange
    _require_display()
    cls = _load_fixture_class()
    fixture = cls(title="Test Fixture AC-3")
    fixture.start()
    try:
        k0 = fixture.get_held_keys()
        assert k0 == frozenset()
        # Act 1 (Hold)
        fixture.simulate_key_press("Control_L")
        k1 = fixture.get_held_keys()
        # Assert 1
        assert len(k1) == 1
        assert "control_l" in k1 or "Control_L" in k1
        # Act 2 (Release)
        fixture.simulate_key_release("Control_L")
        k2 = fixture.get_held_keys()
        # Assert 2
        assert len(k2) == 0
        assert k2 == frozenset()
    finally:
        fixture.stop()


def test_rendered_pattern_deterministic_across_renders():
    # Arrange
    _require_display()
    cls = _load_fixture_class()
    fixture1 = cls(title="Test Fixture AC-4 A")
    fixture2 = cls(title="Test Fixture AC-4 B")
    # Act
    p1 = fixture1.get_rendered_pattern()
    p2 = fixture2.get_rendered_pattern()
    # Assert
    assert p1.pattern_hash == p2.pattern_hash
    assert p1.elements == p2.elements
    assert p1.width == p2.width == 300
    assert p1.height == p2.height == 150


def test_fixture_never_terminates_on_session_close():
    # Arrange
    _require_display()
    cls = _load_fixture_class()
    fixture = cls(title="Session Independence")
    fixture.start()
    try:
        # Act: simulate mock session close/unbind (no-op on fixture).
        alive_status = fixture.is_alive()
        # Assert
        assert alive_status is True
    finally:
        fixture.stop()
    # Assert teardown state.
    assert fixture.is_alive() is False


def test_stop_is_idempotent():
    # Arrange
    _require_display()
    cls = _load_fixture_class()
    fixture = cls(title="Idempotent stop")
    fixture.start()
    # Act + Assert: multiple stops do not raise.
    fixture.stop()
    fixture.stop()
    assert fixture.is_alive() is False
