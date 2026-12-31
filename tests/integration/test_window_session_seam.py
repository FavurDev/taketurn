"""Session-seam serialization integration suite (Phase 3 Sprint 2 Task 7, red phase).

Proves UT-2.15 (same-window strictly non-overlapping recorded intervals) and
UT-2.16 (different-window overlapping recorded intervals) across concurrent
sessions, plus an AST source-inspection test proving serialization routes
exclusively through the shipped Phase 2 ConcurrencyCoordinator.target_lock.

Headless: all dispatch flows through FakeWindowAdapter; interval assertions
read only FakeDispatchRecord.timestamp with zero sleeps or wall-clock timing.
"""

from __future__ import annotations

import asyncio
import ast
from pathlib import Path
from typing import TypedDict

from taketurn.artifacts import StorageManager
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.session import ResourceLedger, SessionRegistry
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.control import WindowController
from taketurn.window.held_input import HeldInputTracker
from taketurn.window.management import WindowManagementService
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)
from taketurn.window.registry import WindowRegistry
from taketurn.window.target import WindowSessionTarget, format_window_target_key
from tests.fixtures.manual_clock import ManualClock

_SEAM_PID = 100
_SEAM_HANDLE_A = "100"
_SEAM_HANDLE_B = "120"
_SEAM_PLATFORM = "windows"


class _SeamEnv(TypedDict):
    """Isolated collaborators for one session-seam integration test."""

    runtime: AsyncRuntime
    coordinator: ConcurrencyCoordinator
    adapter: FakeWindowAdapter
    registry: WindowRegistry
    management: WindowManagementService
    tracker: HeldInputTracker
    controller: WindowController
    sessions: SessionRegistry


def _seam_info(handle: str, title: str) -> WindowInfo:
    """Build a scripted window identity snapshot for the fake topology."""
    return WindowInfo(
        handle=handle,
        process_id=_SEAM_PID,
        process_name="seam_proc",
        title=title,
        client_size=Size(width=100, height=100),
        is_visible=True,
        is_minimized=False,
    )


def _seam_bounds() -> BoundsPair:
    """Build client/window bounds for a scripted seam window."""
    client = Bounds(x=0, y=0, width=100, height=100, space=CoordinateSpace.CLIENT)
    window = Bounds(x=0, y=0, width=120, height=130, space=CoordinateSpace.SCREEN)
    return BoundsPair(client=client, window=window)


def _seam_monitor() -> MonitorInfo:
    """Build the default monitor for a scripted seam window."""
    return MonitorInfo(
        monitor_id="m0",
        bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _make_session_seam_environment(tmp_path: Path) -> _SeamEnv:
    """Construct an isolated harness sharing one runtime and coordinator."""
    runtime = AsyncRuntime()
    coordinator = ConcurrencyCoordinator()
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter)
    clock = ManualClock(current_ms=1000)
    management = WindowManagementService(registry=registry, adapter=adapter, clock=clock)
    tracker = HeldInputTracker(ledger=ResourceLedger())
    controller = WindowController(
        registry=registry, management=management, tracker=tracker, adapter=adapter, clock=clock
    )
    sessions = SessionRegistry(
        storage_manager=StorageManager(tmp_path), runtime=runtime, coordinator=coordinator
    )
    return {
        "runtime": runtime,
        "coordinator": coordinator,
        "adapter": adapter,
        "registry": registry,
        "management": management,
        "tracker": tracker,
        "controller": controller,
        "sessions": sessions,
    }


def test_same_window_operations_execute_strictly_non_overlapping(tmp_path: Path) -> None:
    """Prove UT-2.15: same-window concurrent ops record disjoint intervals."""
    # Arrange
    env = _make_session_seam_environment(tmp_path)
    runtime = env["runtime"]
    coordinator = env["coordinator"]
    adapter = env["adapter"]
    registry = env["registry"]
    sessions = env["sessions"]
    try:
        adapter.add_window(
            _seam_info(_SEAM_HANDLE_A, "Shared Target"), _seam_bounds(), monitor=_seam_monitor()
        )
        sid_a = SessionId("ses_seam_a")
        sid_b = SessionId("ses_seam_b")
        target_a = WindowSessionTarget(
            session_id=sid_a,
            platform=_SEAM_PLATFORM,
            pid=_SEAM_PID,
            handle=_SEAM_HANDLE_A,
            registry=registry,
            adapter=adapter,
        )
        target_b = WindowSessionTarget(
            session_id=sid_b,
            platform=_SEAM_PLATFORM,
            pid=_SEAM_PID,
            handle=_SEAM_HANDLE_A,
            registry=registry,
            adapter=adapter,
        )
        assert target_a.target_key() == target_b.target_key()
        assert target_a.target_key() == format_window_target_key(
            _SEAM_PLATFORM, _SEAM_PID, _SEAM_HANDLE_A
        )
        registry.bind(sid_a, WindowSelector(handle=_SEAM_HANDLE_A))
        registry.bind(sid_b, WindowSelector(handle=_SEAM_HANDLE_A))
        sessions.create(target_a)
        sessions.create(target_b)
        adapter.clear_dispatch_log()

        async def _worker_a() -> None:
            async with coordinator.target_lock(target_a.target_key()):
                await target_a.execute("key_press", {"key": "a"})
                await target_a.execute("key_press", {"key": "a"})

        async def _worker_b() -> None:
            async with coordinator.target_lock(target_b.target_key()):
                await target_b.execute("key_press", {"key": "b"})
                await target_b.execute("key_press", {"key": "b"})

        # Act
        fut_a = runtime.submit(sid_a, _worker_a())
        fut_b = runtime.submit(sid_b, _worker_b())
        fut_a.result(timeout=16)
        fut_b.result(timeout=16)
        records = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
        ts_a = [r.timestamp for r in records if r.arguments.get("key") == "a"]
        ts_b = [r.timestamp for r in records if r.arguments.get("key") == "b"]
        # Assert
        assert len(records) == 4
        assert len(ts_a) == 2
        assert len(ts_b) == 2
        start_a = min(ts_a)
        end_a = max(ts_a)
        start_b = min(ts_b)
        end_b = max(ts_b)
        assert end_a <= start_b or end_b <= start_a
    finally:
        runtime.shutdown()


def test_different_window_operations_execute_overlapping(tmp_path: Path) -> None:
    """Prove UT-2.16: cross-window concurrent ops record overlapping intervals."""
    # Arrange
    env = _make_session_seam_environment(tmp_path)
    runtime = env["runtime"]
    coordinator = env["coordinator"]
    adapter = env["adapter"]
    registry = env["registry"]
    sessions = env["sessions"]
    try:
        adapter.add_window(
            _seam_info(_SEAM_HANDLE_A, "Window One"), _seam_bounds(), monitor=_seam_monitor()
        )
        adapter.add_window(
            _seam_info(_SEAM_HANDLE_B, "Window Two"), _seam_bounds(), monitor=_seam_monitor()
        )
        sid_1 = SessionId("ses_seam_1")
        sid_2 = SessionId("ses_seam_2")
        target_1 = WindowSessionTarget(
            session_id=sid_1,
            platform=_SEAM_PLATFORM,
            pid=_SEAM_PID,
            handle=_SEAM_HANDLE_A,
            registry=registry,
            adapter=adapter,
        )
        target_2 = WindowSessionTarget(
            session_id=sid_2,
            platform=_SEAM_PLATFORM,
            pid=_SEAM_PID,
            handle=_SEAM_HANDLE_B,
            registry=registry,
            adapter=adapter,
        )
        assert target_1.target_key() != target_2.target_key()

        async def _new_gates() -> tuple[asyncio.Event, asyncio.Event]:
            return asyncio.Event(), asyncio.Event()

        gate_a, gate_b = runtime.run(_new_gates())
        sessions.create(target_1)
        sessions.create(target_2)
        registry.bind(sid_1, WindowSelector(handle=_SEAM_HANDLE_A))
        registry.bind(sid_2, WindowSelector(handle=_SEAM_HANDLE_B))
        adapter.clear_dispatch_log()

        async def _worker_1() -> None:
            async with coordinator.target_lock(target_1.target_key()):
                await target_1.execute("key_press", {"key": "1"})
                gate_a.set()
                await gate_b.wait()
                await target_1.execute("key_press", {"key": "1"})

        async def _worker_2() -> None:
            async with coordinator.target_lock(target_2.target_key()):
                await gate_a.wait()
                await target_2.execute("key_press", {"key": "2"})
                gate_b.set()
                await target_2.execute("key_press", {"key": "2"})

        # Act
        fut_1 = runtime.submit(sid_1, _worker_1())
        fut_2 = runtime.submit(sid_2, _worker_2())
        fut_1.result(timeout=16)
        fut_2.result(timeout=16)
        records = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
        ts_1 = [r.timestamp for r in records if r.handle == _SEAM_HANDLE_A]
        ts_2 = [r.timestamp for r in records if r.handle == _SEAM_HANDLE_B]
        # Assert
        assert len(records) == 4
        assert len(ts_1) == 2
        assert len(ts_2) == 2
        start_1 = min(ts_1)
        end_1 = max(ts_1)
        start_2 = min(ts_2)
        end_2 = max(ts_2)
        assert start_2 < end_1 and start_1 < end_2
    finally:
        runtime.shutdown()


def test_source_inspection_no_phase_3_locks() -> None:
    """Prove serialization flows only through ConcurrencyCoordinator.target_lock."""
    # Arrange
    test_file = Path("tests/integration/test_window_session_seam.py")
    window_dir = Path("src/taketurn/window")
    forbidden_names = frozenset({"Lock", "RLock", "Semaphore", "BoundedSemaphore", "Condition"})
    forbidden_modules = frozenset({"threading", "multiprocessing"})
    assert test_file.is_file()
    assert window_dir.is_dir()
    # The Selkies windows all share one keyboard and one pointer, also between processes. Its lock
    # for that (selkies_seat.py) and the guard of its connections (selkies_desktop.py, selkies_x11.py)
    # come on top of the session lock and do not replace it.
    # selkies_video.py watches from a thread whether it may still film. selkies_api.py collects copies
    # of a window from a thread while a picture is taken. Both send no input.
    shared_seat = {
        "selkies_api.py",
        "selkies_desktop.py",
        "selkies_seat.py",
        "selkies_video.py",
        "selkies_x11.py",
    }
    sources = [test_file] + [
        p for p in sorted(window_dir.rglob("*.py")) if p.name not in shared_seat
    ]
    assert len(sources) >= 2
    # Act
    violations: list[str] = []
    for source_path in sources:
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden_modules:
                        violations.append(f"{source_path}:{node.lineno}: {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.module is not None and node.module.split(".")[0] in forbidden_modules:
                    violations.append(f"{source_path}:{node.lineno}: {node.module}")
            elif isinstance(node, ast.Attribute):
                if node.attr in forbidden_names:
                    violations.append(f"{source_path}:{node.lineno}: {node.attr}")
            elif isinstance(node, ast.Name):
                if node.id in forbidden_names:
                    violations.append(f"{source_path}:{node.lineno}: {node.id}")
    # Assert
    assert violations == []
    assert "target_lock" in test_file.read_text(encoding="utf-8")
