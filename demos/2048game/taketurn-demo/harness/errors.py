"""Typed error hierarchy for the taketurn-demo harness package.

Every harness failure carries a short machine-readable ``reason`` string so
callers and ``run_script`` can classify failures without string matching.
"""

from __future__ import annotations


class HarnessError(Exception):
    """Base exception for all harness failures, carrying a machine-readable reason."""

    def __init__(self, message: str, *, reason: str) -> None:
        """Initialise the error with a human-readable message and reason code.

        Args:
            message: Human-readable failure description.
            reason: Short machine-readable reason identifier.
        """
        self.reason = reason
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
