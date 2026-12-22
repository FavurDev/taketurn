"""Headless unit tests for scripts.subsuite6 (Phase 5 Sprint 2 Task 4, ADR-507)."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts import subsuite6 as s6

_FIXED_NOW = "2026-12-19T00:00:00Z"
_DEMO_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT = Path(__file__).resolve().parents[5]
_DRIVER_PATH = _DEMO_ROOT / "scripts" / "subsuite6.py"
_GUARD_PATH = _REPO_ROOT / "tests" / "gate" / "nested_pytest_guard.py"

_MOD_DOUBLE_MERGE = "tests.generated.test_regress_double_merge"
_MOD_UNDO_SCORE = "tests.generated.test_regress_undo_score"
_MOD_ACHIEVEMENT = "tests.generated.test_regress_achievement"

_TEST_DOUBLE_MERGE = "test_regression_run_3ffdc236b20c9ea4"
_TEST_UNDO_SCORE = "test_regression_run_70769f9f8d982830"
_TEST_ACHIEVEMENT = "test_regression_run_0f00a85ff9839118"


@dataclass(frozen=True)
class FakePytestResponse:
    """Configured response for one build in FakeRunner."""

    exit_code: int
    junit_xml: str | None = None
    stdout: str = ""
    stderr: str = ""


class FakeRunner:
    """Fake pytest subprocess runner writing synthetic junit XML to --junitxml."""

    def __init__(self, responses: dict[str, FakePytestResponse]) -> None:
        self.responses = dict(responses)
        self.calls: list[list[str]] = []
        self.builds_run: list[str] = []

    def run_pytest(self, argv: Sequence[str], cwd: Path) -> s6.CommandOutcome:
        """Record argv, write synthetic junit XML if configured, and return CommandOutcome."""
        argv_list = list(argv)
        self.calls.append(argv_list)
        build_id = _arg_value(argv_list, "--build")
        self.builds_run.append(build_id)
        junit_target = _arg_value(argv_list, "--junitxml")
        response = self.responses[build_id]
        if response.junit_xml is not None and junit_target:
            junit_path = Path(junit_target)
            junit_path.parent.mkdir(parents=True, exist_ok=True)
            junit_path.write_text(response.junit_xml, encoding="utf-8")
        return s6.CommandOutcome(
            exit_code=response.exit_code,
            stdout=response.stdout,
            stderr=response.stderr,
        )


class FakeGit:
    """Fake git runner returning queued CommandOutcome values."""

    def __init__(self, outcomes: Sequence[s6.CommandOutcome] | None = None) -> None:
        self._queue: list[s6.CommandOutcome] = list(outcomes or ())
        self.calls: list[list[str]] = []

    def run_git(self, argv: Sequence[str], cwd: Path) -> s6.CommandOutcome:
        """Record argv and pop the next queued CommandOutcome (default clean)."""
        self.calls.append(list(argv))
        if self._queue:
            return self._queue.pop(0)
        return s6.CommandOutcome(exit_code=0, stdout="", stderr="")


def _arg_value(argv: Sequence[str], flag: str) -> str:
    """Return the value immediately following flag in argv, or empty string."""
    for idx, token in enumerate(argv):
        if token == flag and idx + 1 < len(argv):
            return argv[idx + 1]
    return ""


def make_package(tmp_path: Path, name: str) -> Path:
    """Create a synthetic retained run package directory under tmp_path."""
    pkg = tmp_path / "packages" / name
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "run.json").write_text('{"schema": "taketurn/run/1"}\n', encoding="utf-8")
    (pkg / "steps.jsonl").write_text('{"step": 0}\n', encoding="utf-8")
    return pkg


def make_junit(
    cases: Sequence[tuple[str, str, str, str | None, str | None]],
    *,
    build_id: str = "shipped",
    failure_message: str = "Expectation failed at step 3",
) -> str:
    """Build a synthetic pytest junit XML string.

    Each entry in cases is (classname, name, outcome, run_id, package_path).
    """
    testsuites = ET.Element("testsuites", {"name": "pytest tests"})
    failures = sum(1 for c in cases if c[2] == "failed")
    errors = sum(1 for c in cases if c[2] == "error")
    skipped = sum(1 for c in cases if c[2] == "skipped")
    suite = ET.SubElement(
        testsuites,
        "testsuite",
        {
            "name": "pytest",
            "tests": str(len(cases)),
            "failures": str(failures),
            "errors": str(errors),
            "skipped": str(skipped),
        },
    )
    for classname, name, outcome, run_id, package_path in cases:
        tc = ET.SubElement(suite, "testcase", {"classname": classname, "name": name})
        if outcome == "failed":
            fail_el = ET.SubElement(tc, "failure", {"message": failure_message})
            fail_el.text = failure_message
        elif outcome == "error":
            err_el = ET.SubElement(tc, "error", {"message": failure_message})
            err_el.text = failure_message
        elif outcome == "skipped":
            ET.SubElement(tc, "skipped")
        if run_id is not None or package_path is not None:
            props = ET.SubElement(tc, "properties")
            if run_id is not None:
                ET.SubElement(props, "property", {"name": "run_id", "value": run_id})
            ET.SubElement(props, "property", {"name": "build_id", "value": build_id})
            if package_path is not None:
                ET.SubElement(props, "property", {"name": "package_path", "value": package_path})
    return '<?xml version="1.0" encoding="utf-8"?>' + ET.tostring(testsuites, encoding="unicode")


def _make_passing_matrix_responses(tmp_path: Path) -> dict[str, FakePytestResponse]:
    """Build a standard passing matrix: shipped all-pass, each patch fails on its target."""
    pkg_s1 = make_package(tmp_path, "shipped_1")
    pkg_s2 = make_package(tmp_path, "shipped_2")
    pkg_s3 = make_package(tmp_path, "shipped_3")
    pkg_p1 = make_package(tmp_path, "patch_1_fail")
    pkg_p2 = make_package(tmp_path, "patch_2_fail")
    pkg_p3 = make_package(tmp_path, "patch_3_fail")

    shipped_xml = make_junit(
        [
            (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "passed", "run_s1", str(pkg_s1)),
            (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "passed", "run_s2", str(pkg_s2)),
            (_MOD_ACHIEVEMENT, _TEST_ACHIEVEMENT, "passed", "run_s3", str(pkg_s3)),
        ],
        build_id="shipped",
    )
    patch1_xml = make_junit(
        [
            (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "failed", "run_p1", str(pkg_p1)),
            (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "passed", "run_p1_ok1", str(pkg_s2)),
            (_MOD_ACHIEVEMENT, _TEST_ACHIEVEMENT, "passed", "run_p1_ok2", str(pkg_s3)),
        ],
        build_id="patch-1",
    )
    patch2_xml = make_junit(
        [
            (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "passed", "run_p2_ok1", str(pkg_s1)),
            (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "failed", "run_p2", str(pkg_p2)),
            (_MOD_ACHIEVEMENT, _TEST_ACHIEVEMENT, "passed", "run_p2_ok2", str(pkg_s3)),
        ],
        build_id="patch-2",
    )
    patch3_xml = make_junit(
        [
            (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "passed", "run_p3_ok1", str(pkg_s1)),
            (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "passed", "run_p3_ok2", str(pkg_s2)),
            (_MOD_ACHIEVEMENT, _TEST_ACHIEVEMENT, "failed", "run_p3", str(pkg_p3)),
        ],
        build_id="patch-3",
    )
    return {
        "shipped": FakePytestResponse(exit_code=0, junit_xml=shipped_xml),
        "patch-1": FakePytestResponse(exit_code=1, junit_xml=patch1_xml),
        "patch-2": FakePytestResponse(exit_code=1, junit_xml=patch2_xml),
        "patch-3": FakePytestResponse(exit_code=1, junit_xml=patch3_xml),
    }


def run_driver(
    tmp_path: Path,
    fake_pytest: FakeRunner,
    fake_git: FakeGit,
    *,
    builds: str = "shipped,patch-1,patch-2,patch-3",
    known_secrets: Sequence[str] = (),
) -> tuple[int, str, str, dict[str, Any] | None]:
    """Run scripts.subsuite6.main with injected fakes and return exit, streams, and report."""
    out = io.StringIO()
    err = io.StringIO()
    evidence_dir = tmp_path / "evidence"
    exit_code = s6.main(
        argv=[
            "--platform",
            "windows",
            "--builds",
            builds,
            "--evidence-dir",
            str(evidence_dir),
            "--repo-root",
            str(tmp_path),
        ],
        run_pytest=fake_pytest.run_pytest,
        run_git=fake_git.run_git,
        now=lambda: _FIXED_NOW,
        stdout=out,
        stderr=err,
        known_secrets=known_secrets,
    )
    report_path = evidence_dir / "subsuite6-report.json"
    report_dict = (
        json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else None
    )
    return exit_code, out.getvalue(), err.getvalue(), report_dict


# ---------------------------------------------------------------------------
# Group A — verdict pass (AC-1, AC-2)
# ---------------------------------------------------------------------------


def test_a1_shipped_all_pass_and_each_patch_fails_with_package_returns_pass(
    tmp_path: Path,
) -> None:
    """TEST A1: shipped all-pass + one failure per patch with existing packages -> pass, exit 0."""
    # Arrange
    fake_pytest = FakeRunner(_make_passing_matrix_responses(tmp_path))
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 0
    assert stdout_text.strip().splitlines()[-1] == "SUBSUITE6=pass"
    assert report is not None
    assert report["verdict"] == "pass"
    assert report["reasons"] == []
    shipped_tests = report["builds"]["shipped"]["tests"]
    assert len(shipped_tests) == 3
    assert all(t["outcome"] == "passed" for t in shipped_tests)
    for patch_id in ("patch-1", "patch-2", "patch-3"):
        failing = [t for t in report["builds"][patch_id]["tests"] if t["outcome"] == "failed"]
        assert len(failing) >= 1
        assert failing[0]["run_id"] is not None
        assert len(failing[0]["package_listing"]) > 0
    assert report["shipped_tree_clean"]["before"] is True
    assert report["shipped_tree_clean"]["after_each"] == {
        "patch-1": True,
        "patch-2": True,
        "patch-3": True,
    }


def test_a2_report_json_schema_and_markdown_fields(tmp_path: Path) -> None:
    """TEST A2: report JSON carries schema, required fields, design_target_failed, and markdown."""
    # Arrange
    fake_pytest = FakeRunner(_make_passing_matrix_responses(tmp_path))
    fake_git = FakeGit()

    # Act
    exit_code, _stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 0
    assert report is not None
    assert report["schema"] == "taketurn-demo/subsuite6/1"
    assert report["platform"] == "windows"
    assert report["started_utc"] == _FIXED_NOW
    for key in ("platform", "started_utc", "shipped_tree_clean", "builds", "verdict", "reasons"):
        assert key in report
    sha = report["builds"]["patch-1"]["patch_sha256"]
    assert sha is None or (isinstance(sha, str) and len(sha) == 64)
    assert report["builds"]["shipped"]["design_target_failed"] is False
    for patch_id in ("patch-1", "patch-2", "patch-3"):
        assert report["builds"][patch_id]["design_target_failed"] is True
    md_path = tmp_path / "evidence" / "subsuite6-report.md"
    assert md_path.is_file()
    md_text = md_path.read_text(encoding="utf-8")
    assert "# Sub-suite 6 report" in md_text
    assert "verdict: pass" in md_text


# ---------------------------------------------------------------------------
# Group B — verdict fail, exit 1 (AC-4)
# ---------------------------------------------------------------------------


def test_b1_shipped_failure_returns_fail_exit_1_and_lists_outcomes(tmp_path: Path) -> None:
    """TEST B1: shipped build has a failing test -> verdict fail, exit 1, every outcome listed."""
    # Arrange
    responses = _make_passing_matrix_responses(tmp_path)
    pkg_fail = make_package(tmp_path, "shipped_fail")
    responses["shipped"] = FakePytestResponse(
        exit_code=1,
        junit_xml=make_junit(
            [
                (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "failed", "run_sf1", str(pkg_fail)),
                (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "passed", "run_s2", str(pkg_fail)),
                (_MOD_ACHIEVEMENT, _TEST_ACHIEVEMENT, "passed", "run_s3", str(pkg_fail)),
            ],
            build_id="shipped",
        ),
    )
    fake_pytest = FakeRunner(responses)
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 1
    assert stdout_text.strip().splitlines()[-1] == "SUBSUITE6=fail"
    assert report is not None
    assert report["verdict"] == "fail"
    expected_nodeid = f"{_MOD_DOUBLE_MERGE}::{_TEST_DOUBLE_MERGE}"
    assert any(expected_nodeid in reason for reason in report["reasons"])
    assert f"FAIL {expected_nodeid}" in stdout_text
    assert len([ln for ln in stdout_text.splitlines() if ln.startswith("BUILD=")]) == 4
    assert "REASONS:" in stdout_text


def test_b2_patch_with_zero_failures_returns_fail_exit_1(tmp_path: Path) -> None:
    """TEST B2: a patch has zero failing tests -> verdict fail, exit 1, all outcomes listed."""
    # Arrange
    responses = _make_passing_matrix_responses(tmp_path)
    pkg_ok = make_package(tmp_path, "patch1_all_pass")
    responses["patch-1"] = FakePytestResponse(
        exit_code=0,
        junit_xml=make_junit(
            [
                (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "passed", "run_p1_1", str(pkg_ok)),
                (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "passed", "run_p1_2", str(pkg_ok)),
                (_MOD_ACHIEVEMENT, _TEST_ACHIEVEMENT, "passed", "run_p1_3", str(pkg_ok)),
            ],
            build_id="patch-1",
        ),
    )
    fake_pytest = FakeRunner(responses)
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 1
    assert stdout_text.strip().splitlines()[-1] == "SUBSUITE6=fail"
    assert report is not None
    assert report["verdict"] == "fail"
    assert any("patch-1" in r and "no failing test" in r for r in report["reasons"])
    assert len(report["builds"]["patch-1"]["tests"]) == 3
    assert all(t["outcome"] == "passed" for t in report["builds"]["patch-1"]["tests"])


def test_b3_failing_test_with_missing_package_does_not_count(tmp_path: Path) -> None:
    """TEST B3: failing test whose package directory is missing does not count toward its patch."""
    # Arrange
    responses = _make_passing_matrix_responses(tmp_path)
    missing_pkg = tmp_path / "packages" / "does_not_exist"
    pkg_ok = make_package(tmp_path, "patch1_ok")
    responses["patch-1"] = FakePytestResponse(
        exit_code=1,
        junit_xml=make_junit(
            [
                (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "failed", "run_p1_miss", str(missing_pkg)),
                (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "passed", "run_p1_2", str(pkg_ok)),
                (_MOD_ACHIEVEMENT, _TEST_ACHIEVEMENT, "passed", "run_p1_3", str(pkg_ok)),
            ],
            build_id="patch-1",
        ),
    )
    fake_pytest = FakeRunner(responses)
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 1
    assert stdout_text.strip().splitlines()[-1] == "SUBSUITE6=fail"
    assert report is not None
    assert report["verdict"] == "fail"
    patch1_fail = next(t for t in report["builds"]["patch-1"]["tests"] if t["outcome"] == "failed")
    assert patch1_fail["package_listing"] == []
    assert report["builds"]["patch-1"]["design_target_failed"] is False
    assert any("patch-1" in r and "package" in r.lower() for r in report["reasons"])


def test_b4_shipped_zero_tests_returns_fail_exit_1(tmp_path: Path) -> None:
    """TEST B4: shipped build reports zero tests -> verdict fail, exit 1."""
    # Arrange
    responses = _make_passing_matrix_responses(tmp_path)
    responses["shipped"] = FakePytestResponse(
        exit_code=0,
        junit_xml=make_junit([], build_id="shipped"),
    )
    fake_pytest = FakeRunner(responses)
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 1
    assert stdout_text.strip().splitlines()[-1] == "SUBSUITE6=fail"
    assert report is not None
    assert report["builds"]["shipped"]["tests"] == []
    assert any("shipped build reported no tests" in r for r in report["reasons"])


# ---------------------------------------------------------------------------
# Group C — shipped-tree guard, exit 3 (AC-3, AC-5)
# ---------------------------------------------------------------------------


def test_c1_dirty_shipped_tree_before_matrix_exits_3_naming_files(tmp_path: Path) -> None:
    """TEST C1: non-empty shipped-tree status before any run -> exit 3 naming the files."""
    # Arrange
    fake_pytest = FakeRunner(_make_passing_matrix_responses(tmp_path))
    fake_git = FakeGit(
        outcomes=[
            s6.CommandOutcome(
                exit_code=0,
                stdout=" M demos/2048game/src/game/board.py\n?? demos/2048game/src/game/new.py\n",
                stderr="",
            )
        ]
    )

    # Act
    exit_code, stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 3
    assert "SHIPPED_TREE_DIRTY=" in stdout_text
    assert "demos/2048game/src/game/board.py" in stdout_text
    assert "demos/2048game/src/game/new.py" in stdout_text
    assert "SUBSUITE6=fail" in stdout_text
    assert fake_pytest.calls == []
    assert report is not None
    assert report["shipped_tree_clean"]["before"] is False
    assert report["verdict"] == "fail"


def test_c2_dirty_shipped_tree_after_patched_run_exits_3_immediately(tmp_path: Path) -> None:
    """TEST C2: shipped-tree becomes dirty after patch-2 -> exit 3 immediately, patch-3 not run."""
    # Arrange
    fake_pytest = FakeRunner(_make_passing_matrix_responses(tmp_path))
    fake_git = FakeGit(
        outcomes=[
            s6.CommandOutcome(exit_code=0, stdout="", stderr=""),  # before matrix
            s6.CommandOutcome(exit_code=0, stdout="", stderr=""),  # after patch-1
            s6.CommandOutcome(
                exit_code=0,
                stdout=" M demos/2048game/src/game/board.py\n",
                stderr="",
            ),  # after patch-2
        ]
    )

    # Act
    exit_code, stdout_text, _stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 3
    assert "demos/2048game/src/game/board.py" in stdout_text
    assert fake_pytest.builds_run == ["shipped", "patch-1", "patch-2"]
    assert report is not None
    assert report["shipped_tree_clean"]["after_each"]["patch-2"] is False
    assert any("demos/2048game/src/game/board.py" in r for r in report["reasons"])


def test_c3_git_nonzero_exit_returns_exit_2(tmp_path: Path) -> None:
    """TEST C3: git exits non-zero -> exit 2 with git_failed on stderr."""
    # Arrange
    fake_pytest = FakeRunner(_make_passing_matrix_responses(tmp_path))
    fake_git = FakeGit(
        outcomes=[s6.CommandOutcome(exit_code=127, stdout="", stderr="git not found")]
    )

    # Act
    exit_code, stdout_text, stderr_text, _report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 2
    assert "git_failed" in stderr_text
    assert "SUBSUITE6=" not in stdout_text
    assert fake_pytest.calls == []


# ---------------------------------------------------------------------------
# Group D — setup errors, exit 2
# ---------------------------------------------------------------------------


def test_d1_pytest_exit_4_returns_exit_2(tmp_path: Path) -> None:
    """TEST D1: pytest exit 4 -> exit 2 with pytest_exit_4 on stderr and no report."""
    # Arrange
    responses = _make_passing_matrix_responses(tmp_path)
    responses["shipped"] = FakePytestResponse(
        exit_code=4,
        junit_xml=None,
        stderr="ERROR: usage error",
    )
    fake_pytest = FakeRunner(responses)
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, stderr_text, report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 2
    assert "pytest_exit_4" in stderr_text
    assert "SUBSUITE6=" not in stdout_text
    assert report is None


def test_d2_missing_junit_file_after_pytest_exit_1_returns_exit_2(tmp_path: Path) -> None:
    """TEST D2: missing junit file after pytest exit 1 -> exit 2 with junit_missing on stderr."""
    # Arrange
    responses = _make_passing_matrix_responses(tmp_path)
    responses["shipped"] = FakePytestResponse(exit_code=1, junit_xml=None)
    fake_pytest = FakeRunner(responses)
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, stderr_text, _report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 2
    assert "junit_missing" in stderr_text
    assert "SUBSUITE6=" not in stdout_text


def test_d3_malformed_junit_xml_returns_exit_2(tmp_path: Path) -> None:
    """TEST D3: malformed junit XML -> exit 2 with junit_parse_failed on stderr."""
    # Arrange
    responses = _make_passing_matrix_responses(tmp_path)
    responses["shipped"] = FakePytestResponse(exit_code=0, junit_xml="<not-xml")
    fake_pytest = FakeRunner(responses)
    fake_git = FakeGit()

    # Act
    exit_code, stdout_text, stderr_text, _report = run_driver(tmp_path, fake_pytest, fake_git)

    # Assert
    assert exit_code == 2
    assert "junit_parse_failed" in stderr_text
    assert "SUBSUITE6=" not in stdout_text


def test_d4_unknown_build_id_returns_exit_2(tmp_path: Path) -> None:
    """TEST D4: unknown build id in --builds -> exit 2 before any runner is invoked."""
    # Arrange
    fake_pytest = FakeRunner(_make_passing_matrix_responses(tmp_path))
    fake_git = FakeGit()

    # Act
    exit_code, _stdout_text, stderr_text, _report = run_driver(
        tmp_path,
        fake_pytest,
        fake_git,
        builds="shipped,patch-9",
    )

    # Assert
    assert exit_code == 2
    assert "invalid_builds" in stderr_text
    assert fake_pytest.calls == []
    assert fake_git.calls == []


# ---------------------------------------------------------------------------
# Group E — junit parsing and redaction
# ---------------------------------------------------------------------------


def test_e1_parse_junit_extracts_properties_and_outcomes(tmp_path: Path) -> None:
    """TEST E1: parse_junit extracts passed/failed outcomes, run_id, package_path, and message."""
    # Arrange
    pkg = make_package(tmp_path, "e1_pkg")
    xml_text = make_junit(
        [
            (_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "passed", "run_abc", str(pkg)),
            (_MOD_UNDO_SCORE, _TEST_UNDO_SCORE, "failed", "run_def", str(pkg)),
        ],
        build_id="patch-1",
        failure_message="Expectation failed at step 3",
    )
    junit_path = tmp_path / "e1.xml"
    junit_path.write_text(xml_text, encoding="utf-8")

    # Act
    outcomes = s6.parse_junit(junit_path, known_secrets=())

    # Assert
    assert len(outcomes) == 2
    assert outcomes[0].outcome == "passed"
    assert outcomes[0].run_id == "run_abc"
    assert outcomes[0].package_path == str(pkg)
    assert outcomes[0].failing_assertion is None
    assert outcomes[1].outcome == "failed"
    assert outcomes[1].failing_assertion is not None
    assert outcomes[1].failing_assertion.startswith("Expectation failed at step 3")


def test_e2_failing_assertion_text_is_redacted(tmp_path: Path) -> None:
    """TEST E2: known secret literal in junit failure message is redacted."""
    # Arrange
    secret = "SECRET-TOKEN-123456"
    xml_text = make_junit(
        [(_MOD_DOUBLE_MERGE, _TEST_DOUBLE_MERGE, "failed", "run_sec", None)],
        build_id="patch-1",
        failure_message=f"AssertionError: token={secret} leaked",
    )
    junit_path = tmp_path / "e2.xml"
    junit_path.write_text(xml_text, encoding="utf-8")

    # Act
    outcomes = s6.parse_junit(junit_path, known_secrets=(secret,))

    # Assert
    assert len(outcomes) == 1
    assert outcomes[0].failing_assertion is not None
    assert len(outcomes[0].failing_assertion) > 0
    assert secret not in outcomes[0].failing_assertion


def test_e3_testcase_with_no_properties_and_no_failure_element(tmp_path: Path) -> None:
    """TEST E3: bare testcase element parses as passed with None properties."""
    # Arrange
    xml_text = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuites><testsuite name="pytest" tests="1">'
        f'<testcase classname="{_MOD_DOUBLE_MERGE}" name="test_regression_run_abc" />'
        "</testsuite></testsuites>"
    )
    junit_path = tmp_path / "e3.xml"
    junit_path.write_text(xml_text, encoding="utf-8")

    # Act
    outcomes = s6.parse_junit(junit_path, known_secrets=())

    # Assert
    assert len(outcomes) == 1
    assert outcomes[0].nodeid == f"{_MOD_DOUBLE_MERGE}::test_regression_run_abc"
    assert outcomes[0].outcome == "passed"
    assert outcomes[0].run_id is None
    assert outcomes[0].package_path is None
    assert outcomes[0].package_exists is False
    assert outcomes[0].failing_assertion is None


# ---------------------------------------------------------------------------
# Group F — TD-604 no in-process pytest & no writes under tests/generated
# ---------------------------------------------------------------------------


def _load_nested_pytest_scanner() -> Any:
    """Load scan_source_for_nested_pytest from repo-root tests/gate/nested_pytest_guard.py."""
    spec = importlib.util.spec_from_file_location("nested_pytest_guard", _GUARD_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.scan_source_for_nested_pytest


def test_f1_driver_source_contains_no_in_process_pytest_invocation() -> None:
    """TEST F1: scripts/subsuite6.py passes TD-604 nested-pytest guard and never imports pytest."""
    # Arrange
    source = _DRIVER_PATH.read_text(encoding="utf-8")
    scan_source = _load_nested_pytest_scanner()

    # Act
    guard_violations = scan_source(source)
    tree = ast.parse(source)
    pytest_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "pytest" or alias.name.startswith("pytest."):
                    pytest_imports.append(alias.name)
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module
            and (node.module == "pytest" or node.module.startswith("pytest."))
        ):
            pytest_imports.append(node.module)

    # Assert
    assert guard_violations == [], f"TD-604 violations: {guard_violations}"
    assert pytest_imports == [], f"Forbidden in-process pytest import: {pytest_imports}"


def test_f2_driver_source_never_writes_under_tests_generated() -> None:
    """TEST F2: scripts/subsuite6.py never writes to any path under tests/generated."""
    # Arrange
    source = _DRIVER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    write_methods = {"write_text", "write_bytes", "mkdir", "unlink", "replace", "rename"}

    # Act
    write_violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            call_src = ast.unparse(node)
            if "tests/generated" not in call_src:
                continue
            if (isinstance(func, ast.Attribute) and func.attr in write_methods) or (
                isinstance(func, ast.Name) and func.id == "open"
            ):
                write_violations.append(call_src)

    # Assert
    assert write_violations == [], f"Forbidden write targeting tests/generated: {write_violations}"


# ---------------------------------------------------------------------------
# Group G — helper units
# ---------------------------------------------------------------------------


def test_g1_list_package_reports_existence_and_normalised_listing(tmp_path: Path) -> None:
    """TEST G1: list_package returns sorted posix paths for dirs and (False, ()) otherwise."""
    # Arrange
    pkg = tmp_path / "pkg"
    (pkg / "steps").mkdir(parents=True)
    (pkg / "run.json").write_text("{}\n", encoding="utf-8")
    (pkg / "steps" / "step-0.json").write_text("{}\n", encoding="utf-8")
    plain_file = tmp_path / "not_a_dir.txt"
    plain_file.write_text("hi\n", encoding="utf-8")

    # Act
    exists, listing = s6.list_package(str(pkg))
    missing_exists, missing_listing = s6.list_package(str(tmp_path / "missing"))
    file_exists, file_listing = s6.list_package(str(plain_file))
    none_exists, none_listing = s6.list_package(None)

    # Assert
    assert exists is True
    assert listing == ("run.json", "steps/step-0.json")
    assert (missing_exists, missing_listing) == (False, ())
    assert (file_exists, file_listing) == (False, ())
    assert (none_exists, none_listing) == (False, ())


def test_g2_compute_patch_sha256_returns_none_for_shipped_and_hex_for_patch(
    tmp_path: Path,
) -> None:
    """TEST G2: compute_patch_sha256 returns None for shipped/unknown and sha256 hex for patch."""
    # Arrange
    diff_bytes = b"--- a/src/game/board.py\n+++ b/src/game/board.py\n"
    diff_path = tmp_path / "01-double-merge.diff"
    diff_path.write_bytes(diff_bytes)
    expected_sha = hashlib.sha256(diff_bytes).hexdigest()

    # Act
    shipped_sha = s6.compute_patch_sha256("shipped", tmp_path)
    patch1_sha = s6.compute_patch_sha256("patch-1", tmp_path)
    unknown_sha = s6.compute_patch_sha256("patch-99", tmp_path)

    # Assert
    assert shipped_sha is None
    assert patch1_sha == expected_sha
    assert len(patch1_sha) == 64
    assert unknown_sha is None


def test_g3_design_target_modules_maps_each_patch_to_scenario_module() -> None:
    """TEST G3: design_target_modules maps patch-1/2/3 to their canonical generated stems."""
    # Arrange / Act
    mapping = s6.design_target_modules()

    # Assert
    assert set(mapping) == {"patch-1", "patch-2", "patch-3"}
    assert mapping["patch-1"] == "test_regress_double_merge"
    assert mapping["patch-2"] == "test_regress_undo_score"
    assert mapping["patch-3"] == "test_regress_achievement"


def test_g4_evaluate_verdict_returns_pass_for_clean_matrix() -> None:
    """TEST G4: evaluate_verdict returns ('pass', ()) when shipped passes and all patches catch."""
    # Arrange
    builds = {
        "shipped": s6.BuildResult(
            build_id="shipped",
            exit_code=0,
            junit_path="shipped.xml",
            tests=(
                s6.TestOutcome(
                    f"{_MOD_DOUBLE_MERGE}::{_TEST_DOUBLE_MERGE}",
                    "passed",
                    "run_s1",
                    None,
                    (),
                    False,
                    None,
                ),
            ),
            tree_clean_after=None,
            patch_sha256=None,
        ),
        "patch-1": s6.BuildResult(
            build_id="patch-1",
            exit_code=1,
            junit_path="patch-1.xml",
            tests=(
                s6.TestOutcome(
                    f"{_MOD_DOUBLE_MERGE}::{_TEST_DOUBLE_MERGE}",
                    "failed",
                    "run_p1",
                    "/pkg/p1",
                    ("run.json",),
                    True,
                    "failed",
                ),
            ),
            tree_clean_after=True,
            patch_sha256="a" * 64,
        ),
        "patch-2": s6.BuildResult(
            build_id="patch-2",
            exit_code=1,
            junit_path="patch-2.xml",
            tests=(
                s6.TestOutcome(
                    f"{_MOD_UNDO_SCORE}::{_TEST_UNDO_SCORE}",
                    "failed",
                    "run_p2",
                    "/pkg/p2",
                    ("run.json",),
                    True,
                    "failed",
                ),
            ),
            tree_clean_after=True,
            patch_sha256="b" * 64,
        ),
        "patch-3": s6.BuildResult(
            build_id="patch-3",
            exit_code=1,
            junit_path="patch-3.xml",
            tests=(
                s6.TestOutcome(
                    f"{_MOD_ACHIEVEMENT}::{_TEST_ACHIEVEMENT}",
                    "failed",
                    "run_p3",
                    "/pkg/p3",
                    ("run.json",),
                    True,
                    "failed",
                ),
            ),
            tree_clean_after=True,
            patch_sha256="c" * 64,
        ),
    }
    after_each = {"patch-1": True, "patch-2": True, "patch-3": True}

    # Act
    verdict, reasons = s6.evaluate_verdict(
        builds,
        True,
        after_each,
        ("shipped", "patch-1", "patch-2", "patch-3"),
    )

    # Assert
    assert verdict == "pass"
    assert reasons == ()


def test_g5_evaluate_verdict_reports_every_failure_reason() -> None:
    """TEST G5: evaluate_verdict reports each distinct defect in reasons."""
    # Arrange
    shipped_fail_nodeid = f"{_MOD_DOUBLE_MERGE}::{_TEST_DOUBLE_MERGE}"
    builds = {
        "shipped": s6.BuildResult(
            build_id="shipped",
            exit_code=1,
            junit_path="shipped.xml",
            tests=(
                s6.TestOutcome(
                    shipped_fail_nodeid,
                    "failed",
                    "run_sf",
                    "/pkg/sf",
                    ("run.json",),
                    True,
                    "boom",
                ),
            ),
            tree_clean_after=None,
            patch_sha256=None,
        ),
        "patch-1": s6.BuildResult(
            build_id="patch-1",
            exit_code=0,
            junit_path="patch-1.xml",
            tests=(
                s6.TestOutcome(
                    f"{_MOD_DOUBLE_MERGE}::{_TEST_DOUBLE_MERGE}",
                    "passed",
                    "run_p1",
                    None,
                    (),
                    False,
                    None,
                ),
            ),
            tree_clean_after=True,
            patch_sha256="a" * 64,
        ),
        "patch-2": s6.BuildResult(
            build_id="patch-2",
            exit_code=1,
            junit_path="patch-2.xml",
            tests=(
                s6.TestOutcome(
                    f"{_MOD_UNDO_SCORE}::{_TEST_UNDO_SCORE}",
                    "failed",
                    "run_p2",
                    "/pkg/missing",
                    (),
                    False,
                    "failed",
                ),
            ),
            tree_clean_after=False,
            patch_sha256="b" * 64,
        ),
        "patch-3": s6.BuildResult(
            build_id="patch-3",
            exit_code=1,
            junit_path="patch-3.xml",
            tests=(
                s6.TestOutcome(
                    f"{_MOD_DOUBLE_MERGE}::{_TEST_DOUBLE_MERGE}",
                    "failed",
                    "run_p3_wrong",
                    "/pkg/p3",
                    ("run.json",),
                    True,
                    "failed",
                ),
            ),
            tree_clean_after=True,
            patch_sha256="c" * 64,
        ),
    }
    after_each = {"patch-1": True, "patch-2": False, "patch-3": True}

    # Act
    verdict, reasons = s6.evaluate_verdict(
        builds,
        True,
        after_each,
        ("shipped", "patch-1", "patch-2", "patch-3"),
    )

    # Assert
    assert verdict == "fail"
    assert len(reasons) >= 5
    assert any(shipped_fail_nodeid in r for r in reasons)
    assert any("patch-1" in r and "no failing test" in r for r in reasons)
    assert any("patch-2" in r and "package" in r.lower() for r in reasons)
    assert any("patch-3" in r and "test_regress_achievement" in r for r in reasons)
    assert any("patch-2" in r and "clean" in r.lower() for r in reasons)
