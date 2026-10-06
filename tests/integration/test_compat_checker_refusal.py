"""Malformed-package refusal suite for CompatibilityChecker.check (Phase 9 Sprint 2 Task 7).

Direct behavioral tests on the pure static ``CompatibilityChecker.check``:
schema version N-1 refusal (TT-140), empty-operations legitimate-pass and
constrained-refusal contract (TT-143), schema drift at first/middle/last
binding positions (TT-142), and zero-side-effect proof.
"""

# CHANGELOG:
# - Phase 9 Sprint 2 Task 7 (T7 TD-GP7-3 closure): Created compat checker refusal suite.

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import (
    InstrumentationSchemaDriftError,
    ReplayBindingError,
    SequenceVersionError,
)
from taketurn.sequence.compat import CompatibilityChecker, LiveSessionView
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import (
    BindingSnapshot,
    PackageBuilder,
    ReplayConfig,
    RunPackage,
    SubjectFingerprint,
)
from taketurn.sequence.results import SequenceResult


def _empty_interaction() -> Interaction:
    """Build an interaction carrying zero operations."""
    return Interaction(
        interaction_id="int_5eed000100aa",
        session_id="ses_compat000001",  # type: ignore[arg-type]
        operations=(),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )


def _empty_result() -> SequenceResult:
    """Build a completed result with zero steps."""
    return SequenceResult(
        interaction_id="int_5eed000100aa",
        run_id="run_5eed000100aa",
        session_id="ses_compat000001",  # type: ignore[arg-type]
        status="completed",
        steps=(),
        failing_operation_id=None,
        failing_index=None,
    )


def _base_package() -> RunPackage:
    """Build a valid empty-operations base package."""
    return PackageBuilder.build(
        _empty_interaction(),
        _empty_result(),
        "2026-10-05T12:00:00+00:00",
        ended_utc="2026-10-05T12:00:05+00:00",
    )


def _three_bindings() -> tuple[BindingSnapshot, BindingSnapshot, BindingSnapshot]:
    """Build three distinct provider bindings."""
    b1 = BindingSnapshot(
        label="mcp:first",
        provider_type="mcp",
        provider_name="first",
        tools=(SubjectFingerprint(kind="tool", name="tool_1", fingerprint="sha256:orig1"),),
    )
    b2 = BindingSnapshot(
        label="mcp:second",
        provider_type="mcp",
        provider_name="second",
        tools=(SubjectFingerprint(kind="tool", name="tool_2", fingerprint="sha256:orig2"),),
    )
    b3 = BindingSnapshot(
        label="mcp:third",
        provider_type="mcp",
        provider_name="third",
        tools=(SubjectFingerprint(kind="tool", name="tool_3", fingerprint="sha256:orig3"),),
    )
    return (b1, b2, b3)


def _drifted_package() -> RunPackage:
    """Build a package carrying the three bindings (required_bindings derived)."""
    b1, b2, b3 = _three_bindings()
    return PackageBuilder.build(
        _empty_interaction(),
        _empty_result(),
        "2026-10-05T12:00:00+00:00",
        bindings=(b1, b2, b3),
        ended_utc="2026-10-05T12:00:05+00:00",
    )


def test_check_refuses_package_schema_version_n_minus_one() -> None:
    # Arrange: valid base package downgraded to version N-1 (0 < supported 1).
    pkg = dataclasses.replace(_base_package(), package_schema_version=0)
    live = LiveSessionView(session_id="ses_compat000001")
    # Act + Assert: TT-140 with found=0 and supported=(1,).
    with pytest.raises(SequenceVersionError) as exc_info:
        CompatibilityChecker.check(pkg, live)
    assert exc_info.value.code == "TT-140"
    assert exc_info.value.found == 0
    assert exc_info.value.supported == (1,)
    assert "unsupported run package version 0" in str(exc_info.value)


def test_check_empty_operations_package_legitimate_pass() -> None:
    # Arrange: unconstrained empty-operations package, empty live view.
    pkg = _base_package()
    assert pkg.replay_config.requires_window_target is False
    assert pkg.replay_config.required_bindings == ()
    live = LiveSessionView(session_id="ses_compat000001")
    # Act: check must pass cleanly.
    result = CompatibilityChecker.check(pkg, live)
    # Assert: returns None per compat.py semantics.
    assert result is None


def test_check_empty_operations_package_refusal_when_binding_required() -> None:
    # Arrange: empty package constrained to require mcp:auth; live has no bindings.
    pkg = dataclasses.replace(
        _base_package(),
        replay_config=ReplayConfig(required_bindings=("mcp:auth",), requires_window_target=False),
    )
    live = LiveSessionView(session_id="ses_compat000001", bindings=())
    # Act + Assert: TT-143 instrument_binding refusal naming mcp:auth.
    with pytest.raises(ReplayBindingError) as exc_info:
        CompatibilityChecker.check(pkg, live)
    assert exc_info.value.code == "TT-143"
    assert exc_info.value.kind == "instrument_binding"
    assert exc_info.value.name == "mcp:auth"


def test_check_refuses_schema_drift_at_first_binding_position() -> None:
    # Arrange: live b1 drifted, b2/b3 match.
    pkg = _drifted_package()
    b1, b2, b3 = _three_bindings()
    live_b1 = dataclasses.replace(
        b1, tools=(SubjectFingerprint(kind="tool", name="tool_1", fingerprint="sha256:drift1"),)
    )
    live = LiveSessionView(session_id="ses_compat000001", bindings=(live_b1, b2, b3))
    # Act + Assert: TT-142 naming tool_1 with expected/actual fingerprints.
    with pytest.raises(InstrumentationSchemaDriftError) as exc_info:
        CompatibilityChecker.check(pkg, live)
    assert exc_info.value.code == "TT-142"
    assert len(exc_info.value.drift_items) == 1
    item = exc_info.value.drift_items[0]
    assert item.subject_name == "tool_1"
    assert item.expected == "sha256:orig1"
    assert item.actual == "sha256:drift1"


def test_check_refuses_schema_drift_at_middle_binding_position() -> None:
    # Arrange: live b2 drifted, b1/b3 match.
    pkg = _drifted_package()
    b1, b2, b3 = _three_bindings()
    live_b2 = dataclasses.replace(
        b2, tools=(SubjectFingerprint(kind="tool", name="tool_2", fingerprint="sha256:drift2"),)
    )
    live = LiveSessionView(session_id="ses_compat000001", bindings=(b1, live_b2, b3))
    # Act + Assert: TT-142 naming tool_2 with expected/actual fingerprints.
    with pytest.raises(InstrumentationSchemaDriftError) as exc_info:
        CompatibilityChecker.check(pkg, live)
    assert exc_info.value.code == "TT-142"
    assert len(exc_info.value.drift_items) == 1
    item = exc_info.value.drift_items[0]
    assert item.subject_name == "tool_2"
    assert item.expected == "sha256:orig2"
    assert item.actual == "sha256:drift2"


def test_check_refuses_schema_drift_at_last_binding_position() -> None:
    # Arrange: live b3 drifted, b1/b2 match.
    pkg = _drifted_package()
    b1, b2, b3 = _three_bindings()
    live_b3 = dataclasses.replace(
        b3, tools=(SubjectFingerprint(kind="tool", name="tool_3", fingerprint="sha256:drift3"),)
    )
    live = LiveSessionView(session_id="ses_compat000001", bindings=(b1, b2, live_b3))
    # Act + Assert: TT-142 naming tool_3 with expected/actual fingerprints.
    with pytest.raises(InstrumentationSchemaDriftError) as exc_info:
        CompatibilityChecker.check(pkg, live)
    assert exc_info.value.code == "TT-142"
    assert len(exc_info.value.drift_items) == 1
    item = exc_info.value.drift_items[0]
    assert item.subject_name == "tool_3"
    assert item.expected == "sha256:orig3"
    assert item.actual == "sha256:drift3"


def test_compat_checker_refusal_zero_side_effects(tmp_path: Path) -> None:
    # Arrange: storage baseline plus malformed packages.
    store = StorageManager(tmp_path / "store")
    baseline = store.list_json("runs")
    bad_version = dataclasses.replace(_base_package(), package_schema_version=0)
    constrained = dataclasses.replace(
        _base_package(),
        replay_config=ReplayConfig(required_bindings=("mcp:auth",), requires_window_target=False),
    )
    drifted = _drifted_package()
    b1, b2, b3 = _three_bindings()
    live_b1 = dataclasses.replace(
        b1, tools=(SubjectFingerprint(kind="tool", name="tool_1", fingerprint="sha256:drift1"),)
    )
    empty_live = LiveSessionView(session_id="ses_compat000001")
    drift_live = LiveSessionView(session_id="ses_compat000001", bindings=(live_b1, b2, b3))
    # Act: execute each refusal (check is pure, zero I/O).
    with pytest.raises(SequenceVersionError):
        CompatibilityChecker.check(bad_version, empty_live)
    with pytest.raises(ReplayBindingError):
        CompatibilityChecker.check(constrained, empty_live)
    with pytest.raises(InstrumentationSchemaDriftError):
        CompatibilityChecker.check(drifted, drift_live)
    # Assert: storage run directories identical to baseline (no writes).
    assert store.list_json("runs") == baseline
