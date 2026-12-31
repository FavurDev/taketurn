"""Headless TDD red-phase unit tests for FR-6 backend detection (taketurn.window.detect)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from taketurn.errors import CapabilityUnavailableError
from taketurn.window.adapters.selkies_cu import DEFAULT_CU_BASE_URL


@pytest.fixture(autouse=True)
def _no_real_desktop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the answers the same on a machine that is a Selkies desktop itself."""
    monkeypatch.setattr(
        "taketurn.window.adapters.selkies_desktop.DEFAULT_RUNTIME_DIR", str(tmp_path / "none")
    )


def _healthy_desktop(_env: dict[str, str]) -> dict[str, dict[str, Any]]:
    return {"framebuffer": {"ok": True, "critical": True, "width": 1920, "height": 1080}}


def test_detect_backend_picks_selkies_wayland_with_s0_env_and_reachable_cu_api() -> None:
    """S0 Wayland env plus reachable loopback CU API selects selkies-wayland."""
    # Arrange
    from taketurn.window import detect

    env = {
        "WAYLAND_DISPLAY": "wayland-0",
        "XDG_RUNTIME_DIR": "/nonexistent/xdg",
        "DISPLAY": ":0",
    }
    probed_urls: list[str] = []

    def fake_cu_probe(url: str) -> bool:
        probed_urls.append(url)
        return True

    # Act
    backend = detect.detect_backend(env=env, platform="linux", cu_probe=fake_cu_probe)

    # Assert
    assert backend == "selkies-wayland"
    assert probed_urls == [DEFAULT_CU_BASE_URL]


def test_detect_backend_picks_selkies_wayland_without_display_when_cu_reachable() -> None:
    """S0 Wayland env without DISPLAY still selects selkies-wayland when CU API is reachable."""
    # Arrange
    from taketurn.window import detect

    env = {
        "WAYLAND_DISPLAY": "wayland-0",
        "XDG_RUNTIME_DIR": "/nonexistent/xdg",
    }

    # Act
    backend = detect.detect_backend(env=env, platform="linux", cu_probe=lambda _url: True)

    # Assert
    assert backend == "selkies-wayland"


def test_detect_backend_picks_x11_when_only_display_is_set() -> None:
    """Linux host with only DISPLAY set selects x11 without probing the CU API."""
    # Arrange
    from taketurn.window import detect

    env = {"DISPLAY": ":1"}
    probed_urls: list[str] = []

    def fake_cu_probe(url: str) -> bool:
        probed_urls.append(url)
        return True

    # Act
    backend = detect.detect_backend(env=env, platform="linux", cu_probe=fake_cu_probe)

    # Assert
    assert backend == "x11"
    assert probed_urls == []


def test_detect_backend_falls_back_to_x11_when_cu_api_unreachable_and_display_set() -> None:
    """Wayland env with unreachable CU API and DISPLAY set falls back to x11."""
    # Arrange
    from taketurn.window import detect

    env = {
        "WAYLAND_DISPLAY": "wayland-0",
        "XDG_RUNTIME_DIR": "/nonexistent/xdg",
        "DISPLAY": ":0",
    }

    # Act
    backend = detect.detect_backend(env=env, platform="linux", cu_probe=lambda _url: False)

    # Assert
    assert backend == "x11"


def test_detect_backend_picks_windows_on_win32_host() -> None:
    """win32 host selects windows backend without probing the CU API."""
    # Arrange
    from taketurn.window import detect

    probed_urls: list[str] = []

    def fake_cu_probe(url: str) -> bool:
        probed_urls.append(url)
        return True

    # Act
    backend = detect.detect_backend(env={}, platform="win32", cu_probe=fake_cu_probe)

    # Assert
    assert backend == "windows"
    assert probed_urls == []


@pytest.mark.parametrize("capability_name", ["tap", "audio", "a11y"])
def test_run_doctor_reports_unsupported_capabilities_with_reason_on_selkies_wayland(
    capability_name: str,
) -> None:
    """On selkies-wayland, tap, audio, and a11y are reported unsupported with a non-empty reason."""
    # Arrange
    from taketurn.window import detect

    env = {
        "WAYLAND_DISPLAY": "wayland-0",
        "XDG_RUNTIME_DIR": "/nonexistent/xdg",
        "DISPLAY": ":0",
    }

    # Act
    report: dict[str, Any] = detect.run_doctor(
        env=env,
        platform="linux",
        cu_probe=lambda _url: True,
        desktop_probe=_healthy_desktop,
    )

    # Assert
    encoded = json.dumps(report)
    assert isinstance(encoded, str)
    assert report["backend"] == "selkies-wayland"
    assert report["ok"] is True
    capabilities = report["capabilities"]
    assert (
        capability_name in capabilities
    ), f"Missing capability {capability_name!r} in {capabilities!r}"
    entry = capabilities[capability_name]
    assert entry["supported"] is False
    assert isinstance(entry["reason"], str) and entry["reason"].strip() != ""


def test_select_adapter_auto_detects_selkies_wayland_without_platform_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """select_adapter returns SelkiesWaylandAdapter on Linux when detect_backend returns selkies-wayland."""
    # Arrange
    from taketurn.window import detect
    from taketurn.window.adapters import select_adapter
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    monkeypatch.setattr("taketurn.window.adapters.sys.platform", "linux")
    monkeypatch.setattr(detect, "detect_backend", lambda **_kwargs: "selkies-wayland")

    # Act
    adapter_cls = select_adapter()

    # Assert
    assert adapter_cls is SelkiesWaylandAdapter


def test_run_doctor_marks_selkies_wayland_as_experimental() -> None:
    """run_doctor marks selkies-wayland as experimental=True in its JSON-serializable report."""
    # Arrange
    from taketurn.window import detect

    env = {
        "WAYLAND_DISPLAY": "wayland-0",
        "XDG_RUNTIME_DIR": "/nonexistent/xdg",
        "DISPLAY": ":0",
    }

    # Act
    report: dict[str, Any] = detect.run_doctor(
        env=env,
        platform="linux",
        cu_probe=lambda _url: True,
        desktop_probe=_healthy_desktop,
    )

    # Assert
    assert report["backend"] == "selkies-wayland"
    assert "experimental" in report, f"Missing 'experimental' key in doctor report: {report!r}"
    assert report["experimental"] is True
    assert json.loads(json.dumps(report))["experimental"] is True


def test_run_doctor_marks_windows_as_not_experimental() -> None:
    """run_doctor marks windows as experimental=False in its JSON-serializable report."""
    # Arrange
    from taketurn.window import detect

    # Act
    report: dict[str, Any] = detect.run_doctor(
        env={},
        platform="win32",
        cu_probe=lambda _url: False,
    )

    # Assert
    assert report["backend"] == "windows"
    assert "experimental" in report, f"Missing 'experimental' key in doctor report: {report!r}"
    assert report["experimental"] is False
    assert json.loads(json.dumps(report))["experimental"] is False


def test_run_doctor_marks_x11_as_not_experimental() -> None:
    """run_doctor marks x11 as experimental=False in its JSON-serializable report."""
    # Arrange
    from taketurn.window import detect

    # Act
    report: dict[str, Any] = detect.run_doctor(
        env={"DISPLAY": ":1"},
        platform="linux",
        cu_probe=lambda _url: False,
    )

    # Assert
    assert report["backend"] == "x11"
    assert "experimental" in report, f"Missing 'experimental' key in doctor report: {report!r}"
    assert report["experimental"] is False
    assert json.loads(json.dumps(report))["experimental"] is False


# --- a Selkies desktop is never driven through X11 ------------------------------------------------


def _selkies_env(tmp_path: Path, **more: str) -> dict[str, str]:
    runtime = tmp_path / "run"
    runtime.mkdir()
    (runtime / "labwc.sock").touch()
    return {"XDG_RUNTIME_DIR": str(runtime), "DISPLAY": ":1", **more}


def test_the_control_socket_alone_shows_that_this_is_a_selkies_desktop(tmp_path: Path) -> None:
    from taketurn.window import detect

    env = _selkies_env(tmp_path)
    assert (
        detect.detect_backend(env=env, platform="linux", cu_probe=lambda _url: False)
        == "selkies-wayland"
    )


def test_the_x11_mode_of_the_same_image_still_uses_x11(tmp_path: Path) -> None:
    from taketurn.window import detect

    env = _selkies_env(tmp_path, PIXELFLUX_WAYLAND="false")
    assert detect.detect_backend(env=env, platform="linux", cu_probe=lambda _url: False) == "x11"


def test_an_unreachable_selkies_desktop_is_unknown_and_never_x11() -> None:
    from taketurn.window import detect

    env = {"PIXELFLUX_WAYLAND": "true", "DISPLAY": ":0"}
    assert (
        detect.detect_backend(env=env, platform="linux", cu_probe=lambda _url: False) == "unknown"
    )
    report = detect.run_doctor(env=env, platform="linux", cu_probe=lambda _url: False)
    assert report["ok"] is False
    assert "X11 is not used instead" in report["probes"]["desktop"]["detail"]


def test_select_adapter_refuses_instead_of_falling_back(monkeypatch: pytest.MonkeyPatch) -> None:
    from taketurn.window import detect
    from taketurn.window.adapters import select_adapter

    monkeypatch.setattr("taketurn.window.adapters.sys.platform", "linux")
    monkeypatch.setattr(detect, "_default_cu_probe", lambda _url: False, raising=False)
    monkeypatch.setattr(detect, "detect_backend", lambda **_kwargs: "unknown")
    monkeypatch.setenv("PIXELFLUX_WAYLAND", "true")
    with pytest.raises(CapabilityUnavailableError) as caught:
        select_adapter()
    assert "X11 backend is not used instead" in str(caught.value)
    assert "doctor" in caught.value.recovery_hint


def test_the_doctor_adds_the_contract_and_the_size_of_the_real_picture(tmp_path: Path) -> None:
    from taketurn.window import detect

    report = detect.run_doctor(
        env=_selkies_env(tmp_path),
        platform="linux",
        cu_probe=lambda _url: True,
        desktop_probe=_healthy_desktop,
    )
    assert report["probes"]["framebuffer"]["width"] == 1920
    assert report["contract"]["schema"] == "taketurn.selkies-contract/1"
    assert report["capabilities"]["a11y_env"]["supported"] is True
    json.dumps(report)
