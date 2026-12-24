"""Headless TDD red-phase unit tests for FR-6 backend detection (taketurn.window.detect)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from taketurn.window.adapters.selkies_cu import DEFAULT_CU_BASE_URL


def test_detect_backend_picks_selkies_wayland_with_s0_env_and_reachable_cu_api() -> None:
    """S0 Wayland env plus reachable loopback CU API selects selkies-wayland."""
    # Arrange
    from taketurn.window import detect

    env = {
        "WAYLAND_DISPLAY": "wayland-0",
        "XDG_RUNTIME_DIR": "/config/.XDG",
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
        "XDG_RUNTIME_DIR": "/config/.XDG",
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
        "XDG_RUNTIME_DIR": "/config/.XDG",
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
        "XDG_RUNTIME_DIR": "/config/.XDG",
        "DISPLAY": ":0",
    }

    # Act
    report: dict[str, Any] = detect.run_doctor(
        env=env,
        platform="linux",
        cu_probe=lambda _url: True,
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
