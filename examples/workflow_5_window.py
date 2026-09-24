"""Workflow 5: facade-only window input and observation example."""

# CHANGELOG:
# - Phase 4 Sprint 3 Task 4: Rewrote facade-only; vendored adapter double removed (55ea3a4).
# - Phase 5 Sprint 2: Demo-window responsiveness/watchdog hardening for M2 evidence run (M2).

from __future__ import annotations

import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from taketurn import OperationTiming, TakeTurn

_DEMO_TITLE_BASE = "TakeTurn Demo Window"
_WATCHDOG_SEC = 120.0


def _demo_title() -> str:
    """Return a per-process unique demo window title.

    Uniqueness prevents cross-run interference: concurrent or stale demo
    windows from other processes never match this run's lookup filter, so
    the example always attaches to the window it created.
    """
    return f"{_DEMO_TITLE_BASE} pid={os.getpid()}"


def _arm_watchdog(root: Any) -> threading.Timer:
    """Arm a daemon watchdog guaranteeing bounded process lifetime.

    If the TakeTurn operations below ever block indefinitely (e.g. against
    a stale window owned by another process), the watchdog destroys the
    root window and hard-exits before the caller's subprocess timeout.
    """

    def _expire() -> None:
        try:
            root.destroy()
        except Exception:
            pass
        # Hard-exit via public API only (examples must not touch private
        # module members): os.kill with a termination code terminates the
        # current process on both Windows (TerminateProcess) and POSIX.
        os.kill(os.getpid(), 2)

    timer = threading.Timer(_WATCHDOG_SEC, _expire)
    timer.daemon = True
    timer.start()
    return timer


def pump_events(root: Any, duration_sec: float = 0.05, step_ms: int = 10) -> None:
    """Pump pending Tk events for a bounded duration without blocking.

    Args:
        root: Tk root window to pump events for.
        duration_sec: Maximum total pump time in seconds.
        step_ms: Per-iteration update quantum in milliseconds.
    """
    import time

    deadline = time.monotonic() + duration_sec
    while time.monotonic() < deadline:
        try:
            root.update()
        except Exception:
            break
        time.sleep(step_ms / 1000.0)


def main() -> int:
    """Run workflow 5 against an ephemeral storage root."""
    import tkinter

    title = _demo_title()
    root: Any = tkinter.Tk()
    root.title(title)
    root.geometry("400x300")
    root.update()
    watchdog = _arm_watchdog(root)
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            storage_path: Path = Path(temp_dir)
            client: TakeTurn = TakeTurn(storage_root=storage_path)
            print("[WORKFLOW 5] TakeTurn facade initialized")
            pump_events(root)
            candidates = client.window.find_windows(title_contains=title)
            print(f"[WORKFLOW 5] Discovered {len(candidates)} candidate window(s)")
            if len(candidates) != 1:
                print(f"Expected exactly 1 window titled {title!r}, found {len(candidates)}")
                return 2
            pump_events(root)
            # IMPLEMENTATION DECISION: required_caps=frozenset() opts out of birth-time
            # focus gating. Rationale: the static Phase 1 table marks FOCUS_WINDOW
            # unavailable for detached runs, yet this demo owns a live window and
            # exercises focus explicitly below. Alternatives: omit (TT-090 at birth).
            session_id = client.window.attach_window(
                title_contains=title, required_caps=frozenset()
            )
            print(f"[WORKFLOW 5] Attached session for window target: {session_id}")
            print(
                f"[WORKFLOW 5] Window bound to session: handle={candidates[0].handle}, "
                f"pid={candidates[0].process_id}"
            )
            focused = client.window.focus(session_id=session_id)
            print(f"[WORKFLOW 5] Window focus acquired: {focused}")
            pump_events(root)
            timing: OperationTiming = OperationTiming(before_ms=10, after_ms=10)
            client.window.type(
                session_id=session_id, text="TakeTurn automation demo", timing=timing
            )
            pump_events(root)
            client.window.click(session_id=session_id, at={"x": 100, "y": 100}, button="left")
            pump_events(root)
            observation = client.observe.capture(
                session_id=session_id, label="obs1", inline_bytes=True
            )
            pump_events(root)
            print(
                f"[WORKFLOW 5] Captured observation: {observation.observation_id} "
                f"(size: {observation.client_bounds.width}x{observation.client_bounds.height})"
            )
            close_report = client.window.close(session_id=session_id)
            print(f"[WORKFLOW 5] Session closed: already_closed={close_report.already_closed}")
            client.shutdown()
    finally:
        watchdog.cancel()
        root.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
