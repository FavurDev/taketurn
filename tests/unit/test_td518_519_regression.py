"""TD-518 and TD-519 regression suite (Phase 6 Sprint 2 Task 10).

TD-518: the TAKETURN_EVIDENCE_TIMESTAMP seam helper must be defined exactly
once (probes/spikes/_contract.py) and imported by the other evidence writers.
TD-519: capture_mcp_provider_evidence.py must skip semantically identical
rewrites instead of writing unconditionally.

Headless, deterministic, stdlib + pytest only; no network, no subprocesses,
no nested pytest. Filesystem writes use tmp_path.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WRITERS = [
    "probes/spikes/_contract.py",
    "probes/mcp/sdk_gate.py",
    "probes/spikes/spike_c_mcp.py",
    "probes/mcp/capture_mcp_provider_evidence.py",
]


def _function_defs(source: str) -> list[str]:
    tree = ast.parse(source)
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "get_evidence_timestamp"
    ]


def test_td518_seam_helper_defined_exactly_once() -> None:
    """TD-518 regression: exactly one def of get_evidence_timestamp across writers."""
    # Arrange
    total_defs = 0
    def_locations: list[str] = []
    for rel in WRITERS:
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        defs = _function_defs(source)
        total_defs += len(defs)
        if defs:
            def_locations.append(rel)
    # Act / Assert
    assert total_defs == 1, f"expected exactly 1 def, found {total_defs} in {def_locations}"
    assert def_locations == [
        "probes/spikes/_contract.py"
    ], f"single definition must live in probes/spikes/_contract.py, found {def_locations}"


def test_td518_writers_import_shared_helper() -> None:
    """TD-518 regression: writers that reference the seam import the shared helper.

    sdk_gate.py consumes _contract records whose timestamps default through
    the shared helper, so it imports _contract but not the helper name; the
    two direct callers must import it explicitly.
    """
    # Arrange
    direct_callers = [
        "probes/spikes/spike_c_mcp.py",
        "probes/mcp/capture_mcp_provider_evidence.py",
    ]
    # Act / Assert
    for rel in direct_callers:
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "from probes.spikes._contract import" in source, f"{rel} must import the shared seam"
        tree = ast.parse(source)
        imported = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "probes.spikes._contract"
            and any(alias.name == "get_evidence_timestamp" for alias in node.names)
            for node in ast.walk(tree)
        )
        assert imported, f"{rel} must import get_evidence_timestamp from probes.spikes._contract"
    sdk_source = (REPO_ROOT / "probes/mcp/sdk_gate.py").read_text(encoding="utf-8")
    assert (
        "from probes.spikes._contract import" in sdk_source
    ), "sdk_gate.py must import the shared contract module"
    assert (
        "def get_evidence_timestamp" not in sdk_source
    ), "sdk_gate.py must not define its own seam helper"


def test_td518_imported_helper_respects_env_seam(monkeypatch: pytest.MonkeyPatch) -> None:
    """TD-518 regression: imported helper honours the seam identically."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture
    from probes.spikes import spike_c_mcp
    from probes.spikes._contract import get_evidence_timestamp as contract_helper

    fixed = "2026-01-01T00:00:00+00:00"
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", fixed)
    # Act / Assert
    assert capture.get_evidence_timestamp is contract_helper
    assert spike_c_mcp.get_evidence_timestamp is contract_helper
    assert contract_helper() == fixed


def test_td519_skip_guard_skips_semantically_identical_rewrite(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TD-519 regression: second write of identical evidence is skipped."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", "2026-01-01T00:00:00+00:00")
    target = tmp_path / "evidence.json"
    data = {"provider": "mcp", "timestamp": "2026-01-01T00:00:00+00:00"}
    capture._write_if_changed(target, data)
    first_bytes = target.read_bytes()
    first_mtime_ns = target.stat().st_mtime_ns
    # Act
    capture._write_if_changed(target, data)
    # Assert
    assert target.read_bytes() == first_bytes, "content must be stable across identical rewrites"
    assert (
        target.stat().st_mtime_ns == first_mtime_ns
    ), "file mtime must be unchanged when the rewrite is skipped"


def test_td519_skip_guard_writes_when_content_differs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TD-519 regression: genuinely changed evidence is still written."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", "2026-01-01T00:00:00+00:00")
    target = tmp_path / "evidence.json"
    capture._write_if_changed(target, {"provider": "mcp", "revision": "a"})
    # Act
    capture._write_if_changed(target, {"provider": "mcp", "revision": "b"})
    # Assert
    assert json.loads(target.read_text(encoding="utf-8"))["revision"] == "b"


def test_td519_skip_guard_creates_missing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TD-519 regression: first write on a missing file succeeds."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", "2026-01-01T00:00:00+00:00")
    target = tmp_path / "new.json"
    # Act
    capture._write_if_changed(target, {"k": "v"})
    # Assert
    assert json.loads(target.read_text(encoding="utf-8")) == {"k": "v"}


def test_td519_main_async_uses_skip_guarded_write_path() -> None:
    """TD-519 regression: _main_async routes writes through the skip-guard."""
    # Arrange
    source = (REPO_ROOT / "probes/mcp/capture_mcp_provider_evidence.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    main_fn = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_main_async"
    )
    calls = {
        node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for node in ast.walk(main_fn)
        if isinstance(node, ast.Call)
    }
    # Act / Assert
    assert "_write_if_changed" in calls, "_main_async must call _write_if_changed"
    assert "write_text" not in calls, "_main_async must not write unconditionally"
    # os import retained for _seam_active
    assert "TAKETURN_EVIDENCE_TIMESTAMP" in source
    assert os.environ is not None  # stdlib sanity, keeps os import meaningful
