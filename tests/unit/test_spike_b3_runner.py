"""Red-phase TDD suite for the Spike B3 restrictive-CSP demo carrier runner.

Probes probes/spikes/spike_b3_runner.py per the Phase 4 Sprint 2 Task 3
blueprint (TEST-1..TEST-9). Headless, deterministic, loopback-only; no real
browser, no external network. Every test imports the runner inside its body
so collection succeeds but each test FAILS while the runner module is absent.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER_SOURCE = REPO_ROOT / "probes" / "spikes" / "spike_b3_runner.py"
RUNNER_MODULE = "probes.spikes.spike_b3_runner"

VERDICT_RE = re.compile(
    r"^VERDICT spike=B question=B3-restrictive-csp "
    r"result=(ENVIRONMENT_LIMITED|CONFIRMED|BLOCKED)$"
)


def _require_runner() -> ModuleType:
    # Arrange helper: import inside body so collection succeeds (red phase).
    import importlib

    return importlib.import_module(RUNNER_MODULE)


def _read_runner_source() -> str:
    # Arrange: runner source must exist (red phase: it does not).
    assert RUNNER_SOURCE.is_file(), f"runner module missing: {RUNNER_SOURCE}"
    return RUNNER_SOURCE.read_text(encoding="utf-8")


def test_b3_01_runner_not_pytest_collected_guard() -> None:
    # Arrange
    source = _read_runner_source()
    # Act
    tree = ast.parse(source)
    # Assert
    assert "__test__ = False" in source, "runner must carry __test__ = False (ADR-401)"
    found = any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "__test__" for t in node.targets)
        for node in ast.walk(tree)
    )
    assert found, "__test__ assignment not found via AST"


def test_b3_02_runner_imports_stdlib_and_probe_local_only() -> None:
    # Arrange
    source = _read_runner_source()
    tree = ast.parse(source)
    # Act
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    stdlib = set(__import__("sys").stdlib_module_names)
    non_stdlib = {m for m in mods if m not in stdlib}
    # Assert
    assert "taketurn" not in mods, "must not import src/taketurn"
    assert non_stdlib <= {"probes"}, f"non-stdlib imports outside probes.*: {non_stdlib}"
    # NOTE: plain "connect-src" CSP literal contains the substring "src"; the
    # import-surface guard is the AST-based mods check above, not a substring
    # scan, so the honest literal is allowed.
    assert "connect-src" in source, "CSP diagnostic must state connect-src plainly"
    runner = _require_runner()
    assert runner is not None


def test_b3_03_composes_listener_and_restrictive_csp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    runner = _require_runner()
    monkeypatch.setattr(runner, "is_interactive_desktop", lambda: True)
    monkeypatch.setattr(runner, "detect_browser_executables", lambda: ["chrome"])
    # Act
    verdict, findings, written = runner.run_spike_b3(report_root=tmp_path)
    # Assert
    assert verdict.question_id == "B3-restrictive-csp"
    assert "127.0.0.1" in verdict.diagnostic_verbatim
    csp = verdict.diagnostic_verbatim
    assert "default-src 'self'" in csp
    assert "connect-src 'none'" in csp
    assert "script-src 'unsafe-inline'" in csp


def test_b3_04_headless_returns_environment_limited_with_verbatim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    runner = _require_runner()
    monkeypatch.setattr(runner, "is_interactive_desktop", lambda: False)
    monkeypatch.setattr(runner, "detect_browser_executables", lambda: [])
    # Act
    verdict, findings, written = runner.run_spike_b3(report_root=tmp_path)
    # Assert
    from probes.spikes._contract import VerdictLabel

    assert verdict.verdict is VerdictLabel.ENVIRONMENT_LIMITED
    assert "missing interactive desktop" in verdict.diagnostic_verbatim
    assert "rerun" in verdict.diagnostic_verbatim.lower()


def test_b3_05_verdict_contract_conformance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    runner = _require_runner()
    monkeypatch.setattr(runner, "is_interactive_desktop", lambda: False)
    monkeypatch.setattr(runner, "detect_browser_executables", lambda: [])
    # Act
    verdict, findings, written = runner.run_spike_b3(report_root=tmp_path)
    # Assert
    from probes.spikes._contract import SpikeVerdict

    assert isinstance(verdict, SpikeVerdict)
    assert verdict.spike_id == "B"
    assert verdict.absorbing_phase == "Phase 5"
    assert verdict.contract_change.strip()
    for ref in verdict.evidence_refs:
        p = tmp_path / ref if not Path(ref).is_absolute() else Path(ref)
        assert p.is_file(), f"evidence ref missing on disk: {ref}"
        assert p.suffix in {".md", ".txt", ".log"}, f"bad extension: {ref}"


def test_b3_06_cli_main_emits_single_verdict_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    runner = _require_runner()
    monkeypatch.setattr(runner, "is_interactive_desktop", lambda: False)
    monkeypatch.setattr(runner, "detect_browser_executables", lambda: [])
    # Act
    rc = runner.main(["--report-root", str(tmp_path)])
    out = capsys.readouterr().out.strip().splitlines()
    # Assert
    assert rc == 0
    assert len(out) == 1, f"expected exactly one line, got: {out}"
    assert VERDICT_RE.match(out[0]), f"verdict line mismatch: {out[0]}"


def test_b3_07_per_condition_independence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    runner = _require_runner()
    b1 = tmp_path / "B1-http_report.md"
    b2 = tmp_path / "B2-https_report.md"
    b1.write_text("B1", encoding="utf-8")
    b2.write_text("B2", encoding="utf-8")
    monkeypatch.setattr(runner, "is_interactive_desktop", lambda: False)
    monkeypatch.setattr(runner, "detect_browser_executables", lambda: [])
    # Act
    verdict, findings, written = runner.run_spike_b3(report_root=tmp_path)
    # Assert
    assert b1.read_text(encoding="utf-8") == "B1"
    assert b2.read_text(encoding="utf-8") == "B2"
    assert written, "expected new B3 artifacts"
    assert all("B3-restrictive-csp" in str(p) for p in written), f"prefix missing: {written}"


def test_b3_08_interactive_browser_path_honest_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    runner = _require_runner()
    monkeypatch.setattr(runner, "is_interactive_desktop", lambda: True)
    monkeypatch.setattr(runner, "detect_browser_executables", lambda: ["chrome"])
    monkeypatch.setattr(
        runner,
        "_launch_browser",
        lambda *a, **k: {"console": ["Refused to connect (CSP)"], "logs": []},
    )
    # Act
    result = runner._evaluate_browser_vs_listener(
        console_messages=["Refused to connect (CSP)"], listener_logs=[]
    )
    # Assert
    assert result == "BLOCKED", f"expected honest BLOCKED, got {result}"
    source = _read_runner_source()
    assert "websockets.connect" not in source, "no headless WebSocket client on interactive path"
    assert "connect(" not in source, "no headless WebSocket client on interactive path"
    assert runner._evaluate_browser_vs_listener(listener_logs=[]) == "BLOCKED"
    assert (
        runner._evaluate_browser_vs_listener(console_messages=["x"], listener_logs=[]) == "BLOCKED"
    )
    # Arrange (regression: _close_b3 keyword-arg order for non-LIMITED branch)
    from probes.spikes._contract import VerdictLabel as _VL

    diag = runner.format_b3_diagnostic([], True, "Browser launch attempted")
    # Act
    blocked_verdict, _, _ = runner._close_b3(_VL.BLOCKED, diag, None, tmp_path, "")
    # Assert
    assert "connect-src" in blocked_verdict.contract_change
    assert blocked_verdict.rerun_instructions is None


def test_b3_09_condition_server_bind_failure_limited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    runner = _require_runner()
    from probes.spikes import spike_b_page_server as ps

    monkeypatch.setattr(runner, "is_interactive_desktop", lambda: True)
    monkeypatch.setattr(runner, "detect_browser_executables", lambda: ["chrome"])

    def _boom(self: object) -> None:
        raise OSError("Address already in use")

    monkeypatch.setattr(ps.ConditionServer, "start", _boom)
    # Act
    verdict, findings, written = runner.run_spike_b3(report_root=tmp_path)
    # Assert
    from probes.spikes._contract import VerdictLabel

    assert verdict.verdict is VerdictLabel.ENVIRONMENT_LIMITED
    assert "Address already in use" in verdict.diagnostic_verbatim
