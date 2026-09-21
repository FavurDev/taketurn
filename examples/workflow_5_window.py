"""Workflow 5: facade-only window input and observation example."""

from __future__ import annotations

import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from taketurn import OperationTiming, TakeTurn
from taketurn.window.models import (
    Bounds,
    CapturedImage,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)


@dataclass(frozen=True)
class _BoundsPair:
    """Client/window bounds pair mirroring the adapter seam shape."""

    client: Bounds
    window: Bounds


@dataclass(frozen=True)
class _CapabilityProfile:
    """Minimal capability profile exposing platform/backend/records."""

    platform: str
    backend: str
    records: dict[Any, Any]


class InMemoryWindowAdapterDouble:
    """In-memory headless adapter double conforming to WindowPlatformAdapter."""

    def __init__(self) -> None:
        self._handle: str = "win_demo_001"

    def capability_profile(self) -> Any:
        """Return the adapter honesty profile."""
        return _CapabilityProfile(platform="windows", backend="fake", records={})

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """List the single scripted window matching the selector."""
        info = WindowInfo(
            handle=self._handle,
            process_id=1001,
            process_name="demo_app",
            title="Demo Window",
            client_size=Size(width=800, height=600),
            is_visible=True,
            is_minimized=False,
        )
        if selector is None:
            return [info]
        if selector.handle is not None and selector.handle != self._handle:
            return []
        if selector.process_id is not None and selector.process_id != 1001:
            return []
        if selector.title_contains is not None and selector.title_contains not in (
            info.title or ""
        ):
            return []
        if selector.process_name is not None and selector.process_name != info.process_name:
            return []
        return [info]

    def get_bounds(self, handle: str) -> Any:
        """Return client/window bounds for the scripted handle."""
        _ = handle
        return _BoundsPair(
            client=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
            window=Bounds(x=10, y=30, width=820, height=630, space=CoordinateSpace.SCREEN),
        )

    def is_alive(self, handle: str) -> bool:
        """Report handle liveness."""
        return handle == self._handle

    def is_renderable(self, handle: str) -> bool:
        """Report render readiness."""
        return handle == self._handle

    def focus_once(self, handle: str) -> bool:
        """Attempt focus exactly once."""
        return handle == self._handle

    def send_key(self, handle: str, key: str, action: object) -> None:
        """Send one key action."""
        _ = (handle, key, action)
        return None

    def send_pointer(
        self,
        handle: str,
        point: object,
        action: object,
        button: str | None = None,
        scroll_delta: int = 0,
    ) -> None:
        """Send one pointer action."""
        _ = (handle, point, action, button, scroll_delta)
        return None

    def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
        """Synthesize a non-uniform gradient client-area capture."""
        _ = region
        width = 800
        height = 600
        stride = width * 4
        seed = sum(ord(c) for c in handle) + width * 31 + height * 17
        # IMPLEMENTATION DECISION: gradient ((seed+i)%255)+1 mirrors FakeWindowAdapter
        # NORMAL mode. Rationale: every byte nonzero so observer black-frame gate
        # (_is_black_frame: all bytes zero) never fires. Alternatives: random bytes
        # (non-repeatable), solid nonzero (risks uniform-frame heuristics).
        pixels = bytes(((seed + i) % 255) + 1 for i in range(width * height * 4))
        return CapturedImage(
            width=width,
            height=height,
            stride=stride,
            pixel_format="BGRA32",
            pixels=pixels,
            backend="fake",
            captured_at_ms=1000,
            cost_ms=1.5,
        )

    def dpi_scale(self, handle: str) -> float:
        """Return DPI scale."""
        _ = handle
        return 1.0

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return the owning monitor."""
        _ = handle
        return MonitorInfo(
            monitor_id="m0",
            bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
            dpi_scale=1.0,
            is_primary=True,
        )

    def desired_error_type(self) -> type[Exception]:
        """Return the base error class desired by this adapter backend."""
        return Exception

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Spawn a derived error class combining adapter and origin types."""
        return type(f"WindowAdapterError_{origin_type.__name__}", (Exception,), {})


def main() -> int:
    """Run workflow 5 against an ephemeral storage root."""
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_path: Path = Path(temp_dir)
        client: TakeTurn = TakeTurn(storage_root=storage_path)
        print("[WORKFLOW 5] TakeTurn facade initialized")
        adapter: InMemoryWindowAdapterDouble = InMemoryWindowAdapterDouble()
        session_id = client.window.attach(
            platform="windows",
            pid=1001,
            handle="win_demo_001",
            adapter=adapter,
        )
        print(f"[WORKFLOW 5] Attached session for window target: {session_id}")
        binding = client.window.bind(session_id=session_id, selector={"handle": "win_demo_001"})
        print(
            f"[WORKFLOW 5] Window bound to session: handle={binding.handle}, pid={binding.process_id}"
        )
        focused = client.window.focus(session_id=session_id)
        print(f"[WORKFLOW 5] Window focus acquired: {focused}")
        timing: OperationTiming = OperationTiming(before_ms=10, after_ms=10)
        client.window.type(session_id=session_id, text="TakeTurn automation demo", timing=timing)
        print("[WORKFLOW 5] Dispatched typed text to target window")
        client.window.click(session_id=session_id, at={"x": 120, "y": 80}, button="left")
        observation = client.observe.capture(
            session_id=session_id, label="demo_initial_state", inline_bytes=True
        )
        print(
            f"[WORKFLOW 5] Captured observation: {observation.observation_id} "
            f"(size: {observation.client_bounds.width}x{observation.client_bounds.height})"
        )
        close_report = client.window.close(session_id=session_id)
        print(f"[WORKFLOW 5] Session closed: already_closed={close_report.already_closed}")
        client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
