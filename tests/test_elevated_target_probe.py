"""Red-phase headless suite for the elevated-target input probe (Sprint 2 Task 3)."""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "windows" / "elevated_target.py"


def _load_probe():
    # Arrange helper: load standalone probe script (ADR-013).
    if not PROBE.exists():
        raise FileNotFoundError(f"probe not yet implemented: {PROBE.as_posix()}")
    for mod in [m for m in sys.modules if m in ("elevated_target",)]:
        del sys.modules[mod]
    spec = importlib.util.spec_from_file_location("elevated_target", str(PROBE))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_token_deescalation_and_child_spawn():
    # Arrange
    probe = _load_probe()
    mgr = probe.ProcessIntegrityManager()
    with (
        mock.patch.object(
            probe.Win32SecurityBindings, "is_process_elevated", return_value=True
        ) as m_elev,
        mock.patch.object(
            probe.Win32SecurityBindings,
            "create_restricted_process_token",
            return_value=0x1234,
        ) as m_tok,
        mock.patch("subprocess.Popen") as m_popen,
    ):
        m_popen.return_value.pid = 9999
        # Act
        proc = mgr.spawn_non_elevated_probe(
            target_hwnd=0x4321, fixture_title="TakeTurn Elevated Target Fixture"
        )
        # Assert
        assert m_elev.call_count == 1
        assert m_tok.call_count == 1
        assert m_popen.called
        assert proc.pid == 9999


def test_focus_verdict_blocked_and_allowed():
    # Arrange
    probe = _load_probe()
    blocked_kwargs = dict(
        axis="focus",
        api_name="SetForegroundWindow",
        return_code=0,
        last_error=5,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    allowed_kwargs = dict(
        axis="focus",
        api_name="SetForegroundWindow",
        return_code=1,
        last_error=0,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    # Act
    verdict_blocked = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        **blocked_kwargs
    )
    verdict_allowed = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        **allowed_kwargs
    )
    # Assert
    assert verdict_blocked.status == probe.VerdictStatus.BLOCKED
    assert "UIPI / focus steal restriction" in (verdict_blocked.capability_limit or "")
    assert verdict_allowed.status == probe.VerdictStatus.ALLOWED
    assert verdict_allowed.capability_limit is None


def test_keyboard_verdict_blocked_and_allowed():
    # Arrange
    probe = _load_probe()
    # Act
    v_blocked = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        axis="keyboard",
        api_name="SendInput",
        return_code=0,
        last_error=5,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    v_allowed = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        axis="keyboard",
        api_name="SendInput",
        return_code=2,
        last_error=0,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    # Assert
    assert v_blocked.status == probe.VerdictStatus.BLOCKED
    assert "SendInput blocked across integrity level" in (
        v_blocked.capability_limit or ""
    )
    assert v_allowed.status == probe.VerdictStatus.ALLOWED


def test_pointer_verdict_blocked_and_allowed():
    # Arrange
    probe = _load_probe()
    # Act
    v_blocked = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        axis="pointer",
        api_name="SendInput",
        return_code=0,
        last_error=5,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    v_allowed = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        axis="pointer",
        api_name="SendInput",
        return_code=1,
        last_error=0,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    # Assert
    assert v_blocked.status == probe.VerdictStatus.BLOCKED
    assert "SendInput blocked across integrity level" in (
        v_blocked.capability_limit or ""
    )
    assert v_allowed.status == probe.VerdictStatus.ALLOWED


def test_verdict_definiteness():
    # Arrange
    probe = _load_probe()
    axes = ("focus", "keyboard", "pointer")
    rcs = (0, 1, 2)
    errs = (0, 5, 126, 1400)
    allowed = {
        probe.VerdictStatus.BLOCKED,
        probe.VerdictStatus.ALLOWED,
        probe.VerdictStatus.ENVIRONMENT_LIMITED,
    }
    # Act / Assert
    for axis in axes:
        for rc in rcs:
            for err in errs:
                verdict = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
                    axis=axis,
                    api_name="SendInput",
                    return_code=rc,
                    last_error=err,
                    target_is_elevated=True,
                    probe_is_elevated=False,
                    modality="interactive",
                )
                assert verdict.status in allowed


def test_capability_limit_recording():
    # Arrange
    probe = _load_probe()
    # Act
    verdict = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        axis="keyboard",
        api_name="SendInput",
        return_code=0,
        last_error=5,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    # Assert
    assert verdict.capability_limit is not None
    assert "SendInput" in verdict.capability_limit
    assert "ERROR_ACCESS_DENIED" in verdict.capability_limit
    assert "integrity level boundary" in verdict.capability_limit


def test_verdict_format_and_modality():
    # Arrange
    probe = _load_probe()
    verdict = probe.ElevatedTargetProbeVerdict(
        axis="focus",
        api_name="SetForegroundWindow",
        status=probe.VerdictStatus.BLOCKED,
        return_code=0,
        last_error=5,
        details="blocked",
        capability_limit="limit",
        modality="interactive",
    )
    pattern = r"^ELEVATED_TARGET_(FOCUS|KEYBOARD|POINTER): (BLOCKED|ALLOWED|ENVIRONMENT_LIMITED) \[API=(SetForegroundWindow|SendInput), RETURN=\d+, ERROR=\d+, MODALITY=(interactive|detached)\]$"
    # Act
    line = verdict.to_verdict_line()
    # Assert
    assert re.match(pattern, line) is not None
    assert "MODALITY=interactive" in line


def test_adr013_probe_import_boundary():
    # Arrange
    source = PROBE.read_text(encoding="utf-8") if PROBE.exists() else None
    assert source is not None, f"probe not yet implemented: {PROBE.as_posix()}"
    # Act
    tree = ast.parse(source)
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imports.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
    # Assert
    forbidden = [
        i
        for i in imports
        if "taketurn" in i
        or "src" in i.split(".")
        or "focus_and_input" in i
        or "probes" in i
    ]
    assert forbidden == []
    allowed_roots = {"ctypes", "subprocess", "sys", "dataclasses", "enum", "os", "re"}
    for imp in imports:
        assert imp.split(".")[0] in allowed_roots


def test_fixture_lifecycle_and_teardown():
    # Arrange
    probe = _load_probe()
    fixture = probe.ElevatedFixtureWindow()
    fixture._process = mock.Mock()
    # Act
    fixture.setup()
    fixture.teardown()
    # Assert
    assert fixture._process.terminate.called or fixture._process.kill.called
    fixture.teardown()  # idempotent, must not raise


def test_edge_cases_and_environment_limitations():
    # Arrange
    probe = _load_probe()
    # Act
    v_missing = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        axis="focus",
        api_name="SetForegroundWindow",
        return_code=0,
        last_error=1400,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="detached",
    )
    with mock.patch.object(sys, "platform", "linux"):
        v_platform = probe.resolve_platform_verdict()
    v_deesc = probe.ElevatedTargetVerdictDeriver.derive_axis_verdict(
        axis="keyboard",
        api_name="SendInput",
        return_code=0,
        last_error=1314,
        target_is_elevated=True,
        probe_is_elevated=False,
        modality="interactive",
    )
    # Assert
    assert v_missing.status == probe.VerdictStatus.ENVIRONMENT_LIMITED
    assert "TARGET_WINDOW_NOT_FOUND" in (v_missing.details or "")
    assert v_platform.status == probe.VerdictStatus.ENVIRONMENT_LIMITED
    assert "NON_WINDOWS_PLATFORM" in (v_platform.details or "")
    assert v_deesc.status == probe.VerdictStatus.ENVIRONMENT_LIMITED
    assert "DEESCALATION_FAILED" in (v_deesc.details or "")
