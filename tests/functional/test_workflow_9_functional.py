"""Functional suite for the workflow 9 TTIC reference example (FT-9.3.1, red phase).

TDD red phase: ``examples/workflow_9_ttic_reference.py`` does not exist yet, so
every test below fails with ``ModuleNotFoundError`` until Step 3 lands the example.
Tests call ``main(argv)`` in-process and assert on ``capsys`` stdout; no nested
pytest, no GUI, no subprocesses spawned by the tests themselves.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any, cast

import pytest


def _load_main() -> Callable[..., int]:
    """Import the not-yet-existing example entrypoint (red-state failure point)."""
    module: Any = importlib.import_module("examples.workflow_9_ttic_reference")
    return cast("Callable[..., int]", module.main)


def _live_fixture_procs() -> list[str]:
    """Best-effort scan for leaked fixture processes (empty when psutil missing)."""
    try:
        psutil: Any = importlib.import_module("psutil")
    except ImportError:
        return []
    found: list[str] = []
    for proc in psutil.process_iter(["cmdline"]):
        try:
            cmdline: Any = proc.info.get("cmdline") or []
        except Exception:  # noqa: BLE001 - best-effort cross-platform leak scan
            continue
        joined = " ".join(cmdline)
        if "fixtures" in joined and "app.py" in joined:
            found.append(joined)
    return found


def test_workflow_9_runs_end_to_end_and_reaps(capsys: pytest.CaptureFixture[str]) -> None:
    """FT-9.3.1: main([]) exits 0, prints run_id, and reaps the fixture process."""
    # Arrange: load the reference example entrypoint (ModuleNotFoundError while red).
    main = _load_main()
    # Act: run the workflow end to end in-process.
    exit_code = main([])
    # Assert: clean exit, printed run id, and no leaked fixture subprocess.
    assert exit_code == 0
    out = capsys.readouterr().out
    assert "run_id=" in out
    assert _live_fixture_procs() == []


def test_workflow_9_stdout_tool_results_echo_and_add(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """FT-9.3.1: stdout logs the baseline echo/add tool results over loopback."""
    # Arrange: load the reference example entrypoint (ModuleNotFoundError while red).
    main = _load_main()
    # Act: run the workflow end to end in-process and capture stdout.
    exit_code = main([])
    out = capsys.readouterr().out
    # Assert: echo/add results are logged with the expected payload markers.
    assert exit_code == 0
    assert "[WORKFLOW 9] echo result:" in out
    assert "workflow_9_online" in out
    assert "[WORKFLOW 9] add result:" in out
    assert "42" in out


def test_workflow_9_stdout_tool_results_default_profile(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """FT-9.3.1/ADR-906-Wire: stdout logs the Task 1 default-profile tool results."""
    # Arrange: load the reference example entrypoint (ModuleNotFoundError while red).
    main = _load_main()
    # Act: run the workflow end to end in-process and capture stdout.
    exit_code = main([])
    out = capsys.readouterr().out
    # Assert: readiness/state/reset results match the default-profile wire shapes.
    assert exit_code == 0
    assert "[WORKFLOW 9] taketurn.readiness result:" in out
    assert "True" in out
    assert "[WORKFLOW 9] taketurn.state result:" in out
    assert "state" in out
    assert "[WORKFLOW 9] taketurn.reset result:" in out
    assert "True" in out
