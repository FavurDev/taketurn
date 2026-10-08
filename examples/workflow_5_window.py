"""Workflow 5: facade-only window input and observation example."""

# CHANGELOG:
# - Phase 4 Sprint 3 Task 4: Rewrote facade-only; vendored adapter double removed (55ea3a4).
# - Phase 5 Sprint 2: Demo-window responsiveness/watchdog hardening for M2 evidence run (M2).
# - Phase 10 Sprint 1 Task 3: defect-class remediation (D-1/D-8/D-10/D-11/D-26 group).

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


def validate_target_input(raw_text: str) -> tuple[bool, str]:
    """Validate target input text.

    Args:
        raw_text: Raw entry text.

    Returns:
        Tuple of (is_valid, error_message).
    """
    if raw_text.strip() == "":
        return (False, "Input cannot be empty")
    return (True, "")


def _build_demo_ui(root: Any) -> tuple[Any, Any, Any]:
    """Build the interactive demo widgets on root.

    Args:
        root: Tk root window to build widgets on.

    Returns:
        Tuple of (entry_widget, action_button, status_label).
    """
    import tkinter

    root.configure(bg="#f5f5f5")
    root.geometry("400x320")
    header = tkinter.Frame(root, bg="#f5f5f5")
    header.pack(fill="x", padx=16, pady=(12, 6))
    title_lbl = tkinter.Label(
        header,
        text="TakeTurn Automation Demo",
        font=("Segoe UI", 12, "bold"),
        bg="#f5f5f5",
        fg="#111111",
    )
    title_lbl.pack(anchor="w")
    input_box = tkinter.LabelFrame(
        root,
        text="Target Input",
        font=("Segoe UI", 9, "bold"),
        bg="#f5f5f5",
        fg="#222222",
        padx=8,
        pady=6,
    )
    input_box.pack(fill="x", padx=16, pady=4)
    title_label = tkinter.Label(
        input_box, text="Target Window Title:", font=("Segoe UI", 9), bg="#f5f5f5", fg="#222222"
    )
    title_label.pack(side="left", padx=(0, 4))
    entry_widget = tkinter.Entry(input_box, width=28, font=("Segoe UI", 9))
    entry_widget.pack(side="left")
    error_lbl = tkinter.Label(input_box, text="", font=("Segoe UI", 8), bg="#f5f5f5", fg="#B00020")
    error_lbl.pack(side="left", padx=8)
    try:
        entry_widget.focus_set()
    except Exception:
        pass
    btn_frame = tkinter.Frame(root, bg="#f5f5f5")
    btn_frame.pack(fill="x", padx=16, pady=8)
    action_btn = tkinter.Button(
        btn_frame,
        text="Primary Action",
        font=("Segoe UI", 9, "bold"),
        bg="#005a9c",
        fg="#ffffff",
        padx=12,
        pady=4,
    )
    action_btn.pack(side="left")
    status_box = tkinter.LabelFrame(
        root, text="In-Window Status", font=("Segoe UI", 8), bg="#f5f5f5", fg="#555555"
    )
    status_box.pack(fill="both", expand=True, padx=16, pady=(4, 12))
    status_lbl = tkinter.Label(
        status_box,
        text="Status: Ready",
        font=("Segoe UI", 9),
        bg="#f5f5f5",
        fg="#003366",
        wraplength=350,
        justify="left",
    )
    status_lbl.pack(anchor="w", padx=8, pady=6)

    def _on_click() -> None:
        entry_text = entry_widget.get()
        is_valid, err_msg = validate_target_input(entry_text)
        if not is_valid:
            error_lbl.config(text=err_msg)
            status_lbl.config(text="Status: Validation Error - " + err_msg)
            pump_events(root, duration_sec=0.01)
            return
        error_lbl.config(text="")
        action_btn.config(state="disabled")
        try:
            status_lbl.config(text="Status: Primary Button Clicked")
            pump_events(root, duration_sec=0.01)
        finally:
            action_btn.config(state="normal")
            pump_events(root, duration_sec=0.01)

    action_btn.configure(command=_on_click)
    return (entry_widget, action_btn, status_lbl)


def _set_ui_status(status_lbl: Any, root: Any, msg: str) -> None:
    """Update the in-window status label and flush UI events.

    Args:
        status_lbl: Status label widget to update.
        root: Tk root window to pump events for.
        msg: Status message suffix (prefixed with "Status: ").
    """
    status_lbl.config(text="Status: " + msg)
    pump_events(root, duration_sec=0.01)


def main() -> int:
    """Run workflow 5 against an ephemeral storage root."""
    import tkinter

    title = _demo_title()
    root: Any = tkinter.Tk()
    root.title(title)
    entry_widget, action_btn, status_lbl = _build_demo_ui(root)
    root.update()
    watchdog = _arm_watchdog(root)
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            storage_path: Path = Path(temp_dir)
            client: TakeTurn = TakeTurn(storage_root=storage_path)
            print("[WORKFLOW 5] TakeTurn facade initialized")
            _set_ui_status(status_lbl, root, "Facade initialized")
            pump_events(root)
            candidates = client.window.find_windows(title_contains=title)
            print(f"[WORKFLOW 5] Discovered {len(candidates)} candidate window(s)")
            if len(candidates) != 1:
                print(f"Expected exactly 1 window titled {title!r}, found {len(candidates)}")
                return 2
            pump_events(root)
            # IMPLEMENTATION DECISION: default-caps attach relies on process
            # ownership (the demo window shares this process pid), so the facade
            # derives a safe default that omits focus_window and no TT-090 fires
            # at birth. Rationale: the static Phase 1 table marks FOCUS_WINDOW
            # unavailable for detached runs, yet this demo owns a live window and
            # exercises focus explicitly below. Alternatives: required_caps=frozenset().
            session_id = client.window.attach_window(title_contains=title)
            print(f"[WORKFLOW 5] Attached session for window target: {session_id}")
            print(
                f"[WORKFLOW 5] Window bound to session: handle={candidates[0].handle}, "
                f"pid={candidates[0].process_id}"
            )
            _set_ui_status(status_lbl, root, "Session attached: " + str(session_id[:12]) + "...")
            focused = client.window.focus(session_id=session_id)
            print(f"[WORKFLOW 5] Window focus acquired: {focused}")
            _set_ui_status(status_lbl, root, "Window focus acquired: " + str(focused))
            entry_widget.focus_set()
            pump_events(root)
            timing: OperationTiming = OperationTiming(before_ms=10, after_ms=10)
            client.window.type(
                session_id=session_id, text="TakeTurn automation demo", timing=timing
            )
            _set_ui_status(status_lbl, root, "Typed: 'TakeTurn automation demo'")
            pump_events(root)
            client.window.click(session_id=session_id, at="center", button="left")
            _set_ui_status(status_lbl, root, "Clicked center (primary action)")
            pump_events(root)
            observation = client.observe.capture(
                session_id=session_id, label="obs1", inline_bytes=True
            )
            pump_events(root)
            print(
                f"[WORKFLOW 5] Captured observation: {observation.observation_id} "
                f"(size: {observation.client_bounds.width}x{observation.client_bounds.height})"
            )
            _set_ui_status(
                status_lbl, root, "Captured observation: " + str(observation.observation_id[:12])
            )
            sequence_builder = client.interact(session_id)
            sequence_builder.window.click(
                at={
                    "x": observation.client_bounds.width // 2,
                    "y": observation.client_bounds.height // 2,
                }
            )
            sequence_interaction = sequence_builder.run()
            sequence_result = client.execute(sequence_interaction)
            print(f"Sequence result.status: {sequence_result.status}")
            print(f"Sequence failing_operation_id: {sequence_result.failing_operation_id}")
            for step in sequence_result.steps:
                print(f"Step {step.operation_id} status: {step.status}")
            _set_ui_status(status_lbl, root, "Sequence executed: " + str(sequence_result.status))
            pump_events(root)
            close_report = client.window.close(session_id=session_id)
            print(f"[WORKFLOW 5] Session closed: already_closed={close_report.already_closed}")
            _set_ui_status(status_lbl, root, "Session closed cleanly")
            client.shutdown()
    finally:
        watchdog.cancel()
        root.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
