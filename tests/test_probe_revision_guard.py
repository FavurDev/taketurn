"""Green-phase suite for the Task 7 MCP revision-guard probe.

Loads probes/mcp/probe_revision_guard.py via importlib
spec_from_file_location. Headless, no real subprocesses: stdio_client
and ClientSession are mocked per the blueprint.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: repaired ordering-sensitive assertions per sprint review remediation (commit 99b4833).

from __future__ import annotations

import importlib.util
import re
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TypeVar
from unittest import mock

import anyio
import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "probes" / "mcp" / "probe_revision_guard.py"

CURRENT_REVISION = "2026-07-28"
OLDER_REVISION = "2024-11-05"

_T = TypeVar("_T")


def run_async(func: Callable[[], Awaitable[_T]]) -> _T:
    """Drive an async closure to completion via anyio.run."""
    return anyio.run(func)


def load_probe():
    """Load probes/mcp/probe_revision_guard.py; fails in red phase."""
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    # Act
    spec = importlib.util.spec_from_file_location("probe_revision_guard", PROBE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Assert
    return module


def _patch_targets(probe):
    """Return (stdio_path, session_paths) patch targets for the probe."""
    stdio_path = "mcp.client.stdio.stdio_client"
    session_paths = [
        f"{probe.__name__}.ClientSession",
        "mcp.client.session.ClientSession",
    ]
    return stdio_path, session_paths


def _make_stdio_ctx(exc: BaseException | None = None):
    """Build a fake stdio_client context manager (optionally raising)."""

    @asynccontextmanager
    async def _ctx(_params):
        if exc is not None:
            raise exc
        yield (object(), object())

    return _ctx


class _FakeSession:
    """Minimal async ClientSession stand-in with protocol_version surface."""

    def __init__(self, version: Any = None, present: bool = True) -> None:
        self._version = version
        self._present = present

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def initialize(self):
        return None

    @property
    def protocol_version(self):
        if not self._present:
            return None
        return self._version

    def __getattr__(self, name: str):
        if name in ("_protocol_version",):
            if not self._present:
                raise AttributeError(name)
            return self._version
        raise AttributeError(name)


def _run_with_mocks(
    probe,
    fn_name: str,
    version: Any = None,
    present: bool = True,
    exc: BaseException | None = None,
    *args,
):
    """Patch stdio_client + ClientSession, then drive probe coroutine."""
    stdio_path, session_paths = _patch_targets(probe)
    session = _FakeSession(version, present)
    with mock.patch(stdio_path, _make_stdio_ctx(exc)):
        for sp in session_paths:
            try:
                with mock.patch(sp, return_value=session):
                    return run_async(lambda: getattr(probe, fn_name)(*args))
            except (AttributeError, ModuleNotFoundError):
                continue
        with mock.patch.object(
            probe, "ClientSession", return_value=session, create=True
        ):
            return run_async(lambda: getattr(probe, fn_name)(*args))


class _MCPError(Exception):
    def __init__(self, code: int, message: str = "") -> None:
        super().__init__(message)
        self.code = code


def test_probe_inspect_current_revision_observed():
    # Arrange
    probe = load_probe()
    # Act
    obs = _run_with_mocks(
        probe, "inspect_current_revision", CURRENT_REVISION, True, None, "dummy"
    )
    # Assert
    assert obs.status == "OBSERVED"
    assert obs.version == CURRENT_REVISION


def test_probe_inspect_current_revision_not_exposed():
    # Arrange
    probe = load_probe()
    # Act
    obs = _run_with_mocks(probe, "inspect_current_revision", None, False, None, "dummy")
    # Assert
    assert obs.status == "NOT_EXPOSED"
    assert obs.version is None


def test_probe_inspect_older_revision_detected_era_lock():
    # Arrange
    probe = load_probe()
    exc = BaseExceptionGroup("mcp error", [_MCPError(-32022, "Protocol era lock")])
    # Act
    obs = _run_with_mocks(probe, "inspect_older_revision", None, True, exc, "dummy")
    # Assert
    assert obs.status == "DETECTED"
    assert obs.reason == "era_lock_-32022"


def test_probe_inspect_older_revision_detected_version_string():
    # Arrange
    probe = load_probe()
    # Act
    obs = _run_with_mocks(
        probe, "inspect_older_revision", OLDER_REVISION, True, None, "dummy"
    )
    # Assert
    assert obs.status == "DETECTED"
    assert obs.version == OLDER_REVISION


def test_probe_inspect_older_revision_undetected():
    # Arrange
    probe = load_probe()
    # Act
    obs = _run_with_mocks(
        probe, "inspect_older_revision", CURRENT_REVISION, True, None, "dummy"
    )
    # Assert
    assert obs.status == "UNDETECTED"
    assert obs.reason == "silent_fallback"


def test_probe_inspect_older_revision_could_not_determine():
    # Arrange
    probe = load_probe()
    # Act
    obs = _run_with_mocks(
        probe,
        "inspect_older_revision",
        None,
        True,
        BrokenPipeError("Premature EOF"),
        "dummy",
    )
    # Assert
    assert obs.status == "COULD_NOT_DETERMINE"
    assert obs.reason == "premature_eof"


def test_probe_workaround_evaluations():
    # Arrange
    probe = load_probe()
    # Act
    wa = probe.evaluate_workaround_a()
    wb = probe.evaluate_workaround_b()
    # Assert
    assert wa.status == "VIABLE"
    assert wb.status == "VIABLE_WITH_OPERATIONAL_RISK"


def test_probe_verdict_derivation_feasible():
    # Arrange
    probe = load_probe()
    # Act
    verdict, escalation = probe.derive_verdict(
        "OBSERVED", "DETECTED", "VIABLE", "VIABLE_WITH_OPERATIONAL_RISK"
    )
    # Assert
    assert verdict == probe.Verdict.FEASIBLE
    assert escalation == probe.Escalation.NONE


def test_probe_verdict_derivation_feasible_with_caveats():
    # Arrange
    probe = load_probe()
    # Act
    verdict, escalation = probe.derive_verdict(
        "NOT_EXPOSED", "DETECTED", "VIABLE", "VIABLE_WITH_OPERATIONAL_RISK"
    )
    # Assert
    assert verdict == probe.Verdict.FEASIBLE_WITH_CAVEATS
    assert escalation == probe.Escalation.REQUIRED_FOR_BLOCKER_REGISTER


def test_probe_verdict_derivation_infeasible():
    # Arrange
    probe = load_probe()
    # Act
    verdict, escalation = probe.derive_verdict(
        "NOT_EXPOSED", "UNDETECTED", "NOT_VIABLE", "VIABLE_WITH_OPERATIONAL_RISK"
    )
    # Assert
    assert verdict == probe.Verdict.INFEASIBLE
    assert escalation == probe.Escalation.REQUIRED_FOR_BLOCKER_REGISTER


def test_probe_stdout_contract_formatting():
    # Arrange
    probe = load_probe()
    evidence = probe.make_test_evidence_feasible_with_caveats()
    # Act
    output = probe.format_probe_output(evidence)
    # Assert
    assert re.search(
        r"^MCP_CONNECT_CURRENT: Negotiated revision 2026-07-28 -> (OBSERVED|NOT_EXPOSED)",
        output,
        re.M,
    )
    assert re.search(
        r"^MCP_CONNECT_OLDER: Downgrade against 2024-11-05 -> (DETECTED|UNDETECTED|COULD_NOT_DETERMINE)",
        output,
        re.M,
    )
    assert re.search(
        r"^REVISION_GUARD_VERDICT: (FEASIBLE|FEASIBLE_WITH_CAVEATS|INFEASIBLE)",
        output,
        re.M,
    )
    assert re.search(r"^ESCALATION: (NONE|REQUIRED_FOR_BLOCKER_REGISTER)", output, re.M)


def test_probe_adr013_clean_boundary():
    # Arrange
    if not PROBE_PATH.exists():
        pytest.skip(f"probe absent (red phase): {PROBE_PATH}")
    # Act
    source = PROBE_PATH.read_text(encoding="utf-8")
    # Assert
    assert "from src" not in source
    assert "import src" not in source
    assert "taketurn" not in source
    assert "enumerate_windows" not in source
    assert "bounds_and_dpi" not in source
    assert "focus_and_input" not in source
    assert "fixture_server" not in source
