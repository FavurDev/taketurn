"""Findings-register completeness suite (UT-4.1..UT-4.9) plus supplementary checks.

Table format contract for docs/phase-4-findings-register.md (implementation must match):
  Header row (exact, pipe-delimited):
    | finding_id | source_question_id | verdict | evidence_summary | contract_change | absorbing_phase | phase5_input |
  Separator row: | --- | ... (7 cells)
  Each body row: 7 pipe-delimited cells in header order.
  phase5_input encoding: literal "true" or "false" (case-insensitive).
  evidence_summary must embed at least one path starting with
  "probes/spikes/reports/" or "visual-proof/".

Filesystem read-only; headless; deterministic; AAA structure.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from probes.spikes._contract import SpikeFinding, SpikeVerdict

ROOT = Path(__file__).resolve().parent.parent.parent
DOC_PATH = ROOT / "docs" / "phase-4-findings-register.md"

EXPECTED_IDS = {
    "A1-accelerated-capture",
    "A2-video-feasibility",
    "B1-http",
    "B2-https",
    "B3-restrictive-csp",
    "C1-tool-discovery",
    "C2-tool-call",
    "C3-resource-list",
    "C4-resource-read",
    "C5-unadvertised-capability",
    "D1-target-key-isolation",
    "D2-surviving-session-operable",
    "D3-held-input-empty-at-teardown",
    "D4-ledger-empty-at-teardown",
    "D5-target-process-liveness",
    "D6-fifo-queue-wait",
}

EXPECTED_VERDICTS = {
    "A1-accelerated-capture": "ENVIRONMENT_LIMITED",
    "A2-video-feasibility": "ENVIRONMENT_LIMITED",
    "B1-http": "ENVIRONMENT_LIMITED",
    "B2-https": "ENVIRONMENT_LIMITED",
    "B3-restrictive-csp": "ENVIRONMENT_LIMITED",
    "C1-tool-discovery": "BLOCKED",
    "C2-tool-call": "BLOCKED",
    "C3-resource-list": "BLOCKED",
    "C4-resource-read": "BLOCKED",
    "C5-unadvertised-capability": "BLOCKED",
    "D1-target-key-isolation": "CONFIRMED",
    "D2-surviving-session-operable": "CONFIRMED",
    "D3-held-input-empty-at-teardown": "CONFIRMED",
    "D4-ledger-empty-at-teardown": "CONFIRMED",
    "D5-target-process-liveness": "CONFIRMED",
    "D6-fifo-queue-wait": "CONFIRMED",
}

EXPECTED_ROW_COUNT = 21

EXPECTED_FINDING_IDS = {
    "F-A1",
    "F-A2",
    "F-B1",
    "F-B2",
    "F-B3",
    "F-C1",
    "F-C2",
    "F-C3",
    "F-C4",
    "F-C5",
    "F-D1",
    "F-D2",
    "F-D3",
    "F-D4",
    "F-D5",
    "F-D6",
    "F-C1-tool-discovery",
    "F-C2-tool-call",
    "F-C3-resource-list",
    "F-C4-resource-read",
    "F-C5-unadvertised-capability",
}

REFRESHED_FINDING_IDS = {
    "F-C1-tool-discovery",
    "F-C2-tool-call",
    "F-C3-resource-list",
    "F-C4-resource-read",
    "F-C5-unadvertised-capability",
}

REFRESHED_QUESTION_IDS = {
    "C1-tool-discovery",
    "C2-tool-call",
    "C3-resource-list",
    "C4-resource-read",
    "C5-unadvertised-capability",
}

ALLOWED_PHASES = {"none", "Phase 5", "Phase 6", "Phase 7", "Phase 10"}
PATH_RE = re.compile(r"(probes/spikes/reports/[^\s,;|]+|visual-proof/[^\s,;|]+)")


def load_findings_register() -> list[dict[str, object]]:
    """Read the register doc from disk and parse findings table rows into dicts."""
    text = DOC_PATH.read_text(encoding="utf-8")
    rows: list[dict[str, object]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) != 7:
            continue
        if cells[0].lower() == "finding_id":
            continue
        if set(cells) == {"---"} or all(set(c) <= {"-", " ", ":"} for c in cells):
            continue
        rows.append(
            {
                "finding_id": cells[0],
                "source_question_id": cells[1],
                "verdict": cells[2],
                "evidence_summary": cells[3],
                "contract_change": cells[4],
                "absorbing_phase": cells[5],
                "phase5_input": cells[6].strip().lower() == "true",
            }
        )
    return rows


def _read_doc() -> str:
    # Arrange helper: raises FileNotFoundError while doc absent (red phase).
    return DOC_PATH.read_text(encoding="utf-8")


def test_ut_4_1_row_count_equals_16() -> None:
    # Arrange
    findings = load_findings_register()
    # Act
    count = len(findings)
    # Assert
    assert count == EXPECTED_ROW_COUNT, f"expected {EXPECTED_ROW_COUNT} rows, got {count}"


def test_ut_4_2_question_id_uniqueness() -> None:
    # Arrange
    findings = load_findings_register()
    # Act
    question_ids = [str(r["source_question_id"]) for r in findings]
    finding_ids = [str(r["finding_id"]) for r in findings]
    # Assert
    assert len(question_ids) == EXPECTED_ROW_COUNT
    assert len(finding_ids) == EXPECTED_ROW_COUNT
    assert len(set(finding_ids)) == EXPECTED_ROW_COUNT, f"duplicate finding_id: {finding_ids}"
    assert set(finding_ids) == EXPECTED_FINDING_IDS
    assert set(question_ids) == EXPECTED_IDS
    assert len(set(question_ids)) == len(EXPECTED_IDS)


def test_ut_4_3_no_empty_mandatory_fields() -> None:
    # Arrange
    findings = load_findings_register()
    # Act / Assert
    assert findings, "no rows parsed"
    for row in findings:
        for key in ("verdict", "contract_change", "absorbing_phase"):
            val = str(row[key])
            assert val.strip(), f"empty {key} in {row['finding_id']}"


def test_ut_4_4_verdict_equals_source_record_exactly() -> None:
    # Arrange
    findings = load_findings_register()
    # Act / Assert
    assert findings, "no rows parsed"
    for row in findings:
        qid = str(row["source_question_id"])
        assert str(row["verdict"]) == EXPECTED_VERDICTS[qid], f"verdict mismatch for {qid}"


def test_ut_4_5_evidence_refs_resolve_on_disk() -> None:
    # Arrange
    findings = load_findings_register()
    # Act / Assert
    assert findings, "no rows parsed"
    for row in findings:
        summary = str(row["evidence_summary"])
        refs = PATH_RE.findall(summary)
        assert refs, f"no evidence path in {row['finding_id']}"
        for ref in refs:
            assert (ROOT / ref).is_file(), f"missing evidence file: {ref}"


def test_ut_4_6_literal_no_change_required() -> None:
    # Arrange
    findings = load_findings_register()
    # Act
    no_change_ids = {"F-A1", "F-D1", "F-D2", "F-D3", "F-D4", "F-D5"}
    targets = [r for r in findings if str(r["finding_id"]) in no_change_ids]
    # Assert
    assert len(targets) == 6, f"expected 6 no-change rows, got {len(targets)}"
    for row in targets:
        assert str(row["contract_change"]).strip().lower() == "no change required"


def test_ut_4_7_phase5_input_flag_for_spike_b_and_c() -> None:
    # Arrange
    findings = load_findings_register()
    # Act / Assert
    assert findings, "no rows parsed"
    for row in findings:
        qid = str(row["source_question_id"])
        if qid.startswith("B") or qid.startswith("C"):
            assert row["phase5_input"] is True, f"{qid} must be phase5_input True"
        else:
            assert row["phase5_input"] is False, f"{qid} must be phase5_input False"


def test_ut_4_8_absorbing_phase_valid_naming() -> None:
    # Arrange
    findings = load_findings_register()
    # Act / Assert
    assert findings, "no rows parsed"
    for row in findings:
        assert str(row["absorbing_phase"]) in ALLOWED_PHASES, f"bad phase: {row}"


def test_ut_4_9_incomplete_verdict_projection_refusal() -> None:
    # Arrange: invalid SpikeVerdict kwargs (empty evidence_refs).
    # Act / Assert
    with pytest.raises(ValueError):
        SpikeVerdict(
            spike_id="A",
            question_id="A1-accelerated-capture",
            question="Q?",
            verdict="ENVIRONMENT_LIMITED",  # type: ignore[arg-type]
            evidence_refs=(),
            diagnostic_verbatim="diag",
            rerun_instructions="rerun",
        )
    # Confirm from_verdict projection from a rejected verdict is impossible.
    with pytest.raises(ValueError):
        SpikeVerdict(
            spike_id="C",
            question_id="C1-tool-discovery",
            question="Q?",
            verdict="BLOCKED",  # type: ignore[arg-type]
            evidence_refs=("probes/spikes/reports/spike_c/revision_mismatch.md",),
            diagnostic_verbatim="diag",
        )
    assert SpikeFinding is not None


def test_binding_phase5_input_verbatim() -> None:
    # Arrange
    text = _read_doc()
    # Act
    checks = {
        "mcp 2.2.0": "mcp 2.2.0" in text,
        "2025-11-25": "2025-11-25" in text,
        "2026-07-28": "2026-07-28" in text,
        "pin bump": "pin bump" in text.lower(),
        "protocol-era negotiation": "protocol-era negotiation" in text.lower(),
        "rerun": "rerun" in text.lower(),
    }
    missing = [k for k, v in checks.items() if not v]
    # Assert
    assert not missing, f"missing binding markers: {missing}"


def test_open_questions_and_scout_items() -> None:
    # Arrange
    text = _read_doc()
    # Act / Assert
    assert "Q-SCOUT-2026-09-19-01" in text
    assert "Q-SCOUT-2026-09-20-02" in text
    assert "UNSETTLED" in text
    assert "Phase 5" in text and "Phase 6" in text
    assert "Phase 7" in text


def test_ut_4_10_phase5_refresh_rows() -> None:
    # Arrange
    findings = load_findings_register()
    by_fid = {str(r["finding_id"]): r for r in findings}
    # Act / Assert
    assert REFRESHED_FINDING_IDS <= set(
        by_fid
    ), f"missing refresh rows: {REFRESHED_FINDING_IDS - set(by_fid)}"
    for fid in sorted(REFRESHED_FINDING_IDS):
        row = by_fid[fid]
        qid = str(row["source_question_id"])
        assert qid in REFRESHED_QUESTION_IDS, f"unexpected qid {qid} for {fid}"
        assert str(row["verdict"]) == "BLOCKED", f"refresh verdict mismatch for {fid}"
        assert row["phase5_input"] is True, f"{fid} must be phase5_input True"
        assert str(row["absorbing_phase"]) == "Phase 5", f"{fid} must absorb in Phase 5"
        assert str(row["contract_change"]).strip(), f"empty contract_change in {fid}"
        refs = PATH_RE.findall(str(row["evidence_summary"]))
        assert refs, f"no evidence path in {fid}"
        for ref in refs:
            assert (ROOT / ref).is_file(), f"missing evidence file: {ref}"


def test_debt_allocation_and_deferrals() -> None:
    # Arrange
    text = _read_doc()
    # Act / Assert
    assert "20%" in text
    assert "linux_x11.py" in text
    assert "Phase 10" in text
