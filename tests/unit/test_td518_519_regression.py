"""TD-518 and TD-519 behavioural regression suite (Phase 6 Sprint 2 Task 10).

TD-518: all evidence writers resolve identical timestamps through the
shared TAKETURN_EVIDENCE_TIMESTAMP seam (probes/spikes/_contract.py).
TD-519: capture_mcp_provider_evidence.py skips semantically identical
rewrites instead of writing unconditionally.

Behavioural only: no AST walking, no source parsing. Headless,
deterministic, stdlib + pytest only; no network, no subprocesses,
no nested pytest. Filesystem writes use tmp_path.
"""

from __future__ import annotations

import datetime
import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

FIXED_TS = "2026-01-01T00:00:00+00:00"
_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$")


def test_td518_writers_agree_on_frozen_seam_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    """TD-518: frozen seam yields identical timestamps across writers."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture_module
    from probes.spikes import spike_c_mcp as spike_c_module
    from probes.spikes._contract import get_evidence_timestamp as contract_helper

    capture_helper: Callable[[], str] = getattr(capture_module, "get_evidence_timestamp")
    spike_c_helper: Callable[[], str] = getattr(spike_c_module, "get_evidence_timestamp")
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    # Act
    ts_contract = contract_helper()
    ts_capture = capture_helper()
    ts_spike_c = spike_c_helper()
    # Assert
    assert ts_contract == FIXED_TS
    assert ts_capture == FIXED_TS
    assert ts_spike_c == FIXED_TS
    assert ts_contract == ts_capture == ts_spike_c


def test_td518_writers_agree_on_live_clock_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    """TD-518: unset seam yields ISO-8601 UTC timestamps within 2s of each other."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture_module
    from probes.spikes import spike_c_mcp as spike_c_module
    from probes.spikes._contract import get_evidence_timestamp as contract_helper

    capture_helper: Callable[[], str] = getattr(capture_module, "get_evidence_timestamp")
    spike_c_helper: Callable[[], str] = getattr(spike_c_module, "get_evidence_timestamp")
    monkeypatch.delenv("TAKETURN_EVIDENCE_TIMESTAMP", raising=False)
    # Act
    ts_contract = contract_helper()
    ts_capture = capture_helper()
    ts_spike_c = spike_c_helper()
    # Assert
    assert _ISO_UTC_RE.match(ts_contract) is not None, f"Not ISO UTC: {ts_contract}"
    assert _ISO_UTC_RE.match(ts_capture) is not None, f"Not ISO UTC: {ts_capture}"
    assert _ISO_UTC_RE.match(ts_spike_c) is not None, f"Not ISO UTC: {ts_spike_c}"
    parsed = [
        datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        for ts in (ts_contract, ts_capture, ts_spike_c)
    ]
    for first in parsed:
        for second in parsed:
            assert abs((first - second).total_seconds()) < 2.0


def test_td518_imported_helper_respects_env_seam(monkeypatch: pytest.MonkeyPatch) -> None:
    """TD-518 regression: imported helper honours the seam identically."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture_module
    from probes.spikes import spike_c_mcp as spike_c_module
    from probes.spikes._contract import get_evidence_timestamp as contract_helper

    capture_helper: Callable[[], str] = getattr(capture_module, "get_evidence_timestamp")
    spike_c_helper: Callable[[], str] = getattr(spike_c_module, "get_evidence_timestamp")
    fixed = "2026-01-01T00:00:00+00:00"
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", fixed)
    # Act / Assert
    assert capture_helper is contract_helper
    assert spike_c_helper is contract_helper
    assert contract_helper() == fixed


def test_td519_capture_execution_avoids_redundant_write_on_unchanged_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TD-519: identical evidence rewritten through the guard leaves mtime/bytes intact."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    target = tmp_path / "evidence.json"
    data = {"provider": "mcp", "timestamp": FIXED_TS}
    capture._write_if_changed(target, data)
    initial_bytes = target.read_bytes()
    initial_mtime_ns = target.stat().st_mtime_ns
    # Act
    capture._write_if_changed(target, data)
    # Assert
    assert target.read_bytes() == initial_bytes, "content must be stable across identical rewrites"
    assert (
        target.stat().st_mtime_ns == initial_mtime_ns
    ), "file mtime must be unchanged when rewrite is skipped"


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
