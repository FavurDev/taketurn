"""Root conftest (TD-604): bounded session-finish teardown, never blocks exit."""

# CHANGELOG:
# - Phase 10 Sprint 1 Task 2: wired ADR-007 skip-reason collection hook
#   (re-export pytest_collection_modifyitems from tests.gate.skip_reasons).

from __future__ import annotations

import sys
import threading
import warnings

import pytest
from _pytest.warning_types import PytestWarning

from tests.gate.skip_reasons import pytest_collection_modifyitems as pytest_collection_modifyitems


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Dump residual non-daemon threads without blocking interpreter exit.

    Args:
        session: Active pytest session for the completed run.
        exitstatus: Pytest exit status code for the completed run.
    """
    try:
        alive = [t for t in threading.enumerate() if t is not threading.current_thread()]
        lingering = [t for t in alive if not t.daemon and t.is_alive()]
        if lingering:
            details = ", ".join(
                sorted(f"{t.name} (target={getattr(t, '_target', None)!r})" for t in lingering)
            )
            warnings.warn(PytestWarning(f"TD-604: residual non-daemon threads: {details}"))
            print(f"TD-604: residual non-daemon threads: {details}", file=sys.stderr)
    except (OSError, RuntimeError) as exc:
        print(f"TD-604: teardown probe failed: {exc!r}", file=sys.stderr)
