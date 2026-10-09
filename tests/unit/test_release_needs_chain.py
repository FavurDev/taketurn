"""Phase 10 Sprint 3 Task 6: release needs-chain ordering and refusal tests.

Validates the canonical release pipeline
build -> integrity-check -> tag -> dry-run-publish both as YAML
``needs`` edges in .github/workflows/release.yml and as seam verdicts
via T4's ``ReleaseIntegrityCheck.check_needs_chain``.
"""

from __future__ import annotations

from pathlib import Path

from taketurn.release_integrity import CheckStatus, ReleaseIntegrityCheck

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RELEASE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "release.yml"
_CANONICAL = ["build", "integrity-check", "tag", "dry-run-publish"]


def _load_release_jobs() -> dict:
    import yaml  # type: ignore[import-untyped]

    data = yaml.safe_load(_RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("jobs"), dict)
    return data["jobs"]


def test_release_needs_chain_job_set() -> None:
    jobs = _load_release_jobs()
    assert set(_CANONICAL) <= set(jobs), f"missing chain jobs: {set(_CANONICAL) - set(jobs)}"


def test_release_needs_chain_ordering() -> None:
    jobs = _load_release_jobs()
    order = _CANONICAL
    position = {name: order.index(name) for name in order}
    for name in order:
        needs = jobs[name].get("needs", [])
        if isinstance(needs, str):
            needs = [needs]
        for dep in needs:
            assert dep in position, f"{name} needs unknown job {dep!r}"
            assert position[dep] < position[name], f"{name} must run after {dep}"
    assert jobs["integrity-check"].get("needs") == ["build"]
    assert jobs["tag"].get("needs") == ["integrity-check"]
    assert jobs["dry-run-publish"].get("needs") == ["tag"]


def test_release_integrity_step_invokes_checker_seam() -> None:
    content = _RELEASE_WORKFLOW.read_text(encoding="utf-8")
    assert (
        "tools/check_release_integrity.py" in content
    ), "integrity-check job must invoke the T4-backed checker script"


def test_release_chain_tag_trigger_present() -> None:
    import yaml  # type: ignore[import-untyped]

    data = yaml.safe_load(_RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    triggers = data.get("on", data.get(True, {}))
    push_tags = triggers.get("push", {}).get("tags", [])
    assert any(
        "v*" in str(entry) for entry in push_tags
    ), "release workflow must trigger on v* tags"


def test_needs_chain_canonical_pass() -> None:
    checker = ReleaseIntegrityCheck(repo_root=_REPO_ROOT)
    verdict = checker.check_needs_chain(chain=list(_CANONICAL))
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
