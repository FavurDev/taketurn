"""Headless tests for TAKETURN_RUN_SEED parsing and deterministic load_board (Sprint Review Fix 1)."""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest
from src.instrumentation import activate
from src.instrumentation.config.settings import parse_run_seed
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.tools import CoreTools

DOUBLE_MERGE_BOARD: list[list[int]] = [
    [2, 2, 4, 4],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
]


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({}, None),
        ({"TAKETURN_RUN_SEED": ""}, None),
        ({"TAKETURN_RUN_SEED": "0"}, 0),
        ({"TAKETURN_RUN_SEED": "42"}, 42),
        ({"TAKETURN_RUN_SEED": "4294967295"}, 4294967295),
    ],
)
def test_parse_run_seed_table(environ: dict[str, str], expected: int | None) -> None:
    """TEST S1 (valid): parse_run_seed returns None for absent/empty and int for valid decimal seeds."""
    # Act
    result = parse_run_seed(environ)

    # Assert
    assert result == expected


@pytest.mark.parametrize(
    "raw_seed",
    ["abc", "-1", "+1", "1.5", "0x10", "1_000", "4294967296"],
)
def test_parse_run_seed_rejects_invalid_values(raw_seed: str) -> None:
    """TEST S1 (invalid): parse_run_seed raises RunSeedError (ValueError subclass) on invalid values."""
    # Arrange
    from src.instrumentation.config.settings import RunSeedError

    environ = {"TAKETURN_RUN_SEED": raw_seed}

    # Act & Assert
    assert issubclass(RunSeedError, ValueError)
    with pytest.raises(RunSeedError):
        parse_run_seed(environ)


def test_load_board_with_default_seed_is_deterministic(app_factory, tmp_path: Path) -> None:
    """Verify load_board with default_seed=42 produces identical twist and board across apps."""
    # Arrange
    app1 = app_factory(1, tmp_path / "h1.json")
    port1 = ModelPort(app1)
    core1 = CoreTools(port1, default_seed=42)

    app2 = app_factory(2, tmp_path / "h2.json")
    port2 = ModelPort(app2)
    core2 = CoreTools(port2, default_seed=42)

    # Act
    core1.call("load_board", {"board": DOUBLE_MERGE_BOARD, "score": 0})
    core2.call("load_board", {"board": DOUBLE_MERGE_BOARD, "score": 0})
    state1 = core1.call("get_state", {})
    state2 = core2.call("get_state", {})

    # Assert
    assert state1["twist"] == state2["twist"]
    assert state1["board"] == state2["board"] == DOUBLE_MERGE_BOARD


def test_load_board_without_default_seed_keeps_unseeded_behaviour(seeded_port: ModelPort) -> None:
    """Verify CoreTools(port) without default_seed preserves existing load_board invariants."""
    # Arrange
    core = CoreTools(seeded_port)

    # Act
    state = core.call("load_board", {"board": DOUBLE_MERGE_BOARD, "score": 0})

    # Assert
    assert state["board"] == DOUBLE_MERGE_BOARD
    assert state["move_count"] == 0
    assert state["score"] == 0
    assert state["game_over"] is False


def test_activate_tolerates_run_seed_env_and_stays_enabled(
    app_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify activate() accepts TAKETURN_RUN_SEED without disabling instrumentation."""
    # Arrange
    monkeypatch.setenv("TAKETURN_ENABLED", "1")
    monkeypatch.setenv("TAKETURN_TTIC_URL", "ws://127.0.0.1:1")
    monkeypatch.setenv("TAKETURN_TTIC_TOKEN", "test-token")
    monkeypatch.setenv("TAKETURN_RUN_SEED", "42")
    monkeypatch.setenv("FAVUR2048_MCP", "0")
    app1 = app_factory(1, tmp_path / "h1.json")

    # Act
    handle_with_seed = activate(app1, environ=os.environ, stderr=io.StringIO())
    monkeypatch.delenv("TAKETURN_RUN_SEED", raising=False)
    app2 = app_factory(2, tmp_path / "h2.json")
    handle_without_seed = activate(app2, environ=os.environ, stderr=io.StringIO())

    # Assert
    try:
        assert handle_with_seed is not None
        assert handle_without_seed is not None
    finally:
        for handle in (handle_with_seed, handle_without_seed):
            if handle is not None and getattr(handle, "adapters", None) is not None:
                handle.adapters.stop_all()


def test_activate_wires_parsed_run_seed_to_core_tools(
    app_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify activate() passes parse_run_seed(environ) as CoreTools(default_seed=...)."""
    # Arrange
    captured_seeds: list[int | None] = []
    real_core_tools = CoreTools

    def spy_core_tools(port, *, default_seed: int | None = None):
        captured_seeds.append(default_seed)
        return real_core_tools(port, default_seed=default_seed)

    monkeypatch.setattr("src.instrumentation.CoreTools", spy_core_tools)
    monkeypatch.setenv("TAKETURN_ENABLED", "1")
    monkeypatch.setenv("TAKETURN_TTIC_URL", "ws://127.0.0.1:1")
    monkeypatch.setenv("TAKETURN_TTIC_TOKEN", "test-token")
    monkeypatch.setenv("TAKETURN_RUN_SEED", "42")
    monkeypatch.setenv("FAVUR2048_MCP", "0")
    app = app_factory(1, tmp_path / "h_wire.json")

    # Act
    handle = activate(app, environ=os.environ, stderr=io.StringIO())

    # Assert
    try:
        assert handle is not None
        assert captured_seeds == [42]
    finally:
        if handle is not None and getattr(handle, "adapters", None) is not None:
            handle.adapters.stop_all()


def test_seeded_load_board_and_move_yields_identical_board_and_next_spawn(
    app_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify two independent seeded Apps yield identical boards and next spawn after load_board + move."""
    # Arrange
    monkeypatch.setenv("TAKETURN_RUN_SEED", "42")
    run_seed = parse_run_seed(os.environ)

    app1 = app_factory(1, tmp_path / "h1.json")
    core1 = CoreTools(ModelPort(app1), default_seed=run_seed)

    app2 = app_factory(2, tmp_path / "h2.json")
    core2 = CoreTools(ModelPort(app2), default_seed=run_seed)

    # Act
    core1.call("load_board", {"board": DOUBLE_MERGE_BOARD, "score": 0})
    core2.call("load_board", {"board": DOUBLE_MERGE_BOARD, "score": 0})
    moved1 = app1.apply_move("left")
    moved2 = app2.apply_move("left")
    state1 = core1.call("get_state", {})
    state2 = core2.call("get_state", {})

    # Assert
    assert moved1 is True
    assert moved2 is True
    assert state1["board"] == state2["board"]
    assert state1["twist"] == state2["twist"]


def test_activate_refuses_non_numeric_run_seed_with_single_stderr_line_and_nonzero_exit(
    app_factory, tmp_path: Path
) -> None:
    """TEST S2 (AC-2 item 7): TAKETURN_RUN_SEED='abc' prints exactly one stderr line and exits non-zero."""
    # Arrange
    app = app_factory(1, tmp_path / "h_s2.json")
    stderr = io.StringIO()
    environ = {"TAKETURN_RUN_SEED": "abc"}

    # Act
    handle = None
    try:
        with pytest.raises(SystemExit) as excinfo:
            handle = activate(app, environ=environ, stderr=stderr)
    finally:
        if handle is not None and getattr(handle, "adapters", None) is not None:
            handle.adapters.stop_all()

    # Assert
    assert excinfo.value.code == 2
    lines = stderr.getvalue().splitlines()
    assert len(lines) == 1
    assert "run seed refused" in lines[0]


@pytest.mark.parametrize("bad_seed", ["-1", "4294967296"])
def test_activate_refuses_negative_and_out_of_range_run_seed(
    app_factory, tmp_path: Path, bad_seed: str
) -> None:
    """TEST S3 (AC-2 item 7): '-1' and '4294967296' each emit one stderr refusal line and exit 2."""
    # Arrange
    app = app_factory(1, tmp_path / f"h_s3_{bad_seed}.json")
    stderr = io.StringIO()
    environ = {"TAKETURN_RUN_SEED": bad_seed}

    # Act
    with pytest.raises(SystemExit) as excinfo:
        activate(app, environ=environ, stderr=stderr)

    # Assert
    assert excinfo.value.code == 2
    lines = stderr.getvalue().splitlines()
    assert len(lines) == 1
    assert "run seed refused" in lines[0]


@pytest.mark.parametrize("seed_value", ["", None])
def test_activate_accepts_empty_and_absent_run_seed(
    app_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seed_value: str | None
) -> None:
    """TEST S4 (AC-2 item 7): empty or absent TAKETURN_RUN_SEED is accepted with default_seed=None."""
    # Arrange
    captured_seeds: list[int | None] = []
    real_core_tools = CoreTools

    def spy_core_tools(port, *, default_seed: int | None = None):
        captured_seeds.append(default_seed)
        return real_core_tools(port, default_seed=default_seed)

    monkeypatch.setattr("src.instrumentation.CoreTools", spy_core_tools)
    environ: dict[str, str] = {
        "TAKETURN_ENABLED": "1",
        "TAKETURN_TTIC_URL": "ws://127.0.0.1:1",
        "TAKETURN_TTIC_TOKEN": "test-token",
        "FAVUR2048_MCP": "0",
    }
    if seed_value is not None:
        environ["TAKETURN_RUN_SEED"] = seed_value
    app = app_factory(1, tmp_path / "h_s4.json")
    stderr = io.StringIO()

    # Act
    handle = activate(app, environ=environ, stderr=stderr)

    # Assert
    try:
        assert handle is not None
        assert captured_seeds == [None]
    finally:
        if handle is not None and getattr(handle, "adapters", None) is not None:
            handle.adapters.stop_all()


def test_activate_refuses_invalid_run_seed_when_instrumentation_enabled(
    app_factory, tmp_path: Path
) -> None:
    """TEST S5 (AC-2 item 7): enabled instrumentation with TAKETURN_RUN_SEED='abc' refuses and exits 2."""
    # Arrange
    app = app_factory(1, tmp_path / "h_s5.json")
    stderr = io.StringIO()
    environ = {
        "TAKETURN_ENABLED": "1",
        "TAKETURN_TTIC_URL": "ws://127.0.0.1:1",
        "TAKETURN_TTIC_TOKEN": "test-token",
        "TAKETURN_RUN_SEED": "abc",
        "FAVUR2048_MCP": "0",
    }

    # Act
    with pytest.raises(SystemExit) as excinfo:
        activate(app, environ=environ, stderr=stderr)

    # Assert
    assert excinfo.value.code == 2
    lines = stderr.getvalue().splitlines()
    assert len(lines) == 1
    assert "run seed refused" in lines[0]
