"""Bounded git subprocess seam for the taketurn-demo harness (ADR-612).

Routes all git CLI invocations in ``harness/`` and ``scripts/`` through a
single timeout-bounded helper that kills hung children, redacts secret-bearing
arguments from timeout messages, and raises typed :class:`HarnessError`
subtypes. Stdlib only.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from harness.errors import HarnessError

_LOGGER = logging.getLogger("harness.gitcmd")
_SECRET_KEY_FRAGMENTS = (
    "token",
    "secret",
    "password",
    "authorization",
    "http.extraheader",
)


class GitTimeoutError(HarnessError):
    """Raised when a git subprocess exceeds its wall-clock timeout."""

    def __init__(self, message: str, *, argv: Sequence[str]) -> None:
        """Initialise the timeout error with a message and redacted argv.

        Args:
            message: Human-readable timeout description containing redacted argv.
            argv: Redacted command-line argument sequence.
        """
        self.argv: tuple[str, ...] = tuple(argv)
        super().__init__(message, reason="git_timeout")


class GitMissingError(HarnessError):
    """Raised when the git executable cannot be located on PATH."""

    def __init__(self, message: str) -> None:
        """Initialise the missing-git error.

        Args:
            message: Human-readable description of the missing executable.
        """
        super().__init__(message, reason="git_missing")


def _redact_argv(argv: Sequence[str]) -> tuple[str, ...]:
    """Redact secret-bearing tokens from a git argv sequence.

    Args:
        argv: Raw command-line tokens.

    Returns:
        Tuple of tokens with sensitive values replaced by ``***``.
    """
    redacted: list[str] = []
    for token in argv:
        if "=" in token:
            key, _sep, _value = token.partition("=")
            has_eq = True
        else:
            key = token
            has_eq = False
        lower_key = key.lower()
        if any(fragment in lower_key for fragment in _SECRET_KEY_FRAGMENTS):
            redacted.append(f"{key}=***" if has_eq else "***")
        else:
            redacted.append(token)
    return tuple(redacted)


def run_git(
    args: Sequence[str],
    *,
    cwd: Path,
    timeout_s: float = 30.0,
    runner: Callable[..., Any] = subprocess.run,
) -> subprocess.CompletedProcess[str]:
    """Execute a git command with a bounded timeout and typed error mapping.

    Args:
        args: Full command argv (e.g. ``["git", "status", "--porcelain"]``).
        cwd: Working directory for the git subprocess.
        timeout_s: Wall-clock timeout in seconds. Defaults to ``30.0``.
        runner: Injectable subprocess runner seam. Defaults to
            :func:`subprocess.run`.

    Returns:
        :class:`subprocess.CompletedProcess` with decoded stdout/stderr.
        Non-zero exit codes are returned unchanged without raising.

    Raises:
        GitTimeoutError: If ``runner`` raises :class:`subprocess.TimeoutExpired`.
        GitMissingError: If ``runner`` raises :class:`FileNotFoundError`.
    """
    argv_list = list(args)
    try:
        completed: subprocess.CompletedProcess[str] = runner(
            argv_list,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            shell=False,
            timeout=timeout_s,
        )
        return completed
    except subprocess.TimeoutExpired as exc:
        process = getattr(exc, "process", None)
        if process is not None and callable(getattr(process, "kill", None)):
            try:
                process.kill()
            except Exception:
                # Best-effort kill; subprocess.run already kills and reaps the child.
                _LOGGER.debug("best-effort kill failed after git timeout", exc_info=True)
        redacted = _redact_argv(argv_list)
        raise GitTimeoutError(
            f"git timed out after {timeout_s}s: argv={list(redacted)!r}",
            argv=redacted,
        ) from exc
    except FileNotFoundError as exc:
        raise GitMissingError(f"git executable not found: {exc}") from exc
