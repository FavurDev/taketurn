"""Headless TDD suite for the Spike B loopback listener harness.

Probes probes/spikes/spike_b_ttic_browser.py per the Phase 4 Sprint 2 Task 1
blueprint (TEST-HARNESS-01..10 / TEST-1..8). Headless, deterministic,
loopback-only; no GUI, no external network, no shared mutable state.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
from pathlib import Path

import pytest

from probes.spikes import _contract
from probes.spikes import spike_b_ttic_browser as harness
from probes.ttic import listener_sketch

ROOT = Path(__file__).resolve().parents[2]
HARNESS_PATH = ROOT / "probes" / "spikes" / "spike_b_ttic_browser.py"

REQUIRED_SYMBOLS = (
    "make_listener_state",
    "start_loopback_listener",
    "execute_spike_b",
    "build_verdict_b",
)
REUSE_SYMBOLS = ("ListenerState", "handle_frame", "run_server")


def _read_harness_source() -> str:
    """Return the harness source text for AST/scan guards."""
    return HARNESS_PATH.read_text(encoding="utf-8")


def test_harness_imports_resolve_and_reuses_listener_sketch() -> None:
    # Arrange: required harness symbols and reuse symbols.
    # Act: inspect the directly imported harness module and its source.
    source = _read_harness_source()
    # Assert: symbols exist and listener_sketch reuse is referenced.
    for name in REQUIRED_SYMBOLS:
        assert hasattr(harness, name), f"Missing harness symbol: {name}"
    assert "probes.ttic.listener_sketch" in source or "listener_sketch" in source
    assert any(sym in source for sym in REUSE_SYMBOLS)
    assert getattr(harness, "ListenerState") is listener_sketch.ListenerState
    state = harness.make_listener_state(token="TEST", session_id="s1")
    assert isinstance(state, listener_sketch.ListenerState)
    assert state.expected_token == "TEST"
    assert state.expected_session_id == "s1"


def test_harness_not_pytest_collected_guard() -> None:
    # Arrange: harness source text.
    source = _read_harness_source()
    # Act: parse AST and inspect module-level __test__ assignment plus defs.
    tree = ast.parse(source)
    test_flags = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
        and target.id == "__test__"
        and isinstance(node.value, ast.Constant)
        and node.value.value is False
    ]
    collected = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and (node.name.startswith("test_") or node.name.startswith("Test"))
    ]
    # Assert: ADR-401 guard present and no collectable names.
    assert test_flags, "__test__ = False guard missing"
    assert collected == [], f"Collectable names found: {collected}"
    assert harness.__test__ is False


def test_loopback_bind_source_check_cites_127_0_0_1_literally() -> None:
    # Arrange: harness source text.
    source = _read_harness_source()
    # Act: scan for loopback literal, port default, and wildcard binds.
    sig = inspect.signature(harness.start_loopback_listener)
    # Assert: literal 127.0.0.1 cited, port 0 default, no wildcards.
    assert '"127.0.0.1"' in source
    assert sig.parameters["host"].default == "127.0.0.1"
    assert sig.parameters["port"].default == 0
    assert '"0.0.0.0"' not in source
    assert '"::"' not in source
    assert 'host=""' not in source.replace(" ", "")


def _base_verdict_kwargs(host: _contract.HostConfiguration) -> dict[str, object]:
    """Return valid base kwargs for a Spike B verdict."""
    return {
        "spike_id": "B",
        "question_id": "B1-http",
        "question": "Can a real browser dial the loopback listener?",
        "evidence_refs": ("probes/spikes/reports/spike_b/b1.md",),
        "host_config": host,
        "contract_change": "no change required",
        "absorbing_phase": "Phase 5",
    }


def test_verdict_construction_refuses_incomplete_input() -> None:
    # Arrange: valid base kwargs for a Spike B verdict.
    host = _contract.HostConfiguration()
    # Act & Assert: each incomplete input raises ValueError.
    with pytest.raises(ValueError):
        _contract.SpikeVerdict(
            spike_id="B",
            question_id="B1-http",
            question="Can a real browser dial the loopback listener?",
            verdict=_contract.VerdictLabel.BLOCKED,
            evidence_refs=("probes/spikes/reports/spike_b/b1.md",),
            host_config=host,
            diagnostic_verbatim=None,
            contract_change="no change required",
            absorbing_phase="Phase 5",
        )
    with pytest.raises(ValueError):
        _contract.SpikeVerdict(
            spike_id="B",
            question_id="B1-http",
            question="Can a real browser dial the loopback listener?",
            verdict=_contract.VerdictLabel.ENVIRONMENT_LIMITED,
            evidence_refs=("probes/spikes/reports/spike_b/b1.md",),
            host_config=host,
            diagnostic_verbatim="no browser",
            rerun_instructions=None,
            contract_change="no change required",
            absorbing_phase="Phase 5",
        )
    with pytest.raises(ValueError):
        _contract.SpikeVerdict(
            spike_id="B",
            question_id="B1-http",
            question="Can a real browser dial the loopback listener?",
            verdict=_contract.VerdictLabel.CONFIRMED,
            evidence_refs=("probes/spikes/reports/spike_b/b1.md",),
            host_config=host,
            provenance="live",  # type: ignore[arg-type]
            contract_change="no change required",
            absorbing_phase="Phase 5",
        )
    with pytest.raises(ValueError):
        _contract.SpikeVerdict(
            spike_id="B",
            question_id="B1-http",
            question="Can a real browser dial the loopback listener?",
            verdict=_contract.VerdictLabel.CONFIRMED,
            evidence_refs=(),
            host_config=host,
            contract_change="no change required",
            absorbing_phase="Phase 5",
        )
    with pytest.raises(ValueError):
        _contract.SpikeVerdict(
            spike_id="B",
            question_id="B1-http",
            question="Can a real browser dial the loopback listener?",
            verdict=_contract.VerdictLabel.CONFIRMED,
            evidence_refs=("probes/spikes/reports/spike_b/b1.md",),
            host_config=host,
            contract_change="",
            absorbing_phase="Phase 5",
        )
    with pytest.raises(ValueError):
        _contract.SpikeVerdict(
            spike_id="B",
            question_id="B1-http",
            question="Can a real browser dial the loopback listener?",
            verdict=_contract.VerdictLabel.CONFIRMED,
            evidence_refs=("probes/spikes/reports/spike_b/b1.md",),
            host_config=host,
            contract_change="no change required",
            absorbing_phase="",
        )
    # Arrange (helper coverage): base-kwargs helper returns the valid set.
    # Act: build the helper dict.
    base = _base_verdict_kwargs(host)
    # Assert: keys match the explicit constructions above.
    assert base["spike_id"] == "B"


def test_build_verdict_b_rejects_unknown_question_id() -> None:
    # Arrange: harness verdict builder with an unknown question id.
    host = _contract.HostConfiguration()
    # Act & Assert: unknown question_id raises ValueError.
    with pytest.raises(ValueError, match="Unknown Spike B question_id"):
        harness.build_verdict_b(
            "B9-unknown",
            "Unknown question?",
            _contract.VerdictLabel.BLOCKED,
            ("probes/spikes/reports/spike_b/B9-unknown.md",),
            host,
            diagnostic="blocked",
        )


def test_environment_limited_verdict_carries_rerun_instructions() -> None:
    # Arrange: harness verdict builder inputs.
    host = _contract.HostConfiguration()
    # Act: build an ENVIRONMENT_LIMITED verdict via the harness.
    verdict = harness.build_verdict_b(
        "B1-http",
        "Can a real browser dial the loopback listener?",
        _contract.VerdictLabel.ENVIRONMENT_LIMITED,
        ("probes/spikes/reports/spike_b/b1.md",),
        host,
        diagnostic="Browser execution unavailable on host.",
        rerun="Log on to interactive console and re-run spike_b_ttic_browser.py",
    )
    # Assert: label, rerun, diagnostic, and spike id carried through.
    assert verdict.verdict == _contract.VerdictLabel.ENVIRONMENT_LIMITED
    assert verdict.rerun_instructions
    assert "Browser execution unavailable" in (verdict.diagnostic_verbatim or "")
    assert verdict.spike_id == "B"


def test_evaluate_condition_result_headless_carries_rerun() -> None:
    # Arrange: headless host with no interactive desktop.
    host = _contract.HostConfiguration(interactive_desktop=False)
    # Act: evaluate one condition on the headless host.
    verdict = harness.evaluate_condition_result(
        "B3-restrictive-csp",
        False,
        "Browser execution unavailable on host.",
        host,
        [],
        ".",
    )
    # Assert: honest ENVIRONMENT_LIMITED with verbatim diagnostic and rerun.
    assert verdict.verdict == _contract.VerdictLabel.ENVIRONMENT_LIMITED
    assert verdict.diagnostic_verbatim == "Browser execution unavailable on host."
    assert verdict.rerun_instructions, "ENVIRONMENT_LIMITED requires rerun instructions"
    assert any("B3-restrictive-csp" in ref for ref in verdict.evidence_refs)


def test_recorded_divergence_fallback_documented(tmp_path: Path) -> None:
    # Arrange: sandboxed evidence root and harness module docstring.
    # Act: execute the divergence path with recorded diagnostic.
    refs = harness.write_spike_b_evidence(
        str(tmp_path),
        report_md="# divergence",
        diagnostic_text="listener_sketch handshake unavailable",
    )
    doc = harness.__doc__ or ""
    # Assert: evidence refs recorded without crashing; reuse documented.
    assert refs, "Divergence path recorded no evidence refs"
    assert "ListenerState" in doc and "handle_frame" in doc


def test_ephemeral_port_assignment() -> None:
    # Arrange: harness listener entry point on loopback ephemeral port.
    # Act: start the loopback listener and shut it down immediately.
    server, port, _logs = asyncio.run(harness.start_loopback_listener(host="127.0.0.1", port=0))
    try:
        # Assert: ephemeral port assigned on 127.0.0.1.
        assert port > 0
        assert port != 8765
        bound = server.sockets[0].getsockname()[0] if server.sockets else ""
        assert bound == "127.0.0.1"
    finally:
        server.close()


def test_full_suite_count_regression() -> None:
    # Arrange: harness path and expected ADR-401 guard state.
    # Act: check harness exists and carries the non-collection guard.
    source = _read_harness_source()
    tree = ast.parse(source)
    # Assert: harness present with __test__ = False so suite counts unaffected.
    assert HARNESS_PATH.exists()
    assert "__test__ = False" in source
    assert not [
        n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and (n.name.startswith("test_") or n.name.startswith("Test"))
    ]


def test_execute_spike_b_headless_closes_environment_limited_all_conditions(tmp_path: Path) -> None:
    # Arrange: harness with no fake-pass override on a headless host.
    # Act: inspect the honest execute_spike_b signature and run it headless.
    sig = inspect.signature(harness.execute_spike_b)
    assert (
        "interactive_override" not in sig.parameters
    ), "unsound interactive_override fake-pass path present"
    verdicts, _findings = asyncio.run(
        harness.execute_spike_b(condition="all", report_root=str(tmp_path))
    )
    # Assert: all three conditions close ENVIRONMENT_LIMITED with rerun + per-condition refs.
    assert [v.question_id for v in verdicts] == ["B1-http", "B2-https", "B3-restrictive-csp"]
    for verdict in verdicts:
        assert verdict.verdict == _contract.VerdictLabel.ENVIRONMENT_LIMITED
        assert verdict.rerun_instructions, "ENVIRONMENT_LIMITED requires rerun instructions"
        assert verdict.diagnostic_verbatim, "ENVIRONMENT_LIMITED requires verbatim diagnostic"
        assert any(verdict.question_id in ref for ref in verdict.evidence_refs)


def test_confirmed_requires_listener_connection_logs() -> None:
    # Arrange: honest evaluator inputs with empty listener connection logs.
    host = _contract.HostConfiguration()
    # Act: inspect the corroboration gate, then evaluate an uncorroborated success.
    sig = inspect.signature(harness.evaluate_condition_result)
    assert "listener_logs" in sig.parameters, "CONFIRMED must be gated on listener connection logs"
    verdict = harness.evaluate_condition_result(
        "B1-http",
        True,
        "browser claimed success",
        host,
        [],
        ".",
    )
    # Assert: uncorroborated success is refused, never CONFIRMED.
    assert verdict.verdict == _contract.VerdictLabel.BLOCKED
    assert "Uncorroborated" in (verdict.diagnostic_verbatim or "")


def test_no_synthetic_confirmed_branch_in_harness_source() -> None:
    # Arrange: harness source text and AST.
    source = _read_harness_source()
    tree = ast.parse(source)
    # Act: scan for the removed fake-pass shape identifiers.
    # Assert: no synthetic-CONFIRMED construction path remains.
    assert "browser_available" not in source, "browser_available fake-pass parameter present"
    assert "interactive_override" not in source, "interactive_override fake-pass path present"
    assert (
        '["connection remote="]' not in source and "['connection remote=']" not in source
    ), "synthetic listener log literal present"
    func_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "_browser_available" not in func_names, "_browser_available helper present"
    assert "browser_available" not in inspect.signature(harness.execute_spike_b).parameters


def test_execute_spike_b_yields_zero_confirmed_verdicts(tmp_path: Path) -> None:
    # Arrange: harness module on a host with no real browser.
    # Act: run the harness headless.
    verdicts, _findings = asyncio.run(
        harness.execute_spike_b(condition="all", report_root=str(tmp_path))
    )
    # Assert: no CONFIRMED verdict is constructible without measured logs.
    assert verdicts, "Expected three honest verdicts"
    assert all(v.verdict != _contract.VerdictLabel.CONFIRMED for v in verdicts)
    assert all(v.verdict == _contract.VerdictLabel.ENVIRONMENT_LIMITED for v in verdicts)


def test_write_spike_b_evidence_condition_specific_paths(tmp_path: Path) -> None:
    # Arrange: sandboxed evidence root and a B2 condition question id.
    # Act: write evidence keyed to B2-https.
    refs = harness.write_spike_b_evidence(
        str(tmp_path),
        question_id="B2-https",
        report_md="# B2 report",
        diagnostic_text="diag",
        listener_log="log",
    )
    # Assert: artifact paths carry the condition id, not hardcoded B1-http.
    assert refs, "No evidence refs written"
    assert any("B2-https" in ref for ref in refs), f"Condition id missing in refs: {refs}"
    assert not any("B1-http" in ref for ref in refs), f"Hardcoded B1-http leak: {refs}"
