"""Gauntlet 8c1aaf8e: CI workflow schema tests."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ci_workflow_poetry_pin_and_release_job() -> None:
    # Arrange: AC-1 single release pipeline lives in release.yml; CI keeps the poetry pin.
    ci_content = (_REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    content = (_REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    # Act & Assert
    assert "poetry==2.1.2" in ci_content, "CI must pin poetry 2.1.2"
    assert "poetry==1.8.3" not in ci_content, "stale poetry 1.8.3 pin must go"
    assert "release" in content, "release pipeline must exist in release.yml"
    assert "v*" in content or "'v*'" in content or '"v*"' in content
    assert "poetry build" in content
    assert "sha256" in content.lower()
    assert "upload-artifact" in content


def test_ci_workflow_hardened_release_job() -> None:
    # Arrange: AC-1 hardened release job lives in release.yml (single pipeline).
    path = _REPO_ROOT / ".github" / "workflows" / "release.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "environment: pypi" in content
    assert "contents: write" in content
    assert "id-token: write" in content
    assert "attestations: write" in content
    assert "pipx run twine check --strict dist/*" in content
    assert "pipx run check-wheel-contents dist/*.whl" in content
    assert "gh release create" in content
    assert "SHA256SUMS" in content
    assert "actions/attest-build-provenance" in content
    assert "pypa/gh-action-pypi-publish" in content
    assert "repository-url: https://test.pypi.org/legacy/" in content


def test_ci_release_testpypi_precedes_github_release() -> None:
    # Arrange: AC-1 publish ordering lives in release.yml (single pipeline).
    path = _REPO_ROOT / ".github" / "workflows" / "release.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    testpypi_idx = content.find("TestPyPI")
    release_idx = content.find("gh release create")
    # Assert
    assert testpypi_idx != -1, "TestPyPI publish step must exist"
    assert release_idx != -1, "GitHub Release step must exist"
    assert testpypi_idx < release_idx, "TestPyPI publish must precede GitHub Release creation"


def test_ci_release_version_tag_guard() -> None:
    # Arrange: AC-1 version tag guard lives in release.yml (single pipeline).
    path = _REPO_ROOT / ".github" / "workflows" / "release.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "github.ref_name" in content, "version tag guard must reference github.ref_name"
    assert "does not match" in content or "mismatch" in content.lower() or "ref_name" in content


def test_ci_release_notes_version_scoped() -> None:
    # Arrange: AC-1 version-scoped notes live in release.yml (single pipeline).
    path = _REPO_ROOT / ".github" / "workflows" / "release.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "RELEASE_NOTES" in content, "release notes extraction must write version-scoped notes"
    assert "--notes-file CHANGELOG.md" not in content, "must not attach whole CHANGELOG.md as notes"


def test_ci_push_to_main_trigger_present() -> None:
    # Arrange
    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "branches" in content and "main" in content, "push trigger on main must be present"


def _load_ci_jobs() -> dict:
    import yaml  # type: ignore[import-untyped]

    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("jobs"), dict)
    return data["jobs"]


def test_ci_six_job_matrix_present() -> None:
    jobs = _load_ci_jobs()
    expected = {
        "lint-type",
        "test-windows-headless",
        "test-linux-headless",
        "test-linux-gui",
        "ttic-contract",
        "build",
    }
    assert expected <= set(jobs), f"missing I-6 jobs: {expected - set(jobs)}"


def test_ci_job_runners_and_markers() -> None:
    jobs = _load_ci_jobs()
    assert jobs["lint-type"]["runs-on"] == "ubuntu-22.04"
    assert jobs["test-windows-headless"]["runs-on"] == "windows-latest"
    assert jobs["test-linux-headless"]["runs-on"] == "ubuntu-22.04"
    assert jobs["test-linux-gui"]["runs-on"] == "ubuntu-22.04"
    content = (_REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "mypy --strict src" in content
    assert '"3.13"' in content or "'3.13'" in content
    assert "xvfb-run -a" in content
    assert '"linux or gui"' in content or "'linux or gui'" in content
    assert "pytest tests/contract" in content
    assert "poetry build" in content
    assert "twine check --strict dist/*" in content
    for name in (
        "lint-type",
        "test-windows-headless",
        "test-linux-headless",
        "test-linux-gui",
        "ttic-contract",
        "build",
    ):
        assert jobs[name].get("timeout-minutes") == 30, f"{name} must set timeout-minutes: 30"


def test_ci_no_continue_on_error_on_test_jobs() -> None:
    jobs = _load_ci_jobs()
    for name in ("test-windows-headless", "test-linux-headless", "test-linux-gui", "ttic-contract"):
        assert (
            jobs[name].get("continue-on-error") is not True
        ), f"{name} must not set continue-on-error"


def test_ci_no_duplicate_release_job() -> None:
    # Arrange & Act
    jobs = _load_ci_jobs()
    # Assert: AC-1 duplicate release job removed from ci.yml
    assert "release" not in jobs, "ci.yml must not contain a duplicate release job"


def test_ci_matrix_py313_only() -> None:
    # Arrange & Act
    content = (_REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    # Assert: AC-7 matrix is 3.13
    assert '"3.13"' in content or "'3.13'" in content, "CI matrix must include 3.13"
    assert '"3.11"' not in content and "'3.11'" not in content, "CI matrix must not include 3.11"
    assert '"3.12"' not in content and "'3.12'" not in content, "CI matrix must not include 3.12"


def test_ci_build_runs_check_wheel_contents() -> None:
    # Arrange & Act
    content = (_REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    # Assert: AC-7 check-wheel-contents on build job
    assert "check-wheel-contents" in content, "CI build job must run check-wheel-contents"


def test_ci_verdicts_ci_job_crosscheck() -> None:
    import re

    jobs = _load_ci_jobs()
    text = (_REPO_ROOT / "docs" / "platform" / "phase-10-linux-verdicts.md").read_text(
        encoding="utf-8"
    )
    refs = set(
        re.findall(
            r"\|\s*(test-linux-[a-z]+|ttic-contract|build|lint-type|test-windows-headless)\s*\|",
            text,
        )
    )
    assert refs, "verdicts doc must reference ci_job names"
    unknown = refs - set(jobs)
    assert not unknown, f"verdicts doc references unknown ci jobs: {unknown}"


def test_ci_linux_headless_includes_linux_marked() -> None:
    # Arrange
    import yaml  # type: ignore[import-untyped]

    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    steps = data["jobs"]["test-linux-headless"]["steps"]
    blob = " ".join(str(s.get("run", "")) for s in steps if isinstance(s, dict))
    # Assert
    assert (
        "-m" in blob and "not linux" not in blob
    ), f"linux-headless must not exclude linux: {blob!r}"


def test_ci_pytest_includes_rs_summary() -> None:
    # Arrange
    content = (_REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    # Act: collect pytest run lines
    lines = [ln for ln in content.splitlines() if "pytest" in ln]
    # Assert
    assert lines, "CI must contain pytest invocations"
    assert all("-rs" in ln for ln in lines), f"every pytest line must include -rs: {lines!r}"
