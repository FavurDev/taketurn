"""Red-phase functional suite for the Phase 10 release-proof capture tool.

Headless, deterministic, DI fakes only; no subprocesses, no nested pytest,
no network, no GUI. All tests import tools.capture_phase10_release_proof,
which does not exist yet, so every test fails in the red state.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from tools.capture_phase10_release_proof import (
    StageOutcome,
    build_transcript_payload,
    main,
    run_extra_probe_stage,
    run_publish_stages,
    run_wheel_stage,
)


def test_ut_10_4_4_transcript_builder_schema_and_environment_limited() -> None:
    # Arrange
    fake_stage_data = {
        "integrity": {"agree": True, "version": "1.0.0", "tag": None, "mismatches": []},
        "wheel": {"provides_extra": ["all", "mcp", "ttic"], "has_required_extras": True},
        "optional_extra_probe": {"message_has_install_hint": True},
        "workflow": {"run_id": "run-fake-123", "replay_equivalent": True, "steps_executed": 3},
    }
    fake_outcomes = [
        StageOutcome("integrity.agree", "PASS", "Integrity confirmed"),
        StageOutcome("wheel.provides_extra", "PASS", "Extras confirmed"),
        StageOutcome("optional_extra_probe.message_has_install_hint", "PASS", "Hint confirmed"),
        StageOutcome("workflow.replay_equivalent", "PASS", "Workflow confirmed"),
        StageOutcome(
            "publish.publish-testpypi",
            "ENVIRONMENT_LIMITED",
            "Operator blocked per C-3 concern 642e03f9",
        ),
        StageOutcome(
            "publish.github-release",
            "ENVIRONMENT_LIMITED",
            "Operator blocked per C-3 concern 642e03f9",
        ),
        StageOutcome(
            "publish.post-publish-smoke",
            "ENVIRONMENT_LIMITED",
            "Operator blocked per C-3 concern 642e03f9",
        ),
        StageOutcome(
            "publish.tag-push", "ENVIRONMENT_LIMITED", "Operator blocked per C-3 concern 642e03f9"
        ),
    ]
    # Act
    payload = build_transcript_payload(
        stage_data=fake_stage_data,
        outcomes=fake_outcomes,
        overall_exit_code=0,
        timestamp_str="2026-10-09T12:00:00Z",
    )
    # Assert
    assert payload["schema"] == "taketurn.phase10.release-proof/1"
    assert payload["timestamp"] == "2026-10-09T12:00:00Z"
    assert payload["exit_code"] == 0
    assert payload["integrity"]["agree"] is True
    assert payload["wheel"]["has_required_extras"] is True
    assert payload["optional_extra_probe"]["message_has_install_hint"] is True
    assert payload["workflow"]["replay_equivalent"] is True
    assert len(payload["environment_limited"]) == 4
    assert all(r["concern_id"] == "642e03f9" for r in payload["environment_limited"])
    assert all(r["status"] == "ENVIRONMENT_LIMITED" for r in payload["environment_limited"])


def test_ft_10_4_2_integrity_agree_and_install_hint(tmp_path: Path) -> None:
    # Arrange
    temp_dir = tmp_path
    artifacts_dir = temp_dir / "artifacts" / "phase-10"
    fake_stdout = io.StringIO()
    fake_runners = {
        "integrity": lambda root_dir, tag: (
            StageOutcome(
                "integrity.agree",
                "PASS",
                "Fake integrity agree",
                data={"agree": True, "version": "1.0.0"},
            ),
            {"agree": True, "version": "1.0.0"},
        ),
        "extra_probe": lambda: (
            StageOutcome(
                "optional_extra_probe.message_has_install_hint",
                "PASS",
                "Hint found",
                data={"message_has_install_hint": True},
            ),
            {"message_has_install_hint": True},
        ),
        "wheel": lambda root_dir: (
            StageOutcome(
                "wheel.provides_extra",
                "PASS",
                "Extras verified",
                data={"has_required_extras": True, "provides_extra": ["mcp", "ttic", "all"]},
            ),
            {"has_required_extras": True, "provides_extra": ["mcp", "ttic", "all"]},
        ),
        "workflow": lambda root_dir: (
            StageOutcome(
                "workflow.replay_equivalent",
                "PASS",
                "Workflow verified",
                data={"replay_equivalent": True},
            ),
            {"replay_equivalent": True},
        ),
        "publish": lambda: [
            StageOutcome(
                "publish.publish-testpypi",
                "ENVIRONMENT_LIMITED",
                "Blocked",
                data={"concern_ref": "642e03f9"},
            ),
            StageOutcome(
                "publish.github-release",
                "ENVIRONMENT_LIMITED",
                "Blocked",
                data={"concern_ref": "642e03f9"},
            ),
            StageOutcome(
                "publish.post-publish-smoke",
                "ENVIRONMENT_LIMITED",
                "Blocked",
                data={"concern_ref": "642e03f9"},
            ),
            StageOutcome(
                "publish.tag-push",
                "ENVIRONMENT_LIMITED",
                "Blocked",
                data={"concern_ref": "642e03f9"},
            ),
        ],
    }
    # Act
    exit_code = main(
        argv=["--artifacts-dir", str(artifacts_dir), "--root-dir", str(temp_dir)],
        stdout=fake_stdout,
        runner_overrides=fake_runners,
        root_dir=temp_dir,
    )
    # Assert
    assert exit_code == 0
    assert (artifacts_dir / "release-proof.json").exists()
    assert (artifacts_dir / "release-proof.txt").exists()
    parsed = json.loads((artifacts_dir / "release-proof.json").read_text(encoding="utf-8"))
    assert parsed["integrity"]["agree"] is True
    assert parsed["optional_extra_probe"]["message_has_install_hint"] is True
    assert "[ PASS ] integrity.agree" in fake_stdout.getvalue()
    assert "[ PASS ] optional_extra_probe.message_has_install_hint" in fake_stdout.getvalue()


def test_ft_10_4_3_workflow_replay_equivalent(tmp_path: Path) -> None:
    # Arrange
    temp_dir = tmp_path
    artifacts_dir = temp_dir / "artifacts" / "phase-10"
    fake_stdout = io.StringIO()
    fake_runners = {
        # PROVABLY-WRONG-TEST AMENDMENT (Phase 10 Sprint 4 Task 5 recovery):
        # the red-phase version stubbed only "workflow" yet asserted exit 0.
        # The real integrity stage (ReleaseIntegrityCheck on an empty tmp_path
        # with no pyproject.toml -> agree=False -> FAIL) and the real wheel
        # stage (no dist/pyproject -> FAIL TT-014) honestly FAIL, so main
        # correctly returned 1 per AC-10.4.5-10 (exit 0 iff no FAIL), proven by
        # "assert 1 == 0" at line 187. Stubbing integrity+wheel isolates the
        # workflow stage under test, mirroring FT-10.4.2's override pattern.
        "integrity": lambda root_dir, tag: (
            StageOutcome(
                "integrity.agree",
                "PASS",
                "Fake integrity agree",
                data={"agree": True, "version": "1.0.0"},
            ),
            {"agree": True, "version": "1.0.0"},
        ),
        "wheel": lambda root_dir: (
            StageOutcome(
                "wheel.provides_extra",
                "PASS",
                "Extras verified",
                data={"has_required_extras": True, "provides_extra": ["mcp", "ttic", "all"]},
            ),
            {"has_required_extras": True, "provides_extra": ["mcp", "ttic", "all"]},
        ),
        "workflow": lambda root_dir: (
            StageOutcome(
                "workflow.replay_equivalent",
                "PASS",
                "Headless replay equivalence confirmed",
                data={"replay_equivalent": True, "run_id": "run-wf-001"},
            ),
            {"replay_equivalent": True, "run_id": "run-wf-001"},
        ),
    }
    # Act
    exit_code = main(
        argv=["--artifacts-dir", str(artifacts_dir), "--root-dir", str(temp_dir)],
        stdout=fake_stdout,
        runner_overrides=fake_runners,
        root_dir=temp_dir,
    )
    # Assert
    assert exit_code == 0
    parsed = json.loads((artifacts_dir / "release-proof.json").read_text(encoding="utf-8"))
    assert parsed["workflow"]["replay_equivalent"] is True
    assert "[ PASS ] workflow.replay_equivalent" in fake_stdout.getvalue()


def test_ft_10_4_4_tag_mismatch_refusal(tmp_path: Path) -> None:
    # Arrange
    temp_dir = tmp_path
    artifacts_dir = temp_dir / "artifacts" / "phase-10"
    fake_stdout = io.StringIO()
    fake_runners = {
        "integrity": lambda root_dir, tag: (
            StageOutcome(
                "integrity.agree",
                "FAIL",
                "Tag mismatch: expected v1.0.0 got " + str(tag),
                error_code="TT-080",
                data={"agree": False, "mismatches": ["tag mismatch"]},
            ),
            {"agree": False, "mismatches": ["tag mismatch"]},
        ),
    }
    # Act
    exit_code = main(
        argv=[
            "--tag",
            "v999.0.0",
            "--artifacts-dir",
            str(artifacts_dir),
            "--root-dir",
            str(temp_dir),
        ],
        stdout=fake_stdout,
        runner_overrides=fake_runners,
        root_dir=temp_dir,
    )
    # Assert
    assert exit_code == 1
    parsed = json.loads((artifacts_dir / "release-proof.json").read_text(encoding="utf-8"))
    assert parsed["exit_code"] == 1
    assert parsed["verdicts"]["integrity.agree"] == "FAIL"
    assert "[ FAIL ] integrity.agree" in fake_stdout.getvalue()
    assert "TT-080" in fake_stdout.getvalue()


def test_wheel_provides_extra_superset(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "pyproject.toml").write_text(
        '[tool.poetry.extras]\nmcp = ["mcp"]\nttic = ["websockets"]\nall = ["mcp", "websockets"]\n',
        encoding="utf-8",
    )
    # Act
    outcome, data = run_wheel_stage(root_dir=tmp_path)
    # Assert
    assert outcome.status == "PASS"
    assert data["has_required_extras"] is True
    assert {"mcp", "ttic", "all"} <= set(data["provides_extra"])


def test_optional_extra_probe_install_hint() -> None:
    # Arrange
    # Act
    outcome, data = run_extra_probe_stage()
    # Assert
    assert outcome.status == "PASS"
    assert data["message_has_install_hint"] is True
    assert "install" in data.get("sample_hint", "").lower()


def test_publish_stages_environment_limited_concern() -> None:
    # Arrange
    expected = {
        "publish.publish-testpypi",
        "publish.github-release",
        "publish.post-publish-smoke",
        "publish.tag-push",
    }
    # Act
    outcomes = run_publish_stages()
    # Assert
    assert len(outcomes) == 4
    assert all(o.status == "ENVIRONMENT_LIMITED" for o in outcomes)
    assert all(o.data["concern_ref"] == "642e03f9" for o in outcomes)
    assert {o.name for o in outcomes} == expected


def test_exit_code_zero_when_no_fail(tmp_path: Path) -> None:
    # Arrange
    fake_stdout = io.StringIO()
    fake_runners = {
        "integrity": lambda root_dir, tag: (StageOutcome("integrity.agree", "PASS", "ok"), {}),
        "wheel": lambda root_dir: (StageOutcome("wheel.provides_extra", "PASS", "ok"), {}),
        "extra_probe": lambda: (
            StageOutcome("optional_extra_probe.message_has_install_hint", "PASS", "ok"),
            {},
        ),
        "workflow": lambda root_dir: (StageOutcome("workflow.replay_equivalent", "PASS", "ok"), {}),
        "publish": lambda: [
            StageOutcome(
                "publish.test", "ENVIRONMENT_LIMITED", "blocked", data={"concern_ref": "642e03f9"}
            )
        ],
    }
    # Act
    exit_code = main(
        argv=["--artifacts-dir", str(tmp_path / "artifacts"), "--root-dir", str(tmp_path)],
        stdout=fake_stdout,
        runner_overrides=fake_runners,
        root_dir=tmp_path,
    )
    # Assert
    assert exit_code == 0
    assert "SUCCESS (exit 0)" in fake_stdout.getvalue()
