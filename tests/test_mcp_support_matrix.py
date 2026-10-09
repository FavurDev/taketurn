"""Red-phase verification suite for the MCP support-matrix document.

Verifies docs/discovery/mcp-2026-07-28.md per the Task 9 blueprint.
Headless, deterministic: pure filesystem/string inspection only.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created verification suite for the MCP support-matrix document.

from __future__ import annotations

from pathlib import Path

DOC_PATH = Path("docs/discovery/mcp-2026-07-28.md")
PIN_PATH = Path("probes/mcp/VERSION_PIN.md")
SRC_DIR = Path("src/taketurn")


def _read_doc() -> str:
    """Read the support-matrix document text.

    Returns:
        Full UTF-8 text of docs/discovery/mcp-2026-07-28.md.
    """
    return DOC_PATH.read_text(encoding="utf-8")


def test_support_matrix_exists():
    # Arrange
    path = DOC_PATH
    # Act
    exists = path.is_file()
    # Assert
    assert exists, f"Missing support matrix document: {path}"
    text = path.read_text(encoding="utf-8")
    assert len(text.encode("utf-8")) > 500
    assert text.strip() != ""


def test_escalation_prominence_at_top():
    # Arrange
    text = _read_doc()
    first_30 = text.splitlines()[:30]
    # Act
    header = "\n".join(first_30)
    # Assert
    assert "ESCALATION: REQUIRED_FOR_BLOCKER_REGISTER" in header
    assert "MITIGATED" in text
    assert "Workaround A" in text


def test_version_pin_exact_and_authoritative():
    # Arrange
    text = _read_doc()
    # Act
    pin_lines = [ln for ln in text.splitlines() if "2.2.0" in ln]
    pin_block = "\n".join(pin_lines)
    # Assert
    assert "mcp" in text
    assert "2.2.0" in text
    assert "^2.2.0" not in pin_block and "~2.2.0" not in pin_block
    assert ">=" not in pin_block and "<=" not in pin_block
    assert "v2.x" in text
    assert "poetry.lock" in text
    assert "importlib.metadata" in text


def test_revision_guard_verdict_definite():
    # Arrange
    text = _read_doc()
    # Act
    has_verdict = "FEASIBLE_WITH_CAVEATS" in text
    # Assert
    assert has_verdict
    assert "VERDICT: FEASIBLE\n" not in text
    assert "VERDICT: INFEASIBLE\n" not in text
    assert "NOT_EXPOSED" in text
    assert "DETECTED" in text
    assert "Workaround A" in text and "VIABLE" in text
    assert "Workaround B" in text
    assert "VIABLE_WITH_OPERATIONAL_RISK" in text


def test_downgrade_behavior_documented():
    # Arrange
    text = _read_doc()
    lowered = text.lower()
    # Act
    no_fallback = ("did not occur" in lowered) or ("no silent fallback" in lowered)
    # Assert
    assert no_fallback, "must state silent fallback did NOT occur"
    assert "detectable" in lowered and "yes" in lowered
    assert "preventable" in lowered and "yes" in lowered


def test_coverage_boundary_sprint_2_pending():
    # Arrange
    text = _read_doc()
    # Act
    sec4_idx = text.find("## 4. Sprint-2 Pending Coverage Boundary")
    sec5_idx = text.find("## 5. Four-Operation Support Matrix")
    section4 = text[sec4_idx:] if sec4_idx != -1 else text
    later = text[sec5_idx:] if sec5_idx != -1 else ""
    # Assert
    assert sec4_idx != -1, "Section 4 historical boundary missing"
    assert "PENDING" in section4, "Section 4 must retain historical PENDING markers"
    for op in ["tools/list", "tools/call", "resources/list", "resources/read"]:
        assert op in section4, f"missing operation {op} in Section 4"
    assert sec5_idx != -1, "Sections 5-8 must exist and supersede Section 4"
    assert "supersede" in later.lower(), "Section 5 must state supersession of Section 4"
    assert "PENDING" not in later, "Sections 5-8 must contain zero PENDING markers"


def test_four_operations_matrix_pass():
    # Arrange
    text = _read_doc()
    # Act
    sec5_idx = text.find("## 5. Four-Operation Support Matrix")
    section5 = text[sec5_idx:] if sec5_idx != -1 else ""
    # Assert
    assert "## 5. Four-Operation Support Matrix" in text
    for op in ["tools/list", "tools/call", "resources/list", "resources/read"]:
        assert op in section5, f"missing operation {op} in Section 5"
    assert "OPERATION_TOOLS_LIST: PASS" in text
    assert "OPERATION_TOOLS_CALL: PASS" in text
    assert "OPERATION_RESOURCES_LIST: PASS" in text
    assert "OPERATION_RESOURCES_READ: PASS" in text
    assert "STRUCTURED_CONTENT_PRESERVATION: PASS" in text
    assert "TEXT_CONTENT_TYPE_PRESERVED: PASS" in text
    assert "OPERATIONS_VERDICT: PASS" in text


def test_transport_parity_proven_equivalent():
    # Arrange
    text = _read_doc()
    # Act
    sec6_idx = text.find("## 6. Transport Parity & Protocol Transport Findings")
    section6 = text[sec6_idx:] if sec6_idx != -1 else ""
    # Assert
    assert "## 6. Transport Parity & Protocol Transport Findings" in text
    assert "Stdio Subprocess (stdio)" in section6
    assert "Streamable HTTP" in section6
    assert "TRANSPORT_PARITY_STDIO: PASS" in text
    assert "TRANSPORT_PARITY_STREAMABLE_HTTP: PASS" in text
    assert "TRANSPORT_PARITY_VERDICT: PASS" in text
    assert "LEGACY_SSE_REQUIRED: FALSE" in text


def test_capability_surfacing_and_auth_findings():
    # Arrange
    text = _read_doc()
    # Act
    sec7_idx = text.find("## 7. Capability Surfacing, Authentication, and Extension Findings")
    section7 = text[sec7_idx:] if sec7_idx != -1 else ""
    # Assert
    assert "## 7. Capability Surfacing, Authentication, and Extension Findings" in text
    assert "-32601" in section7
    assert "TASKS_EXTENSION_STATUS: NOT_IMPLEMENTED" in text
    assert "AUTH_HEADER_CONFIGURATION: SUPPORTED" in text
    assert "CREDENTIAL_REDACTION_VERIFIED: PASS" in text
    assert "live-probe-bearer-token-abc123" not in text


def test_evidence_citations_and_preservation_contract():
    # Arrange
    text = _read_doc()
    # Act
    has_section8 = "## 8. Evidence Traceability and Citation Registry" in text
    # Assert
    assert has_section8
    assert "probe_operations.py" in text
    assert "probe_transports.py" in text
    assert "e68892c" in text
    assert "f48513e" in text
    assert "MITIGATED" in text
    assert "Workaround A" in text
    assert "FEASIBLE_WITH_CAVEATS" in text
    assert "REQUIRED_FOR_BLOCKER_REGISTER" in text


def test_clean_workspace_no_src_taketurn_created():
    # Arrange
    # Authoritative layout: Phase 2 base plus sanctioned later-phase additions —
    # window/ + instrument/ + sequence/ packages (Phase 3/5/6), facades/ split
    # (Phase 8 Sprint 2), regression/ package (Phase 8 Sprint 1), and the
    # session.py split-outs resource_ledger/session_registry/session_target
    # (Phase 8 Sprint 2). Anything else under src/taketurn/ still fails.
    PHASE2_ALLOWED = {
        "__init__.py",
        "py.typed",
        "errors.py",
        "models.py",
        "_logging.py",
        "config.py",
        "artifacts.py",
        "session.py",
        "timing.py",
        "runtime.py",
        "capabilities.py",
        "concurrency.py",
        "connections.py",
        "resource_ledger.py",
        "session_registry.py",
        "session_target.py",
        "packaging.py",
        "release_integrity.py",
    }
    base = SRC_DIR
    # Act
    files = (
        sorted(
            p.relative_to(base).as_posix()
            for p in base.rglob("*")
            if p.is_file()
            and "__pycache__" not in p.parts
            and not p.name.endswith((".pyc", ".pyo"))
        )
        if base.is_dir()
        else []
    )
    # Assert
    # Sprint 1 Task 2 / ADR-501: Phase 5 instrument package added;
    # Phase 6 sequence, Phase 8 Sprint 1 regression, Phase 8 Sprint 2 facades.
    assert [
        f
        for f in files
        if f.endswith(".py")
        and f not in PHASE2_ALLOWED
        and not f.startswith("window/")
        and not f.startswith("instrument/")
        and not f.startswith("sequence/")
        and not f.startswith("facades/")
        and not f.startswith("regression/")
    ] == [], f"src/taketurn must contain only sanctioned modules, saw: {files}"
    assert "__init__.py" in files


def test_cross_check_with_version_pin_file():
    # Arrange
    pin_text = PIN_PATH.read_text(encoding="utf-8")
    doc_text = _read_doc()
    # Act
    pin_has = ("mcp" in pin_text) and ("2.2.0" in pin_text)
    doc_has = ("mcp" in doc_text) and ("2.2.0" in doc_text)
    # Assert
    assert pin_has
    assert doc_has
