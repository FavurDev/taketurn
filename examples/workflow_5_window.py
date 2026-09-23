"""Workflow 5: facade-only window input and observation example."""

# CHANGELOG:
# - Phase 4 Sprint 3 Task 4: Rewrote facade-only; vendored adapter double removed (55ea3a4).

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

from taketurn import OperationTiming, TakeTurn

_DEMO_TITLE = "TakeTurn Demo Window"


def main() -> int:
    """Run workflow 5 against an ephemeral storage root."""
    import tkinter

    root: Any = tkinter.Tk()
    root.title(_DEMO_TITLE)
    root.geometry("400x300")
    root.update()
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            storage_path: Path = Path(temp_dir)
            client: TakeTurn = TakeTurn(storage_root=storage_path)
            print("[WORKFLOW 5] TakeTurn facade initialized")
            candidates = client.window.find_windows(title_contains="TakeTurn Demo")
            print(f"[WORKFLOW 5] Discovered {len(candidates)} candidate window(s)")
            # IMPLEMENTATION DECISION: required_caps=frozenset() opts out of birth-time
            # focus gating. Rationale: the static Phase 1 table marks FOCUS_WINDOW
            # unavailable for detached runs, yet this demo owns a live window and
            # exercises focus explicitly below. Alternatives: omit (TT-090 at birth).
            session_id = client.window.attach_window(
                title_contains="TakeTurn Demo", required_caps=frozenset()
            )
            print(f"[WORKFLOW 5] Attached session for window target: {session_id}")
            print(
                f"[WORKFLOW 5] Window bound to session: handle={candidates[0].handle}, "
                f"pid={candidates[0].process_id}"
            )
            focused = client.window.focus(session_id=session_id)
            print(f"[WORKFLOW 5] Window focus acquired: {focused}")
            timing: OperationTiming = OperationTiming(before_ms=10, after_ms=10)
            client.window.type(
                session_id=session_id, text="TakeTurn automation demo", timing=timing
            )
            client.window.click(session_id=session_id, at={"x": 100, "y": 100}, button="left")
            observation = client.observe.capture(
                session_id=session_id, label="obs1", inline_bytes=True
            )
            print(
                f"[WORKFLOW 5] Captured observation: {observation.observation_id} "
                f"(size: {observation.client_bounds.width}x{observation.client_bounds.height})"
            )
            close_report = client.window.close(session_id=session_id)
            print(f"[WORKFLOW 5] Session closed: already_closed={close_report.already_closed}")
            client.shutdown()
    finally:
        root.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
