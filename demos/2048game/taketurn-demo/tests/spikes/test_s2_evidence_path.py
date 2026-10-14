"""Phase 1 Sprint 1 Task 6 R6 repair red-phase pins for the evidence filename seam."""

from __future__ import annotations

from pathlib import Path

import pytest

import spikes.s2_blackbox_attach as s2


class _StubTurn:
    """Minimal in-process facade double using the stub fast-path."""

    def __init__(self) -> None:
        self.window = None
        self.changed = True
        self.focus_ok = True
        self.recording_status = "recorded"


def test_evidence_filename_defaults_to_platform_json() -> None:
    # Arrange
    platform = "linux"
    evidence_name = None
    # Act
    name = s2.evidence_filename(platform, evidence_name)
    # Assert
    assert name == "s2_linux.json"


def test_evidence_filename_honors_explicit_override() -> None:
    # Arrange
    platform = "linux"
    evidence_name = "s2_x11.json"
    # Act
    name = s2.evidence_filename(platform, evidence_name)
    # Assert
    assert name == "s2_x11.json"


def test_evidence_filename_empty_override_is_default() -> None:
    # Arrange
    platform = "windows"
    evidence_name = ""
    # Act
    name = s2.evidence_filename(platform, evidence_name)
    # Assert
    assert name == "s2_windows.json"


def test_parse_args_evidence_name_default_and_override() -> None:
    # Arrange
    argv_default = ["--platform", "linux", "--assert"]
    # Act
    args = s2.parse_args(argv_default)
    # Assert
    assert args.evidence_name is None
    # Arrange
    argv_override = ["--platform", "linux", "--evidence-name", "s2_x11.json"]
    # Act
    args = s2.parse_args(argv_override)
    # Assert
    assert args.evidence_name == "s2_x11.json"


def test_parse_args_rejects_path_traversal_evidence_name() -> None:
    # Arrange
    argv = ["--platform", "linux", "--evidence-name", "../evil.json"]
    # Act
    default_args = s2.parse_args(["--platform", "linux"])
    # Assert
    assert default_args.evidence_name is None
    with pytest.raises(SystemExit):
        s2.parse_args(argv)


def test_run_spike_writes_overridden_evidence_filename() -> None:
    # Arrange
    captured: dict = {}

    def capturing_writer(path: object, record: object) -> Path:
        captured["path"] = str(path)
        return Path(str(path))

    def still_exporter(*args: object, **kwargs: object) -> Path:
        out = Path(str(args[1] if len(args) > 1 else kwargs.get("out_path", "")))
        return out

    # Act
    s2.run_spike(
        platform="linux",
        assert_mode=False,
        launch_timeout=15.0,
        turn_factory=lambda **kw: _StubTurn(),
        game_process_factory=lambda **kw: None,
        screenshot_loader=lambda p: None,
        evidence_writer=capturing_writer,
        still_exporter=still_exporter,
        evidence_name="s2_x11.json",
    )
    # Assert
    assert str(captured["path"]).replace("\\", "/").endswith("spikes/out/s2_x11.json")
