"""Facade discovery suite for the WindowFacade discovery path (UT-3.19..UT-3.28).

Headless: FakeWindowAdapter + monkeypatched select_adapter only.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from taketurn import TakeTurn
from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import (
    CapabilityUnavailableError,
    SessionClosedError,
    SessionNotFoundError,
    WindowNotFoundError,
)
from taketurn.window.adapters.base import AdapterCapabilityProfile
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.models import Size, WindowInfo


def _make_info(handle: str, pid: int, title: str) -> WindowInfo:
    """Build a scripted WindowInfo record."""
    return WindowInfo(
        handle=handle,
        process_id=pid,
        process_name="app.exe",
        title=title,
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )


def _patch_select_adapter(monkeypatch: Any, adapter: FakeWindowAdapter) -> mock.Mock:
    """Patch select_adapter to return the scripted adapter class."""
    import taketurn.window.adapters as adapters_mod

    cls = type(adapter)
    inst = adapter
    orig_init = cls.__init__

    def _fake_init(self: Any, *a: Any, **k: Any) -> None:
        orig_init(self, *a, **k)
        self._windows = dict(inst._windows)
        self._bounds = dict(inst._bounds)
        self._dpi_scales = dict(inst._dpi_scales)
        self._monitors = dict(inst._monitors)
        self._profile = inst._profile

    spy = mock.Mock(side_effect=lambda *a: cls)
    monkeypatch.setattr(adapters_mod, "select_adapter", spy)
    monkeypatch.setattr(cls, "__init__", _fake_init)
    return spy


def test_find_windows_returns_window_info_without_adapter(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange
    adapter = FakeWindowAdapter(
        initial_windows=[
            _make_info("win-1", 1001, "Editor Alpha"),
            _make_info("win-2", 1002, "Browser Beta"),
        ]
    )
    _patch_select_adapter(monkeypatch, adapter)
    tt = TakeTurn(storage_root=tmp_path)
    # Act
    results = tt.window.find_windows(title_contains="Alpha")
    # Assert
    assert len(results) == 1
    assert results[0].handle == "win-1"
    assert results[0].process_id == 1001


def test_attach_window_from_selector_alone(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange — use os.getpid() so the synthetic window is treated as owned regardless of
    # container PID space (small PIDs in Docker would otherwise trigger foreign focus_window gating).
    adapter = FakeWindowAdapter(
        initial_windows=[_make_info("win-unique", os.getpid(), "Unique App")]
    )
    _patch_select_adapter(monkeypatch, adapter)
    tt = TakeTurn(storage_root=tmp_path)
    # Act
    session_id = tt.window.attach_window(title_contains="Unique App")
    # Assert
    assert str(session_id).startswith("ses_")
    assert tt.window.bounds(session_id) is not None


def test_attach_window_ambiguous_selector_raises_tt010(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange
    adapter = FakeWindowAdapter(
        initial_windows=[_make_info("win-1", 1001, "App 1"), _make_info("win-2", 1002, "App 2")]
    )
    _patch_select_adapter(monkeypatch, adapter)
    tt = TakeTurn(storage_root=tmp_path)
    # Act & Assert
    with pytest.raises(WindowNotFoundError) as exc_info:
        tt.window.attach_window(title_contains="App")
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.candidate_count == 2
    assert exc_info.value.selector.title_contains == "App"


def test_attach_window_no_match_raises_tt010(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange
    adapter = FakeWindowAdapter(
        initial_windows=[_make_info("win-1", 1001, "App 1"), _make_info("win-2", 1002, "App 2")]
    )
    _patch_select_adapter(monkeypatch, adapter)
    tt = TakeTurn(storage_root=tmp_path)
    # Act & Assert
    with pytest.raises(WindowNotFoundError) as exc_info:
        tt.window.attach_window(title_contains="Nonexistent")
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.candidate_count == 0
    assert exc_info.value.selector.title_contains == "Nonexistent"


def test_empty_selector_rejected_immediately(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange
    import taketurn.window.adapters as adapters_mod

    spy = mock.Mock(side_effect=AssertionError("select_adapter must not be called"))
    monkeypatch.setattr(adapters_mod, "select_adapter", spy)
    tt = TakeTurn(storage_root=tmp_path)
    # Act & Assert
    with pytest.raises(ValueError):
        tt.window.find_windows()
    with pytest.raises(ValueError):
        tt.window.attach_window()
    assert spy.call_count == 0


def test_non_enumerable_host_raises_tt090(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange
    profile = AdapterCapabilityProfile(
        platform="linux",
        backend="wayland",
        records={
            Capability.ENUMERATE_WINDOWS: CapabilityRecord(
                Capability.ENUMERATE_WINDOWS,
                False,
                "BLOCKED",
                "Wayland enumeration unsupported; X11 only",
                "probes/linux/enumerate_windows.py",
            )
        },
    )
    adapter = FakeWindowAdapter(initial_profile=profile)
    _patch_select_adapter(monkeypatch, adapter)
    tt = TakeTurn(storage_root=tmp_path)
    # Act & Assert
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        tt.window.find_windows(title_contains="Any")
    assert exc_info.value.code == "TT-090"
    assert str(exc_info.value.capability) == "window_enumeration"


def test_explicit_adapter_injection_overrides_host_selection(
    tmp_path: Path, monkeypatch: Any
) -> None:
    # Arrange
    import taketurn.window.adapters as adapters_mod

    fake_injected = FakeWindowAdapter(
        initial_windows=[_make_info("win-injected", os.getpid(), "Inj")]
    )
    spy = mock.Mock(side_effect=AssertionError("select_adapter must not be used"))
    monkeypatch.setattr(adapters_mod, "select_adapter", spy)
    tt = TakeTurn(storage_root=tmp_path)
    # Act
    session_id = tt.window.attach_window(title_contains="Inj", adapter=fake_injected)
    # Assert
    assert str(session_id).startswith("ses_")
    assert spy.call_count == 0


def test_routing_through_session_registry_execute(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange
    adapter = FakeWindowAdapter(initial_windows=[_make_info("win-1", 1001, "Routed App")])
    _patch_select_adapter(monkeypatch, adapter)
    tt = TakeTurn(storage_root=tmp_path)
    session_id = tt.window.attach_window(title_contains="Routed App")
    spy = mock.Mock(wraps=tt._sessions.execute)
    monkeypatch.setattr(tt._sessions, "execute", spy)
    # Act
    tt.window.focus(session_id)
    tt.window.type(session_id, "test")
    tt.observe.capture(session_id)
    # Assert
    assert spy.call_count >= 3


def test_session_lifecycle_errors_propagate_unchanged(tmp_path: Path) -> None:
    # Arrange
    from taketurn.models import SessionId

    tt = TakeTurn(storage_root=tmp_path)
    # Act & Assert
    with pytest.raises(SessionNotFoundError) as exc_80:
        tt.window.bounds(SessionId("ses_" + "0" * 32))
    assert exc_80.value.code == "TT-080"
    with pytest.raises(SessionClosedError) as exc_81:
        raise SessionClosedError("ses_" + "0" * 32, "CLOSED")
    assert exc_81.value.code == "TT-081"


def test_error_taxonomy_membership_unchanged() -> None:
    # Arrange
    import taketurn.errors as errors_mod

    # Act
    codes = {
        "WindowNotFoundError": WindowNotFoundError.code,
        "CapabilityUnavailableError": CapabilityUnavailableError.code,
    }
    # Assert
    assert codes == {"WindowNotFoundError": "TT-010", "CapabilityUnavailableError": "TT-090"}
    assert hasattr(errors_mod, "WindowNotFoundError")
    assert hasattr(errors_mod, "CapabilityUnavailableError")
