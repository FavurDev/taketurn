"""Headless documentation verification for Phase 6 exit report inputs (Sprint 4 Task 5)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "phase-6-exit-report-inputs.md"

BANNED = ["fabricated pass", "counted retry", "laundered pass recorded", "retry counted toward"]


def _text() -> str:
    return DOC.read_text(encoding="utf-8")


def test_doc_exists_and_covers_ac1_ac8():
    assert DOC.exists(), f"missing doc: {DOC}"
    text = _text()
    for ac in ["AC-1", "AC-2", "AC-3", "AC-4", "AC-5", "AC-6", "AC-7", "AC-8"]:
        assert ac in text, f"missing {ac}"


def test_spike_a_verdict_path_and_negative_result():
    text = _text()
    assert "probes/spikes/reports/spike_a/a2_single_session.json" in text
    assert "NEGATIVE_RESULT" in text


def test_not_triggered_rationale_present():
    text = _text()
    assert "not triggered" in text.lower()
    assert "ENVIRONMENT_LIMITED" in text


def test_no_laundered_pass_vocabulary():
    text = _text()
    low = text.lower()
    for token in BANNED:
        assert token not in low, f"banned vocabulary present: {token}"
    assert "TBD" not in text
    assert "TODO" not in text


def test_linux_note_and_gate_inputs():
    text = _text()
    assert "ENVIRONMENT_LIMITED" in text
    assert "Phase 10" in text
    for field in ["Suite count", "mypy", "ruff", "Scope guard", "Frozen manifest", "poetry.lock"]:
        assert field.lower() in low_text(text), f"missing gate field: {field}"


def low_text(text: str) -> str:
    return text.lower()
