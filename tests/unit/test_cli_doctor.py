"""Headless TDD red-phase CLI and functional tests for ``taketurn doctor --json``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

import pytest


def test_cli_doctor_json_emits_single_json_object_and_exits_zero_when_probes_pass(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """taketurn doctor --json prints one valid JSON object with backend/capabilities and exits 0."""
    # Arrange
    from taketurn import cli
    from taketurn.window import detect

    passing_report: dict[str, Any] = {
        "backend": "selkies-wayland",
        "ok": True,
        "capabilities": {
            "capture": {"supported": True, "reason": "Selkies CU screenshot"},
            "input": {"supported": True, "reason": "Selkies CU input"},
            "tap": {"supported": False, "reason": "Deferred to 1.1"},
            "audio": {"supported": False, "reason": "Deferred to 1.1"},
            "a11y": {"supported": False, "reason": "Deferred to 1.1"},
        },
        "probes": {
            "cu_api": {"ok": True, "critical": True, "detail": "http://127.0.0.1:5000/ reachable"},
        },
    }
    monkeypatch.setattr(detect, "run_doctor", lambda **_kwargs: passing_report)

    # Act
    code = cli.main(["doctor", "--json"])
    captured = capsys.readouterr()

    # Assert
    assert code == 0
    payload = json.loads(captured.out)
    assert isinstance(payload, dict)
    assert payload["backend"] == "selkies-wayland"
    assert "capabilities" in payload
    assert isinstance(payload["capabilities"], dict)


def test_cli_doctor_needs_no_flag(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The guide says ``taketurn doctor``, and it answers the same as with --json."""
    from taketurn import cli
    from taketurn.window import detect

    monkeypatch.setattr(detect, "run_doctor", lambda **_kwargs: {"backend": "win32", "ok": True})

    assert cli.main(["doctor"]) == 0
    assert json.loads(capsys.readouterr().out) == {"backend": "win32", "ok": True}


def test_cli_doctor_json_exits_two_and_names_failing_critical_probe(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When a critical probe fails, taketurn doctor --json exits 2 and names the failing probe."""
    # Arrange
    from taketurn import cli
    from taketurn.window import detect

    failing_report: dict[str, Any] = {
        "backend": "selkies-wayland",
        "ok": False,
        "capabilities": {
            "tap": {"supported": False, "reason": "Deferred to 1.1"},
            "audio": {"supported": False, "reason": "Deferred to 1.1"},
            "a11y": {"supported": False, "reason": "Deferred to 1.1"},
        },
        "probes": {
            "cu_api": {
                "ok": False,
                "critical": True,
                "detail": "http://127.0.0.1:5000/ unreachable",
            },
        },
    }
    monkeypatch.setattr(detect, "run_doctor", lambda **_kwargs: failing_report)

    # Act
    code = cli.main(["doctor", "--json"])
    captured = capsys.readouterr()

    # Assert
    assert code == 2
    payload = json.loads(captured.out)
    assert isinstance(payload, dict)
    assert payload["ok"] is False
    assert "cu_api" in payload["probes"]
    assert payload["probes"]["cu_api"]["ok"] is False
    assert payload["probes"]["cu_api"]["critical"] is True


def test_python_m_taketurn_doctor_json_subprocess_reports_platform_contract() -> None:
    """Functional: python -m taketurn doctor --json obeys the per-platform exit-code and JSON contract."""
    # Arrange
    cmd = [sys.executable, "-m", "taketurn", "doctor", "--json"]

    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)

    # Assert
    payload = json.loads(proc.stdout)
    assert isinstance(payload, dict)
    assert "backend" in payload
    assert "experimental" in payload
    assert isinstance(payload["experimental"], bool)
    assert "ok" in payload
    assert "capabilities" in payload
    assert "probes" in payload

    if sys.platform == "win32":
        assert proc.returncode == 0, f"stderr={proc.stderr!r} stdout={proc.stdout!r}"
        assert payload["backend"] == "windows"
        assert payload["experimental"] is False
        assert payload["ok"] is True
    elif sys.platform.startswith("linux"):
        has_display = bool(
            os.environ.get("DISPLAY", "").strip() or os.environ.get("WAYLAND_DISPLAY", "").strip()
        )
        if has_display:
            assert proc.returncode == 0, f"stderr={proc.stderr!r} stdout={proc.stdout!r}"
            assert payload["backend"] in {"x11", "selkies-wayland"}
            assert payload["ok"] is True
        else:
            # Per src/taketurn/window/detect.py:189-208 (run_doctor), headless Linux without
            # DISPLAY or WAYLAND_DISPLAY reports backend="unknown", ok=False, and a failing
            # critical "backend" probe, causing cli._run_doctor to exit 2.
            assert proc.returncode == 2, f"stderr={proc.stderr!r} stdout={proc.stdout!r}"
            assert payload["backend"] == "unknown"
            assert payload["ok"] is False
            assert payload["probes"]["backend"]["ok"] is False
            assert payload["probes"]["backend"]["critical"] is True
    else:
        assert proc.returncode in {0, 2}, f"stderr={proc.stderr!r} stdout={proc.stdout!r}"
