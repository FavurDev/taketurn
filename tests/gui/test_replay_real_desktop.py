"""Real-desktop 3/3 replay functional test (Phase 7 Sprint 4 Task 1, FT-7.4.1).

Records a mixed tkinter-fixture + MCP-loopback sequence, persists the run
package, then replays it three times into freshly created sessions asserting
ADR-705 structural equivalence via tt.runs.compare each time.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from tests.gui._require_desktop import _require_windows_interactive_desktop

pytestmark = [pytest.mark.gui, pytest.mark.windows]

FIXED_TIMESTAMP = "2026-07-28T00:00:00Z"
TYPED_TEXT = "REPLAY-FT1"
RUNS_REQUIRED = 3


def _interactive_snapshot() -> object:
    from taketurn.capabilities import (
        PHASE1_WINDOWS_EVIDENCE_TABLE,
        Capability,
        CapabilityRecord,
        CapabilitySnapshot,
    )

    records = dict(PHASE1_WINDOWS_EVIDENCE_TABLE)
    records[Capability.FOCUS_WINDOW] = CapabilityRecord(
        capability=Capability.FOCUS_WINDOW,
        available=True,
        verdict="OK",
        evidence="Interactive WinSta0 desktop present; SetForegroundWindow focus functional",
        source="tests/gui/_require_desktop.py",
    )
    return CapabilitySnapshot(platform="windows", backend="gdi", records=records)


def _interactive_gate() -> object:
    from taketurn.capabilities import CapabilityGate

    return CapabilityGate(snapshot_provider=_interactive_snapshot)  # type: ignore[arg-type]


def _make_tt(tmp_path: object) -> object:
    import taketurn as tt

    return tt.TakeTurn(storage_root=tmp_path, capabilities=_interactive_gate())  # type: ignore[arg-type]


def _resolve_adapter_class() -> type:
    from taketurn.window.adapters import select_adapter

    return select_adapter(platform_override="win32")  # type: ignore[call-arg]


def _wait_until(predicate: object, timeout_sec: float = 5.0) -> bool:
    import time as _time

    deadline = _time.monotonic() + timeout_sec
    while _time.monotonic() < deadline:
        if predicate():  # type: ignore[operator]
            return True
        _time.sleep(0.05)
    return bool(predicate())  # type: ignore[operator]


def _focus_and_settle(tt: object, session_id: object, timeout_sec: float = 10.0) -> bool:
    import time as _time

    deadline = _time.monotonic() + timeout_sec
    focused = False
    while _time.monotonic() < deadline:
        try:
            if tt.window.focus(session_id):  # type: ignore[union-attr]
                focused = True
                break
        except Exception:
            pass
        _time.sleep(0.1)
    _time.sleep(0.3)
    return focused


class _LoopbackSession:
    """In-process fake MCP SDK session backed by the fixture echo contract."""

    tools: bool = True
    resources: bool = True

    def __init__(self, log: list[str]) -> None:
        self._log = log
        self.capabilities: Any = SimpleNamespace(tools=True, resources=True)

    async def discover(self) -> Any:
        return SimpleNamespace(supported_versions=["2026-07-28"])

    async def initialize(self) -> Any:
        return SimpleNamespace(
            protocolVersion="2026-07-28", capabilities={"tools": {}, "resources": {}}
        )

    async def list_tools(self) -> Any:
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="echo_tool",
                    description="Echoes input back with timestamp and structuredContent",
                    inputSchema={"type": "object", "properties": {"message": {"type": "string"}}},
                )
            ]
        )

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        self._log.append(f"instrument:{name}")
        message = str(arguments.get("text", "") or arguments.get("message", ""))
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text=f"Echo: {message}"),
                SimpleNamespace(type="text", text=f"Timestamp: {FIXED_TIMESTAMP}"),
            ],
            structuredContent={
                "echo": message,
                "timestamp": FIXED_TIMESTAMP,
                "length": len(message),
            },
            isError=False,
        )

    async def list_resources(self) -> Any:
        return SimpleNamespace(
            resources=[
                SimpleNamespace(uri="fixture://info", name="info", mimeType="application/json")
            ]
        )

    async def read_resource(self, uri: str) -> Any:
        return SimpleNamespace(
            contents=[
                SimpleNamespace(uri=uri, mimeType="application/json", text='{"status":"ready"}')
            ]
        )


def _session_factory_for(log: list[str]) -> Any:
    session = _LoopbackSession(log)

    @asynccontextmanager
    async def _ctx() -> Any:
        yield (session, None)

    def _factory(endpoint: Any) -> Any:
        return _ctx()

    return _factory


@dataclass
class _SessionHarness:
    """Per-session collaborators for one managed desktop session."""

    session_id: object
    fixture: object
    button_client: tuple[int, int]
    mcp_log: list[str] = field(default_factory=list)


@contextmanager
def _managed_desktop_session(
    tt: object,
    title: str,
    mcp_log: list[str] | None = None,
    timeout_sec: float = 5.0,
    attach_mcp: bool = True,
) -> Iterator[_SessionHarness]:
    """Manage one fixture window + TakeTurn session with bounded teardown."""
    from tests.gui.fixtures.tkinter_fixture import TkinterFixture

    fixture = TkinterFixture(title=title)
    log: list[str] = mcp_log if mcp_log is not None else []
    fixture.start(timeout_sec=timeout_sec)
    try:
        adapter_cls = _resolve_adapter_class()
        session_id = tt.window.attach(  # type: ignore[union-attr]
            platform="windows",
            pid=os.getpid(),
            handle=fixture.get_window_handle(),
            adapter=adapter_cls(),
        )
        try:
            if attach_mcp:
                from taketurn.instrument.providers.mcp import McpProvider

                provider = McpProvider(endpoint=None, session_factory=_session_factory_for(log))  # type: ignore[arg-type]
                tt.instrument.attach_mcp(session_id, provider=provider, timeout_ms=5000)  # type: ignore[union-attr]
            assert _focus_and_settle(tt, session_id)
            bx, by = fixture.get_button_client_point()
            yield _SessionHarness(
                session_id=session_id, fixture=fixture, button_client=(bx, by), mcp_log=log
            )
        finally:
            try:
                tt.instrument.detach(session_id)  # type: ignore[union-attr]
            except Exception:
                pass
            try:
                tt.sessions.close(session_id)  # type: ignore[union-attr]
            except Exception:
                pass
    finally:
        fixture.stop(timeout_sec=timeout_sec)


def _record_mixed_sequence(tt: object, session_id: object, bx: int, by: int) -> object:
    from taketurn.sequence.model import EvidencePolicy, RecordingPolicy

    builder = tt.interact(  # type: ignore[union-attr]
        session_id,
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(frames=True, frame_interval_ms=250, video="if_available"),
    )
    builder.instrument.call("echo_tool", arguments={"message": "hello-replay"}, timeout_ms=5000)
    builder.window.click(at={"x": bx, "y": by}, button="left")
    builder.window.type_text(TYPED_TEXT)
    hold_acks = builder.hold_key("shift", duration_ms=400)
    assert len(hold_acks) == 3
    builder.wait(500)
    builder.observe.screenshot(label="replay-obs")
    return builder.run()
def test_real_desktop_replay_3_of_3_equivalent(tmp_path) -> None:
    # Arrange — gate first so headless skips with a stated reason.
    _require_windows_interactive_desktop()
    tt = _make_tt(tmp_path)
    whole_run_retries = 0
    consecutive_successes = 0
    try:
        # Phase 1: record + persist.
        mcp_record_log: list[str] = []
        with _managed_desktop_session(
            tt, "FT-7.4.1 Record Window", mcp_log=mcp_record_log
        ) as record_harness:
            record_interaction = _record_mixed_sequence(
                tt, record_harness.session_id, *record_harness.button_client
            )
            record_result = tt.execute(record_interaction)  # type: ignore[union-attr]
            assert record_result.status == "completed"
            assert all(step.status == "ok" for step in record_result.steps)
            run_id = record_result.run_id
            assert record_harness.fixture.get_typed_text() == TYPED_TEXT  # type: ignore[union-attr]
            assert record_harness.fixture.get_click_count() >= 1  # type: ignore[union-attr]
            assert any(e.startswith("instrument:echo_tool") for e in mcp_record_log)

        original_pkg = tt.runs.load(run_id)  # type: ignore[union-attr]
        assert original_pkg.run_id == run_id
        assert original_pkg.status == "completed"
        assert len(original_pkg.operations) == 8

        # Phase 2: 3/3 replay loop into fresh sessions.
        for replay_index in range(1, RUNS_REQUIRED + 1):
            assert whole_run_retries == 0, (
                f"replay {replay_index}: whole-run retry detected "
                "(C-13: retries must never count toward 3/3)"
            )
            mcp_replay_log: list[str] = []
            with _managed_desktop_session(
                tt, f"FT-7.4.1 Replay Window {replay_index}", mcp_log=mcp_replay_log
            ) as replay_harness:
                replay_result = tt.runs.replay(run_id, session_id=replay_harness.session_id)  # type: ignore[union-attr]
                assert replay_result.status == "completed"
                assert replay_result.source_run_id == run_id
                assert replay_result.run_id != run_id
                comparison = tt.runs.compare(original_pkg, replay_result)  # type: ignore[union-attr]
                assert comparison.equivalent is True
                assert len(comparison.differences) == 0
                assert comparison.original_run_id == run_id
                assert comparison.replay_run_id == replay_result.run_id
                assert _wait_until(
                    lambda: replay_harness.fixture.get_typed_text() == TYPED_TEXT,  # type: ignore[union-attr]
                    timeout_sec=10.0,
                )
                assert replay_harness.fixture.get_typed_text() == TYPED_TEXT  # type: ignore[union-attr]
                assert _wait_until(
                    lambda: replay_harness.fixture.get_click_count() >= 1,  # type: ignore[union-attr]
                    timeout_sec=10.0,
                )
                assert replay_harness.fixture.get_held_keys() == frozenset()  # type: ignore[union-attr]
                assert any(e.startswith("instrument:echo_tool") for e in mcp_replay_log)
                consecutive_successes += 1
        assert consecutive_successes == 3
    finally:
        try:
            tt.shutdown()  # type: ignore[union-attr]
        except Exception:
            pass


def test_headless_skip_states_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    # Act + Assert — skips with a stated reason, never fabricates a pass.
    with pytest.raises(pytest.skip.Exception, match="ENVIRONMENT_LIMITED"):
        _require_windows_interactive_desktop()
    try:
        _require_windows_interactive_desktop()
    except pytest.skip.Exception as exc:
        assert "non-Windows host" in str(exc)
    else:
        raise AssertionError("expected pytest.skip.Exception")


def test_bounded_teardown_on_replay_failure(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    tt = _make_tt(tmp_path)
    teardown_ran = False
    fixture_ref: Any = None
    try:
        with _managed_desktop_session(
            tt, "Teardown Regression Window", attach_mcp=False
        ) as harness:
            fixture_ref = harness.fixture
            # Act — force an assertion failure inside the guarded region.
            with pytest.raises(AssertionError):
                try:
                    assert harness.fixture.get_typed_text() == "FORCE-ASSERTION-FAILURE-VALUE"  # type: ignore[union-attr]
                finally:
                    teardown_ran = True
            assert teardown_ran is True
    finally:
        try:
            tt.shutdown()  # type: ignore[union-attr]
        except Exception:
            pass
    # Assert — finally-blocked teardown closed the window/session.
    assert teardown_ran is True
    assert fixture_ref is not None
    assert fixture_ref.is_alive() is False


def test_replay_window_responsiveness() -> None:
    # Arrange
    _require_windows_interactive_desktop()
    import threading as _threading
    import time as _time

    from tests.gui.fixtures.tkinter_fixture import TkinterFixture

    before_threads = set(_threading.enumerate())
    start_time = _time.monotonic()
    # Act
    fixture = TkinterFixture(title="Responsiveness Regression Window")
    fixture.start(timeout_sec=3.0)
    assert fixture.is_alive() is True
    assert fixture.get_window_handle()
    fixture.stop(timeout_sec=3.0)
    assert fixture.is_alive() is False
    # Assert
    elapsed = _time.monotonic() - start_time
    assert elapsed < 5.0
    leaked = [t for t in _threading.enumerate() if t not in before_threads and not t.daemon and t.is_alive()]
    assert len(leaked) == 0
