"""Workflow 1: uninstrumented GUI session lifecycle example.

Runs headlessly against a scripted FakeWindowAdapter topology through the
public TakeTurn facade only (no private imports, no test doubles).
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from taketurn import TakeTurn
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.models import Bounds, CoordinateSpace, Size, WindowInfo


def _scripted_adapter() -> FakeWindowAdapter:
    """Build a scripted adapter with one visible window."""
    from taketurn.window.adapters.base import BoundsPair

    info = WindowInfo(
        handle="w_main",
        process_id=1001,
        process_name="example.exe",
        title="Example App",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    bounds = BoundsPair(
        client=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
        window=Bounds(x=10, y=30, width=820, height=630, space=CoordinateSpace.SCREEN),
    )
    adapter = FakeWindowAdapter()
    adapter.add_window(info, bounds)
    return adapter


def main() -> int:
    """Run workflow 1 against an ephemeral storage root."""
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        print("[WORKFLOW 1] TakeTurn facade initialized")
        try:
            adapter = _scripted_adapter()
            windows = client.window.find_windows(title_contains="Example", adapter=adapter)
            print(f"[WORKFLOW 1] Discovered {len(windows)} window(s)")
            session_id = client.window.attach_window(
                title_contains="Example",
                adapter=adapter,
                assume_ownership=True,
            )
            print(f"[WORKFLOW 1] Session created with ID: {session_id}")
            focused = client.window.focus(session_id)
            print(f"[WORKFLOW 1] Window focus acquired: {focused}")
            client.window.type(session_id, "hello")
            client.window.click(session_id, at={"x": 50, "y": 50})
            print("[WORKFLOW 1] Executed timed action: SUCCESS")
            observation = client.observe.capture(session_id, label="post_input")
            print(f"[WORKFLOW 1] Captured observation {observation.observation_id}")
            close_report = client.sessions.close(session_id)
            print(f"[WORKFLOW 1] Session closed. already_closed={close_report.already_closed}")
        finally:
            client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
