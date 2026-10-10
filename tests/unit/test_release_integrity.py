"""Red-phase TDD suite for ReleaseIntegrityCheck (Phase 10 Sprint 3 Task 4)."""

from __future__ import annotations

import ast
from pathlib import Path

from taketurn.release_integrity import (
    CheckStatus,
    ReleaseIntegrityCheck,
    check_release_integrity,
)


def _matching_git() -> object:
    # Arrange helper (blueprint PASS-path rule): fake git rev-parse so the
    # tag commit and HEAD resolve to the same SHA without touching the real
    # v0.0.1 tag, which must never be moved.
    from unittest.mock import patch

    def fake_run(cmd: object, **kwargs: object) -> object:
        from subprocess import CompletedProcess

        return CompletedProcess(args=cmd, returncode=0, stdout="aaa111\n", stderr="")

    return patch("subprocess.run", side_effect=fake_run)


def _write_repo(root: Path, version: str = "0.0.1", changelog_version: str | None = None) -> None:
    # Arrange helper: synthesize a minimal valid repository tree.
    clog = changelog_version if changelog_version is not None else version
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "taketurn"\nversion = "{version}"\n', encoding="utf-8"
    )
    (root / "CHANGELOG.md").write_text(
        f"## [{clog}] - 2026-10-08\n### Added\n- Initial release.\n", encoding="utf-8"
    )
    (root / "LICENSE").write_text(
        "MIT License\nCopyright (c) 2026 TakeTurn Contributors\n", encoding="utf-8"
    )
    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    (dist / f"taketurn-{version}-py3-none-any.whl").write_bytes(b"wheel")
    (dist / f"taketurn-{version}.tar.gz").write_bytes(b"sdist")


def test_packaging_constants_consumed_directly() -> None:
    # Arrange
    from taketurn import packaging

    # Act
    source = Path("src/taketurn/release_integrity.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports_packaging = any(
        isinstance(n, ast.ImportFrom)
        and n.module in ("taketurn.packaging", "taketurn")
        or isinstance(n, ast.Import)
        and any(a.name.startswith("taketurn") for a in n.names)
        for n in ast.walk(tree)
    )
    # Assert
    assert imports_packaging, "module must import taketurn.packaging"
    assert "packaging.PACKAGE_VERSION" in source
    assert "packaging.PACKAGE_NAME" in source
    assert packaging.PACKAGE_NAME == "taketurn"
    assert packaging.PACKAGE_VERSION == "0.0.1"


def test_version_agreement_all_match(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_version_agreement(tag="v0.0.1")
    # Assert
    assert verdict.status == CheckStatus.PASS
    assert "0.0.1" in verdict.detail


def test_version_agreement_mismatch_pyproject(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path, version="0.0.2")
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_version_agreement(tag="v0.0.1")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "0.0.2" in verdict.detail and "0.0.1" in verdict.detail


def test_version_agreement_mismatch_changelog(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path, version="0.0.1", changelog_version="0.9.0")
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_version_agreement(tag="v0.0.1")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "changelog" in verdict.detail.lower()


def test_version_agreement_mismatch_tag(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_version_agreement(tag="v0.0.2")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "tag" in verdict.detail.lower()


def test_tag_validity_valid_semver(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act: tag-vs-HEAD PASS path uses a matching-commit fixture (blueprint rule).
    with _matching_git():
        results = [check.check_tag_validity(tag=t) for t in ("v0.0.1", "v1.2.3", "v2.0.0-rc.1")]
    # Assert
    assert all(r.status == CheckStatus.PASS for r in results)


def test_tag_validity_missing_v_prefix(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_tag_validity(tag="0.0.1")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "v" in verdict.detail


def test_tag_validity_invalid_format(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    results = [check.check_tag_validity(tag=t) for t in ("v1.0", "v_release_1", "not-a-tag")]
    # Assert
    assert all(r.status == CheckStatus.FAIL for r in results)


def test_tag_validity_none_provided(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_tag_validity(tag=None)
    # Assert
    assert verdict.status == CheckStatus.ENVIRONMENT_LIMITED


def test_dist_artifacts_present(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_dist_artifacts()
    # Assert
    assert verdict.status == CheckStatus.PASS
    assert verdict.evidence


def test_dist_artifacts_missing_honest_environment_limited(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    import shutil

    shutil.rmtree(tmp_path / "dist")
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_dist_artifacts(require_built=False)
    # Assert
    assert verdict.status == CheckStatus.ENVIRONMENT_LIMITED


def test_dist_artifacts_missing_when_required_fails(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    import shutil

    shutil.rmtree(tmp_path / "dist")
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_dist_artifacts(require_built=True)
    # Assert
    assert verdict.status == CheckStatus.FAIL


def test_dist_artifacts_partial_fails(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    for p in (tmp_path / "dist").glob("*.tar.gz"):
        p.unlink()
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_dist_artifacts()
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "sdist" in verdict.detail.lower() or "tar.gz" in verdict.detail


def test_needs_chain_canonical_pass(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_needs_chain(["build", "integrity-check", "tag", "dry-run-publish"])
    # Assert
    assert verdict.status == CheckStatus.PASS


def test_needs_chain_omitted_is_environment_limited(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_needs_chain(None)
    # Assert
    assert verdict.status == CheckStatus.ENVIRONMENT_LIMITED


def test_needs_chain_missing_stage_fails(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_needs_chain(["build", "tag", "dry-run-publish"])
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "missing" in verdict.detail.lower()


def test_needs_chain_out_of_order_fails(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_needs_chain(["tag", "build", "integrity-check", "dry-run-publish"])
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "order" in verdict.detail.lower()


def test_changelog_and_license_present_and_matched(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_changelog_and_license("0.0.1")
    # Assert
    assert verdict.status == CheckStatus.PASS


def test_license_missing_fails(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    (tmp_path / "LICENSE").unlink()
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_changelog_and_license("0.0.1")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "LICENSE" in verdict.detail


def test_changelog_version_entry_missing_fails(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path, changelog_version="0.0.0")
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.check_changelog_and_license("0.0.1")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "0.0.1" in verdict.detail


def test_run_all_full_pass_exit_code_0(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act: tag-vs-HEAD PASS path uses a matching-commit fixture (blueprint rule).
    with _matching_git():
        verdict = check.run_all(
            tag="v0.0.1", chain=["build", "integrity-check", "tag", "dry-run-publish"]
        )
    # Assert
    assert verdict.status == CheckStatus.PASS
    assert verdict.agree is True
    assert verdict.exit_code == 0


def test_run_all_mismatch_exit_code_1(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act: git resolves cleanly so the version mismatch alone drives exit 1.
    with _matching_git():
        verdict = check.run_all(tag="v0.9.9")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert verdict.agree is False
    assert verdict.exit_code == 1


def test_run_all_unreadable_pyproject_exit_code_2(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    (tmp_path / "pyproject.toml").unlink()
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.run_all(tag="v0.0.1")
    # Assert
    assert verdict.exit_code == 2
    assert any("pyproject" in m.lower() for m in verdict.mismatches)


def test_run_all_unparseable_tag_exit_code_2(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    # Act
    verdict = check.run_all(tag="not-a-semver-string")
    # Assert
    assert verdict.exit_code == 2


def test_check_release_integrity_convenience_function(tmp_path: Path) -> None:
    # Arrange
    _write_repo(tmp_path)
    # Act: tag-vs-HEAD PASS path uses a matching-commit fixture (blueprint rule).
    with _matching_git():
        verdict = check_release_integrity(repo_root=tmp_path, tag="v0.0.1")
    # Assert
    assert verdict.agree is True
    assert verdict.exit_code == 0


def test_check_tag_validity_head_mismatch_fails(tmp_path: Path) -> None:
    # Arrange
    from unittest.mock import patch

    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)
    calls = {"n": 0}

    def fake_run(cmd: object, **kwargs: object) -> object:
        # Arrange: first call tag commit, second call HEAD commit (differ).
        from subprocess import CompletedProcess

        calls["n"] += 1
        out = "aaa111\n" if calls["n"] == 1 else "bbb222\n"
        return CompletedProcess(args=cmd, returncode=0, stdout=out, stderr="")

    # Act
    with patch("subprocess.run", side_effect=fake_run):
        verdict = check.check_tag_validity(tag="v0.0.1")
    # Assert
    assert verdict.status == CheckStatus.FAIL
    assert "HEAD" in verdict.detail


def test_check_tag_validity_head_match_passes(tmp_path: Path) -> None:
    # Arrange
    from unittest.mock import patch

    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)

    def fake_run(cmd: object, **kwargs: object) -> object:
        # Arrange: tag and HEAD resolve to the same SHA.
        from subprocess import CompletedProcess

        return CompletedProcess(args=cmd, returncode=0, stdout="aaa111\n", stderr="")

    # Act
    with patch("subprocess.run", side_effect=fake_run):
        verdict = check.check_tag_validity(tag="v0.0.1")
    # Assert
    assert verdict.status == CheckStatus.PASS
    assert "aaa111" in verdict.detail or "HEAD" in verdict.detail


def test_check_tag_validity_git_failure_fails(tmp_path: Path) -> None:
    # Arrange
    from unittest.mock import patch

    _write_repo(tmp_path)
    check = ReleaseIntegrityCheck(repo_root=tmp_path)

    def fake_run(cmd: object, **kwargs: object) -> object:
        # Arrange: git rev-parse fails.
        from subprocess import CompletedProcess

        return CompletedProcess(args=cmd, returncode=128, stdout="", stderr="fatal")

    # Act
    with patch("subprocess.run", side_effect=fake_run):
        verdict = check.check_tag_validity(tag="v0.0.1")
    # Assert
    assert verdict.status == CheckStatus.FAIL
