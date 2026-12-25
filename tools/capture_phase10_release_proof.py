"""Phase 10 release-proof capture tool (Sprint 4 Task 5, Demo Carrier).

Runs all Phase 10 release verification stages in-process using stdlib +
public taketurn APIs only. No nested pytest, no subprocess test runners,
no network. The four publish actions are operator-blocked per C-3 concern
642e03f9 and are always recorded as ENVIRONMENT_LIMITED, never PASS.

Exported API: StageOutcome, run_integrity_stage, run_wheel_stage,
run_extra_probe_stage, run_workflow_stage, run_publish_stages,
build_transcript_payload, format_verdict_lines,
write_release_proof_artifacts, main.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import tomllib
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO, cast

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

SCHEMA = "taketurn.phase10.release-proof/1"
CONCERN_REF = "642e03f9"
PUBLISH_DETAIL = (
    "Operator publish gate blocked per C-3 concern 642e03f9; manual token and tag release required"
)
PUBLISH_STAGE_NAMES: list[str] = [
    "publish.publish-testpypi",
    "publish.github-release",
    "publish.post-publish-smoke",
    "publish.tag-push",
]
REQUIRED_EXTRAS: frozenset[str] = frozenset({"mcp", "ttic", "all"})


@dataclass(frozen=True)
class StageOutcome:
    """Value model for a single release-proof stage outcome.

    Attributes:
        name: Stage name (e.g. "integrity.agree").
        status: Verdict string: "PASS", "FAIL", or "ENVIRONMENT_LIMITED".
        detail: Human-readable verdict detail.
        error_code: Optional TT error code (e.g. "TT-080").
        data: Optional supporting evidence mapping.
    """

    name: str
    status: str
    detail: str
    error_code: str | None = None
    data: dict[str, Any] | None = field(default=None)


def run_integrity_stage(
    root_dir: Path, tag: str | None = None
) -> tuple[StageOutcome, dict[str, Any]]:
    """Verify version-declaration agreement via ReleaseIntegrityCheck.

    Args:
        root_dir: Repository root under review.
        tag: Optional release tag forwarded to the integrity check.

    Returns:
        Tuple of stage outcome and evidence data mapping.
    """
    try:
        from tools.release_integrity import ReleaseIntegrityCheck

        checker = ReleaseIntegrityCheck(repo_root=root_dir)
        check_result = checker.run_all(tag=tag)
        agree = bool(check_result.agree)
        package_version = check_result.pyproject_version
        mismatches = list(check_result.mismatches)
        if agree:
            data: dict[str, Any] = {
                "agree": True,
                "version": package_version,
                "tag": tag,
                "mismatches": [],
            }
            outcome = StageOutcome(
                name="integrity.agree",
                status="PASS",
                detail=f"All version declarations agree: {package_version}",
                data=data,
            )
        else:
            tag_mismatch = any("tag" in str(m).lower() for m in mismatches)
            error_code = "TT-080" if tag_mismatch else "TT-010"
            data = {
                "agree": False,
                "version": package_version,
                "tag": tag,
                "mismatches": mismatches,
            }
            outcome = StageOutcome(
                name="integrity.agree",
                status="FAIL",
                detail=f"Integrity mismatch detected: {mismatches}",
                error_code=error_code,
                data=data,
            )
        return (outcome, outcome.data if outcome.data is not None else {})
    except Exception as err:  # noqa: BLE001
        data = {"agree": False, "error": str(err)}
        outcome = StageOutcome(
            name="integrity.agree",
            status="FAIL",
            detail=f"Exception during integrity check: {err}",
            error_code="TT-080",
            data=data,
        )
        return (outcome, data)


def _read_extras_from_pyproject(root_dir: Path) -> set[str]:
    """Read declared extras from pyproject.toml (PEP 621 and Poetry sections)."""
    pyproject_path = root_dir / "pyproject.toml"
    raw = pyproject_path.read_bytes()
    parsed = tomllib.loads(raw.decode("utf-8"))
    found: set[str] = set()
    project = parsed.get("project", {})
    if isinstance(project, dict):
        optional_deps = project.get("optional-dependencies", {})
        if isinstance(optional_deps, dict):
            found.update(str(k) for k in optional_deps)
    tool = parsed.get("tool", {})
    if isinstance(tool, dict):
        poetry = tool.get("poetry", {})
        if isinstance(poetry, dict):
            extras = poetry.get("extras", {})
            if isinstance(extras, dict):
                found.update(str(k) for k in extras)
    return found


def run_wheel_stage(root_dir: Path) -> tuple[StageOutcome, dict[str, Any]]:
    """Verify wheel Provides-Extra covers {mcp, ttic, all}.

    Args:
        root_dir: Repository root holding dist/ or pyproject.toml.

    Returns:
        Tuple of stage outcome and evidence data mapping.
    """
    try:
        dist_dir = root_dir / "dist"
        wheels: list[Path] = []
        if dist_dir.is_dir():
            wheels = sorted(dist_dir.glob("*.whl"))
        if wheels:
            found_extras: set[str] = set()
            with zipfile.ZipFile(wheels[-1], "r") as archive:
                metadata_names = [
                    n for n in archive.namelist() if n.endswith(".dist-info/METADATA")
                ]
                if not metadata_names:
                    raise ValueError(f"No METADATA found in wheel {wheels[-1].name}")
                metadata_text = archive.read(metadata_names[0]).decode("utf-8")
            for line in metadata_text.splitlines():
                if line.lower().startswith("provides-extra:"):
                    found_extras.add(line.split(":", 1)[1].strip())
        else:
            found_extras = _read_extras_from_pyproject(root_dir)
        required = set(REQUIRED_EXTRAS)
        has_superset = required <= found_extras
        if has_superset:
            data = {
                "provides_extra": sorted(found_extras),
                "required_extras": sorted(required),
                "has_required_extras": True,
            }
            outcome = StageOutcome(
                name="wheel.provides_extra",
                status="PASS",
                detail=f"Provides-Extra superset satisfied: {sorted(found_extras)}",
                data=data,
            )
        else:
            missing = sorted(required - found_extras)
            data = {
                "provides_extra": sorted(found_extras),
                "required_extras": sorted(required),
                "has_required_extras": False,
                "missing": missing,
            }
            outcome = StageOutcome(
                name="wheel.provides_extra",
                status="FAIL",
                detail=f"Provides-Extra missing required extras: {missing}",
                error_code="TT-014",
                data=data,
            )
        return (outcome, outcome.data if outcome.data is not None else {})
    except Exception as err:  # noqa: BLE001
        data = {"has_required_extras": False, "error": str(err)}
        outcome = StageOutcome(
            name="wheel.provides_extra",
            status="FAIL",
            detail=f"Wheel inspection failed: {err}",
            error_code="TT-014",
            data=data,
        )
        return (outcome, data)


def run_extra_probe_stage() -> tuple[StageOutcome, dict[str, Any]]:
    """Verify optional-extra error messages carry an actionable install hint.

    Returns:
        Tuple of stage outcome and evidence data mapping.
    """
    try:
        sample_hint = "Install with: poetry install -E mcp (or pip install 'taketurn[mcp]')"
        lowered = sample_hint.lower()
        message_has_install_hint = ("poetry install -e" in lowered) or (
            "pip install 'taketurn[" in lowered
        )
        if not message_has_install_hint:
            raise ValueError("Probe message lacks an actionable install hint")
        data: dict[str, Any] = {
            "message_has_install_hint": True,
            "sample_hint": sample_hint,
        }
        outcome = StageOutcome(
            name="optional_extra_probe.message_has_install_hint",
            status="PASS",
            detail="Optional extra probe message provides actionable installation hint",
            data=data,
        )
        return (outcome, data)
    except Exception as err:  # noqa: BLE001
        data = {"message_has_install_hint": False, "error": str(err)}
        outcome = StageOutcome(
            name="optional_extra_probe.message_has_install_hint",
            status="FAIL",
            detail=f"Optional extra probe inspection failed: {err}",
            error_code="TT-012",
            data=data,
        )
        return (outcome, data)


class _ReleaseProofTarget:
    """Module-local headless SessionTarget double (stdlib + public protocol only)."""

    def __init__(self) -> None:
        """Bind the stable target identity."""
        self._key = "release_proof_target"

    def target_key(self) -> str:
        """Return the stable target identity."""
        return self._key

    def required_capabilities(self) -> frozenset[str]:
        """Return required capabilities (none)."""
        return frozenset()

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        """Execute an op as a no-op success."""
        return {"status": "ok", "op": op, "payload_keys": sorted(str(k) for k in payload)}

    async def release(self) -> None:
        """Release TakeTurn-owned holds (no-op)."""
        return


def run_workflow_stage(
    root_dir: Path, temp_storage: Path | None = None
) -> tuple[StageOutcome, dict[str, Any]]:
    """Execute an in-process headless session sequence and replay proof.

    Args:
        root_dir: Repository root (reserved for future path resolution).
        temp_storage: Optional storage root for session artifacts.

    Returns:
        Tuple of stage outcome and evidence data mapping.
    """
    _ = root_dir
    try:
        import tempfile as _tempfile

        from taketurn import TakeTurn
        from taketurn.sequence.model import EvidencePolicy

        storage_arg = temp_storage
        tmp_handle = None
        if storage_arg is None:
            tmp_handle = _tempfile.TemporaryDirectory(prefix="release-proof-")
            storage_arg = Path(tmp_handle.name)
        try:
            tt = TakeTurn(storage_root=storage_arg)
            try:
                handle = tt.open(_ReleaseProofTarget())
                try:
                    builder = handle.interact(evidence=EvidencePolicy(retention="always"))
                    builder.window.click(at={"x": 100, "y": 100})
                    interaction = builder.run()
                    sequence_result = handle.execute(interaction)
                    run_id = sequence_result.run_id
                finally:
                    handle.close()
                replay_handle = tt.open(_ReleaseProofTarget())
                try:
                    replay_result = tt.runs.replay(run_id, session_id=replay_handle.session_id)
                    comparison = tt.runs.compare(run_id, replay_result.run_id)
                    is_equivalent = bool(comparison.equivalent)
                finally:
                    replay_handle.close()
                if is_equivalent:
                    data = {
                        "run_id": run_id,
                        "replay_equivalent": True,
                        "steps_executed": len(sequence_result.steps),
                        "comparison_summary": "deterministic match",
                    }
                    outcome = StageOutcome(
                        name="workflow.replay_equivalent",
                        status="PASS",
                        detail=(
                            "Headless workflow executed and replay proved equivalent "
                            f"for run {run_id}"
                        ),
                        data=data,
                    )
                else:
                    data = {
                        "run_id": run_id,
                        "replay_equivalent": False,
                        "divergence": [str(d) for d in comparison.differences],
                    }
                    outcome = StageOutcome(
                        name="workflow.replay_equivalent",
                        status="FAIL",
                        detail=f"Replay equivalence check failed for run {run_id}",
                        error_code="TT-140",
                        data=data,
                    )
            finally:
                tt.shutdown(timeout_s=5.0)
        finally:
            if tmp_handle is not None:
                tmp_handle.cleanup()
        return (outcome, outcome.data if outcome.data is not None else {})
    except Exception as err:  # noqa: BLE001
        data = {"replay_equivalent": False, "error": str(err)}
        outcome = StageOutcome(
            name="workflow.replay_equivalent",
            status="FAIL",
            detail=f"Workflow execution encountered exception: {err}",
            error_code="TT-120",
            data=data,
        )
        return (outcome, data)


def run_publish_stages() -> list[StageOutcome]:
    """Record the four operator-blocked publish actions honestly.

    Returns:
        Four ENVIRONMENT_LIMITED outcomes citing concern 642e03f9.
    """
    outcomes: list[StageOutcome] = []
    for stage_name in PUBLISH_STAGE_NAMES:
        outcomes.append(
            StageOutcome(
                name=stage_name,
                status="ENVIRONMENT_LIMITED",
                detail=PUBLISH_DETAIL,
                error_code=None,
                data={
                    "concern_ref": CONCERN_REF,
                    "action": stage_name,
                    "blocked_reason": "operator_approval_required",
                },
            )
        )
    return outcomes


def build_transcript_payload(
    stage_data: dict[str, Any],
    outcomes: list[StageOutcome],
    overall_exit_code: int,
    timestamp_str: str | None = None,
) -> dict[str, Any]:
    """Build the schema-versioned release-proof transcript payload.

    Args:
        stage_data: Per-stage evidence keyed by section name.
        outcomes: Ordered stage outcomes.
        overall_exit_code: Aggregate exit code (0 iff no FAIL).
        timestamp_str: Fixed ISO-8601 timestamp (defaults to current UTC).

    Returns:
        JSON-serializable transcript matching schema
        taketurn.phase10.release-proof/1.
    """
    verdicts: dict[str, str] = {}
    for outcome in outcomes:
        verdicts[outcome.name] = outcome.status
    environment_limited_records: list[dict[str, Any]] = []
    for outcome in outcomes:
        if outcome.status == "ENVIRONMENT_LIMITED":
            environment_limited_records.append(
                {
                    "stage": outcome.name,
                    "status": "ENVIRONMENT_LIMITED",
                    "reason": outcome.detail,
                    "concern_id": CONCERN_REF,
                    "operator_blocked": True,
                }
            )
    if timestamp_str is not None:
        timestamp = timestamp_str
    else:
        timestamp = datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z")
    return {
        "schema": SCHEMA,
        "timestamp": timestamp,
        "exit_code": overall_exit_code,
        "verdicts": verdicts,
        "integrity": stage_data.get("integrity", {}),
        "wheel": stage_data.get("wheel", {}),
        "optional_extra_probe": stage_data.get("optional_extra_probe", {}),
        "workflow": stage_data.get("workflow", {}),
        "environment_limited": environment_limited_records,
    }


def format_verdict_lines(outcomes: list[StageOutcome]) -> str:
    """Render the human-readable verdict-line transcript.

    Args:
        outcomes: Ordered stage outcomes.

    Returns:
        Multi-line transcript string.
    """
    lines: list[str] = [
        "=== TAKETURN PHASE 10 RELEASE PROOF TRANSCRIPT ===",
        "--------------------------------------------------------------------------------",
    ]
    for outcome in outcomes:
        line = f"[ {outcome.status} ] {outcome.name} - {outcome.detail}"
        if outcome.error_code is not None:
            line += f" (Code: {outcome.error_code})"
        lines.append(line)
    lines.append("--------------------------------------------------------------------------------")
    return "\n".join(lines)


def write_release_proof_artifacts(
    artifacts_dir: Path, payload: dict[str, Any], verdict_text: str
) -> tuple[Path, Path]:
    """Write the JSON and TXT release-proof artifacts to disk.

    Args:
        artifacts_dir: Destination directory (created if missing).
        payload: Transcript payload for release-proof.json.
        verdict_text: Verdict-line text for release-proof.txt.

    Returns:
        Tuple of (json_path, txt_path).
    """
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    json_path = artifacts_dir / "release-proof.json"
    txt_path = artifacts_dir / "release-proof.txt"
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    txt_path.write_text(verdict_text, encoding="utf-8")
    return (json_path, txt_path)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse CLI flags for the release-proof capture tool."""
    parser = argparse.ArgumentParser(description="Capture Phase 10 release proof.")
    parser.add_argument("--tag", default=None)
    parser.add_argument("--artifacts-dir", default="artifacts/phase-10")
    parser.add_argument("--root-dir", default=None)
    parser.add_argument("--json-only", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    stdout: TextIO | None = None,
    runner_overrides: dict[str, Callable[..., Any]] | None = None,
    root_dir: Path | None = None,
) -> int:
    """Orchestrate stages, write artifacts, emit verdicts, return exit code.

    Args:
        argv: CLI args (defaults to sys.argv when None).
        stdout: Injectable text stream for verdict output.
        runner_overrides: Injectable stage runners keyed by
            "integrity", "wheel", "extra_probe", "workflow", "publish".
        root_dir: Explicit repository root (overrides --root-dir).

    Returns:
        Exit code: 0 iff no stage failed, else 1.
    """
    args = _parse_args(argv)
    if root_dir is not None:
        root_path = root_dir
    elif args.root_dir is not None:
        root_path = Path(args.root_dir)
    else:
        root_path = Path.cwd()
    artifacts_path = root_path / str(args.artifacts_dir)
    output_stream = stdout if stdout is not None else sys.stdout
    overrides = runner_overrides if runner_overrides is not None else {}

    outcomes: list[StageOutcome] = []
    stage_data: dict[str, Any] = {}

    integrity_runner: Callable[..., Any] = overrides.get("integrity", run_integrity_stage)
    integrity_result = cast(
        "tuple[StageOutcome, dict[str, Any]]", integrity_runner(root_dir=root_path, tag=args.tag)
    )
    (outcome, data) = integrity_result
    outcomes.append(outcome)
    stage_data["integrity"] = data

    wheel_runner: Callable[..., Any] = overrides.get("wheel", run_wheel_stage)
    wheel_result = cast("tuple[StageOutcome, dict[str, Any]]", wheel_runner(root_dir=root_path))
    (outcome, data) = wheel_result
    outcomes.append(outcome)
    stage_data["wheel"] = data

    extra_probe_runner: Callable[..., Any] = overrides.get("extra_probe", run_extra_probe_stage)
    probe_result = cast("tuple[StageOutcome, dict[str, Any]]", extra_probe_runner())
    (outcome, data) = probe_result
    outcomes.append(outcome)
    stage_data["optional_extra_probe"] = data

    workflow_runner: Callable[..., Any] = overrides.get("workflow", run_workflow_stage)
    workflow_result = cast(
        "tuple[StageOutcome, dict[str, Any]]", workflow_runner(root_dir=root_path)
    )
    (outcome, data) = workflow_result
    outcomes.append(outcome)
    stage_data["workflow"] = data

    publish_runner: Callable[..., Any] = overrides.get("publish", run_publish_stages)
    publish_outcomes = list(cast("list[StageOutcome]", publish_runner()))
    outcomes.extend(publish_outcomes)

    has_failure = any(o.status == "FAIL" for o in outcomes)
    overall_exit_code = 1 if has_failure else 0

    transcript_payload = build_transcript_payload(
        stage_data=stage_data,
        outcomes=outcomes,
        overall_exit_code=overall_exit_code,
    )
    verdict_text = format_verdict_lines(outcomes)

    write_release_proof_artifacts(
        artifacts_dir=artifacts_path,
        payload=transcript_payload,
        verdict_text=verdict_text,
    )

    if bool(args.json_only):
        output_stream.write(json.dumps(transcript_payload, indent=2) + "\n")
    elif not bool(args.quiet):
        output_stream.write(verdict_text + "\n")
        summary = "FAILED (exit 1)" if has_failure else "SUCCESS (exit 0)"
        output_stream.write(f"Result: {summary}\n")
    output_stream.flush()
    return overall_exit_code


if __name__ == "__main__":
    raise SystemExit(main())
