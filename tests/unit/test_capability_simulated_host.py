"""Simulated-host capability gating tests (Phase 10 Sprint 4 Task 1, AC-10).

Simulated hosts via monkeypatch only; zero real platform calls.
"""

from __future__ import annotations

import sys

import pytest

from taketurn.capabilities import Capability, CapabilityGate
from taketurn.errors import CapabilityUnavailableError


def test_simulated_linux_host_gating(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    gate = CapabilityGate()
    # Act
    snapshot = gate.snapshot()
    # Assert
    assert snapshot.platform == "linux"
    assert snapshot.backend == "x11"
    # Act
    is_supported = gate.supports(Capability.CAPTURE_ACCELERATED)
    # Assert
    assert is_supported is False
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        gate.require(Capability.CAPTURE_ACCELERATED, "test_capture")
    # Assert
    error = exc_info.value
    assert error.code == "TT-090"
    assert error.capability == Capability.CAPTURE_ACCELERATED
    assert error.platform == "linux"
    assert error.backend == "x11"
    assert error.operation == "test_capture"
    assert error.verdict == "NEGATIVE_RESULT"
    # Act
    is_gdi_supported = gate.supports(Capability.CAPTURE_GDI)
    # Assert
    assert is_gdi_supported is False
    # Act
    with pytest.raises(CapabilityUnavailableError) as gdi_exc_info:
        gate.require(Capability.CAPTURE_GDI, "client_capture")
    # Assert
    gdi_error = gdi_exc_info.value
    assert gdi_error.code == "TT-090"
    assert gdi_error.verdict == "BLOCKED"
    assert "unknown or omitted" in gdi_error.evidence
    # Act
    is_input_supported = gate.supports(Capability.INPUT_BASIC)
    # Assert
    assert is_input_supported is False
    # Act
    with pytest.raises(CapabilityUnavailableError) as input_exc_info:
        gate.require(Capability.INPUT_BASIC, "send_key")
    # Assert
    input_error = input_exc_info.value
    assert input_error.code == "TT-090"
    assert input_error.verdict == "BLOCKED"
    assert "unknown or omitted" in input_error.evidence
    # Act
    is_enum_supported = gate.supports(Capability.ENUMERATE_WINDOWS)
    # Assert
    assert is_enum_supported is False
    # Act
    with pytest.raises(CapabilityUnavailableError) as enum_exc_info:
        gate.require(Capability.ENUMERATE_WINDOWS, "list_windows")
    # Assert
    enum_error = enum_exc_info.value
    assert enum_error.code == "TT-090"
    assert enum_error.verdict == "BLOCKED"


def test_simulated_windows_host_gating(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    gate = CapabilityGate()
    # Act
    snapshot = gate.snapshot()
    # Assert
    assert snapshot.platform == "windows"
    assert snapshot.backend == "gdi"
    # Act
    is_gdi_supported = gate.supports(Capability.CAPTURE_GDI)
    # Assert
    assert is_gdi_supported is True
    # Act
    gate.require(Capability.CAPTURE_GDI, "window_capture")
    # Act
    is_enum_supported = gate.supports(Capability.ENUMERATE_WINDOWS)
    # Assert
    assert is_enum_supported is True
    # Act
    gate.require(Capability.ENUMERATE_WINDOWS, "find_window")
    # Act
    is_input_supported = gate.supports(Capability.INPUT_BASIC)
    # Assert
    assert is_input_supported is True
    # Act
    gate.require(Capability.INPUT_BASIC, "mouse_click")
    # Act
    is_accel_supported = gate.supports(Capability.CAPTURE_ACCELERATED)
    # Assert
    assert is_accel_supported is False
    # Act
    with pytest.raises(CapabilityUnavailableError) as accel_exc_info:
        gate.require(Capability.CAPTURE_ACCELERATED, "direct3d_capture")
    # Assert
    accel_error = accel_exc_info.value
    assert accel_error.code == "TT-090"
    assert accel_error.platform == "windows"
    assert accel_error.backend == "gdi"
    assert accel_error.verdict == "NEGATIVE_RESULT"
    # Act
    is_focus_supported = gate.supports(Capability.FOCUS_WINDOW)
    # Assert
    assert is_focus_supported is False
    # Act
    with pytest.raises(CapabilityUnavailableError) as focus_exc_info:
        gate.require(Capability.FOCUS_WINDOW, "set_focus")
    # Assert
    focus_error = focus_exc_info.value
    assert focus_error.code == "TT-090"
    assert focus_error.verdict == "CONDITIONAL"
    # Act
    is_elevated_supported = gate.supports(Capability.ELEVATED_TARGET_INPUT)
    # Assert
    assert is_elevated_supported is False
    # Act
    with pytest.raises(CapabilityUnavailableError) as elevated_exc_info:
        gate.require(Capability.ELEVATED_TARGET_INPUT, "elevated_click")
    # Assert
    elevated_error = elevated_exc_info.value
    assert elevated_error.code == "TT-090"
    assert elevated_error.verdict == "CONDITIONAL"


def test_simulated_unknown_host_gating(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    gate = CapabilityGate()
    # Act
    snapshot = gate.snapshot()
    # Assert
    assert snapshot.platform == "darwin"
    assert snapshot.backend == "unsupported"
    assert len(snapshot.records) == 0
    # Act & Assert
    for capability in Capability:
        # Act
        is_supported = gate.supports(capability)
        # Assert
        assert is_supported is False
        # Act
        with pytest.raises(CapabilityUnavailableError) as exc_info:
            gate.require(capability, "probe_op")
        # Assert
        error = exc_info.value
        assert isinstance(error, CapabilityUnavailableError)
        assert not isinstance(error, AttributeError)
        assert error.code == "TT-090"
        assert error.platform == "darwin"
        assert error.backend == "unsupported"
        assert error.operation == "probe_op"
        assert error.verdict == "BLOCKED"
        assert "unknown or omitted" in error.evidence


def test_simulated_linux_headless_host_gating(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    gate = CapabilityGate()
    # Act
    snapshot = gate.snapshot()
    # Assert
    assert snapshot.platform == "linux"
    assert snapshot.backend == "headless"
    assert len(snapshot.records) == 0
    # Act & Assert
    for capability in Capability:
        # Act
        is_supported = gate.supports(capability)
        # Assert
        assert is_supported is False
        # Act
        with pytest.raises(CapabilityUnavailableError) as exc_info:
            gate.require(capability, "headless_op")
        # Assert
        error = exc_info.value
        assert error.code == "TT-090"
        assert error.platform == "linux"
        assert error.backend == "headless"
        assert error.verdict == "BLOCKED"
        assert "unknown or omitted" in error.evidence


def test_simulated_host_error_attributes_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "win32")
    gate = CapabilityGate()
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        gate.require(Capability.FOCUS_WINDOW, "bring_to_front")
    # Assert
    caught_error = exc_info.value
    assert isinstance(caught_error, CapabilityUnavailableError)
    assert caught_error.code == "TT-090"
    assert caught_error.capability == Capability.FOCUS_WINDOW
    assert caught_error.platform == "windows"
    assert caught_error.backend == "gdi"
    assert caught_error.operation == "bring_to_front"
    assert caught_error.verdict == "CONDITIONAL"
    assert isinstance(caught_error.evidence, str) and len(caught_error.evidence) > 0
    assert "FOCUS_WINDOW" in str(caught_error)
    assert "windows" in str(caught_error)
    assert "gdi" in str(caught_error)
    assert "bring_to_front" in str(caught_error)
