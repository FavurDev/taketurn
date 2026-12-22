"""Harness runtime configuration and host-platform validation.

Resolves package-relative roots (``game_root`` and ``storage_root``), validates
the target platform against ``sys.platform``, and honours the
``FAVUR2048_GAME_PYTHON`` interpreter override.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from harness.errors import HarnessConfigError

ALLOWED_PLATFORMS: tuple[str, ...] = ("windows", "linux")
WINDOW_TITLE: str = "Favur 2048"
LAUNCH_TIMEOUT_S: float = 60.0
TEARDOWN_BUDGET_S: float = 10.0
GAME_PYTHON_ENV: str = "FAVUR2048_GAME_PYTHON"


@dataclass(frozen=True, kw_only=True)
class HarnessConfig:
    """Frozen configuration for a taketurn-demo harness run."""

    game_root: Path
    game_python: Path
    storage_root: Path
    window_title: str
    launch_timeout_s: float
    teardown_budget_s: float
    platform: str


def _derive_host_platform() -> str:
    """Map ``sys.platform`` to a supported harness platform name."""
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    raise HarnessConfigError(
        f"unsupported host platform: {sys.platform}",
        reason="unsupported_platform",
    )


def load_config(
    *,
    platform: str | None = None,
    storage_root: Path | str | None = None,
) -> HarnessConfig:
    """Resolve and validate the harness configuration for the current host.

    Args:
        platform: Optional explicit platform (``"windows"`` or ``"linux"``).
            When omitted, derived from ``sys.platform``.
        storage_root: Optional override for the TakeTurn storage root.
            Precedence: explicit argument, then the
            ``TAKETURN_STORAGE_ROOT`` environment variable, then
            ``<taketurn-demo>/.taketurn``.

    Returns:
        Frozen :class:`HarnessConfig` populated with resolved paths and defaults.

    Raises:
        HarnessConfigError: With reason ``unsupported_platform``,
            ``invalid_platform``, ``platform_mismatch``, or
            ``missing_interpreter``.
    """
    harness_dir = Path(__file__).resolve().parent
    demo_root = harness_dir.parent
    game_root = demo_root.parent

    host_platform = _derive_host_platform()
    if platform is None:
        resolved_platform = host_platform
    else:
        if platform not in ALLOWED_PLATFORMS:
            raise HarnessConfigError(
                f"unknown platform: {platform}",
                reason="invalid_platform",
            )
        if platform != host_platform:
            raise HarnessConfigError(
                f"platform {platform} does not match host {host_platform}",
                reason="platform_mismatch",
            )
        resolved_platform = platform

    override = os.environ.get(GAME_PYTHON_ENV, "")
    if override:
        candidate = Path(override)
        if not candidate.is_file():
            raise HarnessConfigError(
                f"game interpreter not found: {candidate}",
                reason="missing_interpreter",
            )
        game_python = candidate
    else:
        subdir = "Scripts/python.exe" if os.name == "nt" else "bin/python"
        game_python = game_root / ".venv-spike" / subdir

    if storage_root is not None:
        resolved_storage = Path(storage_root)
    else:
        env_storage = os.environ.get("TAKETURN_STORAGE_ROOT", "")
        resolved_storage = Path(env_storage) if env_storage else demo_root / ".taketurn"

    return HarnessConfig(
        game_root=game_root,
        game_python=game_python,
        storage_root=resolved_storage,
        window_title=WINDOW_TITLE,
        launch_timeout_s=LAUNCH_TIMEOUT_S,
        teardown_budget_s=TEARDOWN_BUDGET_S,
        platform=resolved_platform,
    )
