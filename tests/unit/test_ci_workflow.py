"""Gauntlet 8c1aaf8e & Phase 9 Sprint 3 Task 1: CI and release workflow schema tests."""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CI_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
_RELEASE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "release.yml"
_GATE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "gate.yml"  # release.yml runs it first
_WINDOW_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "window.yml"  # and gate.yml runs this
_SUITES_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "suites.yml"  # and ci.yml this
_ALL_WORKFLOWS = sorted((_REPO_ROOT / ".github" / "workflows").glob("*.yml"))
_BUILD_CHECK_ACTION = _REPO_ROOT / ".github" / "actions" / "build-check" / "action.yml"
# GitHub's standard runners. They are free for a public repository. A larger one costs money there too, and the
# runner groups of the organization have none for a public repository, so a job on it would wait for ever.
_LINUX_RUNNERS = {"ubuntu-26.04", "ubuntu-24.04", "ubuntu-latest"}
_WINDOWS_RUNNERS = {"windows-2025"}
_MAC_RUNNERS = {"macos-15-intel", "macos-26-intel", "macos-26"}
_TAG_PUSH_IF = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"


def _read_action_text() -> str:
    assert _BUILD_CHECK_ACTION.exists(), f"composite action must exist at {_BUILD_CHECK_ACTION}"
    return _BUILD_CHECK_ACTION.read_text(encoding="utf-8")


def _release_text() -> str:
    """The release, and what the gate that it runs first builds."""
    files = (_RELEASE_WORKFLOW, _GATE_WORKFLOW, _WINDOW_WORKFLOW)
    return "\n".join(one.read_text(encoding="utf-8") for one in files)


def test_ci_workflow_poetry_pin_and_release_job() -> None:
    # Arrange: AC-1 single release pipeline lives in release.yml; CI keeps the poetry pin.
    ci_content = _CI_WORKFLOW.read_text(encoding="utf-8")
    content = _release_text()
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
    content = _release_text()
    action_content = (
        _BUILD_CHECK_ACTION.read_text(encoding="utf-8") if _BUILD_CHECK_ACTION.exists() else ""
    )
    combined = content + "\n" + action_content
    # Act & Assert: only the job that puts the windows into the GitHub release may write
    assert content.count("contents: write") == 1
    assert "actions/attest-build-provenance" not in content
    # Act & Assert: retained trusted-publishing and distribution checks
    assert "environment: pypi" in content
    assert "id-token: write" in content
    assert "twine" in combined
    assert "check-wheel-contents" in combined
    assert "pypa/gh-action-pypi-publish" in content
    assert "repository-url: https://test.pypi.org/legacy/" in content


def test_ci_release_windows_precede_testpypi_and_pypi() -> None:
    # Arrange: ADR-954 publishes by publish-testpypi -> publish-pypi, after the windows are out.
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act
    windows_idx = content.find("  publish-window-files:")
    testpypi_idx = content.find("publish-testpypi:")
    pypi_idx = content.find("publish-pypi:")
    # Assert
    assert testpypi_idx != -1, "publish-testpypi job must exist"
    assert pypi_idx != -1, "publish-pypi job must exist"
    assert -1 < windows_idx < testpypi_idx < pypi_idx, "windows, then TestPyPI, then PyPI"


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
    # Arrange
    jobs = _load_ci_jobs()
    linux_jobs = (
        "touched",
        "green",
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


def _runners(workflow: Path) -> set[str]:
    """Every label that a job of this workflow may run on, or give to a workflow that it calls."""
    import yaml  # type: ignore[import-untyped]

    found: set[str] = set()
    for job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].values():
        matrix = job.get("strategy", {}).get("matrix", {})
        found |= {one["runner"] for one in matrix.get("include", [])} | set(
            matrix.get("runner", [])
        )
        found |= {job.get("runs-on", ""), job.get("with", {}).get("runner", "")}
    return {one for one in found if one and "${{" not in one}


def test_every_job_runs_on_a_free_runner() -> None:
    # Act & Assert
    for workflow in _ALL_WORKFLOWS:
        paid = _runners(workflow) - _LINUX_RUNNERS - _WINDOWS_RUNNERS - _MAC_RUNNERS
        assert not paid, f"{workflow.name} names runners that are not GitHub's free ones: {paid}"


def test_ci_has_no_mac_of_its_own() -> None:
    # Arrange: a Mac belongs to the full run. window.yml has some, for a pull request that touches the window
    # Act & Assert
    assert not _runners(_CI_WORKFLOW) & _MAC_RUNNERS


def test_a_pull_request_gets_no_secret_and_no_right_to_write() -> None:
    # Arrange
    import yaml  # type: ignore[import-untyped]

    # Act & Assert
    for workflow in _ALL_WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        assert (
            "pull_request_target" not in text
        ), f"{workflow.name} would run a fork with our rights"
        assert "secrets." not in text and "secrets:" not in text, f"{workflow.name} names a secret"
        data = yaml.safe_load(text)
        assert data["permissions"] == {"contents": "read"}, f"{workflow.name} starts with more"
        triggers = data.get("on", data.get(True))
        writes = {
            name for name, job in data["jobs"].items() if "write" in str(job.get("permissions"))
        }
        if "pull_request" in triggers and writes:
            assert (workflow.name, writes) == ("docs.yml", {"publish"})
            assert data["jobs"]["publish"]["if"] == "github.ref == 'refs/heads/main'"


def test_ci_a_new_push_ends_the_old_run_of_a_pull_request_alone() -> None:
    # Arrange
    import yaml  # type: ignore[import-untyped]

    # Act
    rule = yaml.safe_load(_CI_WORKFLOW.read_text(encoding="utf-8"))["concurrency"]
    # Assert: any other event is in a group of its own, by the number of its run
    assert "github.event_name == 'pull_request' && github.ref || github.run_id" in rule["group"]
    assert "github.workflow" in rule["group"], "else a full run and the CI beside it end each other"
    assert rule["cancel-in-progress"] is True


def test_ci_green_waits_for_every_job() -> None:
    # Arrange
    jobs = _load_ci_jobs()
    # Act
    green = jobs["green"]
    # Assert
    assert set(green["needs"]) == set(jobs) - {"green"}, "a job that green forgets can fail unseen"
    assert green["if"] == "always()"
    assert "'failure'" in green["steps"][0]["if"] and "'cancelled'" in green["steps"][0]["if"]
    assert green["steps"][0]["run"] == "exit 1"


def test_ci_runs_the_host_on_windows_and_linux_in_parts() -> None:
    # Arrange
    import yaml  # type: ignore[import-untyped]

    jobs = _load_ci_jobs()
    suites = yaml.safe_load(_SUITES_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["suites"]
    ran = "\n".join(str(step.get("run", "")) for step in suites["steps"])
    parts = suites["strategy"]["matrix"]["part"]
    # Act & Assert
    assert jobs["host"]["uses"] == "./.github/workflows/suites.yml"
    assert jobs["host"]["strategy"]["matrix"]["runner"] == ["windows-2025", "ubuntu-26.04"]
    dealt = [part for part in parts if part != "timing"]
    assert dealt == [f"{at}/{len(dealt)}" for at in range(1, len(dealt) + 1)], "no part is left out"
    assert "--part ${{ matrix.part }} --ignore tests/test_engine.py" in ran
    assert (
        "tests/test_engine.py" in ran
        and "npm test" in ran
        and "check_wheel.py dist --windows" in ran
    )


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
    import yaml  # type: ignore[import-untyped]

    ci_jobs = _load_ci_jobs()
    release_jobs = yaml.safe_load(_WINDOW_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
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
    for uses in (ci_uses, rel_uses):
        assert "./.github/actions/build-check-host" in uses, "both must check taketurn-host too"


def test_release_publish_jobs_have_tag_push_if() -> None:
    # Arrange
    release_jobs = _load_release_jobs()
    # Act & Assert
    for name in ("publish-testpypi", "smoke-testpypi", "publish-pypi"):
        assert name in release_jobs, f"{name} must exist in release.yml"
        assert (
            release_jobs[name].get("if") == _TAG_PUSH_IF
        ), f"{name} must guard with {_TAG_PUSH_IF!r}, got {release_jobs[name].get('if')!r}"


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


def test_a_pipe_fails_when_its_first_part_does() -> None:
    """GitHub runs a step with `bash -e` alone, and with `pipefail` only when the step or the workflow names bash."""
    import yaml

    for file in _ALL_WORKFLOWS:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
        usual = data.get("defaults", {}).get("run", {}).get("shell")
        for name, job in data["jobs"].items():
            for step in job.get("steps", ()):
                if re.search(r"[^|]\|[^|]", step.get("run", "").replace("run: |", "")):
                    assert step.get("shell", usual) in ("bash", "pwsh"), (file.name, name, step)


def test_what_downloads_has_a_limit_and_a_second_try() -> None:
    """Now and then a download stands still on a runner, for as long as its job may last: tools/again.py."""
    import yaml

    downloads = re.compile(
        r"(?:sudo apt-get|choco install|pipx install|poetry install|uv sync|npm ci|dotnet restore)\b"
    )
    needs_linux = _REPO_ROOT / "packages" / "host" / "tools" / "needs_linux.sh"
    for file in _ALL_WORKFLOWS:
        jobs = yaml.safe_load(file.read_text(encoding="utf-8"))["jobs"]
        for step in (step for job in jobs.values() for step in job.get("steps", ())):
            for command in re.split(r"\n|&&", step.get("run", "")):
                if downloads.search(command):
                    assert re.search(r"again\.py\"? \d+ ", command), (file.name, command)
            if re.match(r"actions/setup-(java|dotnet|go|node)@", step.get("uses", "")):
                assert step["timeout-minutes"] == 5, (file.name, step)
    for line in needs_linux.read_text(encoding="utf-8").splitlines():
        assert "sudo apt-get" not in line or re.search(r"\$again \d+ sudo apt-get", line), line
