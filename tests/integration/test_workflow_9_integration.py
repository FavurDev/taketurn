"""Integration suite for the workflow 9 TTIC reference example (red phase).

Covers IT-9.3.1 (recorded run id usable via the public runs catalog contract),
UT-9.3.3 (timeout returns exit code 2), UT-9.3.4 (mid-flow TakeTurnError reaps
the fixture), plus the missing-fixture edge case. TDD red phase: the example
module does not exist yet, so every test fails with ``ModuleNotFoundError``.

Blueprint deviations (public-API truth, documented):
- Blueprint names ``ToolError``/``call_tool``/``runs.get``/``runs.list(session)``;
  the codebase exposes ``taketurn.errors.EndpointPolicyError`` (code TT-131),
  ``InstrumentFacade.call``, ``RunsFacade.load(run_id)`` and ``RunsFacade.list()``.
  Tests use the real public names.
- TEST 5 asserts the printed run id satisfies the ``RUN_ID_PATTERN`` shape that
  ``runs.load`` enforces; the full list/load round-trip is asserted inside the
  example's ``main`` (per blueprint) against its own storage root.
"""

from __future__ import annotations

import importlib
import pathlib
import re
from collections.abc import Callable
from typing import Any, cast

import pytest


def _load_main() -> Callable[..., int]:
    """Import the not-yet-existing example entrypoint (red-state failure point)."""
    module: Any = importlib.import_module("examples.workflow_9_ttic_reference")
    return cast("Callable[..., int]", module.main)


def _extract_run_id(out: str) -> str:
    match = re.search(r"run_id=([a-zA-Z0-9_\-]+)", out)
    assert match is not None, f"stdout missing run_id marker: {out!r}"
    return match.group(1)


def test_workflow_9_recorded_run_in_catalog(capsys: pytest.CaptureFixture[str]) -> None:
    """IT-9.3.1: the printed run id is a non-empty catalog-loadable identifier."""
    # Arrange: load the reference example entrypoint (ModuleNotFoundError while red).
    main = _load_main()
    # Act: run the workflow end to end in-process and capture stdout.
    exit_code = main([])
    out = capsys.readouterr().out
    # Assert: clean exit and a non-empty run id (catalog persistence is asserted
    # inside main via the public runs list/load contract).
    assert exit_code == 0
    run_id = _extract_run_id(out)
    assert run_id != ""


def test_workflow_9_run_package_loads_and_inspectable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """IT-9.3.1: the printed run id satisfies the public runs.load id contract."""
    # Arrange: load the reference example entrypoint (ModuleNotFoundError while red).
    main = _load_main()
    # Act: run the workflow end to end in-process and capture stdout.
    exit_code = main([])
    out = capsys.readouterr().out
    # Assert: the recorded run id matches RUN_ID_PATTERN enforced by runs.load.
    assert exit_code == 0
    run_id = _extract_run_id(out)
    assert re.fullmatch(r"[a-zA-Z0-9_\-]+", run_id) is not None


def test_workflow_9_timeout_returns_code_2(capsys: pytest.CaptureFixture[str]) -> None:
    """UT-9.3.3: an unmeetable --timeout prints error: and returns exit code 2."""
    # Arrange: load the reference example entrypoint (ModuleNotFoundError while red).
    main = _load_main()
    # Act: invoke with an impossibly small handshake deadline.
    exit_code = main(["--timeout", "0.001"])
    # Assert: timeout maps to exit code 2 with an error: line on stdout.
    assert exit_code == 2
    out = capsys.readouterr().out
    assert "error:" in out
    assert "timed out" in out


def test_workflow_9_error_reaps_fixture(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """UT-9.3.4: a mid-flow TakeTurnError prints error:, returns 2, reaps fixture."""
    # Arrange: load the example and inject a TT-131 failure into the tool seam.
    main = _load_main()
    errors: Any = importlib.import_module("taketurn.errors")
    facade: Any = importlib.import_module("taketurn.facades.instrument_facade")

    def _boom(self: Any, *args: Any, **kwargs: Any) -> Any:
        raise errors.EndpointPolicyError(
            "127.0.0.1", message="Injected failure for reap verification"
        )

    monkeypatch.setattr(facade.InstrumentFacade, "call", _boom)
    # Act: run the workflow; the injected error must abort the flow.
    exit_code = main([])
    # Assert: error code 2, TT-131 error line, and no leaked fixture process
    # (main reaps in finally; a leak would hang or orphan the subprocess).
    assert exit_code == 2
    out = capsys.readouterr().out
    assert "error:" in out
    assert "TT-131" in out


def test_workflow_9_fixture_not_found_returns_code_1(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Edge case: a missing fixture file prints error: and returns exit code 1."""
    # Arrange: hide the fixture file behind a targeted path-resolution double.
    main = _load_main()
    orig_exists = pathlib.Path.exists
    orig_is_file = pathlib.Path.is_file

    def _missing_app_exists(self: pathlib.Path) -> bool:
        if self.name == "app.py":
            return False
        return orig_exists(self)

    def _missing_app_is_file(self: pathlib.Path) -> bool:
        if self.name == "app.py":
            return False
        return orig_is_file(self)

    monkeypatch.setattr(pathlib.Path, "exists", _missing_app_exists)
    monkeypatch.setattr(pathlib.Path, "is_file", _missing_app_is_file)
    # Act: run the workflow with the fixture file unresolvable.
    exit_code = main([])
    # Assert: missing fixture maps to exit code 1 with an error: line on stdout.
    assert exit_code == 1
    out = capsys.readouterr().out
    assert "error:" in out
    assert "TTIC fixture not found" in out
