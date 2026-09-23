"""ADR-304 target-key helpers for the window session target.

# CHANGELOG:
# - Phase 4 Sprint 3 Task 5: Moved verbatim from window/target.py (move-only split).
"""

from __future__ import annotations

from taketurn.window.models import Bounds


def format_window_target_key(platform: str, pid: int, handle: str) -> str:
    """Format an ADR-304 window target key string.

    Args:
        platform: Platform name ('win32', 'linux', etc.).
        pid: Process identifier (positive int).
        handle: Platform window handle string.

    Returns:
        Formatted target key 'window:{platform}:{pid}:{handle}'.

    Raises:
        ValueError: If platform/handle are empty or pid is not positive.
    """

    if not isinstance(platform, str) or not platform:
        raise ValueError("platform must be a non-empty string")

    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ValueError("pid must be a positive integer")

    if not isinstance(handle, str) or not handle:
        raise ValueError("handle must be a non-empty string")

    return "window:" + platform + ":" + str(pid) + ":" + handle


def parse_window_target_key(target_key: str) -> tuple[str, int, str]:
    """Parse an ADR-304 window target key into components.

    Args:
        target_key: String in format 'window:{platform}:{pid}:{handle}'.

    Returns:
        Tuple of (platform, pid, handle).

    Raises:
        ValueError: If target_key does not match the ADR-304 schema.
    """

    if not isinstance(target_key, str) or not target_key:
        raise ValueError("target_key must be a non-empty string")

    parts = target_key.split(":")

    if len(parts) != 4:
        raise ValueError(
            "target_key must have format 'window:{platform}:{pid}:{handle}', got " + target_key
        )

    if parts[0] != "window":
        raise ValueError("target_key prefix must be 'window', got " + parts[0])

    _, platform, raw_pid, handle = parts

    if not platform:
        raise ValueError("target_key platform must not be empty")

    try:
        pid = int(raw_pid)

    except ValueError:
        raise ValueError("target_key pid must be an integer, got " + raw_pid) from None

    if pid <= 0:
        raise ValueError("target_key pid must be positive, got " + str(pid))

    if not handle:
        raise ValueError("target_key handle must not be empty")

    return (platform, pid, handle)


def _bounds_to_dict(bounds: Bounds) -> dict[str, object]:
    """Convert Bounds to a plain mapping."""

    return {
        "x": bounds.x,
        "y": bounds.y,
        "width": bounds.width,
        "height": bounds.height,
        "space": bounds.space.value,
    }
