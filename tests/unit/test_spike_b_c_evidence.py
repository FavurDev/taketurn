"""Evidence-shape enforcement suite for Spike B and Spike C (Phase 4 Sprint 2 Task 6).

Enforces the ADR-402 evidence contract (UT-2.1..UT-2.8), ADR-401 harness
collection guards, loopback-bind literal source checks, and the UT-2.13 mcp
pin check. Headless, deterministic, stdlib+pytest only; AST/source
inspection only — never executes probe code.
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path
from typing import Any

import pytest

from probes.spikes._contract import (
    HostConfiguration,
    SpikeFinding,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS_REL_PATHS = (
    "probes/spikes/spike_b_ttic_browser.py",
    "probes/spikes/spike_b_page_server.py",
    "probes/spikes/spike_c_mcp.py",
)


def build_test_host() -> HostConfiguration:
    """Return the canonical test host configuration."""
    return HostConfiguration(
        os_name="Windows",
        os_build="22631",
        cpu="AMD64",
        gpu="NVIDIA RTX 4090",
        interactive_desktop=True,
    )


def build_valid_verdict_kwargs(
    spike_id: str,
    question_id: str,
    verdict_label: VerdictLabel,
    **overrides: Any,
) -> dict[str, Any]:
    """Return valid base kwargs for a SpikeVerdict construction."""
    host = build_test_host()
    base_map: dict[str, Any] = {
        "spike_id": spike_id,
        "question_id": question_id,
        "question": "Test spike question text",
        "verdict": verdict_label,
        "evidence_refs": ("probes/spikes/reports/spike_b/B1-http_report.md",),
        "host_config": host,
        "contract_change": "no change required",
        "absorbing_phase": "Phase 5",
        "recorded_at": "2026-09-22T12:00:00Z",
    }
    if verdict_label in (VerdictLabel.BLOCKED, VerdictLabel.ENVIRONMENT_LIMITED):
        base_map["diagnostic_verbatim"] = "Diagnostic verbatim error text"
    if verdict_label == VerdictLabel.ENVIRONMENT_LIMITED:
        base_map["rerun_instructions"] = "Rerun instructions text"
    if spike_id == "C":
        base_map["provenance"] = "third_party"
    else:
        base_map["provenance"] = None
    base_map.update(overrides)
    return base_map


def test_blocked_verdict_without_diagnostic_refused() -> None:
    # Arrange: BLOCKED kwargs with missing diagnostic.
    kwargs = build_valid_verdict_kwargs(
        "B", "B1-http", VerdictLabel.BLOCKED, diagnostic_verbatim=None
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)
    # Arrange: BLOCKED kwargs with whitespace-only diagnostic.
    kwargs = build_valid_verdict_kwargs(
        "B", "B1-http", VerdictLabel.BLOCKED, diagnostic_verbatim="   "
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)


def test_environment_limited_verdict_without_diagnostic_refused() -> None:
    # Arrange: ENVIRONMENT_LIMITED kwargs with missing diagnostic.
    kwargs = build_valid_verdict_kwargs(
        "B", "B2-https", VerdictLabel.ENVIRONMENT_LIMITED, diagnostic_verbatim=None
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)
    # Arrange: ENVIRONMENT_LIMITED kwargs with empty diagnostic.
    kwargs = build_valid_verdict_kwargs(
        "B", "B2-https", VerdictLabel.ENVIRONMENT_LIMITED, diagnostic_verbatim=""
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)


def test_environment_limited_verdict_without_rerun_instructions_refused() -> None:
    # Arrange: ENVIRONMENT_LIMITED kwargs with missing rerun instructions.
    kwargs = build_valid_verdict_kwargs(
        "B", "B2-https", VerdictLabel.ENVIRONMENT_LIMITED, rerun_instructions=None
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="rerun_instructions"):
        SpikeVerdict(**kwargs)
    # Arrange: ENVIRONMENT_LIMITED kwargs with whitespace-only rerun instructions.
    kwargs = build_valid_verdict_kwargs(
        "B", "B2-https", VerdictLabel.ENVIRONMENT_LIMITED, rerun_instructions="   "
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="rerun_instructions"):
        SpikeVerdict(**kwargs)


def test_per_condition_independence_spike_b() -> None:
    # Arrange: per-condition kwargs for B1, B2, B3.
    b1_kwargs = build_valid_verdict_kwargs("B", "B1-http", VerdictLabel.ENVIRONMENT_LIMITED)
    b2_kwargs = build_valid_verdict_kwargs("B", "B2-https", VerdictLabel.ENVIRONMENT_LIMITED)
    b3_kwargs = build_valid_verdict_kwargs("B", "B3-restrictive-csp", VerdictLabel.BLOCKED)
    # Act: construct each verdict and format each line independently.
    v1 = SpikeVerdict(**b1_kwargs)
    v2 = SpikeVerdict(**b2_kwargs)
    v3 = SpikeVerdict(**b3_kwargs)
    line1 = format_verdict_line(v1)
    line2 = format_verdict_line(v2)
    line3 = format_verdict_line(v3)
    # Assert: independent question ids and distinct formatted lines.
    assert v1.question_id == "B1-http"
    assert v2.question_id == "B2-https"
    assert v3.question_id == "B3-restrictive-csp"
    assert line1 == "VERDICT spike=B question=B1-http result=ENVIRONMENT_LIMITED"
    assert line2 == "VERDICT spike=B question=B2-https result=ENVIRONMENT_LIMITED"
    assert line3 == "VERDICT spike=B question=B3-restrictive-csp result=BLOCKED"
    assert line1 != line2 and line2 != line3 and line1 != line3


def test_per_operation_independence_spike_c() -> None:
    # Arrange: the five Spike C operation question ids.
    op_ids = [
        "C1-tool-discovery",
        "C2-tool-call",
        "C3-resource-list",
        "C4-resource-read",
        "C5-unadvertised-capability",
    ]
    # Act: construct one verdict and one line per operation.
    verdicts = [
        SpikeVerdict(
            **build_valid_verdict_kwargs(
                "C", qid, VerdictLabel.BLOCKED, provenance="representative_fixture"
            )
        )
        for qid in op_ids
    ]
    lines = [format_verdict_line(v) for v in verdicts]
    # Assert: five verdicts, five distinct lines, each line exact.
    assert len(verdicts) == 5
    assert len(set(lines)) == 5
    for i, v in enumerate(verdicts):
        assert v.question_id == op_ids[i]
        assert lines[i] == "VERDICT spike=C question=" + op_ids[i] + " result=BLOCKED"


def test_spike_b_provenance_forbidden() -> None:
    # Arrange: Spike B kwargs carrying provenance.
    kwargs = build_valid_verdict_kwargs(
        "B", "B1-http", VerdictLabel.ENVIRONMENT_LIMITED, provenance="third_party"
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="provenance is only permitted for Spike C"):
        SpikeVerdict(**kwargs)


def test_spike_c_missing_provenance_refused() -> None:
    # Arrange: Spike C kwargs with missing provenance.
    kwargs = build_valid_verdict_kwargs(
        "C", "C1-tool-discovery", VerdictLabel.BLOCKED, provenance=None
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="Spike C requires provenance"):
        SpikeVerdict(**kwargs)


def test_spike_c_invalid_provenance_value_refused() -> None:
    # Arrange: Spike C kwargs with an unapproved provenance value.
    kwargs = build_valid_verdict_kwargs(
        "C", "C1-tool-discovery", VerdictLabel.BLOCKED, provenance="untrusted_external"
    )
    # Act & Assert: construction refused.
    with pytest.raises(
        ValueError, match="Spike C requires provenance of 'third_party' or 'representative_fixture'"
    ):
        SpikeVerdict(**kwargs)


def test_spike_c_valid_provenance_values_accepted() -> None:
    # Arrange: Spike C kwargs with each approved provenance value.
    kw1 = build_valid_verdict_kwargs(
        "C", "C1-tool-discovery", VerdictLabel.BLOCKED, provenance="third_party"
    )
    kw2 = build_valid_verdict_kwargs(
        "C", "C2-tool-call", VerdictLabel.BLOCKED, provenance="representative_fixture"
    )
    # Act: construct both verdicts.
    v1 = SpikeVerdict(**kw1)
    v2 = SpikeVerdict(**kw2)
    # Assert: provenance carried through.
    assert v1.provenance == "third_party"
    assert v2.provenance == "representative_fixture"


def test_distinct_findings_rows_b3_and_c5() -> None:
    # Arrange: B3 BLOCKED and C5 NEGATIVE_RESULT verdicts.
    vb3 = SpikeVerdict(
        **build_valid_verdict_kwargs(
            "B",
            "B3-restrictive-csp",
            VerdictLabel.BLOCKED,
            contract_change="Phase 5 WebSocket fallback",
            absorbing_phase="Phase 5",
        )
    )
    vc5 = SpikeVerdict(
        **build_valid_verdict_kwargs(
            "C",
            "C5-unadvertised-capability",
            VerdictLabel.NEGATIVE_RESULT,
            contract_change="Phase 5 explicit capability probe refusal",
            absorbing_phase="Phase 5",
        )
    )
    # Act: project each verdict into a findings row.
    fb3 = SpikeFinding.from_verdict("F-B3", vb3, phase5_input=True)
    fc5 = SpikeFinding.from_verdict("F-C5", vc5, phase5_input=True)
    # Assert: distinct rows with distinct sources and carried fields.
    assert fb3.finding_id == "F-B3"
    assert fc5.finding_id == "F-C5"
    assert fb3.finding_id != fc5.finding_id
    assert fb3.source_question_id == "B3-restrictive-csp"
    assert fc5.source_question_id == "C5-unadvertised-capability"
    assert fb3.source_question_id != fc5.source_question_id
    assert fb3.verdict == VerdictLabel.BLOCKED
    assert fc5.verdict == VerdictLabel.NEGATIVE_RESULT
    assert fb3.phase5_input is True and fc5.phase5_input is True
    assert fb3.contract_change == "Phase 5 WebSocket fallback"
    assert fc5.contract_change == "Phase 5 explicit capability probe refusal"


def test_evidence_refs_refusal_empty_and_whitespace() -> None:
    # Arrange: kwargs with empty evidence_refs.
    kw1 = build_valid_verdict_kwargs(
        "B", "B1-http", VerdictLabel.ENVIRONMENT_LIMITED, evidence_refs=()
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="evidence_refs must be a non-empty list"):
        SpikeVerdict(**kw1)
    # Arrange: kwargs with whitespace-only evidence_refs entries.
    kw2 = build_valid_verdict_kwargs(
        "B", "B1-http", VerdictLabel.ENVIRONMENT_LIMITED, evidence_refs=("", "   ")
    )
    # Act & Assert: construction refused.
    with pytest.raises(ValueError, match="evidence_refs entries must be non-empty strings"):
        SpikeVerdict(**kw2)


def test_landed_evidence_paths_exist_on_filesystem() -> None:
    # Arrange: expected landed evidence records under probes/spikes/reports/.
    expected_spike_b_files = [
        "probes/spikes/reports/spike_b/B1-http_report.md",
        "probes/spikes/reports/spike_b/B1-http_diagnostic.txt",
        "probes/spikes/reports/spike_b/B2-https_report.md",
        "probes/spikes/reports/spike_b/B2-https_diagnostic.txt",
        "probes/spikes/reports/spike_b/B3-restrictive-csp_report.md",
        "probes/spikes/reports/spike_b/B3-restrictive-csp_diagnostic.txt",
    ]
    expected_spike_c_files = [
        "probes/spikes/reports/spike_c/revision_mismatch.md",
        "probes/spikes/reports/spike_c/revision_mismatch.json",
    ]
    # Act & Assert: every expected file exists and is non-empty.
    for rel_path in expected_spike_b_files + expected_spike_c_files:
        file_path = REPO_ROOT / rel_path
        assert file_path.is_file(), "Evidence file must exist: " + rel_path
        assert file_path.stat().st_size > 0, "Evidence file must be non-empty: " + rel_path


def test_harness_modules_not_pytest_collected() -> None:
    # Arrange: the three harness module relative paths.
    harness_rel_paths = list(HARNESS_REL_PATHS)
    # Act & Assert: each module exists, declares __test__ = False, has no test defs.
    for rel_path in harness_rel_paths:
        path = REPO_ROOT / rel_path
        assert path.exists()
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        test_flag_assigns = [
            node
            for node in tree.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
            and target.id == "__test__"
            and isinstance(node.value, ast.Constant)
            and node.value.value is False
        ]
        assert len(test_flag_assigns) >= 1, "Module " + rel_path + " missing __test__ = False"
        collectable_defs = [
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and (node.name.startswith("test_") or node.name.startswith("Test"))
        ]
        assert len(collectable_defs) == 0, (
            "Module " + rel_path + " has collectable test symbols: " + str(collectable_defs)
        )


def test_loopback_bind_source_checks() -> None:
    # Arrange: socket-binding modules require the bare loopback literal; the
    # stdio-transport Spike C harness is exempt from the bind-literal shape.
    # IMPLEMENTATION DECISION: spike_c_mcp.py uses mcp.client.stdio (no socket
    # bind); forcing a '"127.0.0.1"' bind literal there would be architecturally
    # false code. Rationale: AC-7 intent (loopback-only networking) is preserved
    # by asserting its default endpoint URL cites 127.0.0.1 and no wildcard bind
    # exists. Alternatives: add a fake bind literal (rejected — dead code in a
    # probe) or exempt the module entirely (rejected — weaker guard).
    socket_modules = [
        "probes/spikes/spike_b_ttic_browser.py",
        "probes/spikes/spike_b_page_server.py",
    ]
    # Act & Assert: socket modules cite 127.0.0.1 literally and forbid wildcards.
    for rel_path in socket_modules:
        path = REPO_ROOT / rel_path
        source = path.read_text(encoding="utf-8")
        assert '"127.0.0.1"' in source, "Module " + rel_path + " must cite '127.0.0.1' literally"
        assert '"0.0.0.0"' not in source, (
            "Module " + rel_path + " contains forbidden wildcard bind 0.0.0.0"
        )
        assert '"::"' not in source, "Module " + rel_path + " contains forbidden wildcard bind ::"
        assert 'host=""' not in source.replace(" ", ""), (
            "Module " + rel_path + " contains forbidden empty host bind"
        )
    # Act & Assert: stdio-transport Spike C harness loopback-endpoint guard.
    spike_c_path = REPO_ROOT / "probes/spikes/spike_c_mcp.py"
    spike_c_source = spike_c_path.read_text(encoding="utf-8")
    assert "127.0.0.1" in spike_c_source, "spike_c_mcp.py default endpoint must cite loopback"
    assert '"0.0.0.0"' not in spike_c_source, "spike_c_mcp.py contains forbidden wildcard bind"
    assert "'0.0.0.0'" not in spike_c_source, "spike_c_mcp.py contains forbidden wildcard bind"
    assert '"::"' not in spike_c_source, "spike_c_mcp.py contains forbidden wildcard bind"
    assert 'host=""' not in spike_c_source.replace(
        " ", ""
    ), "spike_c_mcp.py contains forbidden empty host bind"


def test_mcp_exact_pin_in_pyproject_and_lock() -> None:
    # Arrange: parsed pyproject.toml and poetry.lock content.
    pyproject_content = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock_content = tomllib.loads((REPO_ROOT / "poetry.lock").read_text(encoding="utf-8"))
    # Act: extract the mcp dependency and the locked mcp package.
    project_deps = pyproject_content.get("project", {}).get("dependencies", [])
    optional_deps = pyproject_content.get("project", {}).get("optional-dependencies", {})
    mcp_optional = optional_deps.get("mcp", [])
    locked_mcp: dict[str, Any] = next(
        (p for p in lock_content.get("package", []) if p.get("name") == "mcp"), {}
    )
    # Assert: mcp excluded from base deps, exact 2.2.0 pin in extras and the lock.
    assert "mcp" not in "".join(project_deps), "mcp must not be in base runtime dependencies"
    assert any(
        "mcp==2.2.0" in entry for entry in mcp_optional
    ), "mcp==2.2.0 must be in project.optional-dependencies.mcp"
    assert locked_mcp.get("version") == "2.2.0"


def test_spike_c_no_legacy_sse_transport_import() -> None:
    # Arrange: parsed AST of spike_c_mcp.py.
    spike_c_path = REPO_ROOT / "probes/spikes/spike_c_mcp.py"
    tree = ast.parse(spike_c_path.read_text(encoding="utf-8"))
    # Act: collect all imported module and from-import names.
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                imports.append(node.module)
            imports.extend(alias.name for alias in node.names)
    # Assert: no legacy SSE transport import present.
    for imp in imports:
        assert "sse" not in imp.lower()
        assert "SSEClient" not in imp
        assert "SSEServerTransport" not in imp
        assert "mcp.client.sse" not in imp
