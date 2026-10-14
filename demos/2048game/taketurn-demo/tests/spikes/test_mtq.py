"""Headless TDD red-phase suite for spikes.game_side._mtq MainThreadQueue."""

from __future__ import annotations

import ast
import threading
from pathlib import Path

from spikes.game_side._mtq import (
    DRAIN_MAX_ITEMS,
    HANDLER_ERROR_CODE,
    TIMEOUT_CODE,
    TIMEOUT_MESSAGE,
    MainThreadQueue,
    WorkItem,
)


def test_submit_drain_round_trip_runs_on_draining_thread() -> None:
    # Arrange
    q = MainThreadQueue()
    draining_ident = threading.get_ident()
    captured: dict = {}
    submitted = threading.Event()
    outcome: dict = {}

    def handler() -> str:
        captured["ident"] = threading.get_ident()
        return "sentinel"

    def worker() -> None:
        submitted.set()
        outcome["result"] = q.submit(handler)

    t = threading.Thread(target=worker)
    # Act
    t.start()
    assert submitted.wait(timeout=5.0)
    processed = q.drain()
    t.join(timeout=5.0)
    # Assert
    assert processed == 1
    assert captured["ident"] == draining_ident
    assert outcome["result"] == "sentinel"


def test_unserviced_submit_times_out_and_later_drain_skips() -> None:
    # Arrange
    q = MainThreadQueue()
    ran = threading.Event()

    def handler() -> str:
        ran.set()
        return "ok"

    # Act
    result = q.submit(handler, timeout_s=0.05)
    later_processed = q.drain()
    # Assert
    assert result == {"code": TIMEOUT_CODE, "message": TIMEOUT_MESSAGE}
    assert result["message"] == "main-thread timeout (2000 ms)"
    assert ran.is_set() is False
    assert later_processed == 0


def test_handler_value_error_maps_to_class_name_and_queue_recovers() -> None:
    # Arrange
    q = MainThreadQueue()
    submitted = threading.Event()
    outcomes: list = []

    def raising() -> str:
        raise ValueError("secret-params-should-not-leak")

    def good() -> str:
        return "served"

    def worker() -> None:
        submitted.set()
        outcomes.append(q.submit(raising))
        outcomes.append(q.submit(good))

    t = threading.Thread(target=worker)
    # Act
    t.start()
    assert submitted.wait(timeout=5.0)
    first_processed = q.drain()
    second_processed = q.drain()
    t.join(timeout=5.0)
    # Assert
    assert first_processed == 1
    assert second_processed == 1
    assert outcomes[0] == {"code": HANDLER_ERROR_CODE, "message": "ValueError"}
    assert "secret-params-should-not-leak" not in str(outcomes[0])
    assert "Traceback" not in str(outcomes[0])
    assert outcomes[1] == "served"


def test_drain_cap_processes_32_then_leftovers() -> None:
    # Arrange
    q = MainThreadQueue()
    total = DRAIN_MAX_ITEMS + 5
    run_order: list = []
    lock = threading.Lock()

    def make_handler(i: int) -> object:
        def handler() -> int:
            with lock:
                run_order.append(i)
            return i

        return handler

    for i in range(total):
        done = threading.Event()
        done.set()
        q._queue.put(WorkItem(method=make_handler(i), params={}, event=done))
    # Act
    first_processed = q.drain()
    second_processed = q.drain()
    # Assert
    assert first_processed == DRAIN_MAX_ITEMS
    assert second_processed == total - DRAIN_MAX_ITEMS
    assert run_order == list(range(total))


def test_mtq_module_hygiene_stdlib_only_and_spike_header() -> None:
    # Arrange
    path = Path("spikes") / "game_side" / "_mtq.py"
    if not path.exists():
        path = Path(__file__).resolve().parents[3] / "spikes" / "game_side" / "_mtq.py"
    source = path.read_text(encoding="utf-8")
    parsed = ast.parse(source)
    # Act
    names: set = set()
    for node in ast.walk(parsed):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    # Assert
    assert source.splitlines()[0] == "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
    allowed = {"__future__", "queue", "threading", "time", "dataclasses", "collections", "typing"}
    assert names <= allowed, f"non-stdlib imports: {names - allowed}"
    assert "taketurn" not in names
    assert "pygame" not in names
