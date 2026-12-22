"""Typed error hierarchy for the taketurn-demo harness package.

Every harness failure carries a short machine-readable ``reason`` string so
callers and ``run_script`` can classify failures without string matching.
"""

from __future__ import annotations


class HarnessError(Exception):
    """Base exception for all harness failures, carrying a machine-readable reason."""

    def __init__(self, message: str, *, reason: str, tt_code: str | None = None) -> None:
        """Initialise the error with a human-readable message, reason code, and optional TT code.

        Args:
            message: Human-readable failure description.
            reason: Short machine-readable reason identifier.
            tt_code: Optional TakeTurn error code (e.g. ``"TT-145"``).
        """
        self.reason = reason
        self.tt_code = tt_code
        super().__init__(message)


class HarnessConfigError(HarnessError):
    """Failure resolving or validating harness configuration."""


class HarnessBuildError(HarnessError):
    """Failure building or verifying the game environment."""


class LaunchError(HarnessError):
    """Failure spawning or waiting for the game child process."""


class PortLineError(HarnessError):
    """Malformed ``MCP_PORT=`` readiness line emitted by the game child."""


class AttachError(HarnessError):
    """Failure discovering or attaching to the game window."""


class InstrumentError(HarnessError):
    """Failure binding or invoking an instrumentation provider."""


CAT_ERROR_SLUGS: tuple[tuple[str, str], ...] = (
    ("CAT-01", "unknown_clip"),
    ("CAT-02", "run_not_found"),
    ("CAT-03", "run_not_passed_unlabelled"),
    ("CAT-04", "frame_missing"),
    ("CAT-05", "containment_escape"),
    ("CAT-06", "hash_mismatch"),
    ("CAT-07", "raw_exists"),
    ("CAT-08", "no_screenshots"),
    ("CAT-09", "unfittable_frame_count"),
    ("CAT-10", "media_dependency_missing"),
    ("CAT-11", "size_budget"),
    ("CAT-12", "export_output"),
    ("CAT-13", "duration_out_of_window"),
    ("CAT-14", "probe_failed"),
    ("CAT-15", "source_unreadable"),
    ("CAT-16", "export_input"),
)


class CatalogueError(HarnessError):
    """Failure in the Phase 7 clip-catalogue pipeline.

    ``reason`` is drawn from the closed CAT-01..CAT-16 slug vocabulary in
    :data:`CAT_ERROR_SLUGS`. Optional context fields ``clip_id``, ``run_id``,
    and ``tt_code`` carry structured diagnostic identifiers when available.
    """

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        clip_id: str | None = None,
        run_id: str | None = None,
        tt_code: str | None = None,
    ) -> None:
        """Initialise the catalogue error with message, reason, and optional context.

        Args:
            message: Human-readable failure description.
            reason: Machine-readable CAT-01..CAT-16 reason slug.
            clip_id: Optional two-digit clip identifier (e.g. ``"03"``).
            run_id: Optional TakeTurn run identifier (e.g. ``"run_..."``).
            tt_code: Optional TakeTurn error code (e.g. ``"TT-137"``).
        """
        self.clip_id = clip_id
        self.run_id = run_id
        super().__init__(message, reason=reason, tt_code=tt_code)
