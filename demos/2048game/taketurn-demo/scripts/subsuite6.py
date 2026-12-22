"""Sub-suite 6 shipped-vs-patch regression matrix driver (Phase 5 Sprint 2 Task 4, ADR-507).

Runs the committed generated regression suite (``tests/generated``) once per
build (``shipped``, ``patch-1``, ``patch-2``, ``patch-3``) via one isolated
``pytest`` subprocess per build, guards the shipped game tree with
``git status --porcelain`` before and after every patched run, parses each
per-build junit XML file, lists retained failure packages, and writes
``subsuite6-report.json`` (schema ``taketurn-demo/subsuite6/1``) and
``subsuite6-report.md``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace as dataclass_replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from harness.config import load_config
from harness.errors import HarnessError
from harness.secret_scan import DEFAULT_KNOWN_SECRET_ENV, detect_line, mask_value
from harness.throwaway import PATCH_FILES
from scripts._regression_scenarios import select_scenarios

SCHEMA = "taketurn-demo/subsuite6/1"
BUILD_ORDER: tuple[str, ...] = ("shipped", "patch-1", "patch-2", "patch-3")
DEFAULT_BUILDS = "shipped,patch-1,patch-2,patch-3"
SHIPPED_TREE_PATH = "demos/2048game/src/game"

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_SETUP = 2
EXIT_TREE_CHANGED = 3

PYTEST_TIMEOUT_S = 600.0
GIT_TIMEOUT_S = 60.0
FAILING_ASSERTION_MAX_LINES = 10
PACKAGE_LISTING_MAX = 200
EXCERPT_MAX_LINES = 20

EVIDENCE_DIRS: Mapping[str, str] = {
    "windows": "docs/evidence/phase-5-sprint-2/subsuite6",
    "linux": "docs/evidence/phase-5-linux/subsuite6",
}

_LOGGER = logging.getLogger("harness.subsuite6")


def load_known_secrets(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Collect non-empty known secret values from configured environment keys.

    Args:
        env: Optional environment mapping; defaults to ``os.environ``.

    Returns:
        Tuple of secret values to mask in excerpts.
    """
    source = os.environ if env is None else env
    keys: Sequence[str] = (
        (DEFAULT_KNOWN_SECRET_ENV,)
        if isinstance(DEFAULT_KNOWN_SECRET_ENV, str)
        else DEFAULT_KNOWN_SECRET_ENV
    )
    values: list[str] = []
    for key in keys:
        val = source.get(key, "").strip()
        if val:
            values.append(val)
    return tuple(values)


def redact_excerpt(
    text: str,
    known_secrets: Sequence[str] = (),
    *,
    max_lines: int = EXCERPT_MAX_LINES,
) -> str:
    """Redact secrets and bound a stream excerpt to ``max_lines`` lines.

    Args:
        text: Raw stdout or stderr text.
        known_secrets: Literal secret values to mask in addition to pattern matches.
        max_lines: Maximum number of lines to keep per stream.

    Returns:
        Redacted excerpt bounded to at most ``max_lines`` lines.
    """
    if not text:
        return ""
    raw_lines = text.splitlines()
    bounded = raw_lines[:max_lines]
    redacted_lines: list[str] = []
    for line in bounded:
        cleaned = line
        for secret in known_secrets:
            if secret and secret in cleaned:
                cleaned = cleaned.replace(secret, mask_value(secret))
        for _kind, matched in detect_line(cleaned, known_secrets=known_secrets):
            if matched and matched in cleaned:
                cleaned = cleaned.replace(matched, mask_value(matched))
        redacted_lines.append(cleaned)
    return "\n".join(redacted_lines)


class JunitParseError(Exception):
    """Typed error raised when a per-build junit XML file cannot be read or parsed."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True)
class CommandOutcome:
    """Raw outcome returned by a subprocess runner seam."""

    exit_code: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class TestOutcome:
    """Parsed per-test outcome and retained package metadata from one junit testcase."""

    nodeid: str
    outcome: str
    run_id: str | None
    package_path: str | None
    package_listing: tuple[str, ...]
    package_exists: bool
    failing_assertion: str | None


@dataclass(frozen=True)
class BuildResult:
    """Collected result for one build in the Sub-suite 6 matrix."""

    build_id: str
    exit_code: int
    junit_path: str
    tests: tuple[TestOutcome, ...]
    tree_clean_after: bool | None
    patch_sha256: str | None


@dataclass(frozen=True)
class Subsuite6Report:
    """Top-level ``taketurn-demo/subsuite6/1`` report model."""

    schema: str
    platform: str
    started_utc: str
    tree_clean_before: bool
    tree_clean_after_each: dict[str, bool]
    builds: dict[str, BuildResult]
    verdict: str
    reasons: tuple[str, ...]


def _decode_stream(raw: bytes | str | None) -> str:
    """Decode an optional bytes/str stream from TimeoutExpired safely."""
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


def default_run_command(
    argv: Sequence[str],
    cwd: Path,
    *,
    timeout_s: float,
) -> CommandOutcome:
    """Run one local command without a shell and return its exit code and streams.

    Args:
        argv: Command tokens to execute.
        cwd: Working directory for the child process.
        timeout_s: Hard timeout in seconds.

    Returns:
        :class:`CommandOutcome` with exit code, stdout, and stderr.
    """
    try:
        completed = subprocess.run(
            list(argv),
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            shell=False,
            timeout=timeout_s,
        )
        return CommandOutcome(
            exit_code=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
        )
    except subprocess.TimeoutExpired as exc:
        return CommandOutcome(
            exit_code=-1,
            stdout=_decode_stream(exc.stdout),
            stderr=f"timeout after {timeout_s}s",
        )
    except OSError as exc:
        return CommandOutcome(exit_code=127, stdout="", stderr=str(exc))


def list_package(package_path: str | None) -> tuple[bool, tuple[str, ...]]:
    """Return whether ``package_path`` is an existing directory and its sorted posix listing.

    Args:
        package_path: Directory path recorded by a test's ``package_path`` property.

    Returns:
        Tuple ``(exists, entries)`` where ``entries`` is capped at
        :data:`PACKAGE_LISTING_MAX` sorted posix relative file paths.
    """
    if not package_path:
        return (False, ())
    root = Path(package_path)
    if not root.is_dir():
        return (False, ())
    entries = sorted(
        file_path.relative_to(root).as_posix()
        for file_path in root.rglob("*")
        if file_path.is_file()
    )
    if len(entries) > PACKAGE_LISTING_MAX:
        entries = entries[:PACKAGE_LISTING_MAX]
    return (True, tuple(entries))


def parse_junit(
    path: Path,
    *,
    known_secrets: Sequence[str],
) -> tuple[TestOutcome, ...]:
    """Parse one pytest junit XML file into per-test outcomes with redacted messages.

    Args:
        path: Path to the junit XML file.
        known_secrets: Literal secret values to redact from failure messages.

    Returns:
        Ordered tuple of :class:`TestOutcome` entries.

    Raises:
        JunitParseError: With reason ``junit_unreadable`` or ``junit_parse_failed``.
    """
    try:
        xml_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise JunitParseError("junit_unreadable", str(exc)) from exc
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise JunitParseError("junit_parse_failed", str(exc)) from exc

    outcomes: list[TestOutcome] = []
    for testcase in root.iter("testcase"):
        classname = testcase.attrib.get("classname", "")
        name = testcase.attrib.get("name", "")
        nodeid = f"{classname}::{name}"

        outcome = "passed"
        failing_assertion: str | None = None
        for child in testcase:
            if child.tag == "failure":
                outcome = "failed"
                raw_text = child.attrib.get("message") or (child.text or "")
                failing_assertion = redact_excerpt(
                    raw_text,
                    known_secrets,
                    max_lines=FAILING_ASSERTION_MAX_LINES,
                )
                break
            if child.tag == "error":
                outcome = "error"
                raw_text = child.attrib.get("message") or (child.text or "")
                failing_assertion = redact_excerpt(
                    raw_text,
                    known_secrets,
                    max_lines=FAILING_ASSERTION_MAX_LINES,
                )
                break
            if child.tag == "skipped":
                outcome = "skipped"
                break

        props: dict[str, str] = {}
        for child in testcase:
            if child.tag == "properties":
                for prop in child:
                    if prop.tag == "property" and "name" in prop.attrib:
                        props[prop.attrib["name"]] = prop.attrib.get("value", "")

        run_id = props.get("run_id") or None
        package_path = props.get("package_path") or None
        package_exists, package_listing = list_package(package_path)

        outcomes.append(
            TestOutcome(
                nodeid=nodeid,
                outcome=outcome,
                run_id=run_id,
                package_path=package_path,
                package_listing=package_listing,
                package_exists=package_exists,
                failing_assertion=failing_assertion,
            )
        )
    return tuple(outcomes)


def compute_patch_sha256(build_id: str, regressions_dir: Path) -> str | None:
    """Compute the SHA-256 hex digest of the diff file for ``build_id``.

    Args:
        build_id: Build identifier (``"shipped"`` or a patch id in ``PATCH_FILES``).
        regressions_dir: Directory containing the regression ``.diff`` files.

    Returns:
        64-character lowercase SHA-256 hex digest, or ``None`` for ``shipped``
        or when no matching diff file exists.
    """
    if build_id == "shipped":
        return None
    filename = PATCH_FILES.get(build_id)
    if filename is None:
        return None
    diff_path = regressions_dir / filename
    if not diff_path.is_file():
        return None
    return hashlib.sha256(diff_path.read_bytes()).hexdigest()


def design_target_modules() -> dict[str, str]:
    """Map each patch build id to the generated module stem it is designed to break.

    Returns:
        Dictionary mapping ``patch-1/2/3`` to their canonical scenario module stems.
    """
    result: dict[str, str] = {}
    for scenario in select_scenarios("all"):
        if scenario.catches in BUILD_ORDER and scenario.catches != "shipped":
            result[scenario.catches] = scenario.module
    return result


def _design_target_failed(
    build_id: str,
    tests: Sequence[TestOutcome],
    targets: Mapping[str, str],
) -> bool:
    """Return True when a failing test on ``build_id``'s design-target module has an existing package."""
    target_stem = targets.get(build_id)
    if not target_stem:
        return False
    return any(
        t.outcome in ("failed", "error") and t.package_exists and target_stem in t.nodeid
        for t in tests
    )


def evaluate_verdict(
    builds: Mapping[str, BuildResult],
    tree_clean_before: bool,
    tree_clean_after_each: Mapping[str, bool],
    selected: Sequence[str],
) -> tuple[str, tuple[str, ...]]:
    """Compute the PASS/FAIL verdict and human-readable reasons for the matrix.

    Args:
        builds: Mapping of build id to collected :class:`BuildResult`.
        tree_clean_before: Whether ``git status`` on the shipped tree was empty before any run.
        tree_clean_after_each: Per-patched-build cleanliness after each run.
        selected: Ordered sequence of build ids requested for this matrix.

    Returns:
        Tuple ``(verdict, reasons)`` where ``verdict`` is ``"pass"`` or ``"fail"``.
    """
    reasons: list[str] = []
    targets = design_target_modules()

    if "shipped" in selected:
        shipped = builds.get("shipped")
        if shipped is None:
            reasons.append("shipped build did not run")
        else:
            if len(shipped.tests) == 0:
                reasons.append("shipped build reported no tests")
            for test in shipped.tests:
                if test.outcome != "passed":
                    reasons.append(f"shipped: {test.nodeid} {test.outcome}")

    for build_id in selected:
        if build_id == "shipped":
            continue
        result = builds.get(build_id)
        if result is None:
            reasons.append(f"{build_id}: build did not run")
            continue
        failing = [t for t in result.tests if t.outcome in ("failed", "error")]
        counted = [t for t in failing if t.package_exists]
        if len(failing) == 0:
            reasons.append(f"{build_id}: no failing test (discrimination not demonstrated)")
        elif len(counted) == 0:
            nodeids = ", ".join(t.nodeid for t in failing)
            reasons.append(
                f"{build_id}: failing tests have no existing retained package: {nodeids}"
            )
        target_stem = targets.get(build_id)
        if target_stem is not None and not _design_target_failed(build_id, result.tests, targets):
            reasons.append(
                f"{build_id}: design-target module {target_stem} did not fail with a retained package"
            )

    if not tree_clean_before:
        reasons.append("shipped tree was not clean before the matrix")
    for build_id, clean in tree_clean_after_each.items():
        if not clean:
            reasons.append(f"shipped tree was not clean after {build_id}")

    verdict = "pass" if not reasons else "fail"
    return (verdict, tuple(reasons))


def report_to_dict(report: Subsuite6Report) -> dict[str, object]:
    """Serialize a :class:`Subsuite6Report` into the ``taketurn-demo/subsuite6/1`` JSON dict.

    Args:
        report: The report model to serialize.

    Returns:
        JSON-serializable dictionary matching ``taketurn-demo/subsuite6/1``.
    """
    targets = design_target_modules()
    builds_obj: dict[str, object] = {}
    for build_id in BUILD_ORDER:
        if build_id not in report.builds:
            continue
        result = report.builds[build_id]
        tests_arr = [
            {
                "nodeid": t.nodeid,
                "outcome": t.outcome,
                "run_id": t.run_id,
                "package_path": t.package_path,
                "package_listing": list(t.package_listing),
                "failing_assertion": t.failing_assertion,
            }
            for t in result.tests
        ]
        builds_obj[build_id] = {
            "patch_sha256": result.patch_sha256,
            "exit_code": result.exit_code,
            "junit_path": result.junit_path,
            "design_target_failed": _design_target_failed(build_id, result.tests, targets),
            "tests": tests_arr,
        }
    return {
        "schema": SCHEMA,
        "platform": report.platform,
        "started_utc": report.started_utc,
        "shipped_tree_clean": {
            "before": report.tree_clean_before,
            "after_each": dict(report.tree_clean_after_each),
        },
        "builds": builds_obj,
        "verdict": report.verdict,
        "reasons": list(report.reasons),
    }


def render_markdown(report: Subsuite6Report) -> str:
    """Render a :class:`Subsuite6Report` as a human-readable Markdown summary.

    Args:
        report: The report model to render.

    Returns:
        Markdown document ending with a trailing newline.
    """
    targets = design_target_modules()
    after_each_str = (
        ", ".join(f"{k}={str(v).lower()}" for k, v in report.tree_clean_after_each.items())
        if report.tree_clean_after_each
        else "(none)"
    )
    lines: list[str] = [
        "# Sub-suite 6 report",
        "",
        f"- schema: {SCHEMA}",
        f"- platform: {report.platform}",
        f"- started_utc: {report.started_utc}",
        f"- verdict: {report.verdict}",
        f"- shipped_tree_clean.before: {str(report.tree_clean_before).lower()}",
        f"- shipped_tree_clean.after_each: {after_each_str}",
        "",
    ]
    for build_id in BUILD_ORDER:
        if build_id not in report.builds:
            continue
        result = report.builds[build_id]
        dt_failed = _design_target_failed(build_id, result.tests, targets)
        lines.extend(
            [
                f"## {build_id}",
                f"- patch_sha256: {result.patch_sha256 or 'none'}",
                f"- pytest exit_code: {result.exit_code}",
                f"- design_target_failed: {str(dt_failed).lower()}",
                "",
                "| nodeid | outcome | run_id | package_path | package_exists |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for t in result.tests:
            lines.append(
                f"| {t.nodeid} | {t.outcome} | {t.run_id or 'none'} "
                f"| {t.package_path or 'none'} | {str(t.package_exists).lower()} |"
            )
        for t in result.tests:
            if t.failing_assertion is not None:
                first_line = t.failing_assertion.splitlines()[0] if t.failing_assertion else ""
                lines.append(f"- failing assertion ({t.nodeid}): {first_line}")
        for t in result.tests:
            if t.outcome in ("failed", "error") and t.package_exists:
                listing = ", ".join(t.package_listing) if t.package_listing else "(empty)"
                lines.append(f"- retained package listing ({t.nodeid}): {listing}")
        lines.append("")

    if report.reasons:
        lines.append("## Reasons")
        for reason in report.reasons:
            lines.append(f"- {reason}")
        lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n"


def _atomic_write_text(
    target: Path,
    payload: str,
    replace: Callable[[str | Path, str | Path], object],
) -> None:
    """Write ``payload`` to ``target`` atomically via a sibling temporary file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        replace(str(tmp_path), str(target))
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def write_report(
    report: Subsuite6Report,
    output_dir: Path,
    *,
    replace: Callable[[str | Path, str | Path], object] = os.replace,
) -> tuple[Path, Path]:
    """Atomically persist ``subsuite6-report.json`` and ``subsuite6-report.md``.

    Args:
        report: The report model to persist.
        output_dir: Target directory for the report artifacts.
        replace: Injectable atomic replace callable; defaults to ``os.replace``.

    Returns:
        Tuple ``(json_path, md_path)``.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "subsuite6-report.json"
    md_path = output_dir / "subsuite6-report.md"
    json_text = json.dumps(report_to_dict(report), indent=2, ensure_ascii=False) + "\n"
    md_text = render_markdown(report)
    _atomic_write_text(json_path, json_text, replace)
    _atomic_write_text(md_path, md_text, replace)
    return (json_path, md_path)


def _discover_repo_root(start: Path) -> Path | None:
    """Walk up from resolved ``start`` to the first ancestor containing ``.git``."""
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _extract_porcelain_paths(lines: Sequence[str]) -> list[str]:
    """Extract file paths from ``git status --porcelain`` output lines."""
    paths: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        # Porcelain format: XY<space><path> (or XY<space><orig> -> <new>)
        path_part = line[3:].strip() if len(line) > 3 else line.strip()
        if path_part:
            paths.append(path_part)
    return paths


def _default_utc_now() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 with trailing ``Z``."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``python -m scripts.subsuite6``.

    Returns:
        Configured :class:`argparse.ArgumentParser`.
    """
    parser = argparse.ArgumentParser(
        prog="scripts.subsuite6",
        description="Sub-suite 6 shipped-vs-patch matrix driver",
    )
    parser.add_argument(
        "--platform",
        choices=("windows", "linux"),
        required=True,
        help="Target host platform for evidence output and config validation.",
    )
    parser.add_argument(
        "--builds",
        default=DEFAULT_BUILDS,
        help="Comma-separated subset of shipped,patch-1,patch-2,patch-3.",
    )
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        default=None,
        help="Optional override for the evidence output directory.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Optional override for the repository root directory.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    run_pytest: Callable[[Sequence[str], Path], CommandOutcome] | None = None,
    run_git: Callable[[Sequence[str], Path], CommandOutcome] | None = None,
    now: Callable[[], str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    evidence_dir: Path | None = None,
    repo_root: Path | None = None,
    known_secrets: Sequence[str] | None = None,
) -> int:
    """Run the Sub-suite 6 shipped-vs-patch matrix and write its report.

    Args:
        argv: Optional CLI argument list; defaults to ``sys.argv[1:]``.
        run_pytest: Injectable pytest subprocess runner.
        run_git: Injectable git subprocess runner.
        now: Injectable UTC ISO-8601 timestamp provider.
        stdout: Optional stdout stream; defaults to ``sys.stdout``.
        stderr: Optional stderr stream; defaults to ``sys.stderr``.
        evidence_dir: Optional override for the evidence output directory.
        repo_root: Optional override for the repository root directory.
        known_secrets: Optional literal secret values for redaction.

    Returns:
        ``0`` on PASS, ``1`` on FAIL, ``2`` on setup/runner error, ``3`` on
        dirty shipped game tree.
    """
    args = build_parser().parse_args(argv)
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr

    selected = [b.strip() for b in args.builds.split(",") if b.strip()]
    if not selected or any(b not in BUILD_ORDER for b in selected):
        err.write(f"subsuite6: invalid_builds: {args.builds}\n")
        return EXIT_SETUP
    if "shipped" in selected and selected[0] != "shipped":
        selected = ["shipped", *[b for b in selected if b != "shipped"]]

    platform = args.platform
    clock = now if now is not None else _default_utc_now
    pytest_runner = (
        run_pytest
        if run_pytest is not None
        else (lambda cmd, cwd: default_run_command(cmd, cwd, timeout_s=PYTEST_TIMEOUT_S))
    )
    git_runner = (
        run_git
        if run_git is not None
        else (lambda cmd, cwd: default_run_command(cmd, cwd, timeout_s=GIT_TIMEOUT_S))
    )
    secrets = known_secrets if known_secrets is not None else load_known_secrets()

    try:
        config = load_config(platform=platform)
    except HarnessError as exc:
        err.write(f"subsuite6: {exc.reason}: {exc}\n")
        return EXIT_SETUP

    repo = (
        repo_root
        if repo_root is not None
        else (args.repo_root if args.repo_root is not None else _discover_repo_root(Path.cwd()))
    )
    if repo is None:
        err.write("subsuite6: repo_root_not_found\n")
        return EXIT_SETUP

    demo_root = repo / "demos" / "2048game" / "taketurn-demo"
    evidence = (
        evidence_dir
        if evidence_dir is not None
        else (
            args.evidence_dir
            if args.evidence_dir is not None
            else demo_root / EVIDENCE_DIRS[platform]
        )
    )
    regressions_dir = demo_root / "regressions"
    basetemp_root = config.storage_root / "subsuite6"

    # Shipped-tree guard BEFORE any run.
    status_before = git_runner(["git", "status", "--porcelain", "--", SHIPPED_TREE_PATH], repo)
    if status_before.exit_code != 0:
        excerpt = redact_excerpt(
            status_before.stderr, secrets, max_lines=FAILING_ASSERTION_MAX_LINES
        )
        err.write(f"subsuite6: git_failed: {excerpt}\n")
        return EXIT_SETUP
    dirty_before = _extract_porcelain_paths(status_before.stdout.splitlines())
    if dirty_before:
        files_csv = ",".join(dirty_before)
        out.write(f"SHIPPED_TREE_DIRTY={files_csv}\n")
        out.write("SUBSUITE6=fail\n")
        dirty_report = Subsuite6Report(
            schema=SCHEMA,
            platform=platform,
            started_utc=clock(),
            tree_clean_before=False,
            tree_clean_after_each={},
            builds={},
            verdict="fail",
            reasons=(f"shipped tree not clean before matrix: {files_csv}",),
        )
        try:
            write_report(dirty_report, evidence)
        except OSError as exc:
            _LOGGER.warning("failed to write dirty-tree report: %s", exc)
        return EXIT_TREE_CHANGED

    tree_clean_before = True
    tree_clean_after_each: dict[str, bool] = {}
    builds: dict[str, BuildResult] = {}

    for build_id in selected:
        junit_path = evidence / f"{build_id}.xml"
        basetemp = basetemp_root / build_id
        evidence.mkdir(parents=True, exist_ok=True)
        basetemp.mkdir(parents=True, exist_ok=True)
        if junit_path.exists():
            junit_path.unlink()

        pytest_argv = [
            sys.executable,
            "-m",
            "pytest",
            "tests/generated",
            "--build",
            build_id,
            "-m",
            "gui",
            "--junitxml",
            str(junit_path),
            "--basetemp",
            str(basetemp),
        ]
        outcome = pytest_runner(pytest_argv, demo_root)

        if outcome.exit_code not in (0, 1):
            excerpt = redact_excerpt(outcome.stderr, secrets, max_lines=FAILING_ASSERTION_MAX_LINES)
            err.write(
                f"subsuite6: pytest_exit_{outcome.exit_code} for build {build_id}: {excerpt}\n"
            )
            return EXIT_SETUP
        if not junit_path.is_file():
            err.write(f"subsuite6: junit_missing for build {build_id}\n")
            return EXIT_SETUP

        try:
            tests = parse_junit(junit_path, known_secrets=secrets)
        except JunitParseError as exc:
            err.write(f"subsuite6: {exc.reason} for build {build_id}: {exc}\n")
            return EXIT_SETUP

        patch_sha = compute_patch_sha256(build_id, regressions_dir)
        builds[build_id] = BuildResult(
            build_id=build_id,
            exit_code=outcome.exit_code,
            junit_path=str(junit_path),
            tests=tests,
            tree_clean_after=None,
            patch_sha256=patch_sha,
        )

        passed = sum(1 for t in tests if t.outcome == "passed")
        failed = sum(1 for t in tests if t.outcome == "failed")
        errors = sum(1 for t in tests if t.outcome == "error")
        skipped = sum(1 for t in tests if t.outcome == "skipped")
        out.write(
            f"BUILD={build_id} EXIT={outcome.exit_code} "
            f"PASSED={passed} FAILED={failed} ERRORS={errors} SKIPPED={skipped}\n"
        )
        for t in tests:
            if t.outcome in ("failed", "error"):
                out.write(
                    f"  FAIL {t.nodeid} RUN_ID={t.run_id or 'none'} "
                    f"PACKAGE={t.package_path or 'none'} EXISTS={str(t.package_exists).lower()}\n"
                )
                if t.package_exists:
                    listing = ", ".join(t.package_listing) if t.package_listing else "(empty)"
                    out.write(f"    LISTING {listing}\n")

        if build_id != "shipped":
            status_after = git_runner(
                ["git", "status", "--porcelain", "--", SHIPPED_TREE_PATH],
                repo,
            )
            if status_after.exit_code != 0:
                excerpt = redact_excerpt(
                    status_after.stderr,
                    secrets,
                    max_lines=FAILING_ASSERTION_MAX_LINES,
                )
                err.write(f"subsuite6: git_failed after {build_id}: {excerpt}\n")
                return EXIT_SETUP
            dirty_after = _extract_porcelain_paths(status_after.stdout.splitlines())
            clean = len(dirty_after) == 0
            tree_clean_after_each[build_id] = clean
            builds[build_id] = dataclass_replace(builds[build_id], tree_clean_after=clean)
            if not clean:
                files_csv = ",".join(dirty_after)
                out.write(f"SHIPPED_TREE_DIRTY={files_csv}\n")
                out.write("SUBSUITE6=fail\n")
                partial_report = Subsuite6Report(
                    schema=SCHEMA,
                    platform=platform,
                    started_utc=clock(),
                    tree_clean_before=True,
                    tree_clean_after_each=dict(tree_clean_after_each),
                    builds=dict(builds),
                    verdict="fail",
                    reasons=(f"shipped tree changed after {build_id}: {files_csv}",),
                )
                try:
                    write_report(partial_report, evidence)
                except OSError as exc:
                    _LOGGER.warning("failed to write dirty-tree report: %s", exc)
                return EXIT_TREE_CHANGED

    verdict, reasons = evaluate_verdict(
        builds,
        tree_clean_before,
        tree_clean_after_each,
        selected,
    )
    report = Subsuite6Report(
        schema=SCHEMA,
        platform=platform,
        started_utc=clock(),
        tree_clean_before=tree_clean_before,
        tree_clean_after_each=tree_clean_after_each,
        builds=builds,
        verdict=verdict,
        reasons=reasons,
    )
    try:
        write_report(report, evidence)
    except OSError as exc:
        err.write(f"subsuite6: report_write_failed: {exc}\n")
        return EXIT_SETUP

    if reasons:
        out.write("REASONS:\n")
        for reason in reasons:
            out.write(f"  - {reason}\n")
    out.write(f"SUBSUITE6={verdict}\n")
    return EXIT_PASS if verdict == "pass" else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
