"""Headless documentation verification for Phase 7 exit report inputs (Sprint 4 Task 5, UT-7.4.14)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DOC = ROOT / "docs" / "phase-7-exit-report-inputs.md"

BANNED = ["fabricated pass", "counted retry", "laundered pass recorded", "retry counted toward"]


def _text() -> str:
    return DOC.read_text(encoding="utf-8")


def test_doc_exists_and_covers_ac8_ac9():
    assert DOC.exists(), f"missing doc: {DOC}"
    text = _text()
    for ac in ["AC-8", "AC-9"]:
        assert ac in text, f"missing {ac}"


def test_standing_directive_confirmations_present():
    text = _text()
    low = text.lower()
    assert "bounded teardown" in low
    assert "zero nested pytest" in low or "zero child pytest" in low
    assert "environment_limited" in low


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
    for field in [
        "Suite count",
        "mypy",
        "ruff",
        "Nested-pytest guard",
        "poetry.lock",
        "Proof tool",
    ]:
        assert field.lower() in text.lower(), f"missing gate field: {field}"


def test_td_register_state_present():
    text = _text()
    for td in ["TD-GP6-1", "TD-GP6-2", "TD-GP6-3", "TD-GP6-4"]:
        assert td in text, f"missing {td}"
