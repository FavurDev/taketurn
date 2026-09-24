"""TTIC listener integration suite — scope-note placeholder (Phase 5 Sprint 3 Task 3).

The listener integration suite is out of scope for Task 3, which covers
registration, token, and version handling at the unit level
(tests/unit/test_ttic_handshake.py). This module reserves the
tests/integration/test_ttic_listener.py path so the File Changes table in
registry://pseudocode/phase_5_sprint_3_task_3_code.md is honoured without
introducing a fake passing suite. A later task implements the live listener
tests; until then the single test below skips honestly with its reason.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(
    reason="Listener integration suite deferred to a later Task 3 follow-up; placeholder only."
)
def test_ttic_listener_integration_deferred() -> None:
    """Placeholder: no listener integration coverage in this task."""
