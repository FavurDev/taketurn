"""Headless unit tests for Phase 5 secret scanner precision, controls and targets (ADR-503)."""

from __future__ import annotations

import ast
import importlib
import json
from pathlib import Path
from types import ModuleType

import pytest

_HARNESS_ROOT = Path(__file__).resolve().parents[2] / "harness"
_REPO_ROOT = Path(__file__).resolve().parents[5]

PHASE4_FALSE_POSITIVES: tuple[str, str] = (
    "test_guide_error_table_matches_frozen_table",
    "test_gui_powershell_blocks_execute_verbatim",
)


def _secret_scan() -> ModuleType:
    """Import harness.secret_scan lazily so red-phase collection counts every test."""
    return importlib.import_module("harness.secret_scan")


def _write_tree(base: Path, files: dict[str, str | bytes]) -> Path:
    """Materialize a fixture directory tree under *base*."""
    base.mkdir(parents=True, exist_ok=True)
    for rel_path, content in files.items():
        target = base / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return base


def _make_upper_token() -> str:
    """Build a 43-character URL-safe token containing uppercase letters and '_'."""
    return ("Ab3_" * 10) + "xyz"


def _make_hyphen_token() -> str:
    """Build a 43-character URL-safe token containing '-'."""
    return ("ab-cd" * 8) + "xyz"


def _make_bearer_value() -> str:
    """Build a synthetic bearer credential at runtime (never a literal header line)."""
    return "syntheticBearer" + "Value0123456789"


def test_phase4_false_positive_strings_are_not_reported(tmp_path: Path) -> None:
    """None of the nine Phase 4 false-positive test-name lines is reported (AC-1)."""
    # Arrange
    mod = _secret_scan()
    lines = [
        f"PASSED tests/docs/test_suite.py::{PHASE4_FALSE_POSITIVES[idx % 2]}"
        for idx in range(9)
    ]
    tree = _write_tree(tmp_path / "tree", {"pytest_out.txt": "\n".join(lines) + "\n"})

    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    code = mod.exit_code_for(report)

    # Assert
    assert report.hits == ()
    assert report.excluded_identifier_shaped == 9
    assert report.control_detected is True
    assert code == 0


def test_seeded_ttic_token_with_uppercase_or_hyphen_is_reported(tmp_path: Path) -> None:
    """Seeded 43-char URL-safe tokens with uppercase or '-' are reported masked (AC-2)."""
    # Arrange
    mod = _secret_scan()
    upper = _make_upper_token()
    hyphen = _make_hyphen_token()
    tree = _write_tree(
        tmp_path / "tree",
        {"t.txt": "token=" + upper + "\ntoken=" + hyphen + "\n"},
    )

    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    code = mod.exit_code_for(report)
    serialized = json.dumps(report.to_dict())

    # Assert
    ttic_hits = [hit for hit in report.hits if hit.detector == "ttic_token"]
    assert len(ttic_hits) == 2
    assert {hit.masked for hit in ttic_hits} == {
        mod.mask_value(upper),
        mod.mask_value(hyphen),
    }
    assert upper not in serialized
    assert hyphen not in serialized
    assert code == 1


def test_boundary_lowercase_without_underscore_is_reported_and_42_44_identifier_shaped_not_matched(
    tmp_path: Path,
) -> None:
    """43-char lowercase without '_' is reported; 42/44-char identifier-shaped runs are not (AC-2)."""
    # Arrange
    mod = _secret_scan()
    bare = "a" * 43
    short_id = "a_" * 21
    long_id = "a_" * 22
    tree = _write_tree(
        tmp_path / "tree",
        {"b.txt": "x=" + bare + "\ny=" + short_id + "\nz=" + long_id + "\n"},
    )

    # Act
    report = mod.scan_outputs([tree], known_secrets=[])

    # Assert
    ttic_hits = [hit for hit in report.hits if hit.detector == "ttic_token"]
    assert len(ttic_hits) == 1
    assert ttic_hits[0].masked == mod.mask_value(bare)
    assert report.excluded_identifier_shaped == 0


def test_seeded_authorization_bearer_line_is_reported_masked(tmp_path: Path) -> None:
    """Seeded Authorization Bearer line is reported masked and exits non-zero (AC-2)."""
    # Arrange
    mod = _secret_scan()
    value = _make_bearer_value()
    header_prefix = "Authorization: " + "Bearer "
    tree = _write_tree(tmp_path / "tree", {"h.txt": header_prefix + value + "\n"})

    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    code = mod.exit_code_for(report)
    serialized = json.dumps(report.to_dict())

    # Assert
    auth_hits = [hit for hit in report.hits if hit.detector == "auth_header"]
    assert len(auth_hits) == 1
    assert auth_hits[0].masked == mod.mask_value(value)
    assert value not in serialized
    assert code == 1


def test_removing_either_positive_control_exits_3_and_never_reports_clean(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing either positive control exits 3, sets control_detected False, and never says clean (AC-3)."""
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    out_a = tmp_path / "a.json"
    out_b = tmp_path / "b.json"

    # Act
    code_a = mod.main(["--root", str(tree), "--out", str(out_a)], control_token="short")
    out_a_text = capsys.readouterr().out
    code_b = mod.main(["--root", str(tree), "--out", str(out_b)], control_bearer="short")
    out_b_text = capsys.readouterr().out
    data_a = json.loads(out_a.read_text(encoding="utf-8"))
    data_b = json.loads(out_b.read_text(encoding="utf-8"))

    # Assert
    assert code_a == 3
    assert data_a["controls"] == {"ttic_token": False, "mcp_bearer": True}
    assert data_a["control_detected"] is False
    assert code_b == 3
    assert data_b["controls"] == {"ttic_token": True, "mcp_bearer": False}
    assert data_b["control_detected"] is False
    assert "clean" not in out_a_text.lower()
    assert "clean" not in out_b_text.lower()


def test_phase5_targets_include_tracked_run_root_and_evidence_files(tmp_path: Path) -> None:
    """--phase5 target resolution includes tracked files, .taketurn/runs and docs/evidence/phase-5-* (AC-4)."""
    # Arrange
    mod = _secret_scan()
    root = tmp_path / "repo"
    _write_tree(
        root,
        {
            "src/tracked_file.txt": "x\n",
            ".taketurn/runs/run_1/package.json": "{}\n",
            "docs/evidence/phase-5-sprint-1/report.txt": "y\n",
        },
    )

    def _fake_git_runner(argv: list[str]) -> tuple[int, bytes]:
        return (0, b"src/tracked_file.txt\x00")

    # Act
    targets = mod.resolve_phase5_targets(repo_root=root, git_runner=_fake_git_runner)

    # Assert
    assert targets.tracked_files_source == "git"
    assert targets.tracked_files == 1
    assert targets.run_roots >= 1
    assert targets.evidence_roots >= 1
    assert str(root / "src/tracked_file.txt") in targets.paths
    assert str(root / ".taketurn/runs/run_1/package.json") in targets.paths
    assert str(root / "docs/evidence/phase-5-sprint-1/report.txt") in targets.paths


def test_phase5_targets_walk_fallback_when_git_unavailable(tmp_path: Path) -> None:
    """--phase5 target resolution falls back to filesystem walk skipping .git when git fails (AC-4)."""
    # Arrange
    mod = _secret_scan()
    root = tmp_path / "repo"
    _write_tree(
        root,
        {
            "src/tracked_file.txt": "x\n",
            ".git/config": "[core]\n",
        },
    )

    def _failing_git_runner(argv: list[str]) -> tuple[int, bytes]:
        return (1, b"")

    # Act
    targets = mod.resolve_phase5_targets(repo_root=root, git_runner=_failing_git_runner)

    # Assert
    assert targets.tracked_files_source == "walk"
    assert str(root / "src/tracked_file.txt") in targets.paths
    assert all(".git" not in Path(path_str).parts for path_str in targets.paths)


def test_report_has_no_unmasked_candidate_and_integer_excluded_count(tmp_path: Path) -> None:
    """ScanReport v2 carries integer excluded count, v2 fields, and no unmasked candidates (AC-4)."""
    # Arrange
    mod = _secret_scan()
    upper = _make_upper_token()
    third_ident = "test_" + ("a" * 38)
    content = (
        "t="
        + upper
        + "\n"
        + "\n".join(PHASE4_FALSE_POSITIVES)
        + "\n"
        + third_ident
        + "\n"
    )
    tree = _write_tree(tmp_path / "tree", {"r.txt": content})
    targets_meta = {
        "tracked_files": 1,
        "run_roots": 0,
        "evidence_roots": 0,
        "tracked_files_source": "git",
    }

    # Act
    report = mod.scan_outputs(
        [tree],
        known_secrets=[],
        profile="phase5",
        targets=targets_meta,
    )
    data = report.to_dict()
    serialized = json.dumps(data)

    # Assert
    assert isinstance(data["excluded_identifier_shaped"], int)
    assert data["excluded_identifier_shaped"] == 3
    assert data["profile"] == "phase5"
    assert set(data["controls"]) == {"ttic_token", "mcp_bearer"}
    assert all(isinstance(val, bool) for val in data["controls"].values())
    assert data["targets"] == targets_meta
    assert upper not in serialized
    for hit in data["hits"]:
        assert isinstance(hit["masked"], str)
        assert upper not in hit["masked"]


def test_module_docstring_cites_ttic_token_generator() -> None:
    """Scanner module docstring cites the verified TTIC token generator line (R-1 / A-P5-6)."""
    # Arrange
    source = (_HARNESS_ROOT / "secret_scan.py").read_text(encoding="utf-8")
    service_lines = (
        _REPO_ROOT / "src" / "taketurn" / "instrument" / "service.py"
    ).read_text(encoding="utf-8").splitlines()

    # Act
    docstring = ast.get_docstring(ast.parse(source))

    # Assert
    assert docstring is not None
    assert "src/taketurn/instrument/service.py:504" in docstring
    assert "token_urlsafe(32)" in service_lines[503]
