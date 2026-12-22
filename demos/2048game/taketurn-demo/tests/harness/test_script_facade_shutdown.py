"""Headless unit tests for context-owned facade shutdown (TD-P4S3-1, ADR-511).

Covers AC-1 (context-owned facade shutdown and AsyncRuntime thread exit across
success, failure, setup-error, signal, and SystemExit paths), AC-2 (session-less
parent records create no facade), and AC-3 (caller-supplied facades are never
shut down by run_script).
"""

from __future__ import annotations

import io
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import harness.script as script_mod
from harness.config import HarnessConfig
from harness.errors import HarnessError
from harness.script import ScriptTerminated, run_script


def make_config(tmp_path: Path) -> HarnessConfig:
    """Build a minimal HarnessConfig rooted at ``tmp_path``."""
    fake_python = tmp_path / "python.exe"
    fake_python.write_text("", encoding="utf-8")
    game_dir = tmp_path / "game"
    game_dir.mkdir(exist_ok=True)
    return HarnessConfig(
        game_root=game_dir,
        game_python=fake_python,
        storage_root=tmp_path / "storage",
        window_title="Favur 2048",
        launch_timeout_s=5.0,
        teardown_budget_s=2.0,
        platform="windows",
    )


class _SpyRuns:
    """Minimal runs catalog stub."""

    def __init__(self, entries: list[Any] | None = None) -> None:
        self._entries = list(entries) if entries is not None else []

    def list(self) -> list[Any]:
        return list(self._entries)


class SpyTurn:
    """TakeTurn facade test double recording shutdown calls."""

    def __init__(self, entries: list[Any] | None = None) -> None:
        self.shutdown_calls: list[float] = []
        self.runs = _SpyRuns(entries)

    def get_library_version(self) -> str:
        return "0.0.test"

    def shutdown(self, timeout_s: float = 5.0) -> None:
        self.shutdown_calls.append(timeout_s)


class SpyTurnFactory:
    """Callable turn factory double tracking calls and created SpyTurn instances."""

    def __init__(
        self,
        *,
        entries: list[Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.created: list[SpyTurn] = []
        self.calls: list[Path | str] = []
        self.error = error
        self._entries = entries

    def __call__(self, *, storage_root: Path | str) -> SpyTurn:
        self.calls.append(storage_root)
        if self.error is not None:
            raise self.error
        turn = SpyTurn(entries=self._entries)
        self.created.append(turn)
        return turn


class FakeExit:
    """Exit seam double recording exit codes without raising SystemExit."""

    def __init__(self) -> None:
        self.codes: list[int] = []

    def __call__(self, code: int) -> None:
        self.codes.append(code)


def record_with_session(run_id: str) -> SimpleNamespace:
    """Return a session-backed SequenceResult-like object."""
    return SimpleNamespace(run_id=run_id, session_id="sess_0000000000000001")


def record_without_session(run_id: str) -> SimpleNamespace:
    """Return a session-less parent run record (clip-10 shape)."""
    return SimpleNamespace(run_id=run_id)


def runtime_threads() -> set[int]:
    """Return idents of alive threads named ``taketurn-runtime-loop``."""
    return {
        thread.ident
        for thread in threading.enumerate()
        if thread.is_alive() and thread.name == "taketurn-runtime-loop" and thread.ident is not None
    }


def wait_for_no_new_runtime_threads(before: set[int], timeout_s: float = 3.0) -> bool:
    """Poll until no new ``taketurn-runtime-loop`` threads remain alive, or timeout."""
    deadline = time.monotonic() + timeout_s
    while True:
        if runtime_threads().issubset(before):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


# --- Group A: context-owned facade is shut down on every exit path (AC-1) ---


def test_context_owned_facade_shut_down_on_success_path(tmp_path: Path) -> None:
    """TC-01: context-owned facade is shut down on the success path."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = ctx.turn
        ctx.set_run(record_with_session("run_00000000000000a1"))

    # Assert
    assert len(factory.created) == 1
    assert factory.created[0].shutdown_calls == [5.0]
    assert exit_seam.codes == [0]


def test_context_owned_facade_shut_down_on_failure_path(tmp_path: Path) -> None:
    """TC-02: context-owned facade is shut down on the failure path."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = ctx.turn
        ctx.fail("boom")
        ctx.set_run(record_with_session("run_00000000000000a2"))

    # Assert
    assert len(factory.created) == 1
    assert factory.created[0].shutdown_calls == [5.0]
    assert exit_seam.codes == [1]


def test_context_owned_facade_shut_down_on_setup_error_path(tmp_path: Path) -> None:
    """TC-03: context-owned facade is shut down on the setup-error path."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = ctx.turn
        raise HarnessError("setup failed", reason="setup_failed")

    # Assert
    assert len(factory.created) == 1
    assert factory.created[0].shutdown_calls == [5.0]
    assert exit_seam.codes == [2]


def test_context_owned_facade_shut_down_on_signal_path(tmp_path: Path) -> None:
    """TC-04: context-owned facade is shut down on the signal path."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = ctx.turn
        raise ScriptTerminated(15)

    # Assert
    assert len(factory.created) == 1
    assert factory.created[0].shutdown_calls == [5.0]
    assert exit_seam.codes == [143]


def test_context_owned_facade_shut_down_when_default_exit_raises_system_exit(
    tmp_path: Path,
) -> None:
    """TC-05: context-owned facade is shut down when default sys.exit raises SystemExit."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    stdout = io.StringIO()

    # Act
    with pytest.raises(SystemExit):
        with run_script("clip_x", "01", config, turn_factory=factory, stdout=stdout) as ctx:
            _ = ctx.turn
            ctx.set_run(record_with_session("run_00000000000000a3"))

    # Assert
    assert len(factory.created) == 1
    assert factory.created[0].shutdown_calls == [5.0]


def test_raising_bounded_teardown_does_not_change_exit_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-07: a raising bounded_teardown does not change the exit code or escape."""

    # Arrange
    def _raiser(**_kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(script_mod, "bounded_teardown", _raiser)
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = ctx.turn
        ctx.set_run(record_with_session("run_00000000000000a4"))

    # Assert
    assert exit_seam.codes == [0]


# --- Group B: no new AsyncRuntime thread is alive after each path (AC-1) ---


@pytest.mark.parametrize("exit_path", ["success", "failure", "setup_error", "signal"])
def test_no_new_asyncruntime_thread_alive_after_each_exit_path(
    tmp_path: Path,
    exit_path: str,
) -> None:
    """TC-06: no new AsyncRuntime thread remains alive after each exit path."""
    # Arrange
    before = runtime_threads()
    config = make_config(tmp_path)
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script("clip_x", "01", config, exit=exit_seam, stdout=stdout) as ctx:
        _ = ctx.turn
        if exit_path == "success":
            ctx.set_run(record_with_session("run_00000000000000b1"))
        elif exit_path == "failure":
            ctx.fail("boom")
            ctx.set_run(record_with_session("run_00000000000000b2"))
        elif exit_path == "setup_error":
            raise HarnessError("setup failed", reason="setup_failed")
        elif exit_path == "signal":
            raise ScriptTerminated(15)

    # Assert
    assert wait_for_no_new_runtime_threads(before) is True


# --- Group C: session-less parent record creates no facade (AC-2) ---


def test_sessionless_parent_record_creates_no_facade(tmp_path: Path) -> None:
    """TC-08: resolving a session-less parent record creates no facade."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000c1"
    derived = config.storage_root / "runs" / run_id

    # Act
    with run_script(
        "clip_x", "10", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        ctx.set_run(record_without_session(run_id))

    # Assert
    assert factory.calls == []
    assert ctx.package_path == str(derived)
    assert exit_seam.codes == [0]


def test_session_backed_record_uses_catalog_fallback_and_shuts_down_facade(
    tmp_path: Path,
) -> None:
    """TC-09: a session-backed record uses catalog fallback and shuts down its facade."""
    # Arrange
    config = make_config(tmp_path)
    run_id = "run_00000000000000c2"
    factory = SpyTurnFactory(entries=[{"run_id": run_id, "package_path": "/custom/pkg"}])
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        ctx.set_run(record_with_session(run_id))

    # Assert
    assert len(factory.calls) == 1
    assert ctx.package_path == "/custom/pkg"
    assert factory.created[0].shutdown_calls == [5.0]


# --- Group D: caller-supplied facade is not shut down (AC-3) ---


def test_caller_supplied_facade_never_shut_down(tmp_path: Path) -> None:
    """TC-10: a caller-supplied facade used without ctx.turn is never shut down."""
    # Arrange
    config = make_config(tmp_path)
    external = SpyTurn()
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "10", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = external.get_library_version()
        ctx.set_run(record_without_session("run_00000000000000d1"))

    # Assert
    assert external.shutdown_calls == []
    assert factory.calls == []


def test_caller_supplied_facade_untouched_while_context_facade_shut_down(
    tmp_path: Path,
) -> None:
    """TC-11: a caller-supplied facade stays untouched while context facade is shut down."""
    # Arrange
    config = make_config(tmp_path)
    external = SpyTurn()
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "10", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = external.get_library_version()
        _ = ctx.turn
        ctx.set_run(record_with_session("run_00000000000000d2"))

    # Assert
    assert external.shutdown_calls == []
    assert factory.created[0].shutdown_calls == [5.0]


# --- Unit & edge-case tests for new helpers/methods (TC-12..TC-14) ---


def test_facade_factory_error_does_not_attempt_shutdown(tmp_path: Path) -> None:
    """TC-12: a facade the factory failed to build is not shut down."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory(error=HarnessError("factory failed", reason="setup_failed"))
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        try:
            _ = ctx.turn
        except HarnessError:
            pass
        ctx.set_run(record_without_session("run_00000000000000e1"))

    # Assert
    assert factory.created == []
    assert exit_seam.codes == [0]


def test_release_owned_turn_is_idempotent(tmp_path: Path) -> None:
    """TC-13: release_owned_turn returns the owned facade once and then None."""
    # Arrange
    config = make_config(tmp_path)
    factory = SpyTurnFactory()
    exit_seam = FakeExit()
    stdout = io.StringIO()
    first: Any = None
    second: Any = None

    # Act
    with run_script(
        "clip_x", "01", config, turn_factory=factory, exit=exit_seam, stdout=stdout
    ) as ctx:
        _ = ctx.turn
        first = ctx.release_owned_turn()
        second = ctx.release_owned_turn()
        ctx.set_run(record_without_session("run_00000000000000e2"))

    # Assert
    assert first is factory.created[0]
    assert second is None


def test_record_has_session_classifies_records() -> None:
    """TC-14: _record_has_session classifies session-backed vs session-less records."""
    # Arrange
    with_session = record_with_session("r1")
    without_session = record_without_session("r2")
    none_session = SimpleNamespace(run_id="r3", session_id=None)
    empty_session = SimpleNamespace(run_id="r4", session_id="")

    # Act
    helper = script_mod._record_has_session
    results = (
        helper(with_session),
        helper(without_session),
        helper(none_session),
        helper(empty_session),
    )

    # Assert
    assert results == (True, False, False, False)
