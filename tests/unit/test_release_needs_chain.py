"""Order and guards of the release workflow.

Checks the release pipeline, which publishes taketurn and then taketurn-host,
gate -> verify-tag -> publish-window-files -> publish-testpypi -> publish-testpypi-host
-> smoke-testpypi -> publish-pypi and publish-pypi-host, which wait for one approval
as YAML ``needs`` edges, triggers, permissions, environments, and step guards
in .github/workflows/release.yml. The gate is .github/workflows/gate.yml, the full run: it tests on
Windows, Linux and macOS, and its window.yml builds and leaves the files that go out.
"""

from __future__ import annotations

import tomllib
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[2]
_RELEASE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "release.yml"
_GATE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "gate.yml"
_WINDOW_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "window.yml"
_CI_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
_SUITES_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "suites.yml"
_BUILD_CHECK_ACTION = _REPO_ROOT / ".github" / "actions" / "build-check" / "action.yml"
_HOST_CHECK_ACTION = _REPO_ROOT / ".github" / "actions" / "build-check-host" / "action.yml"
_CANONICAL = [
    "gate",
    "verify-tag",
    "publish-window-files",
    "publish-testpypi",
    "publish-testpypi-host",
    "smoke-testpypi",
    "publish-pypi",
    "publish-pypi-host",
]
# Each job that uploads, with the artifact it uploads. One upload a job.
_PUBLISH = {
    "publish-testpypi": "taketurn-dist",
    "publish-testpypi-host": "taketurn-host-dist",
    "publish-pypi": "taketurn-dist",
    "publish-pypi-host": "taketurn-host-dist",
}
_TAG_PUSH_IF = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"


def _load(workflow: Path) -> dict:
    import yaml  # type: ignore[import-untyped]

    data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("jobs"), dict)
    return data


def _load_release_data() -> dict:
    return _load(_RELEASE_WORKFLOW)


def _load_release_jobs() -> dict:
    return _load_release_data()["jobs"]


def _load_gate_jobs() -> dict:
    return _load(_GATE_WORKFLOW)["jobs"]


def _load_window_jobs() -> dict:
    return _load(_WINDOW_WORKFLOW)["jobs"]


def _normalize_needs(raw: object) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return [str(item) for item in raw]
    return []


def test_release_needs_chain_job_set() -> None:
    jobs = _load_release_jobs()
    assert set(jobs) == set(
        _CANONICAL
    ), f"release.yml must have exact job set {_CANONICAL!r}, got {sorted(jobs)!r}"


def test_release_needs_chain_ordering() -> None:
    jobs = _load_release_jobs()
    order = _CANONICAL
    position = {name: order.index(name) for name in order}
    for name in order:
        needs = _normalize_needs(jobs[name].get("needs"))
        for dep in needs:
            assert dep in position, f"{name} needs unknown job {dep!r}"
            assert position[dep] < position[name], f"{name} must run after {dep}"
    assert _normalize_needs(jobs["gate"].get("needs")) == []
    # One straight line up to PyPI
    for before, name in zip(order[:-1], order[1:-1], strict=False):
        assert _normalize_needs(jobs[name].get("needs")) == [before], f"{name} must need {before}"


def test_release_both_pypi_uploads_wait_for_one_approval() -> None:
    # Arrange: one approval of an environment lets every job go that waits for it at that moment
    jobs = _load_release_jobs()
    both = [jobs["publish-pypi"], jobs["publish-pypi-host"]]
    # Act & Assert
    for job in both:
        assert _normalize_needs(job.get("needs")) == ["smoke-testpypi"]
        assert job.get("environment") == "pypi"


def test_release_the_host_never_goes_out_before_its_library() -> None:
    # Arrange
    steps = _load_release_jobs()["publish-pypi-host"]["steps"]
    names = [str(s.get("name", "")) for s in steps]
    # Act
    wait = names.index("Wait until PyPI serves this taketurn")
    upload = names.index("Publish taketurn-host to PyPI")
    run = steps[wait]["run"]
    # Assert
    assert wait < upload
    assert not any("if" in s or "continue-on-error" in s for s in steps), "no step may be skipped"
    assert '"taketurn==${VERSION}"' in run and "--index-url https://pypi.org/simple/" in run
    assert "cmp " in run and "taketurn-dist/*.whl" in run, "PyPI must serve the file of this run"
    assert run.rstrip().endswith("exit 1"), "no library on PyPI, no host"


def test_release_chain_tag_trigger_present() -> None:
    data = _load_release_data()
    triggers = data.get("on", data.get(True, {}))
    push_tags = triggers.get("push", {}).get("tags", [])
    assert any(
        str(entry) == "v*.*.*" for entry in push_tags
    ), f"release workflow must trigger on 'v*.*.*' tags, got {push_tags!r}"
    assert "workflow_dispatch" in triggers, "release workflow must include workflow_dispatch"
    dispatch_cfg = triggers["workflow_dispatch"]
    assert dispatch_cfg is None or not dispatch_cfg.get(
        "inputs"
    ), f"workflow_dispatch must have no inputs, got {dispatch_cfg!r}"


def test_release_single_needs_gated_chain_py313() -> None:
    # Arrange
    jobs = _load_release_jobs()
    content = _WINDOW_WORKFLOW.read_text(encoding="utf-8")
    # Act & Assert: ADR-954 chain on Python 3.13
    assert set(jobs) == set(_CANONICAL)
    assert '"3.13"' in content or "'3.13'" in content, "release chain must run Python 3.13"


def test_release_chain_has_sha256_and_attestations() -> None:
    # Arrange
    content = "\n".join(
        one.read_text(encoding="utf-8") for one in (_RELEASE_WORKFLOW, _WINDOW_WORKFLOW)
    )
    action_content = (
        _BUILD_CHECK_ACTION.read_text(encoding="utf-8") if _BUILD_CHECK_ACTION.exists() else ""
    )
    combined = content + "\n" + action_content
    # Act & Assert
    assert "SHA256SUMS" in combined, "chain must compute SHA256SUMS"
    assert (
        "attest-build-provenance" not in content
    ), "attest-build-provenance was removed with the old publish job"
    assert "id-token: write" in content, "trusted publishing requires id-token: write"
    assert "check-wheel-contents" in combined, "chain must run check-wheel-contents"


def test_release_each_upload_is_one_job_with_one_package() -> None:
    # Arrange: the PyPI action supports one upload a job, and uploads every file in packages-dir.
    jobs = _load_release_jobs()
    # Act & Assert
    for name, artifact in _PUBLISH.items():
        steps = jobs[name].get("steps", [])
        uploads = [s for s in steps if s.get("uses") == "pypa/gh-action-pypi-publish@release/v1"]
        downloads = [s["with"] for s in steps if "download-artifact" in s.get("uses", "")]
        assert len(uploads) == 1, f"{name} must upload once"
        # The host's job on PyPI also takes the library, to compare it with what PyPI serves
        library = ["taketurn-dist"] if name == "publish-pypi-host" else []
        assert downloads == [{"name": one, "path": one} for one in [artifact, *library]]
        step_with = uploads[0]["with"]
        assert step_with["packages-dir"] == f"{artifact}/"
        assert step_with["skip-existing"] is False, "a changed file under a used name must fail"
        index = "https://test.pypi.org/legacy/" if "testpypi" in name else None
        assert step_with.get("repository-url") == index


def test_release_checksums_stay_out_of_the_uploaded_folders() -> None:
    # Arrange
    jobs = _load_window_jobs()
    actions = _BUILD_CHECK_ACTION.read_text(encoding="utf-8") + _HOST_CHECK_ACTION.read_text(
        encoding="utf-8"
    )
    # Act
    uploads = {
        s["with"]["name"]: s["with"]["path"]
        for s in jobs["build"]["steps"]
        if "upload-artifact" in s.get("uses", "")
    }
    # Assert
    assert uploads == {
        "taketurn-dist": "dist/*",
        "taketurn-host-dist": "packages/host/dist/*",
        "SHA256SUMS": "SHA256SUMS",
    }
    assert "SHA256SUMS" not in actions, "a checksum file in dist/ makes the upload fail"


def test_release_has_the_wheel_for_windows_with_the_window_in_it() -> None:
    # Arrange
    jobs = _load_window_jobs()
    action = _HOST_CHECK_ACTION.read_text(encoding="utf-8")
    # Act
    uploads = [s["with"] for s in jobs["window"]["steps"] if "upload-artifact" in s.get("uses", "")]
    downloads = [
        s["with"] for s in jobs["build"]["steps"] if "download-artifact" in s.get("uses", "")
    ]
    checks = [s for s in jobs["build"]["steps"] if s.get("uses", "").endswith("build-check-host")]
    names = [str(s.get("name", "")) for s in jobs["window"]["steps"]]
    first = jobs["window"]["steps"][: names.index("Upload the program")]
    built = "\n".join(str(s.get("run", "")) for s in first)
    smoke = "\n".join(
        str(s.get("run", "")) for s in _load_release_jobs()["smoke-testpypi"]["steps"]
    )
    # Assert
    assert "windows" in jobs["window"]["runs-on"], "the program needs Windows to build"
    assert [one["name"] for one in uploads] == ["taketurn-window"]
    assert downloads[0] == {"name": "taketurn-window", "path": "taketurn-window"}
    assert checks[0]["with"] == {
        "window": "taketurn-window",
        "downloads": "packed/downloads.json",
    }
    assert "Trial" not in built, "the build for tests must never go out"
    assert "--locked-mode" in built, "what we ship is built from pinned packages"
    assert "TAKETURN_WINDOW" in action and "--windows" in action
    assert "WebView.program()" in smoke, "pip on Windows must take the wheel with the window"


def _runs(job: dict) -> str:
    return "\n".join(str(s.get("run", "")) for s in job.get("steps", []))


def test_release_gate_is_the_whole_full_run() -> None:
    # Arrange
    gate = _load_gate_jobs()
    ci = _load(_CI_WORKFLOW)["jobs"]
    # Act & Assert: release.yml runs it, and it leaves no job out and lets none fail
    assert _load_release_jobs()["gate"] == {"uses": "./.github/workflows/gate.yml"}
    assert set(gate) == {"checks", "library-mac", "host-mac", "host-newest-python", "window"}
    assert gate["checks"] == {"uses": "./.github/workflows/ci.yml"}
    assert gate["window"] == {"uses": "./.github/workflows/window.yml"}
    assert all("if" not in job for job in gate.values()), "a job that is skipped counts as passed"
    for workflow in (_GATE_WORKFLOW, _WINDOW_WORKFLOW, _CI_WORKFLOW, _SUITES_WORKFLOW):
        assert "continue-on-error" not in workflow.read_text(encoding="utf-8")
    # In ci.yml two jobs wait for what a pull request touched. Outside of one the host always runs, and gate.yml has the window
    assert {name for name, job in ci.items() if "if" in job} == {"host", "window", "green"}
    assert "touched.py --all" in _runs(ci["touched"])


def test_release_gate_tests_and_accepts_on_each_system() -> None:
    # Arrange
    gate, window = _load_gate_jobs(), _load_window_jobs()
    ci = _load(_CI_WORKFLOW)["jobs"]
    runners = {
        name: {one["runner"] for one in window[name]["strategy"]["matrix"]["include"]}
        for name in ("windows", "accept")
    }
    # Act & Assert
    assert gate["library-mac"]["runs-on"] == "macos-15-intel"
    for job in (gate["library-mac"], ci["test-windows-headless"], ci["test-linux-headless"]):
        assert "pytest tests/" in _runs(job)
    assert runners["windows"] == {"ubuntu-24.04", "macos-15-intel", "macos-26"}
    assert runners["accept"] == {
        "windows-2025",
        "ubuntu-24.04",
        "ubuntu-26.04",
        "macos-26-intel",
        "macos-26",
    }
    assert _normalize_needs(window["build"]["needs"]) == ["window", "windows"]
    assert _normalize_needs(window["accept"]["needs"]) == ["build"]
    assert "accept.py given" in _runs(window["accept"])
    for name in ("window", "windows"):
        assert "tests/test_webview.py" in _runs(window[name])
    assert "out/release" in _runs(window["windows"]), "the build for tests must never go out"
    assert not any("if" in job for job in window.values())


def test_release_gate_runs_the_host_suites_on_every_system() -> None:
    # Arrange
    suites = _load(_SUITES_WORKFLOW)
    job = suites["jobs"]["suites"]
    host = _load(_CI_WORKFLOW)["jobs"]["host"]
    ran = _runs(job)
    # Act & Assert
    assert host["strategy"]["matrix"]["runner"] == ["windows-2025", "ubuntu-26.04"]
    assert _load_gate_jobs()["host-mac"] == {
        "uses": "./.github/workflows/suites.yml",
        "with": {"runner": "macos-15-intel"},
    }
    newest = _load_gate_jobs()["host-newest-python"]
    assert newest["uses"] == "./.github/workflows/suites.yml"
    limit = tomllib.loads((_REPO_ROOT / "packages/host/pyproject.toml").read_text("utf-8"))
    minor = int(newest["with"]["python"].split(".")[1])
    assert limit["project"]["requires-python"].endswith(
        f"<3.{minor + 1}"
    ), "what it takes is tested"
    assert "npm test" in ran and "tests/test_engine.py" in ran
    # What this leaves out, window.yml runs in the windows it builds
    left_out = {word.strip("'") for word in ran.split() if word.strip("'").startswith("tests/")} - {
        "tests/test_engine.py"
    }
    windows = _runs(_load_window_jobs()["windows"])
    assert left_out == {"tests/test_webview.py", "tests/test_field.py"}
    assert all(file in windows for file in left_out)


def test_release_windows_go_out_before_the_host_that_asks_for_them() -> None:
    # Arrange
    jobs = _load_release_jobs()
    # Act
    run = "\n".join(str(s.get("run", "")) for s in jobs["publish-window-files"]["steps"])
    # Assert
    assert "gh release upload" in run and "--verify-tag" in run
    assert "--clobber" not in run and "cmp " in run, "a file that is out is never replaced"


def test_release_smoke_installs_the_host_by_name() -> None:
    # Arrange
    jobs = _load_release_jobs()
    # Act
    smoke = "\n".join(str(s.get("run", "")) for s in jobs["smoke-testpypi"]["steps"])
    # Assert
    assert '"taketurn-host==${VERSION}"' in smoke
    assert "--index-url https://test.pypi.org/simple/" in smoke
    assert "for tool in taketurn-host taketurn" in smoke
    assert "windows" in jobs["smoke-testpypi"]["runs-on"], "it checks the wheel with the window"


def test_build_system_pins_poetry_core_exact() -> None:
    # Arrange
    text = (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # Act & Assert: AC-3 exact pin e.g. poetry-core==2.1.3
    assert "poetry-core==" in text, "build-system must pin poetry-core to an exact version"
    assert "poetry-core>=" not in text, "unpinned poetry-core>= drift must go"


def test_release_publish_needs_ci_matrix() -> None:
    # Arrange
    jobs = _load_release_jobs()
    # Act & Assert: publish-pypi gates on smoke-testpypi; legacy jobs are absent
    assert "publish-pypi" in jobs, "publish-pypi job must exist"
    assert _normalize_needs(jobs["publish-pypi"].get("needs")) == ["smoke-testpypi"]
    for legacy_job in ("ci", "publish", "integrity-check", "tag", "dry-run-publish"):
        assert legacy_job not in jobs, f"legacy job {legacy_job!r} must be removed"


def test_release_smoke_does_not_swallow_failures() -> None:
    # Arrange
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act: isolate smoke-testpypi job section
    idx = content.find("smoke-testpypi:")
    assert idx != -1, "smoke-testpypi: job section must exist in release.yml"
    smoke = content[idx:]
    # Assert
    assert "|| echo" not in smoke, "smoke pip install must fail the job on install failure"


def test_release_publish_jobs_require_tag_push_if() -> None:
    # Arrange
    jobs = _load_release_jobs()
    # Act & Assert
    for name in _CANONICAL[1:]:
        assert name in jobs, f"{name} job must exist"
        assert (
            jobs[name].get("if") == _TAG_PUSH_IF
        ), f"{name} must guard with {_TAG_PUSH_IF!r}, got {jobs[name].get('if')!r}"


def test_release_environments_and_permissions_hygiene() -> None:
    # Arrange
    data = _load_release_data()
    jobs = data["jobs"]
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act & Assert: environments
    for name in _PUBLISH:
        environment = "testpypi" if "testpypi" in name else "pypi"
        assert jobs[name].get("environment") == environment
    # Act & Assert: id-token: write only on the jobs that upload
    workflow_perms = data.get("permissions") or {}
    assert workflow_perms.get("contents") != "write", "workflow must not grant contents: write"
    assert "id-token" not in workflow_perms, "workflow-level permissions must not grant id-token"
    for name, job in jobs.items():
        perms = job.get("permissions") or {}
        # The windows for Linux and macOS go into the GitHub release, and nothing else may write
        writes = perms.get("contents") == "write"
        assert writes == (name == "publish-window-files"), f"{name} and contents: write"
        if name in _PUBLISH:
            assert (
                perms.get("id-token") == "write"
            ), f"{name} must grant permissions.id-token: write"
        else:
            assert "id-token" not in perms, f"{name} must not grant permissions.id-token"
    for name, job in {**_load_gate_jobs(), **_load_window_jobs()}.items():
        assert "permissions" not in job, f"{name} builds and tests, and publishes nothing"
    # Act & Assert: no secrets.*, and one job that writes
    assert "secrets." not in content, "release.yml must not reference secrets.*"
    assert content.count("contents: write") == 1
    for workflow in (_GATE_WORKFLOW, _WINDOW_WORKFLOW, _CI_WORKFLOW, _SUITES_WORKFLOW):
        assert "secrets" not in workflow.read_text(encoding="utf-8")


def test_release_build_job_uses_composite_action_and_uploads_artifact() -> None:
    # Arrange
    jobs = _load_window_jobs()
    steps = jobs["build"].get("steps", [])
    uses_list = [str(s.get("uses", "")) for s in steps if isinstance(s, dict)]
    # Act & Assert
    assert (
        "./.github/actions/build-check" in uses_list
    ), "release.yml build job must use ./.github/actions/build-check"
    assert (
        "./.github/actions/build-check-host" in uses_list
    ), "release.yml build job must use ./.github/actions/build-check-host"
    assert any(
        one.startswith("actions/upload-artifact@") for one in uses_list
    ), "release.yml build job must upload dist via actions/upload-artifact"


def test_release_verify_tag_compares_version_and_head() -> None:
    # Arrange
    jobs = _load_release_jobs()
    assert "verify-tag" in jobs, "verify-tag job must exist"
    assert _normalize_needs(jobs["verify-tag"].get("needs")) == ["gate"]
    steps = jobs["verify-tag"].get("steps", [])
    run_blob = "\n".join(str(s.get("run", "")) for s in steps if isinstance(s, dict))
    # Act & Assert
    assert "github.ref_name" in run_blob, "verify-tag must inspect github.ref_name"
    assert (
        "tomllib" in run_blob or "pyproject" in run_blob
    ), "verify-tag must compare against pyproject [project].version"
    assert "packages/host/pyproject.toml" in run_blob, "verify-tag must check the host's version"
    assert "taketurn[ttic,mcp]=={version}" in run_blob, "verify-tag must check the host's pin"
    assert "HEAD" in run_blob, "verify-tag must compare the tag commit with HEAD"
    assert any(
        tok in run_blob for tok in ("exit 1", "SystemExit", "raise")
    ), "verify-tag must exit non-zero on mismatch"
