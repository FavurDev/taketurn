"""Headless unit and integration tests for harness.throwaway (Phase 5 Sprint 2 Task 1)."""

from __future__ import annotations

import hashlib
import logging
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

import harness
import harness.throwaway
from harness.config import HarnessConfig
from harness.errors import HarnessError
from harness.throwaway import BuildContext, ThrowawayBuildError, prepare_build

_DEMO_ROOT = Path(__file__).resolve().parents[2]
_GAME_ROOT = _DEMO_ROOT.parent
_REPO_ROOT = _GAME_ROOT.parents[1]
_REGRESSIONS_DIR = _DEMO_ROOT / "regressions"

_SYNTHETIC_BOARD_LINES = [
    "SIZE = 4",
    "",
    "def _compress_row_left(row: list[int]) -> tuple[list[int], int]:",
    "    return row, 0",
]

_SYNTHETIC_PATCH = (
    "diff --git a/src/game/board.py b/src/game/board.py\n"
    "--- a/src/game/board.py\n"
    "+++ b/src/game/board.py\n"
    "@@ -1,4 +1,4 @@\n"
    " SIZE = 4\n"
    " \n"
    " def _compress_row_left(row: list[int]) -> tuple[list[int], int]:\n"
    "-    return row, 0\n"
    "+    return row, 1\n"
)

_FROZEN_EXPORTS = frozenset(
    {
        "DEFAULT_KNOWN_SECRET_ENV",
        "DEFAULT_ROOTS",
        "EXIT_CLEAN",
        "EXIT_CONTROL_MISSED",
        "EXIT_HIT",
        "LABEL_ACHIEVEMENT",
        "LABEL_FINAL",
        "LABEL_GAME_OVER",
        "LABEL_SETUP",
        "LABEL_START",
        "RUN_RECORD_SCHEMA",
        "AssertionFailure",
        "AttachError",
        "GameEnv",
        "GameProcess",
        "HarnessBuildError",
        "HarnessConfig",
        "HarnessConfigError",
        "HarnessError",
        "InstrumentBinding",
        "InstrumentError",
        "LaunchError",
        "LaunchMode",
        "PortLineError",
        "RunRecord",
        "ScanHit",
        "ScanReport",
        "ScriptContext",
        "TeardownReport",
        "TticPrep",
        "attach_game",
        "bind_instrument",
        "bounded_teardown",
        "build_parser",
        "ensure_game_env",
        "label_move",
        "label_undo",
        "launch_game",
        "load_config",
        "mask_value",
        "mcp_connect",
        "parse_args",
        "parse_port_line",
        "print_run_lines",
        "require_interactive_desktop",
        "run_script",
        "scan_outputs",
        "ttic_prepare",
        "write_run_record",
    }
)


def _make_config(game_root: Path) -> HarnessConfig:
    """Build a HarnessConfig pointing at ``game_root`` without touching the filesystem."""
    return HarnessConfig(
        game_root=game_root,
        game_python=Path("python"),
        storage_root=game_root / ".taketurn",
        window_title="Favur 2048",
        launch_timeout_s=60.0,
        teardown_budget_s=10.0,
        platform="windows",
    )


def _make_tree(root: Path, *, crlf: bool = False) -> None:
    """Create a minimal synthetic game source tree under ``root/src``."""
    game_dir = root / "src" / "game"
    game_dir.mkdir(parents=True, exist_ok=True)
    (root / "src" / "__init__.py").write_bytes(b"")
    (game_dir / "__init__.py").write_bytes(b"")
    ending = "\r\n" if crlf else "\n"
    board_text = ending.join(_SYNTHETIC_BOARD_LINES) + ending
    (game_dir / "board.py").write_bytes(board_text.encode("utf-8"))


def _write_patch(patch_dir: Path, name: str, text: str = _SYNTHETIC_PATCH) -> Path:
    """Write an LF-encoded patch file under ``patch_dir``."""
    patch_dir.mkdir(parents=True, exist_ok=True)
    path = patch_dir / name
    path.write_bytes(text.encode("utf-8"))
    return path


class _FakeRunner:
    """Scriptable git runner double recording ``(argv, cwd)`` calls."""

    def __init__(
        self,
        results: list[tuple[int, str, str]] | None = None,
        *,
        raises: BaseException | None = None,
    ) -> None:
        self.calls: list[tuple[list[str], Path]] = []
        self._results = list(results or [])
        self._raises = raises

    def __call__(self, argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        self.calls.append((list(argv), cwd))
        if self._raises is not None:
            raise self._raises
        if not self._results:
            raise AssertionError(f"unexpected runner call: {argv}")
        return self._results.pop(0)


def test_shipped_yields_config_and_creates_no_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shipped build yields the input config unchanged with no temp copy or git call."""
    # Arrange
    config = _make_config(tmp_path)

    def _fail_mkdtemp(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("mkdtemp must not be called for shipped build")

    monkeypatch.setattr(harness.throwaway.tempfile, "mkdtemp", _fail_mkdtemp)
    fake = _FakeRunner(results=[])

    # Act
    with prepare_build(config, "shipped", _run=fake) as build:
        captured = build

    # Assert
    assert isinstance(captured, BuildContext)
    assert captured.build_id == "shipped"
    assert captured.config is config
    assert captured.root == config.game_root
    assert captured.patch_path is None
    assert captured.patch_sha256 is None
    assert captured.kept is False
    assert fake.calls == []


def test_inside_repo_raises_before_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A temp root resolving inside the repository raises inside_repo before any copy."""
    # Arrange
    config = _make_config(_GAME_ROOT)
    patch_dir = tmp_path / "patches"
    _write_patch(patch_dir, "01-double-merge.diff")
    inside = _REPO_ROOT / "demos" / "tt-build-fake"
    existed_before = inside.exists()

    def _fake_mkdtemp(*_args: object, **_kwargs: object) -> str:
        return str(inside)

    def _fail_copytree(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("copytree must not be called when copy resolves inside repo")

    monkeypatch.setattr(harness.throwaway.tempfile, "mkdtemp", _fake_mkdtemp)
    monkeypatch.setattr(harness.throwaway.shutil, "copytree", _fail_copytree)
    fake = _FakeRunner(results=[])

    # Act / Assert
    with (
        pytest.raises(ThrowawayBuildError) as exc_info,
        prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake),
    ):
        pass

    assert isinstance(exc_info.value, HarnessError)
    assert exc_info.value.reason == "inside_repo"
    assert fake.calls == []
    assert inside.exists() == existed_before


def test_crlf_source_normalised_and_lf_patch_applies(tmp_path: Path) -> None:
    """Copied CRLF *.py files are normalised to LF and the LF patch is passed to git."""
    # Arrange
    tree_root = tmp_path / "tree"
    _make_tree(tree_root, crlf=True)
    patch_dir = tmp_path / "patches"
    patch_path = _write_patch(patch_dir, "01-double-merge.diff")
    expected_sha = hashlib.sha256(patch_path.read_bytes()).hexdigest()
    config = _make_config(tree_root)
    fake = _FakeRunner(results=[(0, "", ""), (0, "", "")])

    # Act
    with prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake) as build:
        copy_root = build.root
        board_bytes = (copy_root / "src" / "game" / "board.py").read_bytes()
        build_config_root = build.config.game_root
        build_sha = build.patch_sha256
        build_kept = build.kept

    # Assert
    assert b"\r\n" not in board_bytes
    assert b"\n" in board_bytes
    assert fake.calls == [
        (["git", "apply", "--check", str(patch_path.resolve())], copy_root),
        (["git", "apply", str(patch_path.resolve())], copy_root),
    ]
    assert build_config_root == copy_root
    assert build_sha == expected_sha
    assert build_kept is False


def test_apply_check_failed_quotes_stderr_and_removes_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing git apply --check raises apply_check_failed with quoted stderr and cleans up."""
    # Arrange
    tree_root = tmp_path / "tree"
    _make_tree(tree_root)
    patch_dir = tmp_path / "patches"
    _write_patch(patch_dir, "01-double-merge.diff")
    config = _make_config(tree_root)
    stderr_text = (
        "error: patch failed: src/game/board.py:1\n"
        "error: src/game/board.py: patch does not apply"
    )
    fake = _FakeRunner(results=[(1, "", stderr_text)])
    recorded_copy = tmp_path / "tt-build-fixed"

    def _fake_mkdtemp(*_args: object, **_kwargs: object) -> str:
        recorded_copy.mkdir(parents=True, exist_ok=True)
        return str(recorded_copy)

    monkeypatch.setattr(harness.throwaway.tempfile, "mkdtemp", _fake_mkdtemp)

    # Act / Assert
    with (
        pytest.raises(ThrowawayBuildError) as exc_info,
        prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake),
    ):
        pass

    assert exc_info.value.reason == "apply_check_failed"
    assert f'"{stderr_text}"' in str(exc_info.value)
    assert len(fake.calls) == 1
    assert not recorded_copy.exists()


def test_keep_and_default_removal_and_logged_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """keep=True retains the copy, default removes it, and removal failure is logged not raised."""
    # Arrange
    tree_root = tmp_path / "tree"
    _make_tree(tree_root)
    patch_dir = tmp_path / "patches"
    _write_patch(patch_dir, "01-double-merge.diff")
    config = _make_config(tree_root)

    # Act / Assert: keep=True retains copy
    fake_keep = _FakeRunner(results=[(0, "", ""), (0, "", "")])
    with prepare_build(
        config, "patch-1", keep=True, regressions_dir=patch_dir, _run=fake_keep
    ) as build:
        kept_root = build.root
        assert build.kept is True
    assert kept_root.is_dir()

    # Act / Assert: default keep=False removes copy
    fake_default = _FakeRunner(results=[(0, "", ""), (0, "", "")])
    with prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake_default) as build:
        removed_root = build.root
    assert not removed_root.exists()

    # Act / Assert: removal failure is logged at WARNING and not raised
    def _fail_rmtree(_path: object, *_args: object, **_kwargs: object) -> None:
        raise OSError("locked")

    monkeypatch.setattr(harness.throwaway.shutil, "rmtree", _fail_rmtree)
    fake_fail = _FakeRunner(results=[(0, "", ""), (0, "", "")])
    with (
        caplog.at_level(logging.WARNING, logger="harness.throwaway"),
        prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake_fail) as build,
    ):
        unremoved_root = build.root

    assert any(
        rec.name == "harness.throwaway"
        and rec.levelno == logging.WARNING
        and "failed to remove throwaway copy" in rec.getMessage()
        for rec in caplog.records
    )

    # Clean up the kept and unremoved temp dirs using real rmtree
    monkeypatch.undo()
    harness.throwaway.shutil.rmtree(kept_root, ignore_errors=True)
    harness.throwaway.shutil.rmtree(unremoved_root, ignore_errors=True)


def test_unknown_missing_git_absent_reasons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unknown build id, missing diff, and absent git raise their typed reasons."""
    # Arrange
    tree_root = tmp_path / "tree"
    _make_tree(tree_root)
    patch_dir = tmp_path / "patches"
    _write_patch(patch_dir, "01-double-merge.diff")
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    config = _make_config(tree_root)

    # Act / Assert: unknown build id
    fake_unknown = _FakeRunner(results=[])
    with (
        pytest.raises(ThrowawayBuildError) as exc_unknown,
        prepare_build(config, "patch-9", regressions_dir=patch_dir, _run=fake_unknown),
    ):
        pass
    assert exc_unknown.value.reason == "unknown_build"
    assert fake_unknown.calls == []

    # Act / Assert: missing patch file
    fake_missing = _FakeRunner(results=[])
    with (
        pytest.raises(ThrowawayBuildError) as exc_missing,
        prepare_build(config, "patch-1", regressions_dir=empty_dir, _run=fake_missing),
    ):
        pass
    assert exc_missing.value.reason == "patch_missing"
    expected_missing = str((empty_dir / "01-double-merge.diff").resolve())
    assert f'"{expected_missing}"' in str(exc_missing.value)
    assert fake_missing.calls == []

    # Act / Assert: git absent
    recorded_copy = tmp_path / "tt-build-git-missing"

    def _fake_mkdtemp(*_args: object, **_kwargs: object) -> str:
        recorded_copy.mkdir(parents=True, exist_ok=True)
        return str(recorded_copy)

    monkeypatch.setattr(harness.throwaway.tempfile, "mkdtemp", _fake_mkdtemp)
    fake_git_missing = _FakeRunner(raises=FileNotFoundError("git"))
    with (
        pytest.raises(ThrowawayBuildError) as exc_git,
        prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake_git_missing),
    ):
        pass
    assert exc_git.value.reason == "git_missing"
    assert not recorded_copy.exists()


def test_apply_failed_removes_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing git apply after a passing --check raises apply_failed and removes the copy."""
    # Arrange
    tree_root = tmp_path / "tree"
    _make_tree(tree_root)
    patch_dir = tmp_path / "patches"
    _write_patch(patch_dir, "01-double-merge.diff")
    config = _make_config(tree_root)
    fake = _FakeRunner(results=[(0, "", ""), (1, "", "error: unable to write file")])
    recorded_copy = tmp_path / "tt-build-apply-fail"

    def _fake_mkdtemp(*_args: object, **_kwargs: object) -> str:
        recorded_copy.mkdir(parents=True, exist_ok=True)
        return str(recorded_copy)

    monkeypatch.setattr(harness.throwaway.tempfile, "mkdtemp", _fake_mkdtemp)

    # Act / Assert
    with (
        pytest.raises(ThrowawayBuildError) as exc_info,
        prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake),
    ):
        pass
    assert exc_info.value.reason == "apply_failed"
    assert '"error: unable to write file"' in str(exc_info.value)
    assert len(fake.calls) == 2
    assert not recorded_copy.exists()


def test_copy_failed_removes_partial_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A copytree OSError raises copy_failed and discards the partial copy directory."""
    # Arrange
    tree_root = tmp_path / "tree"
    _make_tree(tree_root)
    patch_dir = tmp_path / "patches"
    _write_patch(patch_dir, "01-double-merge.diff")
    config = _make_config(tree_root)
    recorded_copy = tmp_path / "tt-build-copy-fail"

    def _fake_mkdtemp(*_args: object, **_kwargs: object) -> str:
        recorded_copy.mkdir(parents=True, exist_ok=True)
        return str(recorded_copy)

    def _fail_copytree(*_args: object, **_kwargs: object) -> str:
        raise OSError("disk full")

    monkeypatch.setattr(harness.throwaway.tempfile, "mkdtemp", _fake_mkdtemp)
    monkeypatch.setattr(harness.throwaway.shutil, "copytree", _fail_copytree)
    fake = _FakeRunner(results=[])

    # Act / Assert
    with (
        pytest.raises(ThrowawayBuildError) as exc_info,
        prepare_build(config, "patch-1", regressions_dir=patch_dir, _run=fake),
    ):
        pass
    assert exc_info.value.reason == "copy_failed"
    assert fake.calls == []
    assert not recorded_copy.exists()


def test_harness_exports_throwaway_names() -> None:
    """harness.__all__ exports the new throwaway names additively without removing frozen ones."""
    # Arrange / Act
    exported = set(harness.__all__)

    # Assert
    assert {"BuildContext", "ThrowawayBuildError", "prepare_build"} <= exported
    assert _FROZEN_EXPORTS <= exported
    for name in harness.__all__:
        assert hasattr(harness, name), f"missing export: {name}"
    assert harness.prepare_build is harness.throwaway.prepare_build


def test_real_diffs_apply_and_change_only_named_file() -> None:
    """Each of the three real diffs applies cleanly in a throwaway copy and changes one file."""
    # Arrange
    config = _make_config(_GAME_ROOT)
    expected_files = {
        "patch-1": "src/game/board.py",
        "patch-2": "src/game/app.py",
        "patch-3": "src/game/achievements.py",
    }
    before_status = subprocess.run(
        ["git", "status", "--porcelain", "--", "demos/2048game/src/game"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    # Act / Assert
    for build_id, expected_rel in expected_files.items():
        with prepare_build(config, build_id, regressions_dir=_REGRESSIONS_DIR) as build:
            copy_root = build.root
            assert build.config.game_root == copy_root
            assert _REPO_ROOT not in copy_root.parents and copy_root != _REPO_ROOT
            assert build.patch_path is not None
            patch_bytes = build.patch_path.read_bytes()
            assert b"\r" not in patch_bytes
            expected_sha = hashlib.sha256(patch_bytes).hexdigest()
            assert build.patch_sha256 == expected_sha
            assert len(build.patch_sha256) == 64

            changed: set[str] = set()
            copy_src = copy_root / "src"
            orig_src = config.game_root / "src"
            for copied_file in copy_src.rglob("*"):
                if not copied_file.is_file():
                    continue
                rel = copied_file.relative_to(copy_root).as_posix()
                orig_file = orig_src / copied_file.relative_to(copy_src)
                orig_bytes = orig_file.read_bytes().replace(b"\r\n", b"\n")
                if copied_file.read_bytes() != orig_bytes:
                    changed.add(rel)
            assert changed == {expected_rel}, f"{build_id}: expected {expected_rel}, got {changed}"

        assert not copy_root.exists()

    after_status = subprocess.run(
        ["git", "status", "--porcelain", "--", "demos/2048game/src/game"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert after_status == ""
    assert after_status == before_status


def test_prepare_build_inside_repo_leaves_no_temp_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T6 (AC-4): prepare_build rejecting an inside_repo candidate leaves no tt-build-* dir."""
    # Arrange
    import tempfile

    fake_repo = tmp_path / "repo"
    (fake_repo / ".git").mkdir(parents=True)
    game_root = fake_repo / "demos" / "2048game"
    _make_tree(game_root)
    temp_root = fake_repo / "tmp"
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))

    regressions_dir = tmp_path / "regressions"
    regressions_dir.mkdir()
    (regressions_dir / "01-double-merge.diff").write_bytes(_SYNTHETIC_PATCH.encode("utf-8"))
    config = _make_config(game_root)

    # Act
    with (
        pytest.raises(ThrowawayBuildError) as exc_info,
        prepare_build(
            config,
            "patch-1",
            regressions_dir=regressions_dir,
        ),
    ):
        pass

    # Assert
    assert exc_info.value.reason == "inside_repo"
    assert list(temp_root.glob("tt-build-*")) == []


def test_prepare_build_maps_git_missing_error_and_discards_copy(tmp_path: Path) -> None:
    """T7 (D5): prepare_build maps GitMissingError to ThrowawayBuildError(git_missing) and discards copy."""
    # Arrange
    from harness.gitcmd import GitMissingError

    game_root = tmp_path / "game"
    _make_tree(game_root)
    regressions_dir = tmp_path / "regressions"
    regressions_dir.mkdir()
    (regressions_dir / "01-double-merge.diff").write_bytes(_SYNTHETIC_PATCH.encode("utf-8"))
    config = _make_config(game_root)
    seen_cwds: list[Path] = []

    def _missing_git_runner(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        del argv
        seen_cwds.append(cwd)
        raise GitMissingError("git executable not found")

    # Act
    with (
        pytest.raises(ThrowawayBuildError) as exc_info,
        prepare_build(
            config,
            "patch-1",
            regressions_dir=regressions_dir,
            _run=_missing_git_runner,
        ),
    ):
        pass

    # Assert
    assert exc_info.value.reason == "git_missing"
    assert len(seen_cwds) == 1
    assert not seen_cwds[0].exists()
