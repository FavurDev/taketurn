"""Unit tests for harness.config and harness package exports (Phase 4 Sprint 2 Task 1, AC-6, AC-7)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import harness
import harness.config as config_mod
from harness.config import load_config
from harness.errors import (
    AttachError,
    HarnessBuildError,
    HarnessConfigError,
    HarnessError,
    InstrumentError,
    LaunchError,
    PortLineError,
)

_HARNESS_ROOT = Path(__file__).resolve().parents[2] / "harness"
PUBLIC_TAKETURN_MODULES = ("errors", "models", "instrument", "window", "timing", "regression")

_TASK1_PUBLIC_EXPORTS = {
    "HarnessError",
    "HarnessConfigError",
    "HarnessBuildError",
    "LaunchError",
    "PortLineError",
    "AttachError",
    "InstrumentError",
    "HarnessConfig",
    "load_config",
    "parse_port_line",
    "RUN_RECORD_SCHEMA",
    "RunRecord",
    "write_run_record",
    "print_run_lines",
}


def test_load_config_derives_platform_and_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(config_mod.sys, "platform", "win32")
    monkeypatch.delenv("FAVUR2048_GAME_PYTHON", raising=False)
    # Act
    config = load_config()
    # Assert
    assert config.platform == "windows"
    assert config.window_title == "Favur 2048"
    assert config.launch_timeout_s == 60.0
    assert config.teardown_budget_s == 10.0
    assert config.game_root.name == "2048game"
    assert config.storage_root.name == ".taketurn"
    assert config.storage_root.parent.name == "taketurn-demo"


def test_load_config_rejects_unknown_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(config_mod.sys, "platform", "win32")
    # Act
    with pytest.raises(HarnessConfigError) as excinfo:
        load_config(platform="macos")
    # Assert
    assert excinfo.value.reason == "invalid_platform"


def test_load_config_rejects_platform_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(config_mod.sys, "platform", "win32")
    # Act
    with pytest.raises(HarnessConfigError) as excinfo:
        load_config(platform="linux")
    # Assert
    assert excinfo.value.reason == "platform_mismatch"


def test_load_config_rejects_unsupported_host_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(config_mod.sys, "platform", "darwin")
    # Act
    with pytest.raises(HarnessConfigError) as excinfo:
        load_config()
    # Assert
    assert excinfo.value.reason == "unsupported_platform"


def test_load_config_honours_game_python_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    interp = tmp_path / "python.exe"
    interp.write_bytes(b"")
    monkeypatch.setenv("FAVUR2048_GAME_PYTHON", str(interp))
    monkeypatch.setattr(config_mod.sys, "platform", "win32")
    # Act
    config = load_config()
    # Assert
    assert config.game_python == interp


def test_load_config_rejects_missing_game_python_env_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    monkeypatch.setenv("FAVUR2048_GAME_PYTHON", str(tmp_path / "missing"))
    monkeypatch.setattr(config_mod.sys, "platform", "win32")
    # Act
    with pytest.raises(HarnessConfigError) as excinfo:
        load_config()
    # Assert
    assert excinfo.value.reason == "missing_interpreter"


def test_load_config_accepts_explicit_storage_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    monkeypatch.setattr(config_mod.sys, "platform", "win32")
    storage = tmp_path / "store"
    # Act
    config = load_config(storage_root=storage)
    # Assert
    assert config.storage_root == storage


def test_harness_package_exports_task1_names() -> None:
    # Arrange / Act
    exported = set(harness.__all__)
    harness_files = sorted(_HARNESS_ROOT.rglob("*.py"))
    taketurn_imports: list[str] = []
    for path in harness_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "taketurn" or alias.name.startswith("taketurn."):
                        segments = alias.name.split(".")
                        if len(segments) > 1 and (
                            segments[1].startswith("_")
                            or segments[1] not in PUBLIC_TAKETURN_MODULES
                        ):
                            taketurn_imports.append(f"{path.name}:{node.lineno}:{alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod == "taketurn" or mod.startswith("taketurn."):
                    segments = mod.split(".")
                    if len(segments) > 1 and (
                        segments[1].startswith("_")
                        or segments[1] not in PUBLIC_TAKETURN_MODULES
                    ):
                        taketurn_imports.append(f"{path.name}:{node.lineno}:{mod}")
    # Assert
    assert _TASK1_PUBLIC_EXPORTS.issubset(exported)
    for name in harness.__all__:
        assert hasattr(harness, name), f"harness.__all__ lists missing attribute {name}"
    assert len(harness_files) >= 5
    assert taketurn_imports == []


def test_every_harness_error_carries_reason() -> None:
    # Arrange
    error_classes = (
        HarnessConfigError,
        HarnessBuildError,
        LaunchError,
        PortLineError,
        AttachError,
        InstrumentError,
    )
    # Act / Assert
    for cls in error_classes:
        err = cls("message", reason="some_reason")
        assert isinstance(err, HarnessError)
        assert isinstance(err, Exception)
        assert err.reason == "some_reason"
        assert str(err) == "message"
