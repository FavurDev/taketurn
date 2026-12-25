"""FR-6 environment-based backend detection and doctor diagnostics."""

from __future__ import annotations

import os
import socket
import sys
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlparse

from taketurn.window.adapters.selkies_cu import DEFAULT_CU_BASE_URL

__all__ = [
    "DEFAULT_CU_PROBE_TIMEOUT_S",
    "detect_backend",
    "run_doctor",
]

DEFAULT_CU_PROBE_TIMEOUT_S: float = 0.5


def _default_cu_probe(url: str) -> bool:
    """Check whether the Selkies Computer Use API host/port accepts a TCP connection.

    Args:
        url: Base URL of the Selkies Computer Use API.

    Returns:
        True when a bounded TCP connection succeeds within DEFAULT_CU_PROBE_TIMEOUT_S,
        False otherwise.
    """
    parsed = urlparse(url)
    host = parsed.hostname
    if not host:
        return False
    port = parsed.port
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    try:
        with socket.create_connection((host, port), timeout=DEFAULT_CU_PROBE_TIMEOUT_S):
            return True
    except OSError:
        return False


def _capabilities_for_backend(backend: str) -> dict[str, dict[str, Any]]:
    """Return capability support entries with reasons for a detected backend."""
    if backend == "selkies-wayland":
        return {
            "capture": {"supported": True, "reason": "Selkies Computer Use API screenshot"},
            "input": {"supported": True, "reason": "Selkies Computer Use API input"},
            "tap": {"supported": False, "reason": "Deferred to 1.1 (Owner Directive D1)"},
            "audio": {"supported": False, "reason": "Deferred to 1.1 (Owner Directive D1)"},
            "a11y": {"supported": False, "reason": "Deferred to 1.1 (Owner Directive D1)"},
        }
    if backend == "windows":
        return {
            "capture": {"supported": True, "reason": "Windows Win32 GDI/PrintWindow capture"},
            "input": {"supported": True, "reason": "Windows Win32 SendInput"},
            "tap": {"supported": False, "reason": "Not supported on Windows backend"},
            "audio": {"supported": False, "reason": "Not supported on Windows backend"},
            "a11y": {"supported": False, "reason": "Not supported on Windows backend"},
        }
    if backend == "x11":
        return {
            "capture": {"supported": True, "reason": "Linux X11 XGetImage capture"},
            "input": {"supported": True, "reason": "Linux X11 XTest input"},
            "tap": {"supported": False, "reason": "Not supported on X11 backend"},
            "audio": {"supported": False, "reason": "Not supported on X11 backend"},
            "a11y": {"supported": False, "reason": "Not supported on X11 backend"},
        }
    return {
        "capture": {"supported": False, "reason": "Unsupported or undetected backend"},
        "input": {"supported": False, "reason": "Unsupported or undetected backend"},
        "tap": {"supported": False, "reason": "Unsupported or undetected backend"},
        "audio": {"supported": False, "reason": "Unsupported or undetected backend"},
        "a11y": {"supported": False, "reason": "Unsupported or undetected backend"},
    }


def _has_selkies_wayland_env(env: Mapping[str, str]) -> bool:
    """Return True when the environment indicates a Selkies Wayland session."""
    wayland_display = env.get("WAYLAND_DISPLAY", "").strip()
    xdg_runtime_dir = env.get("XDG_RUNTIME_DIR", "").strip()
    if wayland_display and xdg_runtime_dir:
        return True
    return env.get("PIXELFLUX_WAYLAND", "").strip().lower() in {"1", "true", "yes"}


def detect_backend(
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
    cu_probe: Callable[[str], bool] | None = None,
) -> str:
    """Detect the active window backend from host platform and environment.

    Args:
        env: Environment mapping to inspect (defaults to ``os.environ``).
        platform: Platform identifier override (defaults to ``sys.platform``).
        cu_probe: Callable taking the CU API base URL and returning True if reachable.
            Defaults to a bounded TCP connect probe.

    Returns:
        One of ``"windows"``, ``"selkies-wayland"``, ``"x11"``, or ``"unknown"``.
    """
    resolved_env = os.environ if env is None else env
    resolved_platform = sys.platform if platform is None else platform
    probe = _default_cu_probe if cu_probe is None else cu_probe

    if resolved_platform == "win32":
        return "windows"
    if resolved_platform.startswith("linux"):
        if _has_selkies_wayland_env(resolved_env) and probe(DEFAULT_CU_BASE_URL):
            return "selkies-wayland"
        display = resolved_env.get("DISPLAY", "").strip()
        if display:
            return "x11"
    return "unknown"


def run_doctor(
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
    cu_probe: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Run backend detection, capability reporting, and critical environment probes.

    Args:
        env: Environment mapping to inspect (defaults to ``os.environ``).
        platform: Platform identifier override (defaults to ``sys.platform``).
        cu_probe: Callable taking the CU API base URL and returning True if reachable.

    Returns:
        JSON-serializable dictionary with ``backend``, ``experimental``, ``ok``,
        ``capabilities``, and ``probes``.
    """
    resolved_env = os.environ if env is None else env
    resolved_platform = sys.platform if platform is None else platform
    probe = _default_cu_probe if cu_probe is None else cu_probe

    probes: dict[str, dict[str, Any]] = {}
    backend = "unknown"

    if resolved_platform == "win32":
        backend = "windows"
        probes["platform"] = {
            "ok": True,
            "critical": True,
            "detail": "win32 host detected",
        }
    elif resolved_platform.startswith("linux"):
        wayland_display = resolved_env.get("WAYLAND_DISPLAY", "").strip()
        xdg_runtime_dir = resolved_env.get("XDG_RUNTIME_DIR", "").strip()
        display = resolved_env.get("DISPLAY", "").strip()

        cu_reachable: bool | None = None
        if _has_selkies_wayland_env(resolved_env):
            cu_reachable = bool(probe(DEFAULT_CU_BASE_URL))
            if cu_reachable:
                backend = "selkies-wayland"
                if wayland_display and xdg_runtime_dir:
                    env_detail = (
                        f"WAYLAND_DISPLAY={wayland_display}, XDG_RUNTIME_DIR={xdg_runtime_dir}"
                    )
                else:
                    env_detail = (
                        f"PIXELFLUX_WAYLAND={resolved_env.get('PIXELFLUX_WAYLAND', '').strip()}"
                    )
                probes["wayland_env"] = {
                    "ok": True,
                    "critical": True,
                    "detail": env_detail,
                }
                probes["cu_api"] = {
                    "ok": True,
                    "critical": True,
                    "detail": f"{DEFAULT_CU_BASE_URL} reachable",
                }
        if backend == "unknown" and display:
            backend = "x11"
            probes["x11_display"] = {
                "ok": True,
                "critical": True,
                "detail": f"DISPLAY={display}",
            }
        if backend == "unknown":
            if cu_reachable is False:
                probes["cu_api"] = {
                    "ok": False,
                    "critical": True,
                    "detail": f"{DEFAULT_CU_BASE_URL} unreachable",
                }
            probes["backend"] = {
                "ok": False,
                "critical": True,
                "detail": f"No supported Linux display backend detected for platform={resolved_platform!r}",
            }
    else:
        probes["backend"] = {
            "ok": False,
            "critical": True,
            "detail": f"Unsupported platform {resolved_platform!r}",
        }

    ok = backend != "unknown" and all(entry["ok"] for entry in probes.values() if entry["critical"])
    return {
        "backend": backend,
        "experimental": backend == "selkies-wayland",
        "ok": ok,
        "capabilities": _capabilities_for_backend(backend),
        "probes": probes,
    }
