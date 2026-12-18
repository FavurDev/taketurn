"""Headless unit tests for harness.script signal handling and RunRecord finalisation (GR-166eeb33.1.5)."""

from __future__ import annotations

import io
import json
import signal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import harness.script as script_mod
from harness.config import HarnessConfig


def _make_config(tmp_path: Path) -> HarnessConfig:
    """Build a minimal HarnessConfig rooted in tmp_path."""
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


def test_signal_handler_raises_script_terminated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    config = _make_config(tmp_path)
    installed: dict[int, Any] = {}
    orig_getsignal = signal.getsignal

    def _fake_signal(sig: int, handler: Any) -> Any:
        prev = installed.get(int(sig), orig_getsignal(sig))
        installed[int(sig)] = handler
        return prev

    monkeypatch.setattr(signal, "signal", _fake_signal)
    stream = io.StringIO()
    exit_codes: list[int] = []
    captured_handler: Any = None
    # Act
    with script_mod.run_script(
        "clip_x",
        "01",
        config,
        turn_factory=lambda **_kw: SimpleNamespace(),
        exit=exit_codes.append,
        stdout=stream,
    ):
        captured_handler = installed.get(int(signal.SIGTERM))
    # Assert
    assert callable(captured_handler), "SIGTERM handler was not installed by run_script"
    terminated_cls = getattr(script_mod, "ScriptTerminated")
    with pytest.raises(terminated_cls) as excinfo:
        captured_handler(signal.SIGTERM, None)
    assert excinfo.value.signum == int(signal.SIGTERM)


def test_terminated_run_writes_failed_record_and_teardown_called(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    config = _make_config(tmp_path)
    fake_turn = SimpleNamespace(name="fake_turn")
    teardown_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        script_mod,
        "bounded_teardown",
        lambda **kwargs: teardown_calls.append(kwargs),
        raising=True,
    )
    exit_codes: list[int] = []
    stream = io.StringIO()
    terminated_cls = getattr(script_mod, "ScriptTerminated")
    fake_result = SimpleNamespace(run_id="run-sig-01")
    # Act
    with script_mod.run_script(
        "clip_x",
        "01",
        config,
        turn_factory=lambda **_kw: fake_turn,
        exit=exit_codes.append,
        stdout=stream,
    ) as ctx:
        _ = ctx.turn
        ctx.set_run(fake_result)
        raise terminated_cls(15)
    # Assert
    assert exit_codes == [143]
    assert len(teardown_calls) == 1
    assert teardown_calls[0].get("turn") is fake_turn
    record_files = list(config.storage_root.rglob("*.json"))
    assert record_files, "expected RunRecord JSON to be written on signal termination"
    payload = json.loads(record_files[0].read_text(encoding="utf-8"))
    assert payload["status"] == "failed"
    assert payload["failure"]["error_type"] == "SignalTerminated"


def test_handlers_restored_after_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    config = _make_config(tmp_path)
    calls: list[tuple[int, Any]] = []
    prev_term = signal.getsignal(signal.SIGTERM)
    prev_int = signal.getsignal(signal.SIGINT)

    def _fake_signal(sig: int, handler: Any) -> Any:
        calls.append((int(sig), handler))
        return prev_term if sig == signal.SIGTERM else prev_int

    monkeypatch.setattr(signal, "signal", _fake_signal)
    stream = io.StringIO()
    exit_codes: list[int] = []
    # Act
    with script_mod.run_script(
        "clip_x",
        "01",
        config,
        turn_factory=lambda **_kw: SimpleNamespace(),
        exit=exit_codes.append,
        stdout=stream,
    ):
        pass
    # Assert
    term_calls = [h for s, h in calls if s == int(signal.SIGTERM)]
    int_calls = [h for s, h in calls if s == int(signal.SIGINT)]
    assert len(term_calls) >= 2 and term_calls[-1] is prev_term
    assert len(int_calls) >= 2 and int_calls[-1] is prev_int


def test_signal_install_skipped_off_main_thread(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    config = _make_config(tmp_path)

    def _raise_value_error(_sig: int, _handler: Any) -> Any:
        raise ValueError("signal only works in main thread of the main interpreter")

    monkeypatch.setattr(signal, "signal", _raise_value_error)
    stream = io.StringIO()
    exit_codes: list[int] = []
    ran = {"body": False}
    # Act
    with script_mod.run_script(
        "clip_x",
        "01",
        config,
        turn_factory=lambda **_kw: SimpleNamespace(),
        exit=exit_codes.append,
        stdout=stream,
    ) as ctx:
        ctx.set_run(SimpleNamespace(run_id="run-sig-off-thread"))
        ran["body"] = True
    # Assert
    assert ran["body"] is True
    assert exit_codes == [0]
