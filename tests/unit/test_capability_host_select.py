"""Host-selection unit tests for CapabilityGate default provider (TEST 5-11).

Simulated hosts via monkeypatch only; zero real platform calls.
"""

from __future__ import annotations

import sys

import pytest

import taketurn.capabilities as cap_module
from taketurn.capabilities import (
    PHASE1_LINUX_EVIDENCE_TABLE,
    PHASE1_WINDOWS_EVIDENCE_TABLE,
    Capability,
    CapabilityGate,
    CapabilitySnapshot,
    default_phase1_snapshot_provider,
)


def test_select_host_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "win32")
    # Act
    snapshot = default_phase1_snapshot_provider()
    # Assert
    assert snapshot.platform == "windows"
    assert snapshot.backend == "gdi"
    assert snapshot.records is PHASE1_WINDOWS_EVIDENCE_TABLE
    assert snapshot.records[Capability.CAPTURE_GDI].available is True


def test_select_host_linux_x11(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    # Act
    snapshot = default_phase1_snapshot_provider()
    # Assert
    assert snapshot.platform == "linux"
    assert snapshot.backend == "x11"
    assert snapshot.records is PHASE1_LINUX_EVIDENCE_TABLE


def test_select_host_linux_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    # Act
    snapshot = default_phase1_snapshot_provider()
    # Assert
    assert snapshot.platform == "linux"
    assert snapshot.backend == "wayland"
    assert snapshot.records is PHASE1_LINUX_EVIDENCE_TABLE
    assert snapshot.records[Capability.ENUMERATE_WINDOWS].available is False
    assert snapshot.records[Capability.ENUMERATE_WINDOWS].verdict == "BLOCKED"


def test_select_host_linux_headless(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    # Act
    snapshot = default_phase1_snapshot_provider()
    # Assert
    assert snapshot.platform == "linux"
    assert snapshot.backend == "headless"
    assert len(snapshot.records) == 0


def test_select_host_unsupported_darwin(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "darwin")
    # Act
    snapshot = default_phase1_snapshot_provider()
    # Assert
    assert str(snapshot.platform) == "darwin"
    assert snapshot.backend == "unsupported"
    assert len(snapshot.records) == 0


def test_explicit_provider_injection_bypasses_host_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    dummy_snapshot = CapabilitySnapshot(platform="custom", backend="test", records={})
    monkeypatch.setattr(sys, "platform", "win32")
    gate = CapabilityGate(snapshot_provider=lambda: dummy_snapshot)
    # Act
    snap = gate.snapshot()
    # Assert
    assert snap is dummy_snapshot
    assert str(snap.platform) == "custom"
    assert snap.backend == "test"


def test_gate_snapshot_fallback_no_dishonest_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    def _boom() -> CapabilitySnapshot:
        raise RuntimeError("provider failure")

    monkeypatch.setattr(sys, "platform", "darwin")
    gate = CapabilityGate(snapshot_provider=_boom)
    # Act
    snap = gate.snapshot()
    # Assert
    assert str(snap.platform) == "darwin"
    assert snap.backend == "unsupported"
    assert str(snap.platform) != "windows"
    assert cap_module.PHASE1_WINDOWS_EVIDENCE_TABLE is not snap.records
