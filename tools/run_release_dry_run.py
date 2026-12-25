"""Release dry-run Demo Carrier orchestrator (Phase 10 Sprint 3 Task 8).

Runs local stages mirroring the canonical release needs-chain
(build -> integrity-check -> twine-check -> clean-venv-install -> publish),
prints one verdict line per stage, exits 0 iff no FAIL.

Exported API: StageOutcome, ProcessResult, format_stage_summary,
evaluate_dry_run_verdicts, run_stage_build, run_stage_integrity,
run_stage_twine, run_stage_clean_venv, run_stage_publish,
run_release_dry_run, main. Constraint C-3: publish is always recorded
as ENVIRONMENT_LIMITED and never performs a network publish.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import venv
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.release_integrity import CheckStatus, ReleaseIntegrityCheck  # noqa: E402

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_RUNNER_ERROR = 2

PUBLISH_DETAIL = (
    "remote TestPyPI publish, tag push and GitHub Release are operator-blocked "
    "per C-3 (concern 642e03f9); local dry-run smoke is the executed evidence"
)

DEFAULT_CHAIN: list[str] = ["build", "integrity-check", "tag", "dry-run-publish"]
STAGE_ORDER: list[str] = [
    "build",
    "integrity-check",
    "twine-check",
    "clean-venv-install",
    "publish",
]


@dataclass(frozen=True)
class StageOutcome:
    """Value model for a single dry-run stage outcome.

    Attributes:
        name: Stage name from STAGE_ORDER.
        status: Typed CheckStatus verdict for the stage.
        detail: Human-readable verdict detail.
        evidence: Supporting key/value evidence strings.
    """

    name: str
    status: CheckStatus
    detail: str
    evidence: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ReleaseDryRunResult:
    """Aggregated dry-run result.

    Attributes:
        stages: Ordered per-stage outcomes.
        overall_status: Aggregate status across stages.
        exit_code: Process exit code (0 iff no FAIL).
    """

    stages: list[StageOutcome]
    overall_status: CheckStatus
    exit_code: int


@dataclass
class ProcessResult:
    """Minimal process result seam for injectable runners.

    Attributes:
        exit_code: Child process exit code.
        stdout: Captured standard output text.
        stderr: Captured standard error text.
    """

    exit_code: int
    stdout: str = ""
    stderr: str = ""


def _default_executor(cmd: Sequence[str], cwd: Path | None = None) -> ProcessResult:
    proc = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, check=False)
    return ProcessResult(exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)


def format_stage_summary(outcome: StageOutcome) -> str:
    """Format one stage outcome as '<stage>: <STATUS> - <detail>'.

    Args:
        outcome: Stage outcome to render.

    Returns:
        Verdict line string for stdout.
    """
    detail = outcome.detail if outcome.detail else "ok"
    return f"{outcome.name}: {outcome.status.value} - {detail}"


def evaluate_dry_run_verdicts(stages: Sequence[StageOutcome]) -> tuple[int, list[str]]:
    """Evaluate stages to exit code (0 iff no FAIL) and failure messages.

    Args:
        stages: Ordered stage outcomes to evaluate.

    Returns:
        Tuple of exit code and failure message lines.
    """
    failures: list[str] = []
    has_fail = False
    for stage in stages:
        if stage.status is CheckStatus.FAIL:
            has_fail = True
            failures.append(f"Stage '{stage.name}' failed: {stage.detail}")
    if has_fail:
        return (1, failures)
    return (0, failures)


def run_stage_build(
    repo_root: Path,
    dist_dir: Path,
    runner_func: Callable[..., ProcessResult] | None = None,
) -> StageOutcome:
    """Execute poetry build and verify wheel + sdist artifacts.

    Args:
        repo_root: Repository root for the build command.
        dist_dir: Expected dist/ artifact directory.
        runner_func: Injectable process runner (defaults to subprocess).

    Returns:
        PASS with artifact evidence, or FAIL with error evidence.
    """
    exec_fn = runner_func if runner_func is not None else _default_executor
    proc = exec_fn(["poetry", "build"], repo_root)
    if proc.exit_code != 0:
        return StageOutcome(
            name="build",
            status=CheckStatus.FAIL,
            detail=f"poetry build failed with exit code {proc.exit_code}: {proc.stderr}",
            evidence={"exit_code": str(proc.exit_code), "error": proc.stderr},
        )
    if not dist_dir.is_dir():
        return StageOutcome(
            name="build",
            status=CheckStatus.FAIL,
            detail="dist/ directory was not created by poetry build",
            evidence={"dist_exists": "false"},
        )
    wheels = sorted(p.name for p in dist_dir.glob("*.whl"))
    sdists = sorted(p.name for p in dist_dir.glob("*.tar.gz"))
    if len(wheels) == 0 or len(sdists) == 0:
        return StageOutcome(
            name="build",
            status=CheckStatus.FAIL,
            detail=f"Build artifacts incomplete: found {len(wheels)} wheels and {len(sdists)} sdists",
            evidence={"wheels": str(len(wheels)), "sdists": str(len(sdists))},
        )
    return StageOutcome(
        name="build",
        status=CheckStatus.PASS,
        detail=f"built {len(wheels)} wheel(s) and {len(sdists)} sdist(s) in dist/",
        evidence={"wheels": ",".join(wheels), "sdists": ",".join(sdists)},
    )


def run_stage_integrity(repo_root: Path, tag: str, chain: Sequence[str]) -> StageOutcome:
    """Execute ReleaseIntegrityCheck with tag, chain, required artifacts.

    Args:
        repo_root: Repository root for the integrity check.
        tag: Release tag under test (e.g. v0.0.1).
        chain: Needs-chain stage names forwarded to T4 run_all.

    Returns:
        PASS, ENVIRONMENT_LIMITED, or FAIL stage outcome.
    """
    checker = ReleaseIntegrityCheck(repo_root=repo_root)
    verdict = checker.run_all(tag=tag, chain=list(chain), require_artifacts=True)
    if verdict.status is CheckStatus.FAIL:
        return StageOutcome(
            name="integrity-check",
            status=CheckStatus.FAIL,
            detail="Release integrity check failed: " + "; ".join(verdict.mismatches),
            evidence={"agree": str(verdict.agree), "exit_code": str(verdict.exit_code)},
        )
    if verdict.status is CheckStatus.ENVIRONMENT_LIMITED:
        return StageOutcome(
            name="integrity-check",
            status=CheckStatus.ENVIRONMENT_LIMITED,
            detail="Release integrity check environment-limited: " + "; ".join(verdict.mismatches),
            evidence={"agree": str(verdict.agree), "exit_code": str(verdict.exit_code)},
        )
    py_ver = verdict.pyproject_version if verdict.pyproject_version is not None else "unknown"
    return StageOutcome(
        name="integrity-check",
        status=CheckStatus.PASS,
        detail=f"all version sources agree on {py_ver}; needs-chain and artifacts valid",
        evidence={"pyproject_version": py_ver, "agree": "true"},
    )


def run_stage_twine(
    dist_dir: Path,
    runner_func: Callable[..., ProcessResult] | None = None,
) -> StageOutcome:
    """Run twine check --strict on dist artifacts.

    Args:
        dist_dir: Directory holding wheel/sdist artifacts.
        runner_func: Injectable process runner (defaults to subprocess).

    Returns:
        PASS with verified-artifact count, or FAIL with error output.
    """
    artifacts = sorted([p for p in dist_dir.glob("*.whl")] + [p for p in dist_dir.glob("*.tar.gz")])
    if len(artifacts) == 0:
        return StageOutcome(
            name="twine-check",
            status=CheckStatus.FAIL,
            detail="No distribution packages found in dist/ to verify",
            evidence={"count": "0"},
        )
    exec_fn = runner_func if runner_func is not None else _default_executor
    twine_bin = shutil.which("twine")
    base: list[str] = (
        [twine_bin, "check", "--strict"]
        if twine_bin
        else ["pipx", "run", "twine", "check", "--strict"]
    )
    proc = exec_fn(base + [str(p) for p in artifacts], dist_dir.parent)
    if proc.exit_code != 0:
        return StageOutcome(
            name="twine-check",
            status=CheckStatus.FAIL,
            detail=f"twine check reported distribution errors: {proc.stdout} {proc.stderr}",
            evidence={"exit_code": str(proc.exit_code), "output": proc.stdout},
        )
    return StageOutcome(
        name="twine-check",
        status=CheckStatus.PASS,
        detail=f"twine check --strict passed for {len(artifacts)} distribution package(s)",
        evidence={"artifacts_verified": str(len(artifacts))},
    )


def run_stage_clean_venv(
    dist_dir: Path,
    runner_func: Callable[..., ProcessResult] | None = None,
) -> StageOutcome:
    """Provision temp venv, install wheel, verify import taketurn.

    Args:
        dist_dir: Directory holding the wheel to install.
        runner_func: Injectable process runner (defaults to subprocess).

    Returns:
        PASS with import-verified evidence, or FAIL with venv/pip/import detail.
    """
    wheels = sorted(dist_dir.glob("*.whl"))
    if len(wheels) == 0:
        return StageOutcome(
            name="clean-venv-install",
            status=CheckStatus.FAIL,
            detail="No wheel file found in dist/ for clean-venv installation",
            evidence={"wheels": "0"},
        )
    target = wheels[0]
    exec_fn = runner_func if runner_func is not None else _default_executor
    tmp_dir = Path(tempfile.mkdtemp(prefix="dryrun-venv-"))
    try:
        try:
            venv.EnvBuilder(with_pip=True).create(tmp_dir)
        except Exception as exc:  # noqa: BLE001
            return StageOutcome(
                name="clean-venv-install",
                status=CheckStatus.FAIL,
                detail=f"venv provisioning failed: {exc}",
                evidence={"wheel": target.name},
            )
        if sys.platform == "win32":
            pip_path = str(tmp_dir / "Scripts" / "pip.exe")
            py_path = str(tmp_dir / "Scripts" / "python.exe")
        else:
            pip_path = str(tmp_dir / "bin" / "pip")
            py_path = str(tmp_dir / "bin" / "python")
        pip_proc = exec_fn([pip_path, "install", str(target)], tmp_dir)
        if pip_proc.exit_code != 0:
            return StageOutcome(
                name="clean-venv-install",
                status=CheckStatus.FAIL,
                detail=f"pip install of wheel failed: {pip_proc.stderr}",
                evidence={"wheel": target.name, "exit_code": str(pip_proc.exit_code)},
            )
        imp_proc = exec_fn([py_path, "-c", "import taketurn; print(taketurn.__name__)"], tmp_dir)
        if imp_proc.exit_code != 0 or "taketurn" not in imp_proc.stdout:
            return StageOutcome(
                name="clean-venv-install",
                status=CheckStatus.FAIL,
                detail=f"import taketurn failed in clean venv: {imp_proc.stderr}",
                evidence={"exit_code": str(imp_proc.exit_code), "output": imp_proc.stdout},
            )
        return StageOutcome(
            name="clean-venv-install",
            status=CheckStatus.PASS,
            detail=f"installed {target.name} and verified import taketurn in isolated venv",
            evidence={"wheel": target.name, "import": "verified"},
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _prior_version(tag: str) -> str:
    """Derive the previous patch version from a release tag for rollback guidance.

    Args:
        tag: Release tag such as ``v0.0.1``.

    Returns:
        Previous version string such as ``0.0.0`` for rollback pinning.
    """
    version = tag.removeprefix("v")
    parts = version.split(".")
    try:
        numbers = [int(p) for p in parts]
    except ValueError:
        return version
    if numbers and numbers[-1] > 0:
        numbers[-1] -= 1
    return ".".join(str(n) for n in numbers)


def run_stage_yank_dry_run(tag: str, prior_version: str) -> StageOutcome:
    """Simulate a PEP 592 yank without contacting PyPI.

    Args:
        tag: Release tag that would be marked yanked.
        prior_version: Previous version operators should pin for recovery.

    Returns:
        PASS outcome carrying the rollback recovery command evidence.
    """
    message = (
        f"Simulated yank of release {tag}. Version would be marked yanked on PyPI per PEP 592."
    )
    recovery = f"pip install taketurn=={prior_version}"
    return StageOutcome(
        name="yank-dry-run",
        status=CheckStatus.PASS,
        detail=f"{message} Rollback command: {recovery}",
        evidence={"tag": tag, "recovery_command": recovery},
    )


def run_stage_publish() -> StageOutcome:
    """Record publish as honestly ENVIRONMENT_LIMITED per C-3.

    Returns:
        ENVIRONMENT_LIMITED outcome; never PASS by design (C-3).
    """
    return StageOutcome(
        name="publish",
        status=CheckStatus.ENVIRONMENT_LIMITED,
        detail=PUBLISH_DETAIL,
        evidence={
            "constraint": "C-3",
            "concern_ref": "642e03f9",
            "blocked_actions": "publish-testpypi,tag-push,github-release",
            "status": "ENVIRONMENT_LIMITED",
        },
    )


def _default_stage_runners(
    repo_root: Path, tag: str, chain: Sequence[str]
) -> dict[str, Callable[[], StageOutcome]]:
    dist_dir = repo_root / "dist"
    chain_list = list(chain)
    return {
        "build": lambda: run_stage_build(repo_root, dist_dir),
        "integrity-check": lambda: run_stage_integrity(repo_root, tag, chain_list),
        "twine-check": lambda: run_stage_twine(dist_dir),
        "clean-venv-install": lambda: run_stage_clean_venv(dist_dir),
        "publish": lambda: run_stage_publish(),
    }


def run_release_dry_run(
    repo_root: Path,
    tag: str,
    chain: Sequence[str],
    stage_runners: Mapping[str, Callable[[], StageOutcome]] | None = None,
) -> list[StageOutcome]:
    """Coordinate stages in order with short-circuit on FAIL.

    Args:
        repo_root: Repository root for default stage runners.
        tag: Release tag forwarded to the integrity stage.
        chain: Needs-chain forwarded to the integrity stage.
        stage_runners: Injectable per-stage callables keyed by STAGE_ORDER.

    Returns:
        Ordered stage outcomes, truncated at the first FAIL.
    """
    runners = (
        dict(stage_runners)
        if stage_runners is not None
        else _default_stage_runners(repo_root, tag, chain)
    )
    outcomes: list[StageOutcome] = []
    for stage_name in STAGE_ORDER:
        outcome = runners[stage_name]()
        outcomes.append(outcome)
        if outcome.status is CheckStatus.FAIL:
            return outcomes
    return outcomes


def main(
    argv: Sequence[str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    stage_runners: Mapping[str, Callable[[], StageOutcome]] | None = None,
) -> int:
    """CLI entrypoint: run stages, print verdict lines, return exit code.

    Args:
        argv: CLI args (defaults to sys.argv when None).
        stdout: Injectable text stream for verdict lines.
        stderr: Injectable text stream for failure/FATAL reports.
        stage_runners: Injectable per-stage callables for tests.

    Returns:
        Exit code: 0 iff no FAIL, 1 on stage FAIL, 2 on runner error.
    """
    if stdout is None:
        stdout = sys.stdout
    if stderr is None:
        stderr = sys.stderr
    parser = argparse.ArgumentParser(description="Run the local release dry run.")
    parser.add_argument("--repo-root", default=None)
    parser.add_argument("--tag", default="v0.0.1")
    parser.add_argument("--chain", default=",".join(DEFAULT_CHAIN))
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--yank-dry-run",
        action="store_true",
        help="Simulate version yank and display recovery guidance",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if bool(args.yank_dry_run):
        prior = _prior_version(str(args.tag))
        outcome = run_stage_yank_dry_run(str(args.tag), prior)
        stdout.write(format_stage_summary(outcome) + "\n")
        stdout.write(f"Rollback command: pip install taketurn=={prior}\n")
        stdout.flush()
        return EXIT_SUCCESS
    repo_root = (
        Path(args.repo_root).resolve() if args.repo_root else Path(__file__).resolve().parents[1]
    )
    chain = [s.strip() for s in str(args.chain).split(",") if s.strip()]
    runners = (
        dict(stage_runners)
        if stage_runners is not None
        else _default_stage_runners(repo_root, str(args.tag), chain)
    )
    try:
        outcomes = run_release_dry_run(
            repo_root=repo_root, tag=str(args.tag), chain=chain, stage_runners=runners
        )
        if bool(args.json):
            payload: dict[str, Any] = {
                "tag": str(args.tag),
                "stages": [
                    {
                        "name": o.name,
                        "status": o.status.value,
                        "detail": o.detail,
                        "evidence": dict(o.evidence),
                    }
                    for o in outcomes
                ],
            }
            stdout.write(json.dumps(payload, indent=2) + "\n")
        else:
            for outcome in outcomes:
                stdout.write(format_stage_summary(outcome) + "\n")
        stdout.flush()
        exit_code, failures = evaluate_dry_run_verdicts(outcomes)
        if exit_code != 0:
            stderr.write("FAIL: Release dry run encountered failures:\n")
            for msg in failures:
                stderr.write(f"  - {msg}\n")
            stderr.flush()
        return exit_code
    except Exception as exc:  # noqa: BLE001
        stderr.write(f"FATAL: Unhandled runner error: {exc}\n")
        stderr.flush()
        return EXIT_RUNNER_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
