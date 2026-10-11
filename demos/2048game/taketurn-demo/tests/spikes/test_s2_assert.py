"""Phase 1 Sprint 1 Task 5 red-phase headless --assert suite (stub facade)."""

from __future__ import annotations

from pathlib import Path

import spikes.s2_blackbox_attach as s2


class StubFacade:
    """Stubbed public facade double; defaults are the pass path."""

    def __init__(self, **overrides: object) -> None:
        self.status: str = str(overrides.get("status", "completed"))
        self.focus_ok: bool = bool(overrides.get("focus_ok", True))
        self.matches_native: bool = bool(overrides.get("matches_native", True))
        self.changed: bool = bool(overrides.get("changed", True))
        self.recording_status: str = str(overrides.get("recording_status", "recorded"))
        self.interact_calls: int = 0
        self.deleted: list[str] = []
        self.evidence: dict = {}


def stub_facade(**overrides: object) -> StubFacade:
    """Build a StubFacade test double with pass-path defaults."""
    return StubFacade(**overrides)


def run_assert_with(stub: StubFacade) -> int:
    """Drive run_spike(assert_mode=True) against the stub; return exit code."""
    captured: dict = {}

    def evidence_writer(path: object, record: dict) -> Path:
        captured.update(record)
        stub.evidence = dict(record)
        return Path(str(path))

    code = s2.run_spike(
        platform="windows",
        assert_mode=True,
        launch_timeout=15.0,
        turn_factory=lambda **kw: stub,
        game_process_factory=lambda **kw: None,
        screenshot_loader=lambda p: None,
        evidence_writer=evidence_writer,
        still_exporter=lambda *a, **k: Path("docs/img/s2-windows.png"),
    )
    return int(code)


def test_1_pass_path_exits_zero() -> None:
    # Arrange
    stub = stub_facade()
    # Act
    code = run_assert_with(stub)
    # Assert
    assert code == 0


def test_2_unchanged_board_exits_nonzero_sp_e05() -> None:
    # Arrange
    stub = stub_facade(changed=False)
    # Act
    code = run_assert_with(stub)
    # Assert
    assert code != 0


def test_3_bounds_mismatch_exits_nonzero_sp_e03() -> None:
    # Arrange
    stub = stub_facade(matches_native=False)
    # Act
    code = run_assert_with(stub)
    # Assert
    assert code != 0


def test_4_failed_step_exits_nonzero() -> None:
    # Arrange
    stub = stub_facade(status="failed")
    # Act
    code = run_assert_with(stub)
    # Assert
    assert code != 0


def test_5_focus_refusal_retries_once_then_fails_sp_e04() -> None:
    # Arrange
    stub = stub_facade(focus_ok=False)
    # Act
    code = run_assert_with(stub)
    # Assert
    assert code != 0
    assert stub.interact_calls == 2


def test_6_missing_recording_is_frames_fallback_not_failed_sp_e12() -> None:
    # Arrange
    stub = stub_facade(recording_status="unavailable")
    # Act
    code = run_assert_with(stub)
    # Assert
    assert code == 0
    assert stub.evidence.get("recording_format") == "frames"


def test_7_failed_package_retained_never_deleted() -> None:
    # Arrange
    stub = stub_facade(status="failed")
    # Act
    run_assert_with(stub)
    # Assert
    assert stub.deleted == []
    assert "package_path" in stub.evidence


def test_8_evidence_record_carries_ac6_fields() -> None:
    # Arrange
    stub = stub_facade()
    # Act
    run_assert_with(stub)
    # Assert
    rec = stub.evidence
    assert "run_id" in rec
    assert "package_path" in rec
    assert "client_bounds" in rec
    assert "board_delta_ratio" in rec
    assert "recording_format" in rec
    assert "taketurn_version" in rec


def test_9_spike_header_is_line_1() -> None:
    # Arrange
    path = Path(s2.__file__).parent / "s2_blackbox_attach.py"
    # Act
    first = path.read_text(encoding="utf-8").splitlines()[0]
    # Assert
    assert first == "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"


def test_10_assert_off_does_not_gate() -> None:
    # Arrange
    stub = stub_facade(changed=False)
    # Act
    code = s2.run_spike(
        platform="windows",
        assert_mode=False,
        launch_timeout=15.0,
        turn_factory=lambda **kw: stub,
        game_process_factory=lambda **kw: None,
        screenshot_loader=lambda p: None,
        evidence_writer=lambda p, r: Path(str(p)),
        still_exporter=lambda *a, **k: Path("docs/img/s2-windows.png"),
    )
    # Assert
    assert int(code) == 0
