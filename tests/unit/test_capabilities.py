"""TDD RED-phase unit tests for CapabilityGate with static Phase 1 evidence table."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from taketurn.errors import CapabilityUnavailableError, TakeTurnError

import taketurn.capabilities as cap_module
from taketurn.capabilities import (
    PHASE1_LINUX_EVIDENCE_TABLE,
    PHASE1_WINDOWS_EVIDENCE_TABLE,
    Capability,
    CapabilityGate,
    CapabilitySnapshot,
)


def test_require_unavailable_raises_tt090_with_all_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    import sys as _sys

    monkeypatch.setattr(_sys, "platform", "win32")
    gate = CapabilityGate()
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        gate.require(Capability.CAPTURE_ACCELERATED, "accelerated_screen_capture")
    # Assert
    exc = exc_info.value
    assert exc.capability == Capability.CAPTURE_ACCELERATED
    assert exc.platform == "windows"
    assert exc.backend == "gdi"
    assert exc.operation == "accelerated_screen_capture"
    assert exc.verdict == "NEGATIVE_RESULT"
    assert "Hardware-accelerated capture unavailable" in exc.evidence
    assert "[TT-090]" in str(exc)
    assert "accelerated_screen_capture" in str(exc)


def test_verdict_integrity_negative_blocked_env_limited() -> None:
    # Arrange
    tables = [PHASE1_WINDOWS_EVIDENCE_TABLE, PHASE1_LINUX_EVIDENCE_TABLE]
    # Act
    flagged = [
        record
        for table in tables
        for record in table.values()
        if record.verdict in {"NEGATIVE_RESULT", "BLOCKED", "ENVIRONMENT_LIMITED"}
    ]
    # Assert
    assert len(flagged) > 0
    for record in flagged:
        assert record.available is False
        assert isinstance(record.evidence, str) and len(record.evidence) > 0
        assert isinstance(record.source, str) and len(record.source) > 0


def test_table_integrity_phase1_verdict_pinning() -> None:
    # Arrange
    expected = {
        (PHASE1_WINDOWS_EVIDENCE_TABLE, Capability.CAPTURE_ACCELERATED): (
            "NEGATIVE_RESULT",
            False,
        ),
        (PHASE1_WINDOWS_EVIDENCE_TABLE, Capability.ELEVATED_TARGET_INPUT): (
            "CONDITIONAL",
            False,
        ),
        (PHASE1_WINDOWS_EVIDENCE_TABLE, Capability.FOCUS_WINDOW): (
            "CONDITIONAL",
            False,
        ),
        (PHASE1_LINUX_EVIDENCE_TABLE, Capability.ENUMERATE_WINDOWS): ("BLOCKED", False),
        (PHASE1_LINUX_EVIDENCE_TABLE, Capability.FOCUS_WINDOW): ("CONDITIONAL", False),
    }
    # Act / Assert
    for (table, cap), (verdict, available) in expected.items():
        record = table[cap]
        assert record.verdict == verdict
        assert record.available is available


def test_detached_focus_raises_tt090_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    import sys as _sys

    monkeypatch.setattr(_sys, "platform", "win32")
    gate = CapabilityGate()
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        gate.require(Capability.FOCUS_WINDOW, "focus_target_window")
    # Assert
    exc = exc_info.value
    assert exc.capability == Capability.FOCUS_WINDOW
    assert exc.verdict == "CONDITIONAL"
    assert "interactive desktop" in exc.evidence


def test_supports_unknown_returns_false_and_snapshot_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    import sys as _sys

    monkeypatch.setattr(_sys, "platform", "win32")
    gate = CapabilityGate()
    dummy = "UNKNOWN_CAPABILITY_TOKEN"
    # Act
    result_unknown = gate.supports(dummy)
    snap = gate.snapshot()
    # Assert
    assert result_unknown is False
    assert isinstance(snap, CapabilitySnapshot)
    assert snap.platform == "windows"
    assert snap.backend == "gdi"
    assert len(snap.records) > 0


def test_supports_invalid_types() -> None:
    # Arrange
    gate = CapabilityGate()
    invalid_inputs: list[object] = [None, 12345, [], {}]
    # Act
    results = [gate.supports(item) for item in invalid_inputs]
    # Assert
    assert results == [False, False, False, False]


def test_snapshot_stability_platform_and_backend() -> None:
    # Arrange
    gate = CapabilityGate()
    # Act
    snap1 = gate.snapshot()
    snap2 = gate.snapshot()
    # Assert
    assert snap1 == snap2 or snap1 is snap2
    assert snap1.platform == snap2.platform
    assert snap1.backend == snap2.backend
    assert snap1.records == snap2.records


def test_gate_with_custom_injected_provider() -> None:
    # Arrange
    from taketurn.capabilities import CapabilityRecord

    custom_snapshot = CapabilitySnapshot(
        platform="linux",
        backend="x11",
        records={
            Capability.CAPTURE_GDI: CapabilityRecord(
                Capability.CAPTURE_GDI,
                False,
                "BLOCKED",
                "X11 GDI unavailable",
                "probes/linux",
            )
        },
    )
    gate = CapabilityGate(snapshot_provider=lambda: custom_snapshot)
    # Act
    snap = gate.snapshot()
    supports_gdi = gate.supports(Capability.CAPTURE_GDI)
    # Assert
    assert snap.platform == "linux"
    assert snap.backend == "x11"
    assert supports_gdi is False
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        gate.require(Capability.CAPTURE_GDI, "capture")
    exc = exc_info.value
    assert exc.platform == "linux"
    assert exc.backend == "x11"
    assert exc.verdict == "BLOCKED"


def test_capability_unavailable_error_class_shape() -> None:
    # Arrange
    kwargs = {
        "capability": Capability.CAPTURE_ACCELERATED,
        "platform": "windows",
        "backend": "gdi",
        "operation": "op",
        "verdict": "NEGATIVE_RESULT",
        "evidence": "evidence text",
    }
    # Act
    err = CapabilityUnavailableError(**kwargs)  # type: ignore[arg-type]
    # Assert
    assert isinstance(err, TakeTurnError)
    assert err.code == "TT-090"
    assert err.capability == Capability.CAPTURE_ACCELERATED
    assert err.platform == "windows"
    assert err.backend == "gdi"
    assert err.operation == "op"
    assert err.verdict == "NEGATIVE_RESULT"
    assert err.evidence == "evidence text"
    assert str(err).startswith("[TT-090]")


def test_env6_no_library_code_boundary() -> None:
    # Arrange
    pin_path = Path(__file__).resolve().parents[1] / "test_mcp_pin.py"
    # Act
    text = pin_path.read_text(encoding="utf-8")
    # Assert
    assert '"capabilities.py"' in text


def test_no_os_probing_ast_guard() -> None:
    # Arrange
    source = (Path(cap_module.__file__).resolve()).read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.append(node.module.split(".")[0])
    # Assert
    permitted = {
        "enum",
        "dataclasses",
        "typing",
        "taketurn",
        "collections",
        "types",
        "sys",
        "os",
    }
    for name in imported:
        assert name in permitted, f"forbidden import: {name}"
    for banned in (
        "ctypes",
        "subprocess",
        "platform",
        "win32api",
        "win32gui",
    ):
        assert banned not in imported


def test_require_unlisted_capability() -> None:
    # Arrange
    custom_snapshot = CapabilitySnapshot(platform="windows", backend="gdi", records={})
    gate = CapabilityGate(snapshot_provider=lambda: custom_snapshot)
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        gate.require(Capability.INPUT_BASIC, "basic_input")
    # Assert
    assert exc_info.value.verdict == "BLOCKED"
    assert "unknown or omitted" in exc_info.value.evidence


def test_gate_with_empty_custom_provider() -> None:
    # Arrange
    custom_snapshot = CapabilitySnapshot(platform="windows", backend="gdi", records={})
    gate = CapabilityGate(snapshot_provider=lambda: custom_snapshot)
    # Act
    snap = gate.snapshot()
    supports_any = gate.supports(Capability.INPUT_BASIC)
    # Assert
    assert snap.records == {}
    assert supports_any is False
    with pytest.raises(CapabilityUnavailableError):
        gate.require(Capability.INPUT_BASIC, "basic_input")


def test_snapshot_provider_exception_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    import sys as _sys

    monkeypatch.setattr(_sys, "platform", "win32")

    def _boom() -> CapabilitySnapshot:
        raise RuntimeError("provider failure")

    gate = CapabilityGate(snapshot_provider=_boom)
    # Act
    snap = gate.snapshot()
    # Assert
    assert isinstance(snap, CapabilitySnapshot)
    assert snap.platform == "windows"
    assert snap.backend == "gdi"


# TEST-T7-06..08 red-phase regression tests (Sprint 4 Task 7).


def test_t7_06_explicit_evidence_tables_exported_and_populated() -> None:
    # Arrange
    from taketurn.capabilities import _EvidenceTable

    # Act
    windows_table = cap_module.PHASE1_WINDOWS_EVIDENCE_TABLE
    linux_table = cap_module.PHASE1_LINUX_EVIDENCE_TABLE
    # Assert
    assert isinstance(windows_table, _EvidenceTable)
    assert isinstance(linux_table, _EvidenceTable)
    assert Capability.CAPTURE_GDI in windows_table
    assert Capability.ENUMERATE_WINDOWS in linux_table
    assert not hasattr(cap_module, "_init_evidence_tables")


def test_t7_07_default_snapshot_provider_binds_windows_constant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    import sys as _sys

    from taketurn.capabilities import default_phase1_snapshot_provider

    monkeypatch.setattr(_sys, "platform", "win32")
    # Act
    snapshot = default_phase1_snapshot_provider()
    # Assert
    assert snapshot.platform == "windows"
    assert snapshot.backend == "gdi"
    assert snapshot.records is cap_module.PHASE1_WINDOWS_EVIDENCE_TABLE


def test_t7_08_no_globals_publication_or_noqa_in_capabilities() -> None:
    # Arrange
    source = Path(cap_module.__file__).read_text(encoding="utf-8")
    # Act
    has_globals = "globals()[" in source
    has_noqa = "# noqa: F821" in source
    # Assert
    assert not has_globals, "capabilities.py still publishes tables via globals()"
    assert not has_noqa, "capabilities.py still carries # noqa: F821"
