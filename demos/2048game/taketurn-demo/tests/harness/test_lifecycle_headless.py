"""Headless unit tests for harness attach, instrument, teardown, build, and exports.

Phase 4 Sprint 2 Task 2 (AC-3, AC-4, AC-5, AC-7, AC-8, AC-9). Uses stub facade
and game doubles only; no taketurn import, no real window, socket, or process.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from taketurn.instrument.models import HttpEndpoint

import harness
from harness.attach import attach_game
from harness.build import ensure_game_env
from harness.config import HarnessConfig, load_config
from harness.errors import AttachError, HarnessBuildError, InstrumentError
from harness.instrument import TticPrep, bind_instrument, mcp_connect, ttic_prepare
from harness.teardown import TeardownReport, bounded_teardown


class FakeClock:
    """Deterministic monotonic clock advancing by a fixed step on each call."""

    def __init__(self, start: float = 0.0, step: float = 10.0) -> None:
        self._now: float = start
        self._step: float = step

    def __call__(self) -> float:
        current = self._now
        self._now += self._step
        return current


class StubWindow:
    """Stub for turn.window with scripted find_windows / attach_window."""

    def __init__(
        self,
        calls: list[str],
        *,
        find_windows: list[Any] | None = None,
        find_raises: Exception | None = None,
        attach_result: str = "sess-1",
        attach_raises: Exception | None = None,
        raise_all: bool = False,
    ) -> None:
        self._calls = calls
        self._find_windows = list(find_windows) if find_windows is not None else []
        self._find_raises = find_raises
        self._attach_result = attach_result
        self._attach_raises = attach_raises
        self._raise_all = raise_all
        self.find_calls: list[tuple[str | None, int | None]] = []
        self.attach_calls: list[tuple[str | None, int | None]] = []

    def find_windows(
        self,
        *,
        title_contains: str | None = None,
        process_id: int | None = None,
    ) -> list[Any]:
        self._calls.append("window.find_windows")
        self.find_calls.append((title_contains, process_id))
        if self._raise_all:
            raise RuntimeError("boom")
        if self._find_raises is not None:
            raise self._find_raises
        return list(self._find_windows)

    def attach_window(
        self,
        *,
        title_contains: str | None = None,
        process_id: int | None = None,
        assume_ownership: bool | None = None,
    ) -> str:
        self._calls.append("window.attach_window")
        self.attach_calls.append((title_contains, process_id))
        if self._raise_all:
            raise RuntimeError("boom")
        if self._attach_raises is not None:
            raise self._attach_raises
        return self._attach_result


class StubInstrument:
    """Stub for turn.instrument recording calls in a shared call log."""

    def __init__(
        self,
        calls: list[str],
        *,
        ttic_endpoint: Any = None,
        ttic_endpoint_raises: Exception | None = None,
        attach_mcp_result: Any = None,
        attach_mcp_raises: Exception | None = None,
        await_ttic_result: Any = None,
        await_ttic_raises: Exception | None = None,
        detach_raises: Exception | None = None,
        raise_all: bool = False,
    ) -> None:
        self._calls = calls
        self._ttic_endpoint = ttic_endpoint
        self._ttic_endpoint_raises = ttic_endpoint_raises
        self._attach_mcp_result = attach_mcp_result
        self._attach_mcp_raises = attach_mcp_raises
        self._await_ttic_result = await_ttic_result
        self._await_ttic_raises = await_ttic_raises
        self._detach_raises = detach_raises
        self._raise_all = raise_all
        self.attach_mcp_calls: list[tuple[str, Any, int]] = []
        self.await_ttic_calls: list[tuple[str, int]] = []

    def start_ttic_listener(self, *, host: str = "127.0.0.1", port: int = 0) -> Any:
        self._calls.append("start_ttic_listener")
        if self._raise_all:
            raise RuntimeError("boom")
        return SimpleNamespace(host=host, port=port)

    def ttic_endpoint(self, session_id: str) -> Any:
        self._calls.append(f"ttic_endpoint:{session_id}")
        if self._raise_all:
            raise RuntimeError("boom")
        if self._ttic_endpoint_raises is not None:
            raise self._ttic_endpoint_raises
        return self._ttic_endpoint

    def attach_mcp(
        self,
        session_id: str,
        *,
        endpoint: str | None = None,
        timeout_ms: int = 5000,
    ) -> Any:
        self._calls.append(f"attach_mcp:{session_id}")
        self.attach_mcp_calls.append((session_id, endpoint, timeout_ms))
        if self._raise_all:
            raise RuntimeError("boom")
        if self._attach_mcp_raises is not None:
            raise self._attach_mcp_raises
        return self._attach_mcp_result

    def await_ttic(self, session_id: str, timeout_ms: int = 10000) -> Any:
        self._calls.append(f"await_ttic:{session_id}")
        self.await_ttic_calls.append((session_id, timeout_ms))
        if self._raise_all:
            raise RuntimeError("boom")
        if self._await_ttic_raises is not None:
            raise self._await_ttic_raises
        return self._await_ttic_result

    def detach(self, session_id: str, instrument: Any = None) -> None:
        self._calls.append(f"instrument.detach:{session_id}")
        if self._raise_all:
            raise RuntimeError("boom")
        if self._detach_raises is not None:
            raise self._detach_raises


class StubSessions:
    """Stub for turn.sessions recording list and close calls."""

    def __init__(
        self,
        calls: list[str],
        *,
        sessions_list: list[Any] | None = None,
        raise_all: bool = False,
    ) -> None:
        self._calls = calls
        self._sessions_list = list(sessions_list) if sessions_list is not None else []
        self._raise_all = raise_all

    def list(self) -> list[Any]:
        self._calls.append("sessions.list")
        if self._raise_all:
            raise RuntimeError("boom")
        return list(self._sessions_list)

    def close(self, session_id: str) -> Any:
        self._calls.append(f"sessions.close:{session_id}")
        if self._raise_all:
            raise RuntimeError("boom")
        return SimpleNamespace(session_id=session_id)


class StubTurn:
    """Duck-typed stub for the public TakeTurn facade."""

    def __init__(
        self,
        *,
        find_windows: list[Any] | None = None,
        find_raises: Exception | None = None,
        attach_result: str = "sess-1",
        attach_raises: Exception | None = None,
        ttic_endpoint: Any = None,
        ttic_endpoint_raises: Exception | None = None,
        attach_mcp_result: Any = None,
        attach_mcp_raises: Exception | None = None,
        await_ttic_result: Any = None,
        await_ttic_raises: Exception | None = None,
        detach_raises: Exception | None = None,
        sessions_list: list[Any] | None = None,
        shutdown_raises: Exception | None = None,
        raise_all: bool = False,
    ) -> None:
        self.calls: list[str] = []
        self._shutdown_raises = shutdown_raises
        self._raise_all = raise_all
        self.window = StubWindow(
            self.calls,
            find_windows=find_windows,
            find_raises=find_raises,
            attach_result=attach_result,
            attach_raises=attach_raises,
            raise_all=raise_all,
        )
        self.instrument = StubInstrument(
            self.calls,
            ttic_endpoint=ttic_endpoint,
            ttic_endpoint_raises=ttic_endpoint_raises,
            attach_mcp_result=attach_mcp_result,
            attach_mcp_raises=attach_mcp_raises,
            await_ttic_result=await_ttic_result,
            await_ttic_raises=await_ttic_raises,
            detach_raises=detach_raises,
            raise_all=raise_all,
        )
        self.sessions = StubSessions(
            self.calls,
            sessions_list=sessions_list,
            raise_all=raise_all,
        )

    def shutdown(self, timeout_s: float = 5.0) -> None:
        self.calls.append(f"shutdown:{timeout_s}")
        if self._raise_all:
            raise RuntimeError("boom")
        if self._shutdown_raises is not None:
            raise self._shutdown_raises


class StubGame:
    """Stub for GameProcess used by attach, instrument, and teardown tests."""

    def __init__(
        self,
        pid: int,
        *,
        port: int | None = None,
        mode: str = "plain",
        alive_value: bool = True,
        survive_reap: bool = False,
        raise_on_reap: bool = False,
        raise_on_alive: bool = False,
    ) -> None:
        self.pid = pid
        self.port = port
        self.mode = mode
        self._alive = alive_value
        self._survive_reap = survive_reap
        self._raise_on_reap = raise_on_reap
        self._raise_on_alive = raise_on_alive
        self.calls: list[str] = []

    def alive(self) -> bool:
        self.calls.append("alive")
        if self._raise_on_alive:
            raise RuntimeError("alive boom")
        return self._alive

    def reap(self) -> None:
        self.calls.append("reap")
        if self._raise_on_reap:
            raise RuntimeError("reap boom")
        if not self._survive_reap:
            self._alive = False


def make_config(tmp_path: Path, *, create_python: bool = True) -> HarnessConfig:
    """Build a HarnessConfig backed by tmp_path."""
    dummy_python = tmp_path / "python.exe"
    if create_python:
        dummy_python.write_text("", encoding="utf-8")
    base = load_config(storage_root=tmp_path)
    return dataclasses.replace(
        base,
        game_root=tmp_path,
        game_python=dummy_python,
    )


def test_attach_game_returns_session_when_one_window_found() -> None:
    # Arrange
    turn = StubTurn(find_windows=[object()], attach_result="sess-1")
    game = StubGame(pid=7, alive_value=True)
    sleeps: list[float] = []

    # Act
    result = attach_game(turn, game, timeout_s=1.0, clock=FakeClock(), sleep=sleeps.append)

    # Assert
    assert result == "sess-1"
    assert turn.window.attach_calls == [("Favur 2048", 7)]


def test_attach_game_raises_window_not_found_on_timeout() -> None:
    # Arrange
    turn = StubTurn(find_windows=[])
    game = StubGame(pid=7, alive_value=True)
    sleeps: list[float] = []

    # Act
    with pytest.raises(AttachError) as ei:
        attach_game(turn, game, timeout_s=2.0, clock=FakeClock(step=1.0), sleep=sleeps.append)

    # Assert
    assert ei.value.reason == "window_not_found"
    assert len(turn.window.find_calls) > 1
    assert turn.window.attach_calls == []


def test_attach_game_raises_ambiguous_window_for_two_matches() -> None:
    # Arrange
    turn = StubTurn(find_windows=[object(), object()])
    game = StubGame(pid=7, alive_value=True)
    sleeps: list[float] = []

    # Act
    with pytest.raises(AttachError) as ei:
        attach_game(turn, game, timeout_s=5.0, clock=FakeClock(), sleep=sleeps.append)

    # Assert
    assert ei.value.reason == "ambiguous_window"
    assert len(turn.window.find_calls) == 1
    assert turn.window.attach_calls == []


def test_attach_game_raises_window_not_found_when_child_dies() -> None:
    # Arrange
    turn = StubTurn(find_windows=[])
    game = StubGame(pid=7, alive_value=False)
    sleeps: list[float] = []

    # Act
    with pytest.raises(AttachError) as ei:
        attach_game(turn, game, timeout_s=30.0, clock=FakeClock(), sleep=sleeps.append)

    # Assert
    assert ei.value.reason == "window_not_found"
    assert len(turn.window.find_calls) == 1
    assert sleeps == []


def test_attach_game_wraps_attach_window_error() -> None:
    # Arrange
    turn = StubTurn(find_windows=[object()], attach_raises=RuntimeError("TT-010"))
    game = StubGame(pid=7, alive_value=True)

    # Act
    with pytest.raises(AttachError) as ei:
        attach_game(turn, game, timeout_s=1.0, clock=FakeClock(), sleep=lambda _: None)

    # Assert
    assert ei.value.reason == "attach_failed"
    assert "TT-010" in str(ei.value)


def test_attach_game_wraps_find_windows_error() -> None:
    # Arrange
    turn = StubTurn(find_raises=RuntimeError("adapter down"))
    game = StubGame(pid=7, alive_value=True)

    # Act
    with pytest.raises(AttachError) as ei:
        attach_game(turn, game, timeout_s=1.0, clock=FakeClock(), sleep=lambda _: None)

    # Assert
    assert ei.value.reason == "window_not_found"
    assert "adapter down" in str(ei.value)


def test_ttic_prep_repr_and_str_mask_token() -> None:
    # Arrange
    prep = TticPrep(url="ws://127.0.0.1:9", session="s1", token="secret-token-abc")

    # Act
    r = repr(prep)
    s = str(prep)
    env = prep.env()

    # Assert
    assert "secret-token-abc" not in r
    assert "secret-token-abc" not in s
    assert "***" in r
    assert "***" in s
    assert prep.token == "secret-token-abc"
    assert env["TAKETURN_TTIC_TOKEN"] == "secret-token-abc"
    assert env["TAKETURN_ENABLED"] == "1"


def test_ttic_prepare_builds_prep_from_endpoint() -> None:
    # Arrange
    endpoint = SimpleNamespace(
        session_id="s1",
        host="127.0.0.1",
        port=9,
        token="tok-1",
        url="ws://127.0.0.1:9/ttic",
    )
    turn = StubTurn(ttic_endpoint=endpoint)

    # Act
    prep = ttic_prepare(turn, session_id="s1")

    # Assert
    assert prep.url == "ws://127.0.0.1:9/ttic"
    assert prep.session == "s1"
    assert prep.token == "tok-1"
    assert turn.calls == ["start_ttic_listener", "ttic_endpoint:s1"]


def test_ttic_prepare_wraps_error_without_token() -> None:
    """Verify ttic_prepare redacts token substrings from wrapped errors.

    Because the TTIC token is not yet returned when ttic_endpoint raises,
    ttic_prepare must apply conservative stdlib-only pattern redaction (e.g.
    masking ``token=<value>`` / bearer-like substrings to ``***``) so raw
    token values never leak into InstrumentError messages.
    """
    # Arrange
    turn = StubTurn(ttic_endpoint_raises=RuntimeError("register rejected token=tok-secret-9"))

    # Act
    with pytest.raises(InstrumentError) as ei:
        ttic_prepare(turn, session_id="s1")

    # Assert
    assert ei.value.reason == "ttic_prepare_failed"
    assert "tok-secret-9" not in str(ei.value)
    assert "***" in str(ei.value)


def test_bind_instrument_ttic_wraps_error_without_token() -> None:
    # Arrange
    prep = TticPrep(url="ws://127.0.0.1:9/ttic", session="s1", token="tok-secret-9")
    turn = StubTurn(await_ttic_raises=RuntimeError("handshake failed: tok-secret-9"))
    game = StubGame(pid=7)

    # Act
    with pytest.raises(InstrumentError) as ei:
        bind_instrument(turn, "s1", instrument_id="ttic", game=game, prep=prep)

    # Assert
    assert ei.value.reason == "ttic_bind_failed"
    assert "tok-secret-9" not in str(ei.value)
    assert "tok-secret-9" not in repr(ei.value)


def test_bind_instrument_ttic_returns_binding_without_token_in_url() -> None:
    # Arrange
    handshake = object()
    prep = TticPrep(url="ws://127.0.0.1:9/ttic", session="s1", token="tok-secret-9")
    turn = StubTurn(await_ttic_result=handshake)
    game = StubGame(pid=7)

    # Act
    binding = bind_instrument(turn, "s1", instrument_id="ttic", game=game, prep=prep)

    # Assert
    assert binding.instrument_id == "ttic"
    assert binding.endpoint_url == "ws://127.0.0.1:9/ttic"
    assert "tok-secret-9" not in repr(binding)
    assert binding.handshake is handshake
    assert turn.instrument.await_ttic_calls == [("s1", 10000)]


def test_mcp_connect_builds_endpoint_and_returns_binding() -> None:
    # Arrange
    handshake = object()
    turn = StubTurn(attach_mcp_result=handshake)
    game = StubGame(pid=7, port=54321, mode="mcp")

    # Act
    binding = mcp_connect(turn, "s1", game, timeout_ms=1234)

    # Assert
    assert binding.endpoint_url == "http://127.0.0.1:54321/mcp"
    assert binding.instrument_id == "mcp"
    assert binding.handshake is handshake
    assert turn.instrument.attach_mcp_calls == [
        ("s1", HttpEndpoint(url="http://127.0.0.1:54321/mcp"), 1234),
    ]


def test_mcp_connect_requires_port() -> None:
    # Arrange
    turn = StubTurn()
    game = StubGame(pid=7, port=None, mode="plain")

    # Act
    with pytest.raises(InstrumentError) as ei:
        mcp_connect(turn, "s1", game)

    # Assert
    assert ei.value.reason == "missing_port"
    assert turn.instrument.attach_mcp_calls == []


def test_mcp_connect_wraps_error() -> None:
    # Arrange
    turn = StubTurn(attach_mcp_raises=RuntimeError("TT-131"))
    game = StubGame(pid=7, port=54321, mode="mcp")

    # Act
    with pytest.raises(InstrumentError) as ei:
        mcp_connect(turn, "s1", game)

    # Assert
    assert ei.value.reason == "mcp_connect_failed"
    assert "TT-131" in str(ei.value)


def test_bind_instrument_unknown_id_raises() -> None:
    # Arrange
    turn = StubTurn()
    game = StubGame(pid=7)

    # Act
    with pytest.raises(InstrumentError) as ei:
        bind_instrument(turn, "s1", instrument_id="grpc", game=game)

    # Assert
    assert ei.value.reason == "unknown_instrument"
    assert turn.calls == []


def test_bind_instrument_ttic_without_prep_raises() -> None:
    # Arrange
    turn = StubTurn()
    game = StubGame(pid=7)

    # Act
    with pytest.raises(InstrumentError) as ei:
        bind_instrument(turn, "s1", instrument_id="ttic", game=game, prep=None)

    # Assert
    assert ei.value.reason == "missing_ttic_prep"
    assert turn.instrument.await_ttic_calls == []


def test_bind_instrument_mcp_forwards_explicit_timeout_ms() -> None:
    """TEST B1 (D-5): bind_instrument on MCP route forwards explicit timeout_ms to attach_mcp."""
    # Arrange
    handshake = object()
    turn = StubTurn(attach_mcp_result=handshake)
    game = StubGame(pid=7, port=54321, mode="mcp")

    # Act
    binding = bind_instrument(turn, "s1", instrument_id="mcp", game=game, timeout_ms=2500)

    # Assert
    assert binding.instrument_id == "mcp"
    assert turn.instrument.attach_mcp_calls == [
        ("s1", HttpEndpoint(url="http://127.0.0.1:54321/mcp"), 2500),
    ]


def test_bind_instrument_mcp_forwards_default_timeout_ms() -> None:
    """TEST B2 (D-5): bind_instrument on MCP route forwards default timeout_ms=10000."""
    # Arrange
    handshake = object()
    turn = StubTurn(attach_mcp_result=handshake)
    game = StubGame(pid=7, port=54321, mode="mcp")

    # Act
    binding = bind_instrument(turn, "s1", instrument_id="mcp", game=game)

    # Assert
    assert binding.instrument_id == "mcp"
    assert turn.instrument.attach_mcp_calls == [
        ("s1", HttpEndpoint(url="http://127.0.0.1:54321/mcp"), 10000),
    ]


def test_bounded_teardown_calls_detach_close_shutdown_in_order() -> None:
    # Arrange
    turn = StubTurn()
    game = StubGame(pid=7, alive_value=True)

    # Act
    report = bounded_teardown(turn, ["s1", "s2"], [game], clock=FakeClock())

    # Assert
    assert turn.calls == [
        "instrument.detach:s1",
        "sessions.close:s1",
        "instrument.detach:s2",
        "sessions.close:s2",
        "sessions.list",
        "shutdown:5.0",
    ]
    assert game.calls == ["reap", "alive"]
    assert report.closed_sessions == ("s1", "s2")
    assert report.leftover_pids == ()


def test_bounded_teardown_never_raises_when_every_call_raises() -> None:
    # Arrange
    turn = StubTurn(raise_all=True)
    game = StubGame(pid=7, raise_on_reap=True, raise_on_alive=True)

    # Act
    report = bounded_teardown(turn, ["s1"], [game], clock=FakeClock())

    # Assert
    assert isinstance(report, TeardownReport)
    assert report.closed_sessions == ()
    assert report.leftover_sessions == ()
    assert report.leftover_pids == ()
    assert len(report.errors) >= 4
    assert isinstance(report.elapsed_s, float)


def test_bounded_teardown_reports_leftover_sessions_before_shutdown() -> None:
    # Arrange
    turn = StubTurn(
        sessions_list=[SimpleNamespace(session_id="s1"), SimpleNamespace(session_id="s2")]
    )

    # Act
    report = bounded_teardown(turn, ["s1"], [], clock=FakeClock())

    # Assert
    assert report.leftover_sessions == ("s1", "s2")
    assert turn.calls.index("sessions.list") < turn.calls.index("shutdown:5.0")


def test_bounded_teardown_reports_leftover_pid_when_game_survives_reap() -> None:
    # Arrange
    turn = StubTurn()
    game = StubGame(pid=9, alive_value=True, survive_reap=True)

    # Act
    report = bounded_teardown(turn, [], [game], clock=FakeClock())

    # Assert
    assert report.leftover_pids == (9,)


def test_bounded_teardown_continues_after_detach_failure() -> None:
    # Arrange
    turn = StubTurn(detach_raises=RuntimeError("d"), shutdown_raises=RuntimeError("s"))

    # Act
    report = bounded_teardown(turn, ["s1"], [], clock=FakeClock())

    # Assert
    assert report.closed_sessions == ("s1",)
    assert len(report.errors) == 2
    assert "shutdown:5.0" in turn.calls


def test_bounded_teardown_empty_inputs_still_shuts_down() -> None:
    # Arrange
    turn = StubTurn()

    # Act
    report = bounded_teardown(turn, [], [], clock=FakeClock())

    # Assert
    assert turn.calls == ["sessions.list", "shutdown:5.0"]
    assert report.closed_sessions == ()
    assert report.leftover_pids == ()
    assert report.errors == ()


def test_ensure_game_env_caches_and_reports_reasons(tmp_path: Path) -> None:
    # Arrange
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    ok_config = make_config(ok_dir, create_python=True)
    probe_calls: list[list[str]] = []

    def _ok_runner(argv: list[str], cwd: Path, timeout_s: float) -> tuple[int, str, str]:
        probe_calls.append(list(argv))
        return (0, "", "")

    missing_dir = tmp_path / "missing"
    missing_dir.mkdir()
    missing_config = make_config(missing_dir, create_python=False)

    entry_fail_dir = tmp_path / "entry_fail"
    entry_fail_dir.mkdir()
    entry_fail_config = make_config(entry_fail_dir, create_python=True)

    def _entry_fail_runner(argv: list[str], cwd: Path, timeout_s: float) -> tuple[int, str, str]:
        return (1, "", "ModuleNotFoundError: src.game.main")

    dep_fail_dir = tmp_path / "dep_fail"
    dep_fail_dir.mkdir()
    dep_fail_config = make_config(dep_fail_dir, create_python=True)

    def _dep_fail_runner(argv: list[str], cwd: Path, timeout_s: float) -> tuple[int, str, str]:
        if "import mcp" in argv:
            return (1, "", "No module named mcp")
        return (0, "", "")

    # Act
    env1 = ensure_game_env(ok_config, runner=_ok_runner)
    calls_after_first = len(probe_calls)
    env2 = ensure_game_env(ok_config, runner=_ok_runner)

    # Assert
    assert env1.verified is True
    assert env1.mcp_importable is True
    assert env1.websockets_importable is True
    assert env2 is env1
    assert len(probe_calls) == calls_after_first

    with pytest.raises(HarnessBuildError) as missing_ei:
        ensure_game_env(missing_config, runner=_ok_runner)
    assert missing_ei.value.reason == "missing_interpreter"

    with pytest.raises(HarnessBuildError) as entry_ei:
        ensure_game_env(entry_fail_config, runner=_entry_fail_runner)
    assert entry_ei.value.reason == "import_failed"

    with pytest.raises(HarnessBuildError) as dep_ei:
        ensure_game_env(dep_fail_config, runner=_dep_fail_runner)
    assert dep_ei.value.reason == "deps_missing"


def test_harness_exports_lifecycle_names() -> None:
    # Arrange
    expected = {
        "GameEnv",
        "ensure_game_env",
        "LaunchMode",
        "GameProcess",
        "launch_game",
        "attach_game",
        "TticPrep",
        "InstrumentBinding",
        "mcp_connect",
        "ttic_prepare",
        "bind_instrument",
        "TeardownReport",
        "bounded_teardown",
    }

    # Act
    names = set(harness.__all__)

    # Assert
    for name in expected:
        assert name in names
        assert hasattr(harness, name)


def test_bounded_teardown_shutdown_false_skips_shutdown_and_records_errors() -> None:
    """T13 (D6): bounded_teardown(..., shutdown=False) skips turn.shutdown and keeps error reporting."""
    # Arrange
    turn = StubTurn(raise_all=True)

    # Act
    report = bounded_teardown(turn, ["s1"], [], clock=FakeClock(), shutdown=False)

    # Assert
    assert not any(call.startswith("shutdown") for call in turn.calls)
    assert any("instrument.detach(s1)" in err for err in report.errors)


def test_bounded_teardown_default_calls_shutdown() -> None:
    """T14 (D6): default bounded_teardown still invokes turn.shutdown(timeout_s=5.0)."""
    # Arrange
    turn = StubTurn()

    # Act
    bounded_teardown(turn, ["s1"], [], clock=FakeClock())

    # Assert
    assert "shutdown:5.0" in turn.calls


def test_bind_instrument_ttic_failure_includes_redacted_stderr_tail() -> None:
    """GR-ace8aea2.2.2 (T8): TTIC bind failure includes redacted game stderr tail and no raw token."""

    # Arrange
    class _GameWithStderr(StubGame):
        def stderr_tail(self, lines: int = 20) -> str:
            return "TTIC_BRIDGE=started\ntoken=tok-secret-9\nws handshake refused"

    prep = TticPrep(url="ws://127.0.0.1:9/ttic", session="s1", token="tok-secret-9")
    turn = StubTurn(await_ttic_raises=RuntimeError("TT-137 timed out waiting for TTIC"))
    game = _GameWithStderr(pid=42, alive_value=True)

    # Act
    with pytest.raises(InstrumentError) as ei:
        bind_instrument(turn, "s1", instrument_id="ttic", game=game, prep=prep, timeout_ms=1000)

    # Assert
    msg = str(ei.value)
    assert ei.value.reason == "ttic_bind_failed"
    assert "tok-secret-9" not in msg
    assert (
        "ws handshake refused" in msg
    ), f"Expected redacted stderr tail in error message, got: {msg!r}"


def test_bind_instrument_ttic_threshold_unchanged() -> None:
    """GR-ace8aea2.2.2 (T9): default TTIC bind timeout remains <= 10,000 ms."""
    # Arrange
    import inspect

    # Act
    sig = inspect.signature(bind_instrument)
    default_timeout = sig.parameters["timeout_ms"].default

    # Assert
    assert isinstance(default_timeout, int)
    assert default_timeout <= 10000, f"TTIC bind timeout widened above 10,000 ms: {default_timeout}"


def test_launch_game_ttic_waits_for_bridge_started_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GR-ace8aea2.2.2 (T11): launch_game(TTIC) fails fast if child exits before TTIC_BRIDGE=started."""
    # Arrange
    import io
    from harness import launch as launch_mod
    from harness.config import HarnessConfig
    from harness.errors import LaunchError
    from harness.launch import LaunchMode, launch_game

    monkeypatch.setattr(
        launch_mod,
        "create_containment",
        lambda *_a, **_kw: SimpleNamespace(
            established=True,
            kind="stub",
            popen_kwargs=dict,
            assign=lambda _pid: True,
            close=lambda: None,
            terminate=lambda _proc, _timeout: None,
        ),
    )

    class _DeadTticPopen:
        pid = 9999
        stdout = io.StringIO("")
        stderr = io.StringIO("booting...\n")

        def poll(self) -> int:
            return 1

        def terminate(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            return 1

        def kill(self) -> None:
            pass

    fake_py = tmp_path / "python.exe"
    fake_py.write_text("", encoding="utf-8")
    cfg = HarnessConfig(
        game_root=tmp_path,
        game_python=fake_py,
        storage_root=tmp_path / "storage",
        window_title="Favur 2048",
        launch_timeout_s=1.0,
        teardown_budget_s=5.0,
        platform="windows",
    )
    prep = TticPrep(url="ws://127.0.0.1:9/ttic", session="s1", token="tok-1")

    # Act & Assert
    with pytest.raises(LaunchError) as ei:
        with launch_game(
            cfg,
            LaunchMode.TTIC,
            ttic=prep,
            popen=lambda *a, **kw: _DeadTticPopen(),
        ):
            pass
    assert ei.value.reason in {"early_exit", "ttic_not_ready"}


def test_ttic_listener_start_returns_only_when_accepting(tmp_path: Path) -> None:
    """GR-ace8aea2.2.2 (T12): TticListener / start_ttic_listener is accepting immediately on return."""
    # Arrange
    import socket
    import taketurn

    turn = taketurn.TakeTurn(storage_root=tmp_path / "tt_storage")
    try:
        # Act
        turn.instrument.start_ttic_listener()
        endpoint = turn.instrument.ttic_endpoint("sess-ready-check")

        # Assert: immediate loopback connect with zero sleep succeeds
        with socket.create_connection((endpoint.host, endpoint.port), timeout=1.0):
            pass
    finally:
        turn.shutdown(timeout_s=5.0)


def test_bounded_teardown_escalates_alive_game_to_force_kill() -> None:
    """GR-ace8aea2.2.2 (T14): bounded_teardown calls force_kill() when game is still alive after reap()."""

    # Arrange
    class _StubbornGame(StubGame):
        def __init__(self, pid: int) -> None:
            super().__init__(pid=pid, alive_value=True)
            self.reap_calls = 0
            self.force_kill_calls = 0

        def reap(self) -> None:
            self.reap_calls += 1
            # Simulate process surviving reap()

        def force_kill(self) -> None:
            self.force_kill_calls += 1
            self._alive = False

    turn = StubTurn()
    game = _StubbornGame(pid=777)

    # Act
    report = bounded_teardown(turn, [], [game], clock=FakeClock())

    # Assert
    assert game.reap_calls == 1
    assert (
        game.force_kill_calls == 1
    ), "bounded_teardown must escalate to force_kill() when game.alive()"
    assert report.leftover_pids == ()


def test_bounded_teardown_records_force_kill_error_and_never_raises() -> None:
    """GR-ace8aea2.2.2 (T15): bounded_teardown records force_kill() failure without raising."""

    # Arrange
    class _UnkillableGame(StubGame):
        def __init__(self, pid: int) -> None:
            super().__init__(pid=pid, alive_value=True)
            self.reap_calls = 0
            self.force_kill_calls = 0

        def reap(self) -> None:
            self.reap_calls += 1

        def force_kill(self) -> None:
            self.force_kill_calls += 1
            raise OSError("Access denied")

    turn = StubTurn()
    game = _UnkillableGame(pid=888)

    # Act
    report = bounded_teardown(turn, [], [game], clock=FakeClock())

    # Assert
    assert game.force_kill_calls == 1
    assert any(
        "force_kill" in err or "Access denied" in err for err in report.errors
    ), f"Expected force_kill error recorded in report.errors, got {report.errors!r}"
    assert 888 in report.leftover_pids


def test_bounded_teardown_no_leftover_pids_after_reap_success() -> None:
    """GR-ace8aea2.2.2 (T17): when reap() terminates the game, force_kill() is not called."""

    # Arrange
    class _CleanGame(StubGame):
        def __init__(self, pid: int) -> None:
            super().__init__(pid=pid, alive_value=True)
            self.reap_calls = 0
            self.force_kill_calls = 0

        def reap(self) -> None:
            self.reap_calls += 1
            self._alive = False

        def force_kill(self) -> None:
            self.force_kill_calls += 1

    turn = StubTurn()
    game = _CleanGame(pid=555)

    # Act
    report = bounded_teardown(turn, [], [game], clock=FakeClock())

    # Assert
    assert game.reap_calls == 1
    assert game.force_kill_calls == 0
    assert report.leftover_pids == ()
