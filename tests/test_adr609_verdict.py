"""Headless documentation verification suite for ADR-609 verdict finalization.

Verifies the ADR-609 verdict honestly records the measured cadence verdict
(Phase 6 Sprint 3 Task 6). Filesystem read-only; no GUI, no probe execution.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VERDICT_PATH = ROOT / "probes" / "spikes" / "reports" / "spike_a" / "a2_single_session.json"
VERDICT_REL = "probes/spikes/reports/spike_a/a2_single_session.json"
ARCH_PATH = ROOT / "docs" / "phase-6-architecture.md"


def _read_arch() -> str:
    if not ARCH_PATH.exists():
        pytest.skip(
            "ENVIRONMENT_LIMITED:platform - phase-6-architecture.md is registry-only and not present on this host"
        )
    return ARCH_PATH.read_text(encoding="utf-8")


def _adr609_section(text: str) -> str:
    idx = text.find("ADR-609")
    assert idx != -1, "ADR-609 section missing"
    rest = text[idx:]
    for marker in ("### ADR-608", "### ADR-610", "## Component Diagram"):
        j = rest.find(marker, len("ADR-609"))
        if j != -1:
            rest = rest[:j]
    return rest


def test_verdict_file_carries_negative_result():
    data = json.loads(VERDICT_PATH.read_text(encoding="utf-8"))
    assert data["verdict"] == "NEGATIVE_RESULT", data["verdict"]
    assert data["question_id"] == "A2-single-session-cadence"


def test_adr609_references_verdict_file_path():
    section = _adr609_section(_read_arch())
    assert VERDICT_REL in section, "ADR-609 must cite the verdict file path"


def test_adr609_records_negative_result_honestly():
    section = _adr609_section(_read_arch())
    assert "NEGATIVE_RESULT" in section, "ADR-609 must state NEGATIVE_RESULT"


def test_adr609_claims_no_pass():
    section = _adr609_section(_read_arch())
    assert "No pass is claimed" in section or "no pass" in section.lower()
    body = section.replace("NEGATIVE_RESULT", "")
    assert "CONFIRMED" not in body, "ADR-609 must not launder the verdict into CONFIRMED"


def test_adr609_frame_interval_with_rationale():
    section = _adr609_section(_read_arch())
    assert "250" in section and "100" in section
    assert "frame_interval_ms" in section


def test_null_backend_reason_cites_verdict_path():
    from taketurn.sequence.recording import NullVideoBackend

    assert VERDICT_REL in NullVideoBackend.UNAVAILABLE_REASON
    assert "<verdict>" not in NullVideoBackend.UNAVAILABLE_REASON
