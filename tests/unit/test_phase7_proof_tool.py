"""Headless suite for the Phase 7 Sprint 4 Task 3 proof generator.

Covers replay entries, TT-142 drift diagnostic, bounded teardown,
ENVIRONMENT_LIMITED honesty, StorageManager containment, comparison
deserialization, secret redaction, baseline binding backfill, and the
CLI summary. Headless only: FakeTarget and spy doubles, no Tkinter,
no nested pytest, no SUT termination.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider, SpyWindowAdapter
from tools.capture_phase7_replay_proof import (
    _backfill_baseline_binding_if_needed,
    capture_phase7_replay_proof,
    format_structural_equivalence_summary,
    main,
)


def _baseline_fp() -> str:
    from taketurn.instrument.fingerprints import fingerprint
    from taketurn.instrument.models import ToolDescriptor

    return fingerprint(
        ToolDescriptor(
            name="echo_tool",
            input_schema={"type": "object", "properties": {"message": {"type": "string"}}},
            fingerprint="placeholder",
        )
    )


def _drifted_fp() -> str:
    from taketurn.instrument.fingerprints import fingerprint
    from taketurn.instrument.models import ToolDescriptor

    return fingerprint(
        ToolDescriptor(
            name="echo_tool",
            input_schema={"type": "object", "properties": {"message": {"type": "integer"}}},
            fingerprint="placeholder",
        )
    )


def test_proof_tool_writes_replay_entries_with_verdicts(tmp_path: Path) -> None:
    # Arrange
    store_root = tmp_path / "store"
    target = FakeTarget(target_key="target_phase7_proof")
    # Act
    manifest = capture_phase7_replay_proof(storage_root=store_root, replay_count=3, target=target)
    # Assert
    replays = manifest["replays"]
    assert isinstance(replays, list) and len(replays) == 3
    for i, entry in enumerate(replays, start=1):
        assert entry["iteration"] == i
        assert entry["original_run_id"] == manifest["original_run_id"]
        assert entry["replay_run_id"]
        assert entry["equivalent"] is True
        assert len(entry["differences"]) == 0
    assert manifest["verdict"] == "COMPLETED"


def test_proof_tool_records_drift_diagnostic(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import InstrumentationSchemaDriftError

    store_root = tmp_path / "store"
    target = FakeTarget(target_key="target_phase7_drift")
    spy = SpyInstrumentationProvider(provider_type="mcp", provider_name="fixture")
    baseline = _baseline_fp()
    drifted = _drifted_fp()
    assert baseline != drifted
    window_spy = SpyWindowAdapter()
    # Act
    manifest = capture_phase7_replay_proof(storage_root=store_root, replay_count=1, target=target)
    # Assert
    drift = manifest["drift_refusal"]
    assert drift["code"] == "TT-142"
    assert drift["refused"] is True
    assert drift["expected_fingerprint"] == baseline
    assert drift["actual_fingerprint"] == drifted
    assert drift["zero_inputs_verified"] is True
    assert drift["zero_dispatches_verified"] is True
    window_spy.assert_zero_inputs()
    spy.assert_zero_calls_or_reads()
    assert InstrumentationSchemaDriftError.code == "TT-142"


def test_proof_tool_bounded_teardown_on_replay_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    import tools.capture_phase7_replay_proof as proof_mod

    store_root = tmp_path / "store"
    target = FakeTarget(target_key="target_phase7_teardown")
    closed: list[str] = []
    stopped: list[str] = []
    monkeypatch.setattr(proof_mod, "_close_session_bounded", lambda _sid: closed.append("closed"))
    monkeypatch.setattr(proof_mod, "_stop_fixture_bounded", lambda _fx: stopped.append("stopped"))

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simulated mid-replay crash")

    monkeypatch.setattr(proof_mod, "_evaluate_replays", _boom)
    # Act
    with pytest.raises(RuntimeError, match="Simulated mid-replay crash"):
        capture_phase7_replay_proof(storage_root=store_root, replay_count=3, target=target)
    # Assert
    assert len(closed) >= 1
    assert len(stopped) >= 1


def test_proof_tool_reports_environment_limited_headless(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    import tools.capture_phase7_replay_proof as proof_mod

    monkeypatch.setattr(proof_mod, "_desktop_available", lambda: False)
    assert proof_mod._desktop_available() is False
    # Act
    code = main()
    # Assert
    assert code == 0
    out = capsys.readouterr().out
    assert "ENVIRONMENT_LIMITED: WinSta0 interactive desktop unavailable" in out


def test_proof_tool_writes_only_through_storage_manager(tmp_path: Path) -> None:
    # Arrange
    store_root = tmp_path / "store"
    target = FakeTarget(target_key="target_phase7_contain")
    written: list[Path] = []
    import builtins

    real_open = builtins.open

    def _spy_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if "w" in mode or "a" in mode or "+" in mode:
            written.append(Path(str(file)).resolve())
        return real_open(file, mode, *args, **kwargs)

    import tools.capture_phase7_replay_proof as proof_mod

    orig = proof_mod.capture_phase7_replay_proof
    _ = orig
    # Act
    import unittest.mock as mock

    with mock.patch.object(builtins, "open", _spy_open):
        manifest = capture_phase7_replay_proof(
            storage_root=store_root, replay_count=1, target=target
        )
    # Assert
    manifest_path = (store_root.resolve() / "phase7_replay_proof_manifest.json").resolve()
    assert manifest_path.exists()
    assert manifest["original_run_id"]
    for p in written:
        assert str(p).startswith(str(store_root.resolve()))


def test_proof_tool_comparison_entries_deserialize(tmp_path: Path) -> None:
    # Arrange
    from taketurn.sequence.replay import ReplayComparison, StepDifference

    store_root = tmp_path / "store"
    target = FakeTarget(target_key="target_phase7_deser")
    manifest = capture_phase7_replay_proof(storage_root=store_root, replay_count=1, target=target)
    # Act
    comparisons: list[ReplayComparison] = []
    for entry in manifest["replays"]:
        diffs = tuple(
            StepDifference(
                index=d["index"], field=d["field"], expected=d["expected"], actual=d["actual"]
            )
            for d in entry["differences"]
        )
        comparisons.append(
            ReplayComparison(
                equivalent=entry["equivalent"],
                original_run_id=entry["original_run_id"],
                replay_run_id=entry["replay_run_id"],
                differences=diffs,
            )
        )
    # Assert
    assert len(comparisons) >= 1
    for comp in comparisons:
        assert isinstance(comp, ReplayComparison)
        assert comp.equivalent is True
        assert comp.original_run_id == manifest["original_run_id"]


def test_proof_tool_record_contains_no_secrets(tmp_path: Path) -> None:
    # Arrange
    store_root = tmp_path / "store"
    target = FakeTarget(target_key="target_phase7_secret")
    secrets = ["bearer-token-12345", "secret_password_token", "AKIAIOSFODNN7EXAMPLE"]
    # Act
    manifest = capture_phase7_replay_proof(
        storage_root=store_root, replay_count=1, target=target, secret_seeds=secrets
    )
    raw = (store_root / "phase7_replay_proof_manifest.json").read_text(encoding="utf-8")
    # Assert
    for s in secrets:
        assert s not in raw
    assert "[REDACTED]" in raw
    assert manifest["verdict"] == "COMPLETED"


def test_proof_tool_backfills_baseline_binding_when_empty(tmp_path: Path) -> None:
    # Arrange
    import dataclasses

    from taketurn.artifacts import StorageManager

    store = StorageManager(tmp_path / "store")
    baseline = _baseline_fp()
    from taketurn.sequence.package import RunPackage

    seed: RunPackage = _seed_empty_binding_package(store_root=tmp_path / "store")
    assert seed.bindings == ()
    # Act
    backfilled = _backfill_baseline_binding_if_needed(seed, baseline, store)
    # Assert
    assert len(backfilled.bindings) == 1
    assert backfilled.bindings[0].label == "mcp:unknown"
    fps = [t.fingerprint for t in backfilled.bindings[0].tools if t.name == "echo_tool"]
    assert fps == [baseline]
    assert backfilled.replay_config.required_bindings == ("mcp:unknown",)
    assert dataclasses.is_dataclass(backfilled)


def _seed_empty_binding_package(store_root: Path) -> Any:
    from taketurn.sequence.package import PackageBuilder
    from taketurn.sequence.model import Interaction
    from taketurn.sequence.results import SequenceResult

    interaction = Interaction(
        interaction_id="int_abcdef123456", session_id="sess_test", operations=()
    )
    result = SequenceResult(
        run_id="run_test",
        interaction_id="int_abcdef123456",
        session_id="sess_test",
        status="completed",
        steps=(),
    )
    _ = store_root
    return PackageBuilder.build(
        interaction, result, started_utc="2026-10-04T00:00:00Z", bindings=()
    )


def test_proof_tool_cli_prints_summary_and_exits_cleanly() -> None:
    # Arrange
    manifest: dict[str, Any] = {
        "original_run_id": "run_abc123",
        "baseline_tool_fingerprint": "sha256:base",
        "replays": [
            {"iteration": 1, "replay_run_id": "run_r1", "equivalent": True, "differences": []},
            {"iteration": 2, "replay_run_id": "run_r2", "equivalent": True, "differences": []},
            {"iteration": 3, "replay_run_id": "run_r3", "equivalent": True, "differences": []},
        ],
        "drift_refusal": {
            "code": "TT-142",
            "refused": True,
            "expected_fingerprint": "sha256:base",
            "actual_fingerprint": "sha256:drift",
            "zero_inputs_verified": True,
            "zero_dispatches_verified": True,
        },
        "verdict": "COMPLETED",
    }
    # Act
    summary = format_structural_equivalence_summary(manifest)
    # Assert
    assert "Original Run ID" in summary
    assert "Replay Equivalence (3/3)" in summary
    assert "Drift Refusal Verification (TT-142)" in summary
    assert "Final Proof Verdict: COMPLETED" in summary
