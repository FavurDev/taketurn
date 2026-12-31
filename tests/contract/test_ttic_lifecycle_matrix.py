"""7-row TTIC lifecycle contract matrix suite (Phase 9 Sprint 1 Task 3, red phase).

Drives the frozen Task 2 run_lifecycle engine over the Task 1 LIFECYCLE_ROWS
spec via the planned tests/contract/lifecycle_harness.py adapter surface.
lifecycle_harness.py does NOT exist yet, so this module fails on import
 (import-red) until Step 3 creates it.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 3: Created 7-row lifecycle contract matrix suite.
from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest

from tools.lifecycle_models import STATUS_ENVIRONMENT_LIMITED, STATUS_PASS
from tools.lifecycle_spec import LIFECYCLE_ROWS
from tests.contract.lifecycle_harness import (
    LifecycleHarnessLauncher,
    adapt_spec_row,
    run_row,
)

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

# A row compiles its fixture first, which can take a while on a clean machine.
_BOUND = 720.0
_WORKSPACE_ROOT = Path(__file__).resolve().parents[2]


def _probe_toolchain(toolchain: str) -> bool:
    return shutil.which(toolchain) is not None


async def _run_row_async(
    row_dict: dict[str, Any], service: Any, listener_url: str, loop: Any
) -> Any:
    # Arrange
    row = adapt_spec_row(row_dict)
    probe = _probe_toolchain
    launcher = LifecycleHarnessLauncher(service, listener_url, loop, _WORKSPACE_ROOT)
    # Act
    outcome = await asyncio.to_thread(run_row, row, launcher, probe)
    # Assert handled by caller
    return outcome


@pytest.mark.parametrize(
    "row_dict", list(LIFECYCLE_ROWS), ids=[str(r["language"]) for r in LIFECYCLE_ROWS]
)
async def test_ttic_lifecycle_matrix(row_dict: dict[str, Any], ttic_environment: Any) -> None:
    # Arrange
    service = ttic_environment.service
    listener_url = ttic_environment.listener_url
    loop = ttic_environment.loop
    # Act
    outcome = await asyncio.wait_for(
        _run_row_async(row_dict, service, listener_url, loop), timeout=_BOUND
    )
    # Assert
    if outcome.status == STATUS_ENVIRONMENT_LIMITED:
        pytest.skip(
            f"ENVIRONMENT_LIMITED:toolchain - {row_dict['toolchain']} not found on this host"
        )
    if outcome.status != STATUS_PASS:
        failed = [(s.name, s.ok, s.detail) for s in outcome.steps if not s.ok]
        pytest.fail("Lifecycle matrix row failed: " + str(failed))
    assert outcome.status == STATUS_PASS


async def test_ttic_lifecycle_matrix_absent_toolchain_skips(ttic_environment: Any) -> None:
    # Arrange
    from tests.contract.lifecycle_harness import HarnessFixtureClient  # noqa: F401

    service = ttic_environment.service
    listener_url = ttic_environment.listener_url
    loop = ttic_environment.loop
    row_dict: dict[str, Any] = {
        "language": "mock_lang",
        "fixture_dir": "fixtures/ttic/python",
        "launch": ("definitely_missing_binary_xyz", "app.py"),
        "toolchain": "definitely_missing_binary_xyz",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    }
    # Act
    outcome = await asyncio.wait_for(
        _run_row_async(row_dict, service, listener_url, loop), timeout=_BOUND
    )
    # Assert
    assert outcome.status == STATUS_ENVIRONMENT_LIMITED
    pytest.skip(f"ENVIRONMENT_LIMITED:toolchain - {row_dict['toolchain']} not found on this host")


def test_adapt_spec_row_invariants() -> None:
    # Arrange
    raw: dict[str, Any] = {
        "language": "python",
        "fixture_dir": "fixtures/ttic/python",
        "launch": ("python", "fixtures/ttic/python/app.py"),
        "toolchain": "python",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    }
    # Act
    row = adapt_spec_row(raw)
    # Assert
    assert row.language == "python"
    assert row.toolchain == "python"
    assert len(row.tools_expected) >= 2
    assert row.valid_call[0] == "add"
    assert row.valid_call[2] == {"sum": 5}
    assert row.invalid_call == ("add", {"a": "x"})
    assert row.expected_error_code == -32602
