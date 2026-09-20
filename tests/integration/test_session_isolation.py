"""Concurrent-isolation and cleanup integration tests (Sprint 4 Task 3, UT-17)."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

from taketurn.artifacts import StorageManager
from taketurn.models import CleanupWarning, ResourceKind, SessionStatus
from taketurn.runtime import AsyncRuntime
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget


def _make_registry(tmp_path: Path, runtime: AsyncRuntime) -> SessionRegistry:
    """Build a registry bound to an isolated storage root and shared runtime."""
    return SessionRegistry(storage_manager=StorageManager(tmp_path), runtime=runtime)


def test_concurrent_sessions_interleave_markers_and_distinct_ids(
    tmp_path: Path,
) -> None:
    # Arrange
    runtime = AsyncRuntime()
    try:
        registry = _make_registry(tmp_path, runtime)
        sid_a = registry.create(FakeTarget(target_key="iso_a"))
        sid_b = registry.create(FakeTarget(target_key="iso_b"))

        async def _new_events() -> tuple[asyncio.Event, asyncio.Event]:
            return asyncio.Event(), asyncio.Event()

        gate_a, gate_b = runtime.run(_new_events())
        markers: list[str] = []

        async def _worker_a() -> str:
            markers.append("a:start")
            gate_a.set()
            await gate_b.wait()
            markers.append("a:end")
            return "a-done"

        async def _worker_b() -> str:
            markers.append("b:start")
            gate_b.set()
            await gate_a.wait()
            markers.append("b:end")
            return "b-done"

        # Act
        fut_a = runtime.submit(sid_a, _worker_a())
        fut_b = runtime.submit(sid_b, _worker_b())
        assert fut_a.result(timeout=10.0) == "a-done"
        assert fut_b.result(timeout=10.0) == "b-done"
        active = registry.list_active()
        # Assert
        assert markers[0] in ("a:start", "b:start")
        assert markers[1] in ("a:start", "b:start")
        assert markers[1] != markers[0]
        assert set(markers[2:]) == {"a:end", "b:end"}
        assert {s.session_id for s in active} == {sid_a, sid_b}
        assert sid_a != sid_b
        assert sid_a.startswith("ses_") and sid_b.startswith("ses_")
    finally:
        runtime.shutdown()


def test_close_one_session_leaves_other_active_and_operable(tmp_path: Path) -> None:
    # Arrange
    runtime = AsyncRuntime()
    try:
        registry = _make_registry(tmp_path, runtime)
        target_slow = FakeTarget(target_key="iso_slow", delay_s=0.05)
        sid_1 = registry.create(target_slow)
        sid_2 = registry.create(FakeTarget(target_key="iso_fast"))
        started = threading.Event()

        async def _slow() -> Mapping[str, object]:
            started.set()
            return await target_slow.execute("slow", {})

        # Act
        future = runtime.submit(sid_1, _slow())
        assert started.wait(timeout=10.0)
        report = registry.close(sid_1)
        result_2 = registry.execute(sid_2, "ping", {})
        active = registry.list_active()
        # Assert
        assert report.already_closed is False
        assert [s.session_id for s in active] == [sid_2]
        assert registry.get(sid_2).status == SessionStatus.ACTIVE
        assert result_2["status"] == "ok"
        assert future.result(timeout=10.0)["status"] == "ok"
    finally:
        runtime.shutdown()


def test_concurrent_closed_session_empties_ledger_target_alive_and_answers_execute(
    tmp_path: Path,
) -> None:
    # Arrange
    runtime = AsyncRuntime()
    try:
        registry = _make_registry(tmp_path, runtime)
        target_1 = FakeTarget(target_key="iso_ledger_1")
        sid_1 = registry.create(target_1)
        sid_2 = registry.create(FakeTarget(target_key="iso_ledger_2"))
        ledger = registry._ledgers[
            sid_1
        ]  # narrowest route: no public resources accessor
        released: list[str] = []

        async def _releaser(name: str) -> None:
            released.append(name)

        def _make_releaser(name: str) -> Callable[[], Awaitable[None]]:
            async def _run() -> None:
                await _releaser(name)

            return _run

        ledger.register(ResourceKind.TASK, "task-1", _make_releaser("first"))
        ledger.register(ResourceKind.LOCK, "lock-1", _make_releaser("second"))
        # Act
        report = registry.close(sid_1)
        direct = runtime.run(target_1.execute("ping", {"k": "v"}))
        result_2 = registry.execute(sid_2, "ping", {})
        # Assert
        assert report.already_closed is False
        assert ledger.resource_count == 0
        assert released == ["second", "first"]
        assert target_1.alive is True
        assert direct["status"] == "ok"
        assert result_2["status"] == "ok"
    finally:
        runtime.shutdown()


def test_concurrent_close_failing_releaser_produces_warning_and_completes_cleanup(
    tmp_path: Path,
) -> None:
    # Arrange
    runtime = AsyncRuntime()
    try:
        registry = _make_registry(tmp_path, runtime)
        sid = registry.create(FakeTarget(target_key="iso_warn"))
        ledger = registry._ledgers[sid]  # narrowest route: no public resources accessor
        completed: list[str] = []

        async def _ok(name: str) -> None:
            completed.append(name)

        def _make_ok(name: str) -> Callable[[], Awaitable[None]]:
            async def _run() -> None:
                await _ok(name)

            return _run

        async def _boom() -> None:
            raise RuntimeError("boom-releaser")

        ledger.register(ResourceKind.TASK, "ok-first", _make_ok("first"))
        ledger.register(ResourceKind.LOCK, "bad-middle", _boom)
        ledger.register(ResourceKind.TOKEN, "ok-last", _make_ok("last"))
        # Act
        report = registry.close(sid)
        # Assert
        assert isinstance(report.warnings, tuple)
        assert len(report.warnings) == 1
        warning = report.warnings[0]
        assert isinstance(warning, CleanupWarning)
        assert warning.handle == "bad-middle"
        assert "boom-releaser" in warning.message
        assert completed == ["last", "first"]
        assert ledger.resource_count == 0
    finally:
        runtime.shutdown()
