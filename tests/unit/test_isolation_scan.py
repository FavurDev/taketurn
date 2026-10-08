"""Red-phase TDD suite for isolation scan (Phase 9 Sprint 1 Task 4).

Tests ONLY — production module taketurn.regression.isolation does not exist yet.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 4: Created isolation scan red-phase suite.
from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from taketurn.regression.isolation import Violation, scan_isolation, scan_row_isolation, scan_tree
from taketurn.regression.lifecycle_engine import FixtureError, run_lifecycle
from taketurn.regression.lifecycle_models import STATUS_FAIL, STATUS_PASS, STEP_NAMES, LifecycleRow

HAS_SYMLINK = hasattr(os, "symlink")
needs_symlink = pytest.mark.skipif(
    not HAS_SYMLINK,
    reason="ENVIRONMENT_LIMITED:platform - symlink creation is not available on this host (isolation scan needs symlinks)",
)


def _seed_src(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    src = tmp_path / "mock_src" / "taketurn"
    src.mkdir(parents=True)
    payload = files or {
        "models.py": "ORIGINAL_MODELS_V1\n",
        "wire.py": "WIRE_V1\n",
        "__init__.py": "",
    }
    for name, content in payload.items():
        (src / name).write_text(content, encoding="utf-8")
    return tmp_path / "mock_src"


def _row(language: str, fixture_dir: Path) -> LifecycleRow:
    return LifecycleRow(
        language=language,
        fixture_dir=fixture_dir,
        launch=("python", "-c", "pass"),
        toolchain=sys.executable,
        tools_expected=frozenset({"echo", "add"}),
        valid_call=("echo", {"text": "hi"}, "hi"),
        invalid_call=("add", {"a": "x", "b": 1}),
        expected_error_code=-32602,
    )


class _FakeProc:
    def __init__(self) -> None:
        self.reaped = False
        self._alive = False

    def poll(self) -> int | None:
        return None if self._alive else 0


class _FakeClient:
    def __init__(self, row: LifecycleRow) -> None:
        self._row = row

    def list_tools(self) -> list[str]:
        return sorted(self._row.tools_expected)

    def call_tool(self, tool: str, args: Mapping[str, Any], timeout_s: float) -> Any:
        _ = (args, timeout_s)
        name, valid_args, expected = self._row.valid_call
        if tool == name and dict(args) == dict(valid_args):
            return expected
        raise FixtureError(self._row.expected_error_code, "bad params")

    def close(self) -> None:
        return None

    def is_alive(self) -> bool:
        return True


class _FakeSession:
    def __init__(self, client: _FakeClient, proc: _FakeProc) -> None:
        self._client = client
        self._proc = proc

    @property
    def client(self) -> _FakeClient:
        return self._client

    @property
    def process(self) -> _FakeProc:
        return self._proc


class _FakeLauncher:
    def __init__(self, row: LifecycleRow | None = None) -> None:
        self._row = row
        self.reap_calls = 0
        self.active: list[_FakeProc] = []

    def launch(
        self, cmd: tuple[str, ...], cwd: Path | None = None, *, bad_token: bool = False
    ) -> _FakeSession:
        _ = (cmd, cwd)
        assert self._row is not None
        proc = _FakeProc()
        proc._alive = bool(bad_token) is False and False  # auth proc terminated; normal tracked
        # bad_token session must appear terminated (poll() is not None)
        self.active.append(proc)
        return _FakeSession(_FakeClient(self._row), proc)

    def reap(self, proc: _FakeProc, timeout: float = 5.0) -> None:
        _ = timeout
        self.reap_calls += 1
        proc.reaped = True
        if proc in self.active:
            self.active.remove(proc)


class _ManualClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def now(self) -> float:
        self.t += 0.01
        return self.t


@needs_symlink
def test_scan_tree_detects_three_way_vendored_copies(tmp_path: Path) -> None:
    # Arrange
    src_root = _seed_src(tmp_path)
    fixture = tmp_path / "fixture_app"
    (fixture / "nested" / "taketurn").mkdir(parents=True)
    (fixture / "models.py").write_text("ORIGINAL_MODELS_V1\n", encoding="utf-8")
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    (outside / "x.py").write_text("x", encoding="utf-8")
    (fixture / "escape_link").symlink_to(outside, target_is_directory=True)
    # Act
    violations = scan_tree(fixture, src_root=src_root)
    # Assert
    assert len(violations) == 3
    by_kind = {v.kind: v for v in violations}
    assert by_kind["vendored_dir"].token == "taketurn"
    assert by_kind["vendored_dir"].path.endswith("taketurn")
    assert by_kind["vendored_file"].token == "models.py"
    assert by_kind["vendored_file"].path.endswith("models.py")
    assert by_kind["symlink"].token is not None and "outside_dir" in by_kind["symlink"].token


def test_scan_isolation_clean_tree_yields_pass(tmp_path: Path) -> None:
    # Arrange
    src_root = _seed_src(tmp_path)
    clean = tmp_path / "clean_fixture"
    clean.mkdir()
    (clean / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (clean / "helper.py").write_text("X = 1\n", encoding="utf-8")
    # Act
    outcome = scan_isolation(clean, src_root=src_root)
    # Assert
    assert outcome.status == STATUS_PASS
    assert len(outcome.steps) == 7
    assert all(s.ok for s in outcome.steps)
    assert tuple(s.name for s in outcome.steps) == STEP_NAMES
    assert outcome.reason == "Tree isolation verified cleanly"


def test_scan_isolation_injected_error_yields_fail_with_context(tmp_path: Path) -> None:
    # Arrange
    missing = tmp_path / "does_not_exist"
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    # Act
    outcome = scan_isolation(fixture, src_root=missing)
    # Assert
    assert outcome.status == STATUS_FAIL
    assert outcome.steps[0].name == "connect"
    assert outcome.steps[0].ok is False
    assert all(s.detail == "not reached" for s in outcome.steps[1:])
    assert outcome.reason.startswith("connect: Failed to index source tree")


def test_scan_row_isolation_two_consecutive_rows_no_state_leak(tmp_path: Path) -> None:
    # Arrange
    row1 = _row("python", tmp_path)
    row2 = _row("python", tmp_path)
    shared = _FakeLauncher(row2)
    shared._row = row1  # first launch uses row1 shape; then switch
    baseline_launcher = _FakeLauncher(row2)
    baseline = run_lifecycle(
        row2, launcher=baseline_launcher, probe=lambda t: True, clock=_ManualClock()
    )

    def runner(row: LifecycleRow, **kwargs: Any) -> Any:
        launcher = kwargs.get("launcher", shared)
        assert isinstance(launcher, _FakeLauncher)
        launcher._row = row
        return run_lifecycle(row, launcher=launcher, probe=lambda t: True, clock=_ManualClock())

    # Act
    outcome = scan_row_isolation([row1, row2], runner=runner, launcher=shared)
    # Assert
    assert outcome.status == STATUS_PASS
    assert shared.reap_calls >= 2
    assert shared.active == []
    assert baseline.status == STATUS_PASS


def test_scan_tree_same_basename_different_content_not_flagged(tmp_path: Path) -> None:
    # Arrange
    src_root = _seed_src(tmp_path, {"wire.py": "HASH_A_CONTENT\n"})
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "wire.py").write_text("COMPLETELY_DIFFERENT_HASH_B\n", encoding="utf-8")
    # Act
    violations = scan_tree(fixture, src_root=src_root)
    # Assert
    assert violations == []


def test_scan_tree_excludes_build_directories(tmp_path: Path) -> None:
    # Arrange
    src_root = _seed_src(tmp_path)
    fixture = tmp_path / "fixture"
    for d in ("build", "target", "node_modules", ".gradle"):
        (fixture / d / "taketurn").mkdir(parents=True)
    # Act
    violations = scan_tree(fixture, src_root=src_root)
    # Assert
    assert violations == []


def test_scan_tree_unreadable_file_classified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    src_root = _seed_src(tmp_path)
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    locked = fixture / "locked.py"
    locked.write_text("x = 1\n", encoding="utf-8")
    orig = Path.read_bytes

    def boom(self: Path) -> bytes:
        if self == locked:
            raise PermissionError("access denied")
        return orig(self)

    monkeypatch.setattr(Path, "read_bytes", boom)
    # Act
    violations = scan_tree(fixture, src_root=src_root)
    # Assert
    assert len(violations) == 1
    assert violations[0].kind == "import"
    assert violations[0].token == "<unreadable>"
    assert violations[0].line == 0


def test_violation_frozen_dataclass_invariants() -> None:
    # Arrange
    v = Violation(path="foo/bar.py", line=10, kind="import", token="taketurn")
    # Act & Assert
    assert (v.path, v.line, v.kind, v.token) == ("foo/bar.py", 10, "import", "taketurn")
    with pytest.raises(AttributeError):
        v.line = 20
    with pytest.raises(ValueError):
        Violation(path="x.py", line=0, kind="bogus", token="t")
