"""TD-518 and TD-519 behavioural regression suite (TD-GP7-2 closure).

TD-518: all evidence writers resolve identical timestamps through the
shared TAKETURN_EVIDENCE_TIMESTAMP seam (probes/spikes/_contract.py).
TD-519: capture_mcp_provider_evidence.py skips identical rewrites
instead of writing unconditionally.

Behavioural only: no AST walking, no source parsing, no helper-identity
checks. Headless, deterministic, stdlib + pytest only; no network,
no subprocesses, no nested pytest. Filesystem writes use tmp_path.
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Any

import pytest

FIXED_TS = "2026-01-01T00:00:00+00:00"
_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$")


def _parse_iso_utc(value: str) -> datetime.datetime:
    """Parse an ISO-8601 UTC timestamp into an aware datetime."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def test_td518_writers_agree_on_frozen_seam_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    """TD-518: frozen seam yields identical timestamps across all evidence writers."""
    # Arrange
    from probes.mcp.capture_mcp_provider_evidence import (  # type: ignore[attr-defined]
        get_evidence_timestamp as capture_helper,
    )
    from probes.spikes._contract import get_evidence_timestamp as contract_helper
    from probes.spikes.spike_c_mcp import get_evidence_timestamp as spike_c_helper  # type: ignore[attr-defined]

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    # Act
    ts_contract = contract_helper()
    ts_capture = capture_helper()
    ts_spike_c = spike_c_helper()
    # Assert
    assert ts_contract == FIXED_TS
    assert ts_capture == FIXED_TS
    assert ts_spike_c == FIXED_TS
    assert ts_contract == ts_capture
    assert ts_capture == ts_spike_c


def test_td518_writers_agree_on_live_clock_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    """TD-518: live clock yields ISO-8601 UTC timestamps within a bounded window."""
    # Arrange
    from probes.mcp.capture_mcp_provider_evidence import (  # type: ignore[attr-defined]
        get_evidence_timestamp as capture_helper,
    )
    from probes.spikes._contract import get_evidence_timestamp as contract_helper
    from probes.spikes.spike_c_mcp import get_evidence_timestamp as spike_c_helper  # type: ignore[attr-defined]

    monkeypatch.delenv("TAKETURN_EVIDENCE_TIMESTAMP", raising=False)
    # Act
    ts_contract = contract_helper()
    ts_capture = capture_helper()
    ts_spike_c = spike_c_helper()
    # Assert
    assert _ISO_UTC_RE.match(ts_contract) is not None, f"Not ISO UTC: {ts_contract}"
    assert _ISO_UTC_RE.match(ts_capture) is not None, f"Not ISO UTC: {ts_capture}"
    assert _ISO_UTC_RE.match(ts_spike_c) is not None, f"Not ISO UTC: {ts_spike_c}"
    parsed = [_parse_iso_utc(ts) for ts in (ts_contract, ts_capture, ts_spike_c)]
    for first in parsed:
        for second in parsed:
            assert abs((first - second).total_seconds()) < 2.0


def test_td518_writers_agree_on_advancing_clock_seam(monkeypatch: pytest.MonkeyPatch) -> None:
    """TD-518: advancing clock seam yields distinct progressing timestamps across writers."""
    # Arrange
    from probes.mcp.capture_mcp_provider_evidence import (  # type: ignore[attr-defined]
        get_evidence_timestamp as capture_helper,
    )
    from probes.spikes._contract import get_evidence_timestamp as contract_helper
    from probes.spikes.spike_c_mcp import get_evidence_timestamp as spike_c_helper  # type: ignore[attr-defined]

    timestamp_t1 = "2026-01-01T00:00:01+00:00"
    timestamp_t2 = "2026-01-01T00:00:02+00:00"
    timestamp_t3 = "2026-01-01T00:00:03+00:00"
    # Act & Assert: step 1
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", timestamp_t1)
    ts_1_contract = contract_helper()
    ts_1_capture = capture_helper()
    ts_1_spike_c = spike_c_helper()
    assert ts_1_contract == timestamp_t1
    assert ts_1_capture == timestamp_t1
    assert ts_1_spike_c == timestamp_t1
    # Act & Assert: step 2
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", timestamp_t2)
    ts_2_contract = contract_helper()
    ts_2_capture = capture_helper()
    ts_2_spike_c = spike_c_helper()
    assert ts_2_contract == timestamp_t2
    assert ts_2_capture == timestamp_t2
    assert ts_2_spike_c == timestamp_t2
    # Act & Assert: step 3
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", timestamp_t3)
    ts_3_contract = contract_helper()
    ts_3_capture = capture_helper()
    ts_3_spike_c = spike_c_helper()
    assert ts_3_contract == timestamp_t3
    assert ts_3_capture == timestamp_t3
    assert ts_3_spike_c == timestamp_t3
    # Assert ordering and cross-writer agreement
    assert ts_1_contract < ts_2_contract
    assert ts_2_contract < ts_3_contract
    assert ts_1_capture == ts_1_contract == ts_1_spike_c
    assert ts_2_capture == ts_2_contract == ts_2_spike_c
    assert ts_3_capture == ts_3_contract == ts_3_spike_c


def test_td519_skip_guard_skips_identical_rewrite_preserving_mtime_and_bytes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TD-519: identical evidence rewritten through the guard leaves mtime and bytes unchanged."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    target_path = tmp_path / "evidence.json"
    evidence_data: dict[str, Any] = {"provider": "mcp", "timestamp": FIXED_TS}
    capture._write_if_changed(target_path, evidence_data)
    initial_bytes = target_path.read_bytes()
    initial_mtime_ns = target_path.stat().st_mtime_ns
    # Act
    capture._write_if_changed(target_path, evidence_data)
    # Assert
    final_bytes = target_path.read_bytes()
    final_mtime_ns = target_path.stat().st_mtime_ns
    assert final_bytes == initial_bytes
    assert final_mtime_ns == initial_mtime_ns


def test_td519_skip_guard_writes_when_content_differs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TD-519: genuinely changed evidence updates file content."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    target_path = tmp_path / "evidence.json"
    initial_data: dict[str, Any] = {"provider": "mcp", "revision": "rev_a"}
    updated_data: dict[str, Any] = {"provider": "mcp", "revision": "rev_b"}
    capture._write_if_changed(target_path, initial_data)
    # Act
    capture._write_if_changed(target_path, updated_data)
    # Assert
    updated_text = target_path.read_text(encoding="utf-8")
    parsed_json: dict[str, Any] = json.loads(updated_text)
    assert parsed_json["revision"] == "rev_b"
    assert parsed_json["provider"] == "mcp"


def test_td519_skip_guard_creates_missing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TD-519: write to a nonexistent file path creates the file."""
    # Arrange
    from probes.mcp import capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    target_path = tmp_path / "new_evidence.json"
    payload: dict[str, Any] = {"status": "ok", "count": 42}
    assert not target_path.exists()
    # Act
    capture._write_if_changed(target_path, payload)
    # Assert
    assert target_path.is_file()
    file_text = target_path.read_text(encoding="utf-8")
    assert file_text.endswith("\n")
    parsed_json = json.loads(file_text)
    assert parsed_json == payload
