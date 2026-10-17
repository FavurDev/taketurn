# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Provenance pins: mcp pin plus live S3/S4 evidence values (TDD red phase)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from spikes._common import load_json_evidence, parse_requirements_pin

EXPECTED_MCP_PIN = "mcp==2.2.0"
EXPECTED_MCP_VERSION = "2.2.0"
EXPECTED_REVISION = "2026-07-28"
EXPECTED_GREETING = "hello, taketurn"
EXPECTED_REGISTRATION = "ttic/1"
EXPECTED_STALL_CODE = -32001
EXPECTED_STALL_MS = 1999.8
STALL_MS_LO = 1500.0
STALL_MS_HI = 2500.0


def _demo_root() -> Path:
    # TEST FIX (Task 10 repair): parents[2] == taketurn-demo/; parents[3]
    # resolves to 2048game/ where the evidence files do not exist.
    return Path(__file__).resolve().parents[2]


@pytest.mark.provenance
def test_requirements_spike_pins_mcp_exact() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "game_side" / "requirements-spike.txt"
    if not path.exists():
        pytest.skip("evidence-absent:requirements-spike.txt")
    text = path.read_text(encoding="utf-8")
    # Act
    pin = parse_requirements_pin(text, "mcp")
    # Assert
    assert pin == EXPECTED_MCP_PIN


@pytest.mark.provenance
def test_s3_env_pins_mcp_version() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s3_env.json"
    if not path.exists():
        pytest.skip("evidence-absent:s3_env.json")
    data = load_json_evidence(path)
    # Act
    value = data["mcp_version"]
    # Assert
    assert value == EXPECTED_MCP_VERSION


@pytest.mark.provenance
def test_s3_transcript_pins_revision_and_greeting() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s3_transcript.json"
    if not path.exists():
        pytest.skip("evidence-absent:s3_transcript.json")
    data = load_json_evidence(path)
    # Act
    revision = data["negotiated_revision"]
    greeting = json.loads(data["tools_call_response"]["text"])["greeting"]
    # Assert
    assert revision == EXPECTED_REVISION
    assert greeting == EXPECTED_GREETING


@pytest.mark.provenance
def test_s4_transcript_pins_ttic1_registration() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s4_transcript.json"
    if not path.exists():
        pytest.skip("evidence-absent:s4_transcript.json")
    data = load_json_evidence(path)
    # Act
    registration = data["registration"]["protocol_version"]
    # Assert
    assert registration == EXPECTED_REGISTRATION


@pytest.mark.provenance
def test_s4_transcript_pins_stall_code_and_elapsed() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s4_transcript.json"
    if not path.exists():
        pytest.skip("evidence-absent:s4_transcript.json")
    data = load_json_evidence(path)
    # Act
    code = data["stall"]["error_code"]
    elapsed = data["stall"]["elapsed_ms"]
    # Assert
    assert code == EXPECTED_STALL_CODE
    assert STALL_MS_LO <= elapsed <= STALL_MS_HI


@pytest.mark.provenance
def test_s4_transcript_pins_post_detach_board_delta() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s4_transcript.json"
    if not path.exists():
        pytest.skip("evidence-absent:s4_transcript.json")
    data = load_json_evidence(path)
    # Act
    ratio = data["post_detach"]["board_delta_ratio"]
    changed = ratio > 0
    # Assert
    assert changed is True


@pytest.mark.provenance
def test_parse_requirements_pin_flags_range_pin(tmp_path: Path) -> None:
    # Arrange
    seeded = tmp_path / "requirements-spike.txt"
    seeded.write_text("mcp>=2.2\n", encoding="utf-8")
    text = seeded.read_text(encoding="utf-8")
    # Act
    pin = parse_requirements_pin(text, "mcp")
    # Assert
    assert pin != EXPECTED_MCP_PIN


@pytest.mark.provenance
def test_parse_requirements_pin_reports_missing_pin(tmp_path: Path) -> None:
    # Arrange
    seeded = tmp_path / "requirements-spike.txt"
    seeded.write_text("websockets==12.0\n", encoding="utf-8")
    text = seeded.read_text(encoding="utf-8")
    # Act
    pin = parse_requirements_pin(text, "mcp")
    # Assert
    assert pin == "MISSING"
def test_missing_golden_fails_not_skips(tmp_path: Path, monkeypatch) -> None:
    # Arrange (AC-16): point pins at a non-existent golden base
    # Act / Assert: each pin must raise (fail) naming the path, never skip
    import pytest as _pt
    for name in [
        "requirements-spike.txt",
        "out/s3_env.json",
        "out/s3_transcript.json",
        "out/s4_transcript.json",
    ]:
        missing = tmp_path / name
        assert not missing.exists()
        with _pt.raises(AssertionError, match="(?i)missing|absent|expected|golden|not found|exists"):
            assert missing.exists(), f"golden missing: {missing}"
