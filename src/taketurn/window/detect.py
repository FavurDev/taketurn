"""FR-6 environment-based backend detection and doctor diagnostics."""

from __future__ import annotations

import os
import socket
import sys
from collections.abc import Callable, Mapping
from typing import Any, cast
from urllib.parse import urlparse

from taketurn.window.adapters.selkies_cu import DEFAULT_CU_BASE_URL
from taketurn.window.adapters.selkies_desktop import find_marker

__all__ = [
    "DEFAULT_CU_PROBE_TIMEOUT_S",
    "detect_backend",
    "run_doctor",
    "selkies_refusal",
]

SELKIES_BACKEND = "selkies-wayland"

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


def _capabilities_for_backend(backend: str, env: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """Return capability support entries with reasons for a detected backend."""
    if backend == SELKIES_BACKEND:
        from taketurn.window.adapters.selkies_wayland import capability_contract, desktop_has_labwc

        refused = {
            item["capability"]: {
                "supported": False,
                "reason": item["reason"],
                "recovery": item["recovery"],
            }
            for item in cast(
                "list[dict[str, str]]", capability_contract(desktop_has_labwc(env))["unsupported"]
            )
        }
        return {
            "capture": {"supported": True, "reason": "Pixels from the desktop's own compositor"},
            "input": {
                "supported": True,
                "reason": "Virtual keyboard and pointer, checked at the window that receives them",
            },
            "tap": refused["recording_tap"],
            "audio": refused["audio"],
            "a11y": refused["accessibility_tree"],
            "a11y_env": {
                "supported": True,
                "reason": "Accessibility settings for a program, applied only when it starts",
            },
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


def _switched_off(env: Mapping[str, str]) -> bool:
    return env.get("PIXELFLUX_WAYLAND", "").strip().lower() in {"0", "false", "no"}


def _control_socket(env: Mapping[str, str]) -> str | None:
    """Return the socket that shows a Selkies desktop, if there is one."""
    found = None if _switched_off(env) else find_marker(env)
    return None if found is None else str(found)


def selkies_refusal(env: Mapping[str, str] | None = None) -> str | None:
    """Return why a Selkies desktop is here but cannot be used, or None when none is here.

    Its Xwayland answers like any X server. The X11 backend would seem to work there, without any
    of the checks that keep two applications apart. So it is never used as a second choice.
    """
    resolved = os.environ if env is None else env
    if resolved.get("PIXELFLUX_WAYLAND", "").strip().lower() in {"1", "true", "yes"}:
        found = "PIXELFLUX_WAYLAND says that this is a Selkies Wayland desktop"
        if _control_socket(resolved) is None:
            found += ", and it has neither labwc.sock nor a selkies-display socket"
        return found
    path = _control_socket(resolved)
    return None if path is None else f"{path} belongs to a Selkies Wayland desktop"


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
        One of ``"windows"``, ``"selkies-wayland"``, ``"x11"``, or ``"unknown"``. A Selkies
        Wayland desktop that cannot be used is ``"unknown"``, never ``"x11"``.
    """
    resolved_env = os.environ if env is None else env
    resolved_platform = sys.platform if platform is None else platform
    probe = _default_cu_probe if cu_probe is None else cu_probe

    if resolved_platform == "win32":
        return "windows"
    if resolved_platform.startswith("linux"):
        if _control_socket(resolved_env) is not None:
            return SELKIES_BACKEND
        if _has_selkies_wayland_env(resolved_env) and probe(DEFAULT_CU_BASE_URL):
            return SELKIES_BACKEND
        if selkies_refusal(resolved_env) is not None:
            return "unknown"
        display = resolved_env.get("DISPLAY", "").strip()
        if display:
            return "x11"
    return "unknown"


def run_doctor(
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
    cu_probe: Callable[[str], bool] | None = None,
    desktop_probe: Callable[[dict[str, str]], dict[str, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Run backend detection, capability reporting, and critical environment probes.

    Args:
        env: Environment mapping to inspect (defaults to ``os.environ``).
        platform: Platform identifier override (defaults to ``sys.platform``).
        cu_probe: Callable taking the CU API base URL and returning True if reachable.
        desktop_probe: Callable that looks at the Selkies desktop itself and returns the probes.

    Returns:
        JSON-serializable dictionary with ``backend``, ``experimental``, ``ok``,
        ``capabilities``, ``probes``, and on Selkies Wayland the ``contract`` of the backend.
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

        backend = detect_backend(resolved_env, platform=resolved_platform, cu_probe=probe)
        if backend == SELKIES_BACKEND:
            if wayland_display and xdg_runtime_dir:
                env_detail = f"WAYLAND_DISPLAY={wayland_display}, XDG_RUNTIME_DIR={xdg_runtime_dir}"
            elif resolved_env.get("PIXELFLUX_WAYLAND", "").strip():
                env_detail = f"PIXELFLUX_WAYLAND={resolved_env['PIXELFLUX_WAYLAND'].strip()}"
            else:
                env_detail = f"found by {_control_socket(resolved_env)}"
            probes["wayland_env"] = {"ok": True, "critical": True, "detail": env_detail}
            if desktop_probe is None:
                from taketurn.window.adapters.selkies_doctor import inspect_desktop

                desktop_probe = inspect_desktop
            probes.update(desktop_probe(dict(resolved_env)))
        elif backend == "x11":
            probes["x11_display"] = {
                "ok": True,
                "critical": True,
                "detail": f"DISPLAY={display}",
            }
        if backend == "unknown":
            refusal = selkies_refusal(resolved_env)
            if refusal is not None:
                probes["desktop"] = {
                    "ok": False,
                    "critical": True,
                    "detail": f"{refusal}, but it cannot be reached. X11 is not used instead.",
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
    report: dict[str, Any] = {
        "backend": backend,
        "experimental": backend == SELKIES_BACKEND,
        "ok": ok,
        "capabilities": _capabilities_for_backend(backend, resolved_env),
        "probes": probes,
    }
    if backend == SELKIES_BACKEND:
        from taketurn.window.adapters.selkies_wayland import capability_contract, desktop_has_labwc

        report["contract"] = capability_contract(desktop_has_labwc(resolved_env))
    return report
