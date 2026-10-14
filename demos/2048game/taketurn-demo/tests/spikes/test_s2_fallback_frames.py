"""SP-E12 fallback_frames evidence pin (headless, stub facade)."""

from __future__ import annotations

from pathlib import Path

import spikes.s2_blackbox_attach as s2
from tests.spikes.test_s2_assert import stub_facade


def _run(stub: object) -> int:
    def evidence_writer(path: object, record: dict) -> Path:
        stub.evidence = dict(record)  # type: ignore[attr-defined]
        return Path(str(path))

    return int(
        s2.run_spike(
            platform="windows",
            assert_mode=True,
            launch_timeout=15.0,
            turn_factory=lambda **kw: stub,
            game_process_factory=lambda **kw: None,
            screenshot_loader=lambda p: None,
            evidence_writer=evidence_writer,
            still_exporter=lambda *a, **k: Path("docs/img/s2-windows.png"),
        )
    )


def test_fallback_frames_true_on_sp_e12() -> None:
    # Arrange
    stub = stub_facade(recording_status="unavailable")
    # Act
    code = _run(stub)
    # Assert
    assert code == 0
    assert stub.evidence.get("fallback_frames") is True
    assert stub.evidence.get("recording_format") == "frames"


def test_fallback_frames_absent_on_video_success() -> None:
    # Arrange
    stub = stub_facade(recording_status="recorded")
    # Act
    code = _run(stub)
    # Assert
    assert code == 0
    assert "fallback_frames" not in stub.evidence
