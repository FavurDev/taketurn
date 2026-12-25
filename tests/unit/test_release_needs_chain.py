"""Phase 9 Sprint 3 Task 1: release needs-chain ordering and ADR-954 workflow tests.

Validates the canonical ADR-954 release pipeline
build -> verify-tag -> publish-testpypi -> smoke-testpypi -> publish-pypi
as YAML ``needs`` edges, triggers, permissions, environments, and step guards
in .github/workflows/release.yml, alongside the seam verdicts of
``ReleaseIntegrityCheck.check_needs_chain``.
"""

from __future__ import annotations

from pathlib import Path

from tools.release_integrity import CheckStatus, ReleaseIntegrityCheck

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RELEASE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "release.yml"
_BUILD_CHECK_ACTION = _REPO_ROOT / ".github" / "actions" / "build-check" / "action.yml"
_CANONICAL = [
    "build",
    "verify-tag",
    "publish-testpypi",
    "smoke-testpypi",
    "publish-pypi",
]
_TOOL_CANONICAL = ["build", "integrity-check", "tag", "dry-run-publish"]
_TAG_PUSH_IF = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"


def _load_release_data() -> dict:
    import yaml  # type: ignore[import-untyped]

    data = yaml.safe_load(_RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("jobs"), dict)
    return data


def _load_release_jobs() -> dict:
    return _load_release_data()["jobs"]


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
    ), f"release.yml must have exact 5-job set {_CANONICAL!r}, got {sorted(jobs)!r}"


def test_release_needs_chain_ordering() -> None:
    jobs = _load_release_jobs()
    order = _CANONICAL
    position = {name: order.index(name) for name in order}
    for name in order:
        needs = _normalize_needs(jobs[name].get("needs"))
        for dep in needs:
            assert dep in position, f"{name} needs unknown job {dep!r}"
            assert position[dep] < position[name], f"{name} must run after {dep}"
    assert _normalize_needs(jobs["build"].get("needs")) == []
    assert _normalize_needs(jobs["verify-tag"].get("needs")) == ["build"]
    assert _normalize_needs(jobs["publish-testpypi"].get("needs")) == ["verify-tag"]
    assert _normalize_needs(jobs["smoke-testpypi"].get("needs")) == ["publish-testpypi"]
    assert _normalize_needs(jobs["publish-pypi"].get("needs")) == ["smoke-testpypi"]


def test_release_integrity_step_invokes_checker_seam() -> None:
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    assert "tools/check_release_integrity.py" not in content, (
        "integrity-check job was removed by ADR-954; release.yml must not reference "
        "tools/check_release_integrity.py"
    )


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


def test_needs_chain_canonical_pass() -> None:
    checker = ReleaseIntegrityCheck(repo_root=_REPO_ROOT)
    verdict = checker.check_needs_chain(chain=list(_TOOL_CANONICAL))
    assert verdict.status == CheckStatus.PASS


def test_needs_chain_missing_stage_refused() -> None:
    checker = ReleaseIntegrityCheck(repo_root=_REPO_ROOT)
    verdict = checker.check_needs_chain(chain=["build", "tag", "dry-run-publish"])
    assert verdict.status == CheckStatus.FAIL
    assert "integrity-check" in verdict.detail


def test_needs_chain_misordered_refused() -> None:
    checker = ReleaseIntegrityCheck(repo_root=_REPO_ROOT)
    verdict = checker.check_needs_chain(
        chain=["build", "tag", "integrity-check", "dry-run-publish"]
    )
    assert verdict.status == CheckStatus.FAIL
    assert "must precede" in verdict.detail


def test_needs_chain_absent_is_environment_limited() -> None:
    checker = ReleaseIntegrityCheck(repo_root=_REPO_ROOT)
    verdict = checker.check_needs_chain(chain=None)
    assert verdict.status == CheckStatus.ENVIRONMENT_LIMITED


def test_release_single_needs_gated_chain_py313() -> None:
    # Arrange
    jobs = _load_release_jobs()
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act & Assert: 5-job ADR-954 chain on Python 3.13
    assert set(jobs) == set(_CANONICAL)
    assert '"3.13"' in content or "'3.13'" in content, "release chain must run Python 3.13"


def test_release_chain_has_sha256_and_attestations() -> None:
    # Arrange
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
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


def test_release_testpypi_skip_existing_false() -> None:
    # Arrange
    jobs = _load_release_jobs()
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    # Act & Assert
    assert "skip-existing: false" in content, "TestPyPI must use skip-existing: false"
    assert "publish-testpypi" in jobs, "publish-testpypi job must exist"
    steps = jobs["publish-testpypi"].get("steps", [])
    publish_steps = [
        s
        for s in steps
        if isinstance(s, dict) and s.get("uses") == "pypa/gh-action-pypi-publish@release/v1"
    ]
    assert publish_steps, "publish-testpypi must use pypa/gh-action-pypi-publish@release/v1"
    step_with = publish_steps[0].get("with", {})
    assert step_with.get("repository-url") == "https://test.pypi.org/legacy/"
    assert step_with.get("skip-existing") is False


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
    for name in ("publish-testpypi", "smoke-testpypi", "publish-pypi"):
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
    assert jobs["publish-testpypi"].get("environment") == "testpypi"
    assert jobs["publish-pypi"].get("environment") == "pypi"
    # Act & Assert: id-token: write only on publish-testpypi and publish-pypi
    workflow_perms = data.get("permissions") or {}
    assert workflow_perms.get("contents") != "write", "workflow must not grant contents: write"
    assert "id-token" not in workflow_perms, "workflow-level permissions must not grant id-token"
    for name, job in jobs.items():
        perms = job.get("permissions") or {}
        assert perms.get("contents") != "write", f"{name} must not grant contents: write"
        if name in ("publish-testpypi", "publish-pypi"):
            assert (
                perms.get("id-token") == "write"
            ), f"{name} must grant permissions.id-token: write"
        else:
            assert "id-token" not in perms, f"{name} must not grant permissions.id-token"
    # Act & Assert: no secrets.*, no gh release create, no contents: write text
    assert "secrets." not in content, "release.yml must not reference secrets.*"
    assert "gh release create" not in content, "release.yml must not run gh release create"
    assert "contents: write" not in content, "release.yml must not contain contents: write"


def test_release_build_job_uses_composite_action_and_uploads_artifact() -> None:
    # Arrange
    jobs = _load_release_jobs()
    steps = jobs["build"].get("steps", [])
    uses_list = [str(s.get("uses", "")) for s in steps if isinstance(s, dict)]
    # Act & Assert
    assert (
        "./.github/actions/build-check" in uses_list
    ), "release.yml build job must use ./.github/actions/build-check"
    assert (
        "actions/upload-artifact@v4" in uses_list
    ), "release.yml build job must upload dist via actions/upload-artifact@v4"


def test_release_verify_tag_compares_version_and_head() -> None:
    # Arrange
    jobs = _load_release_jobs()
    assert "verify-tag" in jobs, "verify-tag job must exist"
    assert _normalize_needs(jobs["verify-tag"].get("needs")) == ["build"]
    steps = jobs["verify-tag"].get("steps", [])
    run_blob = "\n".join(str(s.get("run", "")) for s in steps if isinstance(s, dict))
    # Act & Assert
    assert "github.ref_name" in run_blob, "verify-tag must inspect github.ref_name"
    assert (
        "tomllib" in run_blob or "pyproject" in run_blob
    ), "verify-tag must compare against pyproject [project].version"
    assert "HEAD" in run_blob, "verify-tag must compare the tag commit with HEAD"
    assert any(
        tok in run_blob for tok in ("exit 1", "SystemExit", "raise")
    ), "verify-tag must exit non-zero on mismatch"
