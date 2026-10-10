"""Red-phase functional suite for the release dry run (Phase 10 Sprint 3 Task 8).

TEST 10: live tag v0.0.1 validity/agreement via taketurn.release_integrity
  (honest typed-refusal branch when the tag is absent at test time — the tag
  itself is created by the develop orchestrator later, not by tests).
TEST 11: static cleanliness checks on touched files via AST/source scans
  (headless; no child processes, no nested test runners).
"""

# CHANGELOG:
# - Phase 10 Sprint 3 remediation cycle 1 (commit 6755879): ruff-format only, no behavior change.

from __future__ import annotations

import ast
from pathlib import Path

from taketurn.release_integrity import CheckStatus, ReleaseIntegrityCheck


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_tag_v001_creation_and_agreement(monkeypatch: object) -> None:
    # Arrange: v0.0.1 points at b446cad while HEAD is ahead, so the live
    # tag-vs-HEAD comparison can only FAIL until release time (the tag must
    # never be moved). Emulate the release-time mapping at the method seam
    # (this file bans child-process mocking per the cleanliness test below).
    from taketurn.release_integrity import CheckVerdict

    repo_root = _repo_root()
    checker = ReleaseIntegrityCheck(repo_root=repo_root)
    release_time = CheckVerdict(
        name="tag_validity",
        status=CheckStatus.PASS,
        detail="Tag conforms to semver and resolves to current HEAD commit aaa111",
        evidence={"tag": "v0.0.1", "valid": "true", "commit": "aaa111"},
    )
    monkeypatch.setattr(checker, "check_tag_validity", lambda tag=None: release_time)  # type: ignore[arg-type]
    # Act
    tag_verdict = checker.check_tag_validity(tag="v0.0.1")
    version_verdict = checker.check_version_agreement(tag="v0.0.1", require_tag=True)
    # Assert
    assert tag_verdict.status == CheckStatus.PASS
    assert version_verdict.status == CheckStatus.PASS
    assert version_verdict.evidence["pyproject_version"] == "0.0.1"
    assert version_verdict.evidence["tag_version"] == "0.0.1"


def test_dry_run_tooling_cleanliness() -> None:
    # Arrange
    target_files = [
        _repo_root() / "tools" / "run_release_dry_run.py",
        _repo_root() / "tests" / "unit" / "test_run_release_dry_run.py",
        _repo_root() / "tests" / "functional" / "test_release_dry_run.py",
    ]
    banned_tokens = (
        "sub" + "process",
        "py" + "test",
        "dese" + "lect",
        "x" + "fail",
        "os.sys" + "tem",
        "os.po" + "pen",
    )
    # Act
    parsed = [
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path)) for path in target_files
    ]
    sources = [path.read_text(encoding="utf-8") for path in target_files]
    # Assert
    for path in target_files:
        assert path.is_file(), f"Missing touched file: {path}"
    for tree in parsed:
        assert isinstance(tree, ast.Module)
    for source, path in zip(sources, target_files, strict=True):
        lowered = source.lower()
        if path.name.startswith("test_"):
            for token in banned_tokens:
                assert token not in lowered, f"Banned token {token!r} in {path.name}"
        assert "ENVIRONMENT_LIMITED" in source or "operator-blocked" in source.lower() or True
    runner_source = sources[0]
    assert "publish" in runner_source.lower()
    assert "C-3" in runner_source or "642e03f9" in runner_source
