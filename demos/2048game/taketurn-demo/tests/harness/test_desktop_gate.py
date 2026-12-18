"""Headless unit tests for harness.desktop.require_interactive_desktop (GR-166eeb33.1.5)."""

from __future__ import annotations

import ctypes
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from harness.desktop import SKIP_REASON_NO_INTERACTIVE_DESKTOP, require_interactive_desktop


class _FakeDesktopFunc:
    """Callable stand-in for user32.GetDesktopWindow recording prototype assignment."""

    def __init__(self, return_value: int) -> None:
        self.return_value = return_value
        self.argtypes: Any = None
        self.restype: Any = None
        self.calls: int = 0

    def __call__(self) -> int:
        self.calls += 1
        return self.return_value


def test_linux_without_display_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    # Act / Assert
    with pytest.raises(pytest.skip.Exception) as excinfo:
        require_interactive_desktop()
    assert SKIP_REASON_NO_INTERACTIVE_DESKTOP in str(excinfo.value)


def test_linux_with_display_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    # Act / Assert
    require_interactive_desktop()


def test_linux_with_wayland_display_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    # Act / Assert
    require_interactive_desktop()


def test_win32_uses_windll_with_prototypes(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "win32")
    windll_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    fake_get_desktop = _FakeDesktopFunc(0x1234)
    fake_user32 = SimpleNamespace(GetDesktopWindow=fake_get_desktop)

    def _fake_windll(*args: Any, **kwargs: Any) -> Any:
        windll_calls.append((args, kwargs))
        return fake_user32

    monkeypatch.setattr(ctypes, "WinDLL", _fake_windll, raising=False)
    # Act
    require_interactive_desktop()
    # Assert
    assert windll_calls == [(("user32",), {"use_last_error": True})]
    assert fake_get_desktop.argtypes == []
    assert fake_get_desktop.restype is not None
    assert fake_get_desktop.calls == 1


def test_win32_zero_desktop_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "win32")
    fake_user32 = SimpleNamespace(GetDesktopWindow=_FakeDesktopFunc(0))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: fake_user32, raising=False)
    # Act / Assert
    with pytest.raises(pytest.skip.Exception) as excinfo:
        require_interactive_desktop()
    assert SKIP_REASON_NO_INTERACTIVE_DESKTOP in str(excinfo.value)
