"""D3D accelerated-capture refusal test (Sprint 4 Task 7, UT-4.20). RED phase."""

from __future__ import annotations

import os

import pytest

from tests.gui._require_desktop import _require_windows_interactive_desktop

pytestmark = [pytest.mark.gui, pytest.mark.d3d]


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


def test_accelerated_capture_refused_ut_4_20(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    from tests.gui.fixtures.direct3d_fixture import (
        AcceleratedSurfaceUnavailableError,
        Direct3DFixture,
    )

    fixture = Direct3DFixture(title="UT-4.20 D3D")
    try:
        fixture.start(timeout_sec=10.0)
    except AcceleratedSurfaceUnavailableError as exc:
        pytest.skip(f"ENVIRONMENT_LIMITED: accelerated surface unavailable: {exc}")
    try:
        import taketurn as tt_module

        from taketurn.errors import CapabilityUnavailableError
        from taketurn.window.adapters import select_adapter

        adapter_cls = select_adapter(platform_override="win32")  # type: ignore[call-arg]
        tt = tt_module.TakeTurn(storage_root=tmp_path, capabilities=_interactive_gate())
        # Act: explicit accelerated cap forces the ADR-306 refusal at attach time.
        try:
            session_id = tt.window.attach(
                platform="windows",
                pid=os.getpid(),
                handle=fixture.get_window_handle(),
                adapter=adapter_cls(),
                required_caps=frozenset(
                    {
                        "enumerate_windows",
                        "focus_window",
                        "capture_gdi",
                        "input_basic",
                        "capture_accelerated",
                    }
                ),
            )
        except CapabilityUnavailableError as exc:
            # Assert: refusal names capture_accelerated.
            assert "capture_accelerated" in str(exc)
            return
        try:
            observation = tt.observe.capture(session_id, label="ut-4-20", inline_bytes=True)
        except CapabilityUnavailableError as exc:
            # Assert: refusal names capture_accelerated.
            assert "capture_accelerated" in str(exc)
            return
        # Assert: any returned image is an ADR-306 violation.
        pytest.fail(
            f"ADR-306 violation: accelerated capture returned {observation!r} instead of refusing"
        )
    finally:
        fixture.stop(timeout_sec=10.0)
