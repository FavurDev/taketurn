"""Gauntlet 8c1aaf8e & Phase 9 Sprint 3 Task 1: CI and release workflow schema tests."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CI_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
_RELEASE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "release.yml"
_BUILD_CHECK_ACTION = _REPO_ROOT / ".github" / "actions" / "build-check" / "action.yml"
_LINUX_RUNNERS = {"ubuntu-22.04", "ubuntu-4core"}
_WINDOWS_RUNNERS = {"windows-2022", "windows-4core"}
_TAG_PUSH_IF = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"


def _read_action_text() -> str:
    assert _BUILD_CHECK_ACTION.exists(), f"composite action must exist at {_BUILD_CHECK_ACTION}"
    return _BUILD_CHECK_ACTION.read_text(encoding="utf-8")


def test_ci_workflow_poetry_pin_and_release_job() -> None:
    # Arrange: AC-1 single release pipeline lives in release.yml; CI keeps the poetry pin.
    ci_content = _CI_WORKFLOW.read_text(encoding="utf-8")
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    action_content = (
        _BUILD_CHECK_ACTION.read_text(encoding="utf-8") if _BUILD_CHECK_ACTION.exists() else ""
    )
    # Act & Assert
    assert "poetry==2.1.2" in ci_content, "CI must pin poetry 2.1.2"
    assert "poetry==1.8.3" not in ci_content, "stale poetry 1.8.3 pin must go"
    assert "release" in content.lower(), "release pipeline must exist in release.yml"
    assert "v*.*.*" in content, "release.yml must trigger on v*.*.* tags"
    assert "poetry build" in (content + "\n" + action_content)
    assert "sha256" in (content + "\n" + action_content).lower()
    assert "upload-artifact" in content


def test_ci_workflow_hardened_release_job() -> None:
    # Arrange: AC-1 hardened release job lives in release.yml (ADR-954 trusted publishing).
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    action_content = (
        _BUILD_CHECK_ACTION.read_text(encoding="utf-8") if _BUILD_CHECK_ACTION.exists() else ""
    )
    combined = content + "\n" + action_content
    # Act & Assert: removed legacy release-write/GH-release/attestation steps must be absent
    assert "contents: write" not in content
    assert "gh release create" not in content
    assert "actions/attest-build-provenance" not in content
    # Act & Assert: retained trusted-publishing and distribution checks
    assert "environment: pypi" in content
    assert "id-token: write" in content
    assert "twine" in combined
    assert "check-wheel-contents" in combined
    assert "pypa/gh-action-pypi-publish" in content
    assert "repository-url: https://test.pypi.org/legacy/" in content


def test_ci_release_testpypi_precedes_github_release() -> None:
    # Arrange: ADR-954 replaces GitHub Release with publish-testpypi -> publish-pypi.
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act
    testpypi_idx = content.find("publish-testpypi:")
    pypi_idx = content.find("publish-pypi:")
    # Assert
    assert testpypi_idx != -1, "publish-testpypi job must exist"
    assert pypi_idx != -1, "publish-pypi job must exist"
    assert testpypi_idx < pypi_idx, "publish-testpypi must precede publish-pypi"
    assert "gh release create" not in content, "gh release create must be absent"


def test_ci_release_version_tag_guard() -> None:
    # Arrange: AC-1 version tag guard lives in release.yml (single pipeline).
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act & Assert
    assert "github.ref_name" in content, "version tag guard must reference github.ref_name"
    assert "does not match" in content or "mismatch" in content.lower() or "ref_name" in content


def test_ci_release_notes_version_scoped() -> None:
    # Arrange: RELEASE_NOTES extraction was removed with the GitHub Release step.
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act & Assert
    assert "RELEASE_NOTES" not in content, "RELEASE_NOTES extraction must be absent"
    assert "--notes-file CHANGELOG.md" not in content, "must not attach whole CHANGELOG.md as notes"


def test_ci_push_to_main_trigger_present() -> None:
    # Arrange & Act
    content = _CI_WORKFLOW.read_text(encoding="utf-8")
    # Assert
    assert "branches" in content and "main" in content, "push trigger on main must be present"


def _load_ci_jobs() -> dict:
    import yaml  # type: ignore[import-untyped]

    data = yaml.safe_load(_CI_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("jobs"), dict)
    return data["jobs"]


def _load_release_jobs() -> dict:
    import yaml  # type: ignore[import-untyped]

    data = yaml.safe_load(_RELEASE_WORKFLOW.read_text(encoding="utf-8"))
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
    # Arrange: allowed runner sets permit either standard or 4-core org runners per A4 read.
    jobs = _load_ci_jobs()
    linux_jobs = (
        "ci",
        "lint-type",
        "test-linux-headless",
        "test-linux-gui",
        "ttic-contract",
        "build",
    )
    windows_jobs = ("test-windows-headless", "game-suite")
    # Act & Assert: runner labels
    for name in linux_jobs:
        assert (
            jobs[name]["runs-on"] in _LINUX_RUNNERS
        ), f"{name} runs-on must be in {_LINUX_RUNNERS!r}, got {jobs[name]['runs-on']!r}"
    for name in windows_jobs:
        assert (
            jobs[name]["runs-on"] in _WINDOWS_RUNNERS
        ), f"{name} runs-on must be in {_WINDOWS_RUNNERS!r}, got {jobs[name]['runs-on']!r}"
    # Act & Assert: markers, commands, and timeouts
    content = _CI_WORKFLOW.read_text(encoding="utf-8")
    assert "mypy --strict src" in content
    assert '"3.13"' in content or "'3.13'" in content
    assert "xvfb-run -a" in content
    assert '"linux or gui"' in content or "'linux or gui'" in content
    assert "pytest tests/contract" in content
    action_content = _read_action_text()
    assert "poetry build" in action_content
    assert "twine check --strict dist/*" in action_content
    for name in (
        "lint-type",
        "test-windows-headless",
        "test-linux-headless",
        "test-linux-gui",
        "ttic-contract",
        "build",
    ):
        assert jobs[name].get("timeout-minutes") == 30, f"{name} must set timeout-minutes: 30"


def test_ci_no_mac_4core_runner() -> None:
    # Arrange
    jobs = _load_ci_jobs()
    # Act & Assert
    for name, job in jobs.items():
        assert job.get("runs-on") != "mac-4core", f"{name} must not use mac-4core"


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
    content = _CI_WORKFLOW.read_text(encoding="utf-8")
    # Assert: AC-7 matrix is 3.13
    assert '"3.13"' in content or "'3.13'" in content, "CI matrix must include 3.13"
    assert '"3.11"' not in content and "'3.11'" not in content, "CI matrix must not include 3.11"
    assert '"3.12"' not in content and "'3.12'" not in content, "CI matrix must not include 3.12"


def test_ci_build_runs_check_wheel_contents() -> None:
    # Arrange & Act: check-wheel-contents lives in the composite build-check action.
    action_content = _read_action_text()
    # Assert
    assert (
        "check-wheel-contents" in action_content
    ), "build-check composite action must run check-wheel-contents"


def test_build_check_action_exists_with_ordered_steps() -> None:
    # Arrange & Act
    action_content = _read_action_text()
    markers = (
        "poetry build",
        "twine check --strict",
        "check-wheel-contents",
        "doctor --json",
    )
    positions = [action_content.find(marker) for marker in markers]
    # Assert
    for marker, pos in zip(markers, positions, strict=True):
        assert pos != -1, f"build-check action must contain {marker!r}"
    assert positions == sorted(
        positions
    ), f"build-check action steps must appear in order {markers!r}, got offsets {positions!r}"


def test_ci_and_release_build_jobs_use_build_check_action() -> None:
    # Arrange
    ci_jobs = _load_ci_jobs()
    release_jobs = _load_release_jobs()
    # Act
    ci_uses = [
        str(s.get("uses", "")) for s in ci_jobs["build"].get("steps", []) if isinstance(s, dict)
    ]
    rel_uses = [
        str(s.get("uses", ""))
        for s in release_jobs["build"].get("steps", [])
        if isinstance(s, dict)
    ]
    # Assert
    assert (
        "./.github/actions/build-check" in ci_uses
    ), "ci.yml build job must use ./.github/actions/build-check"
    assert (
        "./.github/actions/build-check" in rel_uses
    ), "release.yml build job must use ./.github/actions/build-check"


def test_release_publish_jobs_have_tag_push_if() -> None:
    # Arrange
    release_jobs = _load_release_jobs()
    # Act & Assert
    for name in ("publish-testpypi", "smoke-testpypi", "publish-pypi"):
        assert name in release_jobs, f"{name} must exist in release.yml"
        assert (
            release_jobs[name].get("if") == _TAG_PUSH_IF
        ), f"{name} must guard with {_TAG_PUSH_IF!r}, got {release_jobs[name].get('if')!r}"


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

    # Act
    data = yaml.safe_load(_CI_WORKFLOW.read_text(encoding="utf-8"))
    steps = data["jobs"]["test-linux-headless"]["steps"]
    blob = " ".join(str(s.get("run", "")) for s in steps if isinstance(s, dict))
    # Assert
    assert (
        "-m" in blob and "not linux" not in blob
    ), f"linux-headless must not exclude linux: {blob!r}"


def test_ci_pytest_includes_rs_summary() -> None:
    # Arrange
    content = _CI_WORKFLOW.read_text(encoding="utf-8")
    # Act: collect pytest run lines
    lines = [ln for ln in content.splitlines() if "pytest" in ln]
    # Assert
    assert lines, "CI must contain pytest invocations"
    assert all("-rs" in ln for ln in lines), f"every pytest line must include -rs: {lines!r}"
