"""Phase 1 Sprint 1 Task 5 round-5 pinning tests for still_path (red phase)."""

from __future__ import annotations

from pathlib import Path

import spikes.s2_blackbox_attach as s2


class _StubTurn:
    """Minimal in-process facade double using the stub fast-path."""

    def __init__(self) -> None:
        self.window = None
        self.changed = True
        self.focus_ok = True
        self.recording_status = "recorded"


def _run_with_platform(platform: str, captured: dict) -> int:
    def recording_exporter(*args: object, **kwargs: object) -> Path:
        out = Path(str(args[1] if len(args) > 1 else kwargs.get("out_path", "")))
        captured["out_path"] = out
        return out

    return int(
        s2.run_spike(
            platform=platform,
            assert_mode=False,
            launch_timeout=15.0,
            turn_factory=lambda **kw: _StubTurn(),
            game_process_factory=lambda **kw: None,
            screenshot_loader=lambda p: None,
            evidence_writer=lambda p, r: Path(str(p)),
            still_exporter=recording_exporter,
        )
    )


def test_still_path_windows_maps_to_s2_windows_png() -> None:
    # Arrange
    platform = "windows"
    # Act
    name = s2.still_path(platform)
    # Assert
    assert name == "s2-windows.png"


def test_still_path_linux_maps_to_s2_x11_png() -> None:
    # Arrange
    platform = "linux"
    # Act
    name = s2.still_path(platform)
    # Assert
    assert name == "s2-x11.png"


def test_still_path_unknown_platform_falls_back() -> None:
    # Arrange
    platform = "freebsd"
    # Act
    name = s2.still_path(platform)
    # Assert
    assert name == "s2-freebsd.png"


def test_still_path_is_used_by_run_spike() -> None:
    # Arrange
    source = Path(s2.__file__).read_text(encoding="utf-8")
    # Act
    body = source.split("def run_spike", 1)[1]
    idx = body.find("export_still(")
    call_site = body[idx : idx + 600]
    # Assert
    assert "still_path(platform)" in call_site
    assert "s2-windows.png" not in call_site


def test_run_spike_export_path_is_platform_scoped() -> None:
    # Arrange
    captured_linux: dict = {}
    captured_windows: dict = {}
    # Act
    _run_with_platform("linux", captured_linux)
    _run_with_platform("windows", captured_windows)
    # Assert
    linux_path = str(captured_linux["out_path"]).replace("\\", "/")
    windows_path = str(captured_windows["out_path"]).replace("\\", "/")
    assert linux_path.endswith("docs/img/s2-x11.png")
    assert not linux_path.endswith("s2-windows.png")
    assert windows_path.endswith("docs/img/s2-windows.png")
