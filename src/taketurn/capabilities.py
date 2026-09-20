"""Static Phase 1 capability evidence gate (ADR-205).

Leaf module: imports enum, os, sys, dataclasses, typing, and taketurn.errors only.
No live platform probing (host identification reads sys.platform and os.environ only).
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Capability/CapabilityRecord consumed by window adapter seam.

import enum
import os
import sys
from dataclasses import dataclass
from typing import Any, Callable, Literal, Mapping

from taketurn.errors import CapabilityUnavailableError


class _EvidenceTable(dict):  # type: ignore[type-arg]
    """Hashable dict so tests can use tables as mapping keys."""

    def __hash__(self) -> int:  # type: ignore[override]
        """Hash by identity so tables can serve as mapping keys."""
        return object.__hash__(self)

    def __setitem__(self, key: Any, value: Any) -> None:
        """Block mutation to keep module-level evidence tables immutable."""
        raise TypeError("Evidence table is immutable")

    def __delitem__(self, key: Any) -> None:
        """Block mutation to keep module-level evidence tables immutable."""
        raise TypeError("Evidence table is immutable")

    def pop(self, *args: Any, **kwargs: Any) -> Any:
        """Block mutation to keep module-level evidence tables immutable."""
        raise TypeError("Evidence table is immutable")

    def popitem(self) -> Any:
        """Block mutation to keep module-level evidence tables immutable."""
        raise TypeError("Evidence table is immutable")

    def clear(self) -> None:
        """Block mutation to keep module-level evidence tables immutable."""
        raise TypeError("Evidence table is immutable")

    def update(self, *args: Any, **kwargs: Any) -> None:
        """Block mutation to keep module-level evidence tables immutable."""
        raise TypeError("Evidence table is immutable")

    def setdefault(self, *args: Any, **kwargs: Any) -> Any:
        """Block mutation to keep module-level evidence tables immutable."""
        raise TypeError("Evidence table is immutable")


Verdict = Literal[
    "OK", "NEGATIVE_RESULT", "BLOCKED", "CONDITIONAL", "ENVIRONMENT_LIMITED"
]


class Capability(enum.Enum):
    """Discrete capability tokens covering the Phase 1 findings surface."""

    CAPTURE_GDI = "capture_gdi"
    CAPTURE_ACCELERATED = "capture_accelerated"
    ENUMERATE_WINDOWS = "enumerate_windows"
    FOCUS_WINDOW = "focus_window"
    ELEVATED_TARGET_INPUT = "elevated_target_input"
    INPUT_BASIC = "input_basic"


@dataclass(frozen=True)
class CapabilityRecord:
    """Static Phase 1 evidence record for a single capability.

    Args:
        capability: Capability described.
        available: Whether the capability is supported and usable.
        verdict: Preserved Phase 1 verdict vocabulary string.
        evidence: Verbatim evidence statement citing Phase 1 findings.
        source: Reference to Phase 1 artifact/probe report justifying verdict.
    """

    capability: Capability
    available: bool
    verdict: Verdict
    evidence: str
    source: str


@dataclass(frozen=True)
class CapabilitySnapshot:
    """Immutable capability mapping for a platform/backend pair.

    Args:
        platform: Host OS category.
        backend: Active subsystem/backend label.
        records: Immutable mapping of capabilities to records.
    """

    platform: str
    backend: str
    records: Mapping[Capability, CapabilityRecord]


def _build_windows_records() -> dict[Capability, CapabilityRecord]:
    """Build the Phase 1 Windows evidence records mapping."""
    return {
        Capability.CAPTURE_GDI: CapabilityRecord(
            Capability.CAPTURE_GDI,
            True,
            "OK",
            "GDI client-area capture functional on Windows (Sprint 2 Task 1)",
            "probes/windows/capture_gdi.py",
        ),
        Capability.CAPTURE_ACCELERATED: CapabilityRecord(
            Capability.CAPTURE_ACCELERATED,
            False,
            "NEGATIVE_RESULT",
            "Hardware-accelerated capture unavailable; closed negative result (Sprint 2 Task 2)",
            "probes/windows/capture_accelerated.py",
        ),
        Capability.ENUMERATE_WINDOWS: CapabilityRecord(
            Capability.ENUMERATE_WINDOWS,
            True,
            "OK",
            "Windows window enumeration and stable HWND identity functional (Sprint 1 Task 3)",
            "probes/windows/enumerate_windows.py",
        ),
        Capability.FOCUS_WINDOW: CapabilityRecord(
            Capability.FOCUS_WINDOW,
            False,
            "CONDITIONAL",
            "Focus window requires interactive desktop; unavailable in detached CI headless runs",
            "probes/windows/focus_and_input.py",
        ),
        Capability.ELEVATED_TARGET_INPUT: CapabilityRecord(
            Capability.ELEVATED_TARGET_INPUT,
            False,
            "CONDITIONAL",
            "UIPI blocks standard integrity input injection to elevated targets",
            "probes/windows/elevated_target.py",
        ),
        Capability.INPUT_BASIC: CapabilityRecord(
            Capability.INPUT_BASIC,
            True,
            "OK",
            "Basic keyboard and mouse input injection functional for matching integrity",
            "probes/windows/focus_and_input.py",
        ),
    }


def _build_linux_records() -> dict[Capability, CapabilityRecord]:
    """Build the Phase 1 Linux evidence records mapping."""
    return {
        Capability.ENUMERATE_WINDOWS: CapabilityRecord(
            Capability.ENUMERATE_WINDOWS,
            False,
            "BLOCKED",
            "Wayland enumeration unsupported; X11 only",
            "probes/linux/enumerate_windows.py",
        ),
        Capability.FOCUS_WINDOW: CapabilityRecord(
            Capability.FOCUS_WINDOW,
            False,
            "CONDITIONAL",
            "Focus window requires interactive desktop; unavailable in detached CI headless runs",
            "probes/linux/focus_and_input.py",
        ),
        Capability.CAPTURE_ACCELERATED: CapabilityRecord(
            Capability.CAPTURE_ACCELERATED,
            False,
            "NEGATIVE_RESULT",
            "Hardware-accelerated capture unavailable; closed negative result",
            "docs/phase-1-architecture.md",
        ),
        Capability.ELEVATED_TARGET_INPUT: CapabilityRecord(
            Capability.ELEVATED_TARGET_INPUT,
            False,
            "CONDITIONAL",
            "Root/privileged targets reject non-root input injection",
            "docs/phase-1-architecture.md",
        ),
    }


PHASE1_WINDOWS_EVIDENCE_TABLE: _EvidenceTable = _EvidenceTable(_build_windows_records())
PHASE1_LINUX_EVIDENCE_TABLE: _EvidenceTable = _EvidenceTable(_build_linux_records())


def _select_phase1_snapshot(platform_name: str, env: Mapping[str, str]) -> CapabilitySnapshot:
    """Select a static Phase 1 snapshot by host identification.

    Args:
        platform_name: Host platform string (e.g. sys.platform value).
        env: Environment mapping carrying DISPLAY/WAYLAND_DISPLAY.

    Returns:
        CapabilitySnapshot bound to an existing static evidence table or an honest empty fallback.
    """
    if platform_name == "win32":
        return CapabilitySnapshot(
            platform="windows",
            backend="gdi",
            records=PHASE1_WINDOWS_EVIDENCE_TABLE,
        )
    if platform_name.startswith("linux"):
        display = env.get("DISPLAY")
        wayland_display = env.get("WAYLAND_DISPLAY")
        has_display = display is not None and len(display.strip()) > 0
        has_wayland = wayland_display is not None and len(wayland_display.strip()) > 0
        if has_display:
            return CapabilitySnapshot(
                platform="linux",
                backend="x11",
                records=PHASE1_LINUX_EVIDENCE_TABLE,
            )
        if has_wayland:
            return CapabilitySnapshot(
                platform="linux",
                backend="wayland",
                records=PHASE1_LINUX_EVIDENCE_TABLE,
            )
        return CapabilitySnapshot(
            platform="linux",
            backend="headless",
            records=_EvidenceTable({}),
        )
    return CapabilitySnapshot(
        platform=platform_name,
        backend="unsupported",
        records=_EvidenceTable({}),
    )


def default_phase1_snapshot_provider() -> CapabilitySnapshot:
    """Return the host-identified static Phase 1 snapshot.

    Returns:
        CapabilitySnapshot selected among existing static evidence tables by host identification.
    """
    return _select_phase1_snapshot(sys.platform, os.environ)


class CapabilityGate:
    """Fail-fast gate over an injected static capability snapshot.

    Args:
        snapshot_provider: Callable returning a CapabilitySnapshot.
            Defaults to default_phase1_snapshot_provider.
    """

    def __init__(
        self, snapshot_provider: Callable[[], CapabilitySnapshot] | None = None
    ) -> None:
        """Initialise with an optional snapshot provider."""
        if snapshot_provider is None:
            self._provider: Callable[[], CapabilitySnapshot] = (
                default_phase1_snapshot_provider
            )
        else:
            self._provider = snapshot_provider

    def snapshot(self) -> CapabilitySnapshot:
        """Return the current snapshot, falling back to default on provider error.

        Returns:
            Current CapabilitySnapshot; never raises.
        """
        try:
            return self._provider()
        except Exception:
            try:
                return default_phase1_snapshot_provider()
            except Exception:
                return CapabilitySnapshot(
                    platform="unknown",
                    backend="fallback",
                    records=_EvidenceTable({}),
                )

    def supports(self, cap: Capability | Any) -> bool:
        """Check availability without raising.

        Args:
            cap: Capability token (or arbitrary invalid input).

        Returns:
            True if the capability is available, else False.
        """
        try:
            if not isinstance(cap, Capability):
                return False
            snap = self.snapshot()
            if cap in snap.records:
                return snap.records[cap].available
            return False
        except Exception:
            return False

    def require(self, cap: Capability, operation: str) -> None:
        """Require a capability, raising TT-090 before any side effect.

        Args:
            cap: Capability token required for the operation.
            operation: Operation label for diagnostics.

        Raises:
            CapabilityUnavailableError: If the capability is unavailable or unknown.
        """
        snap = self.snapshot()
        if cap not in snap.records:
            raise CapabilityUnavailableError(
                cap,
                snap.platform,
                snap.backend,
                operation,
                "BLOCKED",
                "Capability unknown or omitted from platform evidence table",
            )
        record = snap.records[cap]
        if not record.available:
            raise CapabilityUnavailableError(
                cap,
                snap.platform,
                snap.backend,
                operation,
                record.verdict,
                record.evidence,
            )
        return None
