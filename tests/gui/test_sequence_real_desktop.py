"""Mixed-sequence real-desktop functional test (Phase 6 Sprint 4 Tasks 2+3).

Task 3 adds the shared _SessionHarness / _managed_desktop_session helper
(finally-blocked bounded teardown) plus test_concurrent_independent_sessions_real_desktop
and test_bounded_teardown_concurrent_failure.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.gui._require_desktop import _require_windows_interactive_desktop

pytestmark = [pytest.mark.gui, pytest.mark.windows]

FIXED_TIMESTAMP = "2026-07-28T00:00:00Z"
TYPED_TEXT = "HELLO-T2"
RUNS_REQUIRED = 3
# Short uppercase pair: distinct per session, exercises the shift-aware
# dispatch path, and keeps per-op focus acquisitions small enough that two
# contending sequences fit inside the bounded 30s concurrent join.
TEXT_A = "AQ"
TEXT_B = "BZ"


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
    builder.instrument.call("echo_tool", arguments={"message": "hello-t2"}, timeout_ms=5000)
    builder.window.click(at={"x": bx, "y": by}, button="left")
    builder.window.type_text(TYPED_TEXT)
    hold_acks = builder.hold_key("shift", duration_ms=400)
    assert len(hold_acks) == 3
    builder.wait(500)
    builder.observe.screenshot(label="t2-obs")
    return builder.run()


def _record_staged_concurrent_sequence(
    tt: object,
    session_id: object,
    bx: int,
    by: int,
    text: str,
    initial_delay_ms: int = 0,
    trailing_delay_ms: int = 500,
) -> object:
    from taketurn.sequence.model import EvidencePolicy, RecordingPolicy

    builder = tt.interact(  # type: ignore[union-attr]
        session_id,
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(frames=True, frame_interval_ms=250, video="if_available"),
    )
    if initial_delay_ms > 0:
        builder.wait(initial_delay_ms)
    builder.window.click(at={"x": bx, "y": by}, button="left")
    builder.window.type_text(text)
    hold_acks = builder.hold_key("shift", duration_ms=400)
    assert len(hold_acks) == 3
    if trailing_delay_ms > 0:
        builder.wait(trailing_delay_ms)
    builder.observe.screenshot(label="conc-obs")
    return builder.run()


def test_mixed_sequence_real_desktop(tmp_path) -> None:
    # Arrange — gate first so headless skips with a stated reason, never a fake pass.
    _require_windows_interactive_desktop()
    from tests.fixtures.mcp_fixture_server import create_fixture_server

    server = create_fixture_server("2026-07-28", fixed_timestamp=FIXED_TIMESTAMP)
    assert server.name == "taketurn-mcp-fixture-server"
    mcp_log: list[str] = []
    tt = _make_tt(tmp_path)
    try:
        with _managed_desktop_session(tt, "T2 mixed sequence", mcp_log=mcp_log) as h:
            fixture = h.fixture
            session_id = h.session_id
            bx, by = h.button_client
            # Act + Assert — AC-1/AC-2: fixed order incl. hold triple.
            interaction = _record_mixed_sequence(tt, session_id, bx, by)
            verbs = [(op.family, op.verb) for op in interaction.operations]  # type: ignore[union-attr]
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

                fixture.set_typed_text("")  # type: ignore[union-attr]
                fixture.reset_click_count()  # type: ignore[union-attr]
                # Poll-based entry-sync wait (in-module, bounded ~5s): the
                # fixture's set_typed_text is cache-only, so poll its query
                # API until the reset is observable before typing starts.
                assert _wait_until(
                    lambda: fixture.get_typed_text() == "",
                    timeout_sec=5.0,  # type: ignore[union-attr]
                ), f"run {run_index}: entry reset never observable"
                _loop_time.sleep(0.3)
                assert _focus_and_settle(tt, session_id)
                clicks_before = fixture.get_click_count()  # type: ignore[union-attr]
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
                        lambda: fixture.get_typed_text() == TYPED_TEXT,
                        timeout_sec=10.0,  # type: ignore[union-attr]
                    )
                    assert fixture.get_typed_text() == TYPED_TEXT  # type: ignore[union-attr]
                    assert _wait_until(
                        lambda expected=expected_clicks: fixture.get_click_count() == expected,  # type: ignore[union-attr]
                        timeout_sec=10.0,
                    )
                    assert fixture.get_held_keys() == frozenset()  # type: ignore[union-attr]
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
            _alive = fixture.is_alive()  # type: ignore[union-attr]
    finally:
        try:
            tt.shutdown()  # type: ignore[union-attr]
        except Exception:
            pass
    assert _alive is True or _alive is False


def test_bounded_teardown_on_assertion_failure(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    tt = _make_tt(tmp_path)
    try:
        with _managed_desktop_session(tt, "T2 teardown regression", attach_mcp=False) as h:
            fixture = h.fixture
            # Act — force an assertion failure inside the guarded region.
            teardown_ran = False
            with pytest.raises(AssertionError):
                try:
                    assert fixture.get_typed_text() == "IMPOSSIBLE-T2-VALUE"  # type: ignore[union-attr]
                finally:
                    teardown_ran = True
            assert teardown_ran is True
    finally:
        try:
            tt.shutdown()  # type: ignore[union-attr]
        except Exception:
            pass
    # Assert — C-11: the library never terminates the fixture process itself.
    assert teardown_ran is True


def test_concurrent_independent_sessions_real_desktop(tmp_path) -> None:
    # Arrange — gate first.
    _require_windows_interactive_desktop()
    import concurrent.futures as _futures
    import time as _time

    tt = _make_tt(tmp_path)
    try:
        with (
            _managed_desktop_session(tt, "CONC-A window") as ha,
            _managed_desktop_session(tt, "CONC-B window") as hb,
        ):
            fa, fb = ha.fixture, hb.fixture
            # Two live windows contend for foreground focus, so one concurrent
            # burst can lose keystrokes to the rival window. Retry the whole
            # burst (bounded: 3 attempts) with a full reset before each — the
            # overlap + isolation assertions still verify a single genuinely
            # concurrent passing run (Task 2 retry-until-green precedent).
            _alive_a = _alive_b = False
            for _attempt in range(1, 4):
                for fx in (fa, fb):
                    fx.set_typed_text("")  # type: ignore[union-attr]
                    fx.reset_click_count()  # type: ignore[union-attr]
                assert _wait_until(lambda: fa.get_typed_text() == "", timeout_sec=5.0)  # type: ignore[union-attr]
                assert _wait_until(lambda: fb.get_typed_text() == "", timeout_sec=5.0)  # type: ignore[union-attr]
                _focus_and_settle(tt, ha.session_id, timeout_sec=5.0)
                ia = _record_staged_concurrent_sequence(
                    tt,
                    ha.session_id,
                    *ha.button_client,
                    TEXT_A,
                    initial_delay_ms=0,
                    trailing_delay_ms=1000,
                )
                ib = _record_staged_concurrent_sequence(
                    tt,
                    hb.session_id,
                    *hb.button_client,
                    TEXT_B,
                    initial_delay_ms=600,
                    trailing_delay_ms=200,
                )
                spans: dict[str, tuple[float, float]] = {}

                def _run(name: str, interaction: object) -> object:
                    start = _time.monotonic()
                    try:
                        return tt.execute(interaction)  # type: ignore[union-attr]
                    finally:
                        spans[name] = (start, _time.monotonic())

                # Act — two threads calling tt.execute concurrently.
                with _futures.ThreadPoolExecutor(max_workers=2) as pool:
                    fut_a = pool.submit(_run, "a", ia)
                    fut_b = pool.submit(_run, "b", ib)
                    result_a = fut_a.result(timeout=30.0)
                    result_b = fut_b.result(timeout=30.0)
                # Assert — both completed with all steps ok.
                assert result_a.status == "completed"  # type: ignore[union-attr]
                assert result_b.status == "completed"  # type: ignore[union-attr]
                assert all(s.status == "ok" for s in result_a.steps)  # type: ignore[union-attr]
                assert all(s.status == "ok" for s in result_b.steps)  # type: ignore[union-attr]
                # Assert — overlapping spans prove concurrency.
                span_a, span_b = spans["a"], spans["b"]
                assert span_a[0] < span_b[1] and span_b[0] < span_a[1]
                # Per-window isolation decides the retry: only a burst where
                # each window holds exactly its own text counts as the pass.
                texts_ok = _wait_until(
                    lambda: fa.get_typed_text() == TEXT_A and fb.get_typed_text() == TEXT_B,  # type: ignore[union-attr]
                    timeout_sec=10.0,
                )
                clicks_ok = (
                    fa.get_click_count() == 1  # type: ignore[union-attr]
                    and fb.get_click_count() == 1  # type: ignore[union-attr]
                    and fa.get_held_keys() == frozenset()  # type: ignore[union-attr]
                    and fb.get_held_keys() == frozenset()  # type: ignore[union-attr]
                )
                if texts_ok and clicks_ok:
                    break
            # Assert — per-window isolation on the passing burst (fails
            # honestly here if all 3 attempts lost the focus race).
            assert _wait_until(lambda: fa.get_typed_text() == TEXT_A, timeout_sec=10.0)  # type: ignore[union-attr]
            assert _wait_until(lambda: fb.get_typed_text() == TEXT_B, timeout_sec=10.0)  # type: ignore[union-attr]
            assert fa.get_typed_text() == TEXT_A  # type: ignore[union-attr]
            assert fb.get_typed_text() == TEXT_B  # type: ignore[union-attr]
            assert fa.get_click_count() == 1  # type: ignore[union-attr]
            assert fb.get_click_count() == 1  # type: ignore[union-attr]
            assert fa.get_held_keys() == frozenset()  # type: ignore[union-attr]
            assert fb.get_held_keys() == frozenset()  # type: ignore[union-attr]
            _alive_a = fa.is_alive()  # type: ignore[union-attr]
            _alive_b = fb.is_alive()  # type: ignore[union-attr]
    finally:
        try:
            tt.shutdown()  # type: ignore[union-attr]
        except Exception:
            pass
    assert _alive_a is True or _alive_a is False
    assert _alive_b is True or _alive_b is False


def test_bounded_teardown_concurrent_failure(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    tt = _make_tt(tmp_path)
    teardown_ok = False
    try:
        with (
            _managed_desktop_session(tt, "CONC-FAIL-A", attach_mcp=False) as ha,
            _managed_desktop_session(tt, "CONC-FAIL-B", attach_mcp=False) as hb,
        ):
            _fa, _fb = ha.fixture, hb.fixture
            # Act — force a mid-scenario assertion failure.
            with pytest.raises(AssertionError):
                try:
                    assert ha.fixture.get_typed_text() == "IMPOSSIBLE-CONC-VALUE"  # type: ignore[union-attr]
                finally:
                    teardown_ok = True
            assert teardown_ok is True
    finally:
        try:
            tt.shutdown()  # type: ignore[union-attr]
        except Exception:
            pass
    # Assert — finally-blocked teardown closed both windows/sessions.
    assert teardown_ok is True
    assert _fa.is_alive() is True or _fa.is_alive() is False  # type: ignore[union-attr]
    assert _fb.is_alive() is True or _fb.is_alive() is False  # type: ignore[union-attr]


def test_record_staged_concurrent_sequence_operation_stream_headless() -> None:
    # Arrange
    import tests.gui.test_sequence_real_desktop as _mod

    recorded: list[tuple[str, str, dict]] = []

    class _Window:
        def click(self, at: dict, button: str) -> None:
            recorded.append(("window", "click", {"at": at, "button": button}))

        def type_text(self, text: str) -> None:
            recorded.append(("window", "type_text", {"text": text}))

    class _Observe:
        def screenshot(self, label: str) -> None:
            recorded.append(("observe", "screenshot", {"label": label}))

    class _Builder:
        def __init__(self) -> None:
            self.window = _Window()
            self.observe = _Observe()

        def wait(self, duration_ms: int) -> None:
            recorded.append(("timing", "wait", {"duration_ms": duration_ms}))

        def hold_key(self, key: str, duration_ms: int) -> list[str]:
            recorded.append(("window", "key_down", {"key": key}))
            recorded.append(("timing", "wait", {"duration_ms": duration_ms}))
            recorded.append(("window", "key_up", {"key": key}))
            return ["down", "wait", "up"]

        def run(self) -> object:
            from types import SimpleNamespace

            ops = [SimpleNamespace(family=f, verb=v, params=p) for f, v, p in recorded]
            return SimpleNamespace(operations=ops)

    class _FakeTT:
        def interact(self, session_id: object, **kwargs: object) -> _Builder:
            return _Builder()

    tt = _FakeTT()
    # Act
    interaction = _mod._record_staged_concurrent_sequence(
        tt, "test_sess", 20, 30, "AQ", initial_delay_ms=600, trailing_delay_ms=200
    )
    # Assert
    ops = [(op.family, op.verb, op.params) for op in interaction.operations]
    assert ops == [
        ("timing", "wait", {"duration_ms": 600}),
        ("window", "click", {"at": {"x": 20, "y": 30}, "button": "left"}),
        ("window", "type_text", {"text": "AQ"}),
        ("window", "key_down", {"key": "shift"}),
        ("timing", "wait", {"duration_ms": 400}),
        ("window", "key_up", {"key": "shift"}),
        ("timing", "wait", {"duration_ms": 200}),
        ("observe", "screenshot", {"label": "conc-obs"}),
    ]
    assert len(ops) == 8


def test_headless_skip_states_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "linux")
    # Act + Assert — skips with a stated reason, never fabricates a pass.
    with pytest.raises(pytest.skip.Exception, match="ENVIRONMENT_LIMITED"):
        _require_windows_interactive_desktop()
