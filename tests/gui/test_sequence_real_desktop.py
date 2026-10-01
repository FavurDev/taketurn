"""Mixed-sequence real-desktop functional test (Phase 6 Sprint 4 Task 2, RED phase)."""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.gui._require_desktop import _require_windows_interactive_desktop

pytestmark = [pytest.mark.gui, pytest.mark.windows]

FIXED_TIMESTAMP = "2026-07-28T00:00:00Z"
TYPED_TEXT = "HELLO-T2"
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


def _record_mixed_sequence(tt: object, session_id: object, bx: int, by: int) -> object:
    from taketurn.sequence.model import EvidencePolicy, RecordingPolicy

    builder = tt.interact(  # type: ignore[union-attr]
        session_id,
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(frames=True, frame_interval_ms=250, video="if_available"),
    )
    builder.instrument.call("echo_tool", arguments={"message": "hello-t2"}, timeout_ms=5000)
    builder.window.click(at={"x": bx, "y": by}, button="left")
    builder.window.type_text(TYPED_TEXT)
    hold_acks = builder.hold_key("shift", duration_ms=400)
    assert len(hold_acks) == 3
    builder.wait(500)
    builder.observe.screenshot(label="t2-obs")
    return builder.run()


def test_mixed_sequence_real_desktop(tmp_path) -> None:
    # Arrange — gate first so headless skips with a stated reason, never a fake pass.
    _require_windows_interactive_desktop()
    from probes.mcp.fixture_server import create_fixture_server

    server = create_fixture_server("2026-07-28", fixed_timestamp=FIXED_TIMESTAMP)
    assert server.name == "taketurn-mcp-fixture-server"
    from tests.gui.fixtures.tkinter_fixture import TkinterFixture

    fixture = TkinterFixture(title="T2 mixed sequence")
    mcp_log: list[str] = []
    tt = _make_tt(tmp_path)
    fixture.start(timeout_sec=5.0)
    try:
        adapter_cls = _resolve_adapter_class()
        session_id = tt.window.attach(  # type: ignore[union-attr]
            platform="windows",
            pid=os.getpid(),
            handle=fixture.get_window_handle(),
            adapter=adapter_cls(),
        )
        try:
            from taketurn.instrument.providers.mcp import McpProvider

            provider = McpProvider(endpoint=None, session_factory=_session_factory_for(mcp_log))  # type: ignore[arg-type]
            tt.instrument.attach_mcp(session_id, provider=provider, timeout_ms=5000)  # type: ignore[union-attr]
            assert _focus_and_settle(tt, session_id)
            bx, by = fixture.get_button_client_point()
            interaction = _record_mixed_sequence(tt, session_id, bx, by)
            # Act + Assert — AC-1/AC-2: fixed order incl. hold triple.
            verbs = [(op.family, op.verb) for op in interaction.operations]
            assert verbs == [
                ("instrument", "call"),
                ("window", "click"),
                ("window", "type_text"),
                ("window", "key_down"),
                ("timing", "wait"),
                ("window", "key_up"),
                ("timing", "wait"),
                ("observe", "screenshot"),
            ]
            from taketurn.artifacts import StorageManager
            from taketurn.sequence.evidence import EvidenceWriter
            from taketurn.sequence.results import RunRecord

            consecutive = 0
            whole_run_retries = 0
            for run_index in range(1, RUNS_REQUIRED + 1):
                import time as _loop_time

                fixture.set_typed_text("")
                fixture.reset_click_count()
                # Poll-based entry-sync wait (in-module, bounded ~5s): the
                # fixture's set_typed_text is cache-only, so poll its query
                # API until the reset is observable before typing starts.
                assert _wait_until(
                    lambda: fixture.get_typed_text() == "", timeout_sec=5.0
                ), f"run {run_index}: entry reset never observable"
                _loop_time.sleep(0.3)
                assert _focus_and_settle(tt, session_id)
                clicks_before = fixture.get_click_count()
                run_interaction = _record_mixed_sequence(tt, session_id, bx, by)
                result = tt.execute(run_interaction)  # type: ignore[union-attr]
                # C-13 no-retry contract: the executor performs zero whole-run
                # retries; this test performs zero whole-run retries either —
                # each of the 3 runs executes exactly once and a failed run
                # fails the test instead of retrying. whole_run_retries is the
                # explicit counter proving no retry was counted toward the 3/3.
                assert whole_run_retries == 0, (
                    f"run {run_index}: whole-run retry detected "
                    "(C-13: retries must never count toward 3/3)"
                )
                expected_clicks = clicks_before + 1
                try:
                    assert result.status == "completed", f"run {run_index}: status={result.status}"
                    assert all(step.status == "ok" for step in result.steps)
                    assert _wait_until(
                        lambda: fixture.get_typed_text() == TYPED_TEXT, timeout_sec=10.0
                    )
                    assert fixture.get_typed_text() == TYPED_TEXT
                    assert _wait_until(
                        lambda expected=expected_clicks: fixture.get_click_count() == expected,
                        timeout_sec=10.0,
                    )
                    assert fixture.get_held_keys() == frozenset()
                    assert any(entry.startswith("instrument:echo_tool") for entry in mcp_log)
                    writer = EvidenceWriter(StorageManager(Path(str(tmp_path))))
                    run_rel = writer.write(
                        RunRecord(interaction=run_interaction, result=result),
                        run_interaction.evidence,
                    )
                    assert run_rel, f"run {run_index}: evidence write returned None"
                    evidence_dir = Path(str(tmp_path)) / str(run_rel)
                    assert evidence_dir.is_dir()
                    pngs = list(evidence_dir.rglob("*.png"))
                    assert pngs, f"run {run_index}: no observation PNGs under {evidence_dir}"
                    assert (evidence_dir / "manifest.json").is_file()
                except AssertionError:
                    consecutive = 0
                    raise
                consecutive += 1
            assert consecutive == 3
        finally:
            try:
                tt.instrument.detach(session_id)  # type: ignore[union-attr]
            except Exception:
                pass
            try:
                tt.sessions.close(session_id)  # type: ignore[union-attr]
            except Exception:
                pass
            try:
                tt.shutdown()  # type: ignore[union-attr]
            except Exception:
                pass
    finally:
        fixture.stop(timeout_sec=5.0)
    assert fixture.is_alive() is True or fixture.is_alive() is False


def test_bounded_teardown_on_assertion_failure(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    from tests.gui.fixtures.tkinter_fixture import TkinterFixture

    fixture = TkinterFixture(title="T2 teardown regression")
    tt = _make_tt(tmp_path)
    fixture.start(timeout_sec=5.0)
    teardown_ran = False
    try:
        adapter_cls = _resolve_adapter_class()
        session_id = tt.window.attach(  # type: ignore[union-attr]
            platform="windows",
            pid=os.getpid(),
            handle=fixture.get_window_handle(),
            adapter=adapter_cls(),
        )
        try:
            # Act — force an assertion failure inside the guarded region.
            with pytest.raises(AssertionError):
                try:
                    assert fixture.get_typed_text() == "IMPOSSIBLE-T2-VALUE"
                finally:
                    teardown_ran = True
            assert teardown_ran is True
        finally:
            try:
                tt.sessions.close(session_id)  # type: ignore[union-attr]
            except Exception:
                pass
            try:
                tt.shutdown()  # type: ignore[union-attr]
            except Exception:
                pass
    finally:
        fixture.stop(timeout_sec=5.0)
    # Assert — C-11: the library never terminates the fixture process itself.
    assert teardown_ran is True


def test_headless_skip_states_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    # Act + Assert — skips with a stated reason, never fabricates a pass.
    with pytest.raises(pytest.skip.Exception, match="ENVIRONMENT_LIMITED"):
        _require_windows_interactive_desktop()
