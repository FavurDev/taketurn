"""Phase 7 release-wide secret scan profile: deterministic shards, merge and calibration (ADR-709, ADR-711). Stdlib only."""

from __future__ import annotations

import argparse
import fnmatch
import getpass
import hashlib
import json
import os
import re
import shutil
import tarfile
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from harness.errors import HarnessError
from harness.gitcmd import GitMissingError, GitTimeoutError, run_git
from harness.secret_scan import (
    CONTROL_BEARER,
    CONTROL_TOKEN,
    EXIT_CLEAN,
    EXIT_CONTROL_MISSED,
    EXIT_HIT,
    PRINTABLE_RUN_MIN_LEN,
    ScanHit,
    SuppressedHit,
    _default_git_runner,
    _discover_repo_root,
    detect_line_with_exclusions,
    mask_value,
    run_bearer_control,
    run_png_text_chunk_control,
    run_positive_control,
    scan_outputs,
)

RELEASE_SHARDS = 16
RELEASE_SHARD_BUDGET_S = 90
RELEASE_EXIT_INCOMPLETE = 4
RELEASE_CONTROL_KEYS: tuple[str, ...] = ("ttic_token", "mcp_bearer", "png_text_chunk")
RELEASE_GROUP_ORDER: tuple[str, ...] = ("tracked", "run_packages", "clips", "logs", "evidence")
RELEASE_RUN_ROOTS: tuple[str, ...] = (
    ".taketurn*",
    "demos/2048game/taketurn-demo/.taketurn*",
)
RELEASE_CLIPS_ROOTS: tuple[str, ...] = (
    "clips",
    "demos/2048game/taketurn-demo/clips",
)
RELEASE_EVIDENCE_ROOTS: tuple[str, ...] = (
    "docs/evidence",
    "docs/img",
    "demos/2048game/taketurn-demo/docs/evidence",
    "demos/2048game/taketurn-demo/docs/img",
)
RELEASE_LOG_ROOTS: tuple[str, ...] = (
    ".taketurn/harness-records",
    "demos/2048game/taketurn-demo/.taketurn/harness-records",
)
RELEASE_LOG_NAME_PATTERNS: tuple[str, ...] = ("*.log", "stdout*.txt", "stderr*.txt")
DEFAULT_RELEASE_SHARD_DIR = "docs/evidence/phase-7-sprint-3/scan-shards"
DEFAULT_RELEASE_REPORT_PATH = "docs/evidence/phase-7-sprint-3/secret-scan-release.json"
DEFAULT_BASELINE_PATH = "harness/secret_scan_baseline.json"
LEGACY_INVENTORY_REL_PATH = "docs/evidence/phase-7-sprint-2/legacy-hit-inventory.json"
SHARD_SCHEMA = "taketurn-demo/shard-report/1"
RELEASE_SCHEMA = "taketurn-demo/release-scan/1"
CALIBRATION_SCHEMA = "taketurn-demo/scan-calibration/1"


class ReleaseScanError(HarnessError):
    """Typed failure for release-profile target resolution, shard parsing, or merge."""

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message, reason=reason)


@dataclass(frozen=True)
class ScanTargetSet:
    """Sorted, de-duplicated release scan targets with group counts and digest."""

    paths: tuple[str, ...]
    groups: dict[str, int]
    target_digest: str


@dataclass(frozen=True)
class ShardSpec:
    """Validated 1-based shard specification ``K/N``."""

    k: int
    n: int


@dataclass(frozen=True)
class ShardReport:
    """Result of scanning one release shard with all three positive controls."""

    shard: dict[str, int]
    target_digest: str
    target_total: int
    groups: dict[str, int]
    files_assigned: int
    files_scanned: int
    elapsed_s: float
    hits: tuple[ScanHit, ...]
    suppressed: tuple[SuppressedHit, ...]
    excluded_identifier_shaped: int
    controls: dict[str, bool]
    control_detected: bool
    baseline_ok: bool


@dataclass(frozen=True)
class ReleaseReport:
    """Merged release-wide secret scan report across all shards."""

    schema: str
    profile: str
    target_digest: str | None
    target_total: int
    shards: list[dict[str, object]]
    shards_complete: bool
    shard_errors: list[dict[str, str]]
    groups: dict[str, int]
    files_scanned: int
    hits: tuple[dict[str, object], ...]
    suppressed: tuple[dict[str, object], ...]
    suppressed_by_rule: dict[str, int]
    controls: dict[str, bool]
    control_detected: bool
    legacy_41_disposition: dict[str, object]


def shard_index(relpath: str, n: int) -> int:
    """Compute the deterministic 0-based shard index for *relpath* across *n* shards.

    Args:
        relpath: Repo-relative POSIX file path.
        n: Total number of shards (must be >= 1).

    Returns:
        Zero-based shard index in ``[0, n - 1]``.

    Raises:
        ReleaseScanError: With ``reason="bad_shard_spec"`` if ``n < 1``.
    """
    if n < 1:
        raise ReleaseScanError("shard count must be >= 1", reason="bad_shard_spec")
    digest = hashlib.sha256(relpath.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % n


def partition_paths(paths: Sequence[str], k: int, n: int) -> tuple[str, ...]:
    """Select the sorted subset of *paths* assigned to 1-based shard ``k/n``.

    Args:
        paths: Sequence of repo-relative POSIX paths.
        k: 1-based shard index (``1 <= k <= n``).
        n: Total shard count (``n >= 1``).

    Returns:
        Sorted tuple of paths assigned to shard *k*.

    Raises:
        ReleaseScanError: With ``reason="bad_shard_spec"`` if *k* or *n* is out of range.
    """
    if n < 1 or k < 1 or k > n:
        raise ReleaseScanError("shard spec out of range", reason="bad_shard_spec")
    target = k - 1
    return tuple(sorted(p for p in paths if shard_index(p, n) == target))


def parse_shard_spec(text: str) -> ShardSpec:
    """Parse a CLI ``K/N`` shard specification string into a validated ``ShardSpec``.

    Args:
        text: Raw ``--shard`` argument value.

    Returns:
        Validated ``ShardSpec(k=k, n=n)``.

    Raises:
        ReleaseScanError: With ``reason="bad_shard_spec"`` on malformed or out-of-range input.
    """
    parts = text.strip().split("/")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ReleaseScanError("--shard must be K/N", reason="bad_shard_spec")
    k = int(parts[0])
    n = int(parts[1])
    if n < 1 or k < 1 or k > n:
        raise ReleaseScanError("shard spec out of range", reason="bad_shard_spec")
    return ShardSpec(k=k, n=n)


def _normalize_relpath(raw: str) -> str:
    """Normalize a repo-relative path to POSIX separators without a leading ``./``."""
    posix = raw.replace("\\", "/")
    while posix.startswith("./"):
        posix = posix[2:]
    return posix


def _scandir_files(root: Path, start: Path, collected: list[str]) -> None:
    """Recursively collect regular files under *start* without following symlinks."""
    try:
        with os.scandir(start) as entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        _scandir_files(root, Path(entry.path), collected)
                    elif entry.is_file(follow_symlinks=False):
                        rel = Path(entry.path).relative_to(root).as_posix()
                        collected.append(rel)
                except OSError:
                    continue
    except OSError:
        return


def _walk_roots(root: Path, root_specs: Sequence[str]) -> list[str]:
    """Expand *root_specs* (supporting trailing ``*`` prefixes) and collect regular files."""
    collected: list[str] = []
    for spec in root_specs:
        if spec.endswith("*"):
            prefix_path = Path(spec[:-1])
            parent = root / prefix_path.parent
            name_prefix = prefix_path.name
            try:
                with os.scandir(parent) as entries:
                    for entry in entries:
                        if not entry.name.startswith(name_prefix):
                            continue
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                _scandir_files(root, Path(entry.path), collected)
                            elif entry.is_file(follow_symlinks=False):
                                rel = Path(entry.path).relative_to(root).as_posix()
                                collected.append(rel)
                        except OSError:
                            continue
            except OSError:
                continue
        else:
            candidate = root / spec
            try:
                if candidate.is_symlink():
                    continue
                if candidate.is_dir():
                    _scandir_files(root, candidate, collected)
                elif candidate.is_file():
                    collected.append(candidate.relative_to(root).as_posix())
            except OSError:
                continue
    return collected


def resolve_release_targets(
    repo_root: Path,
    *,
    git_runner: Callable[[list[str]], tuple[int, bytes]] | None = None,
) -> ScanTargetSet:
    """Resolve the release target set across tracked, run-package, clips, logs, and evidence groups.

    Calls ``git ls-files -z`` directly via *git_runner* with no filesystem-walk fallback.

    Args:
        repo_root: Repository root directory.
        git_runner: Optional injectable git runner ``(argv) -> (returncode, stdout_bytes)``.

    Returns:
        Sorted, de-duplicated ``ScanTargetSet`` with priority-assigned group counts and SHA-256 digest.

    Raises:
        ReleaseScanError: With ``reason="git_failed"`` if git is missing, times out, or exits non-zero.
    """
    root = Path(repo_root)
    runner = git_runner if git_runner is not None else _default_git_runner

    try:
        code, out = runner(["git", "-C", str(root), "ls-files", "-z"])
    except (GitMissingError, GitTimeoutError, OSError) as exc:
        raise ReleaseScanError("git ls-files failed", reason="git_failed") from exc
    if code != 0:
        raise ReleaseScanError("git ls-files exited non-zero", reason="git_failed")

    decoded = out.decode("utf-8", errors="surrogateescape")
    tracked = [_normalize_relpath(entry) for entry in decoded.split("\x00") if entry]

    run_files = _walk_roots(root, RELEASE_RUN_ROOTS)
    clips_files = _walk_roots(root, RELEASE_CLIPS_ROOTS)
    evidence_files = _walk_roots(root, RELEASE_EVIDENCE_ROOTS)
    log_files = _walk_roots(root, RELEASE_LOG_ROOTS)
    for rel in evidence_files:
        basename = Path(rel).name
        if any(fnmatch.fnmatch(basename, pat) for pat in RELEASE_LOG_NAME_PATTERNS):
            log_files.append(rel)

    group_of: dict[str, str] = {}
    for group_name, items in (
        ("tracked", tracked),
        ("run_packages", run_files),
        ("clips", clips_files),
        ("logs", log_files),
        ("evidence", evidence_files),
    ):
        for rel in items:
            if rel not in group_of:
                group_of[rel] = group_name

    paths = tuple(sorted(group_of.keys()))
    counts = Counter(group_of.values())
    groups = {name: int(counts.get(name, 0)) for name in RELEASE_GROUP_ORDER}
    digest = hashlib.sha256("\n".join(paths).encode("utf-8")).hexdigest()
    return ScanTargetSet(paths=paths, groups=groups, target_digest=digest)


def _relativize_path(raw_path: str, root: Path) -> str:
    """Convert *raw_path* to a repo-relative POSIX path, never emitting an absolute path."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        try:
            rel = candidate.resolve().relative_to(root.resolve())
            return rel.as_posix()
        except ValueError:
            return candidate.name
    return _normalize_relpath(raw_path)


def run_shard(
    repo_root: Path,
    spec: ShardSpec,
    *,
    known_secrets: Sequence[str] = (),
    control_token: str | None = None,
    control_bearer: str | None = None,
    baseline_path: str | Path | None = None,
    git_runner: Callable[[list[str]], tuple[int, bytes]] | None = None,
    clock: Callable[[], float] | None = None,
) -> ShardReport:
    """Scan one release shard with all three positive controls in-invocation.

    Args:
        repo_root: Repository root directory.
        spec: Validated ``ShardSpec(k, n)`` for this shard.
        known_secrets: Optional known secret values to detect.
        control_token: Optional override for the synthetic TTIC control token.
        control_bearer: Optional override for the synthetic bearer control value.
        baseline_path: Optional path to the reviewed PR-5 baseline JSON; defaults to
            ``Path.cwd() / DEFAULT_BASELINE_PATH``.
        git_runner: Optional injectable git runner.
        clock: Optional monotonic clock callable returning seconds as ``float``.

    Returns:
        ``ShardReport`` with repo-relative POSIX paths and masked hit values.

    Raises:
        ReleaseScanError: With ``reason="git_failed"`` if git target resolution fails.
    """
    root = Path(repo_root)
    now = clock if clock is not None else time.monotonic
    started = now()

    targets = resolve_release_targets(root, git_runner=git_runner)
    assigned = partition_paths(targets.paths, spec.k, spec.n)
    abs_paths = [root / rel for rel in assigned]

    baseline = baseline_path if baseline_path is not None else (Path.cwd() / DEFAULT_BASELINE_PATH)

    report = scan_outputs(
        abs_paths,
        known_secrets=known_secrets,
        control_token=control_token,
        control_bearer=control_bearer,
        profile="release",
        targets={
            "tracked_files": targets.groups["tracked"],
            "run_roots": targets.groups["run_packages"],
            "evidence_roots": targets.groups["evidence"],
            "tracked_files_source": "git",
        },
        precision=True,
        baseline_path=baseline,
    )
    elapsed = round(now() - started, 3)

    hits = sorted(
        (
            ScanHit(
                path=_relativize_path(hit.path, root),
                line=hit.line,
                detector=hit.detector,
                masked=hit.masked,
            )
            for hit in report.hits
        ),
        key=lambda h: (h.path, h.line, h.detector, h.masked),
    )
    suppressed = sorted(
        (
            SuppressedHit(
                path=_relativize_path(item.path, root),
                line=item.line,
                detector=item.detector,
                masked=item.masked,
                rule=item.rule,
            )
            for item in report.suppressed
        ),
        key=lambda s: (s.path, s.line, s.detector, s.rule, s.masked),
    )
    controls = {
        "ttic_token": bool(report.controls.get("ttic_token", False)),
        "mcp_bearer": bool(report.controls.get("mcp_bearer", False)),
        "png_text_chunk": bool(report.controls.get("png_text_chunk", False)),
    }
    control_detected = all(controls[key] for key in RELEASE_CONTROL_KEYS) and bool(
        report.baseline_ok
    )

    return ShardReport(
        shard={"k": spec.k, "n": spec.n},
        target_digest=targets.target_digest,
        target_total=len(targets.paths),
        groups=dict(targets.groups),
        files_assigned=len(assigned),
        files_scanned=report.files_scanned,
        elapsed_s=elapsed,
        hits=tuple(hits),
        suppressed=tuple(suppressed),
        excluded_identifier_shaped=report.excluded_identifier_shaped,
        controls=controls,
        control_detected=control_detected,
        baseline_ok=bool(report.baseline_ok),
    )


def shard_report_to_dict(report: ShardReport) -> dict[str, object]:
    """Serialize a ``ShardReport`` to the shard JSON schema dictionary."""
    return {
        "schema": SHARD_SCHEMA,
        "profile": "release",
        "shard": {"k": report.shard["k"], "n": report.shard["n"]},
        "target_digest": report.target_digest,
        "target_total": report.target_total,
        "groups": dict(report.groups),
        "files_assigned": report.files_assigned,
        "files_scanned": report.files_scanned,
        "elapsed_s": report.elapsed_s,
        "controls": dict(report.controls),
        "control_detected": report.control_detected,
        "baseline_ok": report.baseline_ok,
        "excluded_identifier_shaped": report.excluded_identifier_shaped,
        "hits": [
            {"path": h.path, "line": h.line, "detector": h.detector, "masked": h.masked}
            for h in report.hits
        ],
        "suppressed": [
            {
                "path": s.path,
                "line": s.line,
                "detector": s.detector,
                "masked": s.masked,
                "rule": s.rule,
            }
            for s in report.suppressed
        ],
    }


def release_report_to_dict(report: ReleaseReport, *, exit_code: int) -> dict[str, object]:
    """Serialize a ``ReleaseReport`` to the merged release-scan JSON schema dictionary."""
    return {
        "schema": report.schema,
        "profile": report.profile,
        "target_digest": report.target_digest,
        "target_total": report.target_total,
        "shards": list(report.shards),
        "shards_complete": report.shards_complete,
        "shard_errors": list(report.shard_errors),
        "groups": dict(report.groups),
        "files_scanned": report.files_scanned,
        "hits": list(report.hits),
        "suppressed": list(report.suppressed),
        "suppressed_by_rule": dict(report.suppressed_by_rule),
        "controls": dict(report.controls),
        "control_detected": report.control_detected,
        "legacy_41_disposition": dict(report.legacy_41_disposition),
        "exit_code": exit_code,
    }


def write_json_lf(path: Path, payload: Mapping[str, object]) -> None:
    """Write *payload* as UTF-8 JSON with ``indent=2``, ``sort_keys=True``, and LF line endings."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def load_legacy_inventory(path: str | Path) -> dict[str, object]:
    """Load the Sprint 2 legacy-hit inventory and filter to the 41 non-PR-1 legacy hits.

    Never raises on missing or unreadable files; returns ``available=False`` instead.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "available": False,
            "source": LEGACY_INVENTORY_REL_PATH,
            "reason": "unreadable",
            "recorded_legacy_count": None,
            "dispositioned": 0,
            "by_rule": {},
            "hits": [],
        }

    recorded = int(data.get("recorded_legacy_count", 0))
    raw_hits = data.get("hits", [])
    legacy_hits = [h for h in raw_hits if isinstance(h, dict) and h.get("rule_id") != "PR-1"]
    rule_counts = Counter(str(h.get("rule_id", "")) for h in legacy_hits)
    by_rule = {rule: int(rule_counts[rule]) for rule in sorted(rule_counts)}
    return {
        "available": True,
        "source": LEGACY_INVENTORY_REL_PATH,
        "recorded_legacy_count": recorded,
        "dispositioned": len(legacy_hits),
        "by_rule": by_rule,
        "hits": [
            {
                "path": h["path"],
                "line": h["line"],
                "detector": h["detector"],
                "masked": h["masked"],
                "rule_id": h["rule_id"],
                "disposition": h["disposition"],
            }
            for h in legacy_hits
        ],
    }


def merge_shards(
    shard_dir: Path,
    *,
    known_secrets: Sequence[str] = (),
    control_token: str | None = None,
    control_bearer: str | None = None,
    legacy_inventory_path: str | Path | None = None,
) -> ReleaseReport:
    """Validate and merge all shard JSON reports in *shard_dir* into a ``ReleaseReport``.

    Args:
        shard_dir: Directory containing ``*.json`` shard reports.
        known_secrets: Optional known secret values for the merge-side control re-run.
        control_token: Optional override for the synthetic TTIC control token.
        control_bearer: Optional override for the synthetic bearer control value.
        legacy_inventory_path: Optional override path for the Sprint 2 legacy-hit inventory.

    Returns:
        ``ReleaseReport`` with completeness status, unioned hits/suppressed, and controls.

    Raises:
        ReleaseScanError: With ``reason="shard_dir_missing"`` if *shard_dir* does not exist.
    """
    directory = Path(shard_dir)
    if not directory.is_dir():
        raise ReleaseScanError("shard directory missing", reason="shard_dir_missing")

    errors: list[dict[str, str]] = []
    loaded: list[dict[str, object]] = []
    for file in sorted(directory.glob("*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            errors.append({"shard": file.name, "reason": "unreadable"})
            continue
        shard_info = data.get("shard") if isinstance(data, dict) else None
        if not isinstance(shard_info, dict) or "k" not in shard_info or "n" not in shard_info:
            errors.append({"shard": file.name, "reason": "unreadable"})
            continue
        loaded.append(data)

    ns = sorted({int(d["shard"]["n"]) for d in loaded})  # type: ignore[index]
    if len(loaded) == 0:
        errors.append({"shard": "0/0", "reason": "missing"})
        n = 0
    elif len(ns) > 1:
        errors.append({"shard": "mixed", "reason": "bad_n"})
        n = max(ns)
    else:
        n = ns[0]

    by_k: dict[int, dict[str, object]] = {}
    for d in loaded:
        k = int(d["shard"]["k"])  # type: ignore[index]
        if k in by_k:
            errors.append({"shard": f"{k}/{n}", "reason": "duplicate"})
        else:
            by_k[k] = d
    for k in range(1, n + 1):
        if k not in by_k:
            errors.append({"shard": f"{k}/{n}", "reason": "missing"})

    # Reference target_digest: shard k=1 if present, else most common digest, else None.
    reference_digest: str | None = None
    if 1 in by_k:
        ref_val = by_k[1].get("target_digest")
        reference_digest = str(ref_val) if ref_val is not None else None
    elif loaded:
        digest_counts = Counter(
            str(d.get("target_digest")) for d in loaded if d.get("target_digest") is not None
        )
        if digest_counts:
            reference_digest = digest_counts.most_common(1)[0][0]

    sorted_loaded = sorted(loaded, key=lambda d: int(d["shard"]["k"]))  # type: ignore[index]
    for d in sorted_loaded:
        k = int(d["shard"]["k"])  # type: ignore[index]
        if d.get("target_digest") != reference_digest:
            errors.append({"shard": f"{k}/{n}", "reason": "digest_mismatch"})

    totals = {int(d.get("target_total", -1)) for d in loaded}  # type: ignore[arg-type]
    target_total = 0 if not totals else (next(iter(totals)) if len(totals) == 1 else max(totals))
    if len(totals) > 1:
        errors.append({"shard": "mixed", "reason": "count_mismatch"})
    sum_assigned = sum(int(d.get("files_assigned", 0)) for d in loaded)  # type: ignore[arg-type]
    if len(loaded) > 0 and sum_assigned != target_total:
        errors.append({"shard": "all", "reason": "count_mismatch"})

    shards_complete = len(errors) == 0 and n >= 1 and len(by_k) == n

    # Union hits and suppressed, de-duplicated and sorted.
    hit_keys: set[tuple[str, int, str, str]] = set()
    hits_list: list[dict[str, object]] = []
    for d in sorted_loaded:
        for h in d.get("hits", []):  # type: ignore[union-attr]
            if not isinstance(h, dict):
                continue
            key = (str(h["path"]), int(h["line"]), str(h["detector"]), str(h["masked"]))
            if key not in hit_keys:
                hit_keys.add(key)
                hits_list.append(
                    {"path": key[0], "line": key[1], "detector": key[2], "masked": key[3]}
                )
    hits_list.sort(
        key=lambda h: (str(h["path"]), int(h["line"]), str(h["detector"]), str(h["masked"]))
    )  # type: ignore[arg-type]

    supp_keys: set[tuple[str, int, str, str, str]] = set()
    supp_list: list[dict[str, object]] = []
    for d in sorted_loaded:
        for s in d.get("suppressed", []):  # type: ignore[union-attr]
            if not isinstance(s, dict):
                continue
            key = (
                str(s["path"]),
                int(s["line"]),
                str(s["detector"]),
                str(s["masked"]),
                str(s["rule"]),
            )
            if key not in supp_keys:
                supp_keys.add(key)
                supp_list.append(
                    {
                        "path": key[0],
                        "line": key[1],
                        "detector": key[2],
                        "masked": key[3],
                        "rule": key[4],
                    }
                )
    supp_list.sort(
        key=lambda s: (
            str(s["path"]),
            int(s["line"]),
            str(s["detector"]),
            str(s["rule"]),
            str(s["masked"]),
        )  # type: ignore[arg-type]
    )
    supp_counts = Counter(str(s["rule"]) for s in supp_list)
    suppressed_by_rule = {rule: int(supp_counts[rule]) for rule in sorted(supp_counts)}

    # Shard controls + merge-side control re-run.
    # Missing shards are reported as shards_complete=False (exit 4), not missed controls (exit 3).
    shard_controls_ok = all(
        isinstance(d.get("controls"), dict)
        and all(bool(d["controls"].get(key, False)) for key in RELEASE_CONTROL_KEYS)  # type: ignore[index]
        and bool(d.get("baseline_ok", True))
        for d in loaded
    )

    secrets = tuple(s for s in known_secrets if s)
    token = CONTROL_TOKEN if control_token is None else control_token
    bearer = CONTROL_BEARER if control_bearer is None else control_bearer
    merge_controls = {
        "ttic_token": run_positive_control(token, secrets),
        "mcp_bearer": run_bearer_control(bearer, secrets),
        "png_text_chunk": run_png_text_chunk_control(token, secrets),
    }
    merge_controls_ok = all(merge_controls[key] for key in RELEASE_CONTROL_KEYS)
    control_detected = shard_controls_ok and merge_controls_ok

    # Summed group counts and files_scanned across loaded shards.
    groups = {name: 0 for name in RELEASE_GROUP_ORDER}
    files_scanned = 0
    shard_summaries: list[dict[str, object]] = []
    for d in sorted_loaded:
        files_scanned += int(d.get("files_scanned", 0))  # type: ignore[arg-type]
        raw_groups = d.get("groups")
        if isinstance(raw_groups, dict):
            for name in RELEASE_GROUP_ORDER:
                groups[name] += int(raw_groups.get(name, 0))
        shard_info = d["shard"]  # type: ignore[index]
        shard_summaries.append(
            {
                "k": int(shard_info["k"]),  # type: ignore[index]
                "n": int(shard_info["n"]),  # type: ignore[index]
                "files_assigned": int(d.get("files_assigned", 0)),  # type: ignore[arg-type]
                "files_scanned": int(d.get("files_scanned", 0)),  # type: ignore[arg-type]
                "elapsed_s": float(d.get("elapsed_s", 0.0)),  # type: ignore[arg-type]
                "controls": dict(d.get("controls", {})),  # type: ignore[arg-type]
            }
        )

    inventory_path = (
        legacy_inventory_path
        if legacy_inventory_path is not None
        else (Path.cwd() / LEGACY_INVENTORY_REL_PATH)
    )
    legacy = load_legacy_inventory(inventory_path)

    return ReleaseReport(
        schema=RELEASE_SCHEMA,
        profile="release",
        target_digest=reference_digest,
        target_total=target_total,
        shards=shard_summaries,
        shards_complete=shards_complete,
        shard_errors=errors,
        groups=groups,
        files_scanned=files_scanned,
        hits=tuple(hits_list),
        suppressed=tuple(supp_list),
        suppressed_by_rule=suppressed_by_rule,
        controls=merge_controls,
        control_detected=control_detected,
        legacy_41_disposition=legacy,
    )


def release_exit_code(report: ReleaseReport) -> int:
    """Apply release-scan exit precedence: ``3 > 4 > 1 > 0``."""
    if not report.control_detected:
        return EXIT_CONTROL_MISSED
    if not report.shards_complete:
        return RELEASE_EXIT_INCOMPLETE
    if report.hits:
        return EXIT_HIT
    return EXIT_CLEAN


def format_shard_line(report: ShardReport) -> str:
    """Format the single-line stdout summary for a completed shard run."""
    controls_text = "ok" if report.control_detected else "missed"
    k = report.shard["k"]
    n = report.shard["n"]
    return (
        f"SCAN_SHARD={k}/{n} FILES={report.files_scanned} "
        f"HITS={len(report.hits)} CONTROLS={controls_text} ELAPSED_S={report.elapsed_s:.3f}"
    )


def format_merge_line(report: ReleaseReport, out_path: str) -> str:
    """Format the single-line stdout summary for a completed merge run."""
    controls_text = "ok" if report.control_detected else "missed"
    complete_text = "true" if report.shards_complete else "false"
    code = release_exit_code(report)
    return (
        f"SCAN_MERGE SHARDS_COMPLETE={complete_text} HITS={len(report.hits)} "
        f"CONTROLS={controls_text} EXIT_CODE={code} REPORT={out_path}"
    )


def run_release_cli(
    args: argparse.Namespace,
    *,
    control_token: str | None,
    control_bearer: str | None,
    git_runner: Callable[[list[str]], tuple[int, bytes]] | None,
    clock: Callable[[], float] | None,
) -> int:
    """Dispatch ``--release --shard K/N`` and ``--release-merge DIR`` from ``secret_scan.main``."""
    repo_root = _discover_repo_root()
    env_value = os.environ.get(args.known_secret_env) or ""
    secrets: tuple[str, ...] = (env_value,) if env_value else ()
    baseline = args.baseline if args.baseline is not None else (Path.cwd() / DEFAULT_BASELINE_PATH)

    if args.release_merge is not None:
        shard_dir = Path(args.release_merge)
        out_path = Path(args.out) if args.out is not None else Path(DEFAULT_RELEASE_REPORT_PATH)
        try:
            report = merge_shards(
                shard_dir,
                known_secrets=secrets,
                control_token=control_token,
                control_bearer=control_bearer,
            )
        except ReleaseScanError as err:
            print(
                f"SCAN_MERGE SHARDS_COMPLETE=false HITS=0 CONTROLS=missed EXIT_CODE=4 REASON={err.reason}"
            )
            return RELEASE_EXIT_INCOMPLETE
        code = release_exit_code(report)
        payload = release_report_to_dict(report, exit_code=code)
        try:
            write_json_lf(out_path, payload)
        except OSError:
            print("SCAN_SHARD_ERROR reason=write_failed")
            return RELEASE_EXIT_INCOMPLETE
        print(format_merge_line(report, out_path.as_posix()))
        for entry in report.shard_errors:
            print(f"SCAN_SHARD_ERROR shard={entry['shard']} reason={entry['reason']}")
        return code

    try:
        spec = parse_shard_spec(str(args.shard))
        out_path = (
            Path(args.out)
            if args.out is not None
            else Path(DEFAULT_RELEASE_SHARD_DIR) / f"shard-{spec.k}-of-{spec.n}.json"
        )
        shard_report = run_shard(
            repo_root,
            spec,
            known_secrets=secrets,
            control_token=control_token,
            control_bearer=control_bearer,
            baseline_path=baseline,
            git_runner=git_runner,
            clock=clock,
        )
    except ReleaseScanError as err:
        print(f"SCAN_SHARD_ERROR reason={err.reason}")
        return RELEASE_EXIT_INCOMPLETE

    try:
        write_json_lf(out_path, shard_report_to_dict(shard_report))
    except OSError:
        print("SCAN_SHARD_ERROR reason=write_failed")
        return RELEASE_EXIT_INCOMPLETE

    print(format_shard_line(shard_report))
    if not shard_report.control_detected:
        return EXIT_CONTROL_MISSED
    if shard_report.hits:
        return EXIT_HIT
    return EXIT_CLEAN


# ---------------------------------------------------------------------------
# Phase 9 Sprint 3 Task 3 (D8, SOW:P9.11): archive-dir, privacy, allowlist, history
# ---------------------------------------------------------------------------

D8_ALLOWLIST_SCHEMA = "taketurn-demo/d8-allowlist/1"
D8_REPORT_SCHEMA = "taketurn-demo/d8-scan/1"
DEFAULT_D8_ALLOWLIST_PATH = "harness/d8_allowlist.json"
D8_EXIT_ERROR = 2
D8_GIT_TIMEOUT_S = 300.0
D8_PROGRESS_INTERVAL_S = 120.0
_D8_HEX64_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_D8_WILDCARD_CHARS = ("*", "?", "[", "]")
_D8_WIN_ABS_PATH_PATTERN = re.compile(r"""[A-Za-z]:\\[^\s"'<>|]+""")
_D8_POSIX_ABS_PATH_PATTERN = re.compile(
    r"""(?<![A-Za-z0-9_./])(?:/home/|/Users/|/root/)[^\s"'<>|]+"""
)


@dataclass(frozen=True)
class AllowlistEntry:
    """Single exact-fingerprint allowlist entry (no wildcards or globs)."""

    fingerprint: str
    path: str
    rule_id: str
    reason: str


@dataclass(frozen=True)
class D8Hit:
    """Single masked finding from a D8 directory or history scan."""

    path: str
    line: int
    detector: str
    masked: str
    fingerprint: str
    commit: str | None = None


@dataclass(frozen=True)
class D8AllowlistedHit:
    """Single masked finding suppressed by an exact-fingerprint allowlist entry."""

    path: str
    line: int
    detector: str
    masked: str
    fingerprint: str
    reason: str
    commit: str | None = None


@dataclass(frozen=True)
class D8Report:
    """Result of a D8 directory or git-history secret and privacy scan."""

    mode: str
    files_scanned: int
    hits: tuple[D8Hit, ...]
    allowlisted: tuple[D8AllowlistedHit, ...]
    controls: dict[str, bool]
    control_detected: bool
    elapsed_s: float
    scanned_files: tuple[str, ...] = ()
    skipped_files: tuple[str, ...] = ()
    blobs_scanned: int = 0


def compute_fingerprint(path: str, rule_id: str, matched_text: str) -> str:
    """Compute the exact SHA-256 fingerprint for a finding.

    Args:
        path: Repo- or archive-relative POSIX file path.
        rule_id: Detector / rule identifier.
        matched_text: Raw matched substring (hashed immediately, never stored).

    Returns:
        Lowercase 64-character hexadecimal SHA-256 digest.
    """
    norm_path = _normalize_relpath(path)
    payload = f"{norm_path}\x00{rule_id}\x00{matched_text}".encode()
    return hashlib.sha256(payload).hexdigest()


def load_allowlist(path: str | Path) -> tuple[AllowlistEntry, ...]:
    """Load and strictly validate a D8 exact-fingerprint allowlist JSON file.

    Rejects missing/empty/multiline reasons, malformed fingerprints, and any
    wildcard or glob characters in ``path`` or ``rule_id``.

    Args:
        path: Path to the allowlist JSON file.

    Returns:
        Tuple of validated :class:`AllowlistEntry` records.

    Raises:
        ReleaseScanError: With ``reason="invalid_allowlist"`` on any schema or
            validation error.
    """
    try:
        raw_data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReleaseScanError(
            "allowlist file is unreadable or invalid JSON",
            reason="invalid_allowlist",
        ) from exc

    if not isinstance(raw_data, dict):
        raise ReleaseScanError("allowlist root must be a JSON object", reason="invalid_allowlist")
    if raw_data.get("schema") != D8_ALLOWLIST_SCHEMA:
        raise ReleaseScanError("allowlist schema mismatch", reason="invalid_allowlist")
    raw_entries = raw_data.get("entries")
    if not isinstance(raw_entries, list):
        raise ReleaseScanError("allowlist entries must be a list", reason="invalid_allowlist")

    validated: list[AllowlistEntry] = []
    for idx, item in enumerate(raw_entries):
        if not isinstance(item, dict):
            raise ReleaseScanError(
                f"allowlist entry {idx} must be an object",
                reason="invalid_allowlist",
            )
        fp = item.get("fingerprint")
        entry_path = item.get("path")
        rule_id = item.get("rule_id")
        reason = item.get("reason")

        if not isinstance(fp, str) or not _D8_HEX64_PATTERN.match(fp):
            raise ReleaseScanError(
                f"allowlist entry {idx} fingerprint must be 64-char lowercase hex sha256",
                reason="invalid_allowlist",
            )
        if not isinstance(entry_path, str) or not entry_path.strip():
            raise ReleaseScanError(
                f"allowlist entry {idx} path must be non-empty",
                reason="invalid_allowlist",
            )
        if any(ch in entry_path for ch in _D8_WILDCARD_CHARS):
            raise ReleaseScanError(
                f"allowlist entry {idx} path must not contain wildcards or globs",
                reason="invalid_allowlist",
            )
        if entry_path.startswith("/") or "\\" in entry_path:
            raise ReleaseScanError(
                f"allowlist entry {idx} path must be a relative POSIX path",
                reason="invalid_allowlist",
            )
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise ReleaseScanError(
                f"allowlist entry {idx} rule_id must be non-empty",
                reason="invalid_allowlist",
            )
        if any(ch in rule_id for ch in _D8_WILDCARD_CHARS):
            raise ReleaseScanError(
                f"allowlist entry {idx} rule_id must not contain wildcards or globs",
                reason="invalid_allowlist",
            )
        if (
            not isinstance(reason, str)
            or not reason.strip()
            or "\n" in reason
            or "\r" in reason
        ):
            raise ReleaseScanError(
                f"allowlist entry {idx} reason must be a non-empty single-line string",
                reason="invalid_allowlist",
            )

        validated.append(
            AllowlistEntry(
                fingerprint=fp,
                path=entry_path,
                rule_id=rule_id,
                reason=reason.strip(),
            )
        )
    return tuple(validated)


def _detect_privacy_line(
    line: str,
    *,
    host_username_pattern: re.Pattern[str] | None,
) -> list[tuple[str, str]]:
    """Run D8 privacy detectors (host username and absolute Windows/POSIX paths) over one line."""
    found: list[tuple[str, str]] = []
    if host_username_pattern is not None:
        for match in host_username_pattern.finditer(line):
            found.append(("privacy_host_user", match.group(0)))
    for match in _D8_WIN_ABS_PATH_PATTERN.finditer(line):
        found.append(("privacy_abs_path", match.group(0)))
    for match in _D8_POSIX_ABS_PATH_PATTERN.finditer(line):
        found.append(("privacy_abs_path", match.group(0)))
    return found


def _build_host_username_pattern(host_username: str | None) -> re.Pattern[str] | None:
    """Compile a word-bounded regex for the host username when privacy scanning is active."""
    user = host_username
    if user is None:
        try:
            user = getpass.getuser()
        except (OSError, KeyError):
            user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    user = user.strip()
    if not user:
        return None
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(user) + r"(?![A-Za-z0-9_])")


def _scan_text_lines_d8(
    text: str,
    *,
    rel_path: str,
    known_secrets: Sequence[str],
    privacy: bool,
    host_username_pattern: re.Pattern[str] | None,
    allowlist_map: Mapping[str, AllowlistEntry],
    commit: str | None,
    hits_out: list[D8Hit],
    allowlisted_out: list[D8AllowlistedHit],
) -> None:
    """Scan UTF-8 text lines for secrets and optional privacy matches, applying exact allowlist."""
    for line_no, line in enumerate(text.splitlines(), start=1):
        pairs, _excluded = detect_line_with_exclusions(line, known_secrets)
        if privacy:
            pairs = list(pairs) + _detect_privacy_line(
                line,
                host_username_pattern=host_username_pattern,
            )
        seen: set[tuple[str, str]] = set()
        for detector, raw_value in pairs:
            if (detector, raw_value) in seen:
                continue
            seen.add((detector, raw_value))
            fp = compute_fingerprint(rel_path, detector, raw_value)
            masked = mask_value(raw_value)
            entry = allowlist_map.get(fp)
            if entry is not None:
                allowlisted_out.append(
                    D8AllowlistedHit(
                        path=rel_path,
                        line=line_no,
                        detector=detector,
                        masked=masked,
                        fingerprint=fp,
                        reason=entry.reason,
                        commit=commit,
                    )
                )
            else:
                hits_out.append(
                    D8Hit(
                        path=rel_path,
                        line=line_no,
                        detector=detector,
                        masked=masked,
                        fingerprint=fp,
                        commit=commit,
                    )
                )


def _scan_bytes_d8(
    raw: bytes,
    *,
    rel_path: str,
    known_secrets: Sequence[str],
    privacy: bool,
    host_username_pattern: re.Pattern[str] | None,
    allowlist_map: Mapping[str, AllowlistEntry],
    commit: str | None,
    hits_out: list[D8Hit],
    allowlisted_out: list[D8AllowlistedHit],
) -> None:
    """Scan raw file bytes as UTF-8 text or printable ASCII runs for D8 findings."""
    text: str | None = None
    if b"\x00" not in raw:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = None

    if text is not None:
        _scan_text_lines_d8(
            text,
            rel_path=rel_path,
            known_secrets=known_secrets,
            privacy=privacy,
            host_username_pattern=host_username_pattern,
            allowlist_map=allowlist_map,
            commit=commit,
            hits_out=hits_out,
            allowlisted_out=allowlisted_out,
        )
        return

    offset = 0
    raw_len = len(raw)
    while offset < raw_len:
        if 0x20 <= raw[offset] <= 0x7E:
            run_start = offset
            while offset < raw_len and 0x20 <= raw[offset] <= 0x7E:
                offset += 1
            run_bytes = raw[run_start:offset]
            if len(run_bytes) >= PRINTABLE_RUN_MIN_LEN:
                run_text = run_bytes.decode("ascii")
                line_no = raw.count(b"\n", 0, run_start) + 1
                pairs, _excluded = detect_line_with_exclusions(run_text, known_secrets)
                if privacy:
                    pairs = list(pairs) + _detect_privacy_line(
                        run_text,
                        host_username_pattern=host_username_pattern,
                    )
                for detector, raw_value in pairs:
                    fp = compute_fingerprint(rel_path, detector, raw_value)
                    masked = mask_value(raw_value)
                    entry = allowlist_map.get(fp)
                    if entry is not None:
                        allowlisted_out.append(
                            D8AllowlistedHit(
                                path=rel_path,
                                line=line_no,
                                detector=detector,
                                masked=masked,
                                fingerprint=fp,
                                reason=entry.reason,
                                commit=commit,
                            )
                        )
                    else:
                        hits_out.append(
                            D8Hit(
                                path=rel_path,
                                line=line_no,
                                detector=detector,
                                masked=masked,
                                fingerprint=fp,
                                commit=commit,
                            )
                        )
        else:
            offset += 1


def _run_d8_controls(
    *,
    known_secrets: Sequence[str],
    control_token: str | None,
    control_bearer: str | None,
) -> tuple[dict[str, bool], bool]:
    """Run all three mandatory positive controls for a D8 scan invocation."""
    token = CONTROL_TOKEN if control_token is None else control_token
    bearer = CONTROL_BEARER if control_bearer is None else control_bearer
    controls = {
        "ttic_token": run_positive_control(token, known_secrets),
        "mcp_bearer": run_bearer_control(bearer, known_secrets),
        "png_text_chunk": run_png_text_chunk_control(token, known_secrets),
    }
    return controls, all(controls[key] for key in RELEASE_CONTROL_KEYS)


def scan_directory(
    directory: Path,
    *,
    known_secrets: Sequence[str] = (),
    control_token: str | None = None,
    control_bearer: str | None = None,
    privacy: bool = False,
    host_username: str | None = None,
    allowlist_path: str | Path | None = None,
    clock: Callable[[], float] | None = None,
) -> D8Report:
    """Uncapped scan of every regular file under *directory* with positive controls.

    Args:
        directory: Root directory to walk recursively (e.g. extracted wheel/sdist).
        known_secrets: Optional known secret strings to match literally.
        control_token: Optional override for the synthetic TTIC control token.
        control_bearer: Optional override for the synthetic bearer control value.
        privacy: When ``True``, enable host-username and absolute-path privacy rules.
        host_username: Optional explicit host username for privacy scanning.
        allowlist_path: Optional path to a D8 exact-fingerprint allowlist JSON file.
        clock: Optional monotonic clock callable returning seconds as ``float``.

    Returns:
        Frozen :class:`D8Report` with masked findings and exact SHA-256 fingerprints.
    """
    root = Path(directory)
    now = clock if clock is not None else time.monotonic
    started = now()
    secrets = tuple(s for s in known_secrets if s)

    allowlist_map: dict[str, AllowlistEntry] = {}
    if allowlist_path is not None:
        for entry in load_allowlist(allowlist_path):
            allowlist_map[entry.fingerprint] = entry

    host_user_pattern = _build_host_username_pattern(host_username) if privacy else None

    collected: list[str] = []
    if root.is_dir():
        _scandir_files(root, root, collected)
    rel_paths = sorted({_normalize_relpath(p) for p in collected})

    hits: list[D8Hit] = []
    allowlisted: list[D8AllowlistedHit] = []
    scanned: list[str] = []
    skipped: list[str] = []

    for rel in rel_paths:
        file_path = root / rel
        try:
            raw = file_path.read_bytes()
        except OSError:
            skipped.append(rel)
            continue
        scanned.append(rel)
        _scan_bytes_d8(
            raw,
            rel_path=rel,
            known_secrets=secrets,
            privacy=privacy,
            host_username_pattern=host_user_pattern,
            allowlist_map=allowlist_map,
            commit=None,
            hits_out=hits,
            allowlisted_out=allowlisted,
        )

    controls, control_detected = _run_d8_controls(
        known_secrets=secrets,
        control_token=control_token,
        control_bearer=control_bearer,
    )
    hits.sort(key=lambda h: (h.path, h.line, h.detector, h.fingerprint))
    allowlisted.sort(key=lambda a: (a.path, a.line, a.detector, a.fingerprint))
    elapsed = round(now() - started, 3)

    return D8Report(
        mode="directory",
        files_scanned=len(scanned),
        hits=tuple(hits),
        allowlisted=tuple(allowlisted),
        controls=controls,
        control_detected=control_detected,
        elapsed_s=elapsed,
        scanned_files=tuple(scanned),
        skipped_files=tuple(skipped),
    )


def _map_history_blobs(
    repo_root: Path,
    *,
    git_timeout_s: float,
) -> list[tuple[str, str, str]]:
    """Enumerate git history blobs and map each blob SHA to ``(blob_sha, commit_sha, path)``."""
    try:
        rev_res = run_git(
            ["git", "-C", str(repo_root), "rev-list", "--all", "--objects"],
            cwd=repo_root,
            timeout_s=git_timeout_s,
        )
    except (GitMissingError, GitTimeoutError, OSError) as exc:
        raise ReleaseScanError("git rev-list --all --objects failed", reason="git_failed") from exc
    if rev_res.returncode != 0:
        raise ReleaseScanError("git rev-list --all --objects exited non-zero", reason="git_failed")

    rev_paths: dict[str, str] = {}
    for line in rev_res.stdout.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[1].strip():
            rev_paths.setdefault(parts[0].strip(), _normalize_relpath(parts[1].strip()))

    try:
        log_res = run_git(
            [
                "git",
                "-C",
                str(repo_root),
                "log",
                "--all",
                "-m",
                "--raw",
                "--no-abbrev",
                "--format=COMMIT %H",
            ],
            cwd=repo_root,
            timeout_s=git_timeout_s,
        )
    except (GitMissingError, GitTimeoutError, OSError) as exc:
        raise ReleaseScanError("git log --all -m --raw failed", reason="git_failed") from exc
    if log_res.returncode != 0:
        raise ReleaseScanError("git log --all -m --raw exited non-zero", reason="git_failed")

    blob_to_commit_path: dict[str, tuple[str, str]] = {}
    current_commit = ""
    for line in log_res.stdout.splitlines():
        if line.startswith("COMMIT "):
            current_commit = line[7:].strip()
            continue
        if not line.startswith(":") or "	" not in line:
            continue
        meta, path_part = line.split("	", 1)
        meta_parts = meta.split()
        if len(meta_parts) < 5:
            continue
        new_sha = meta_parts[3]
        if new_sha == "0" * 40 or not current_commit:
            continue
        dest_path = path_part.split("	")[-1].strip()
        blob_to_commit_path[new_sha] = (current_commit, _normalize_relpath(dest_path))

    ordered: list[tuple[str, str, str]] = []
    for blob_sha in sorted(rev_paths):
        mapped = blob_to_commit_path.get(blob_sha)
        if mapped is None:
            continue
        commit_sha, rel_path = mapped
        ordered.append((blob_sha, commit_sha, rel_path or rev_paths[blob_sha]))
    return ordered


def scan_history(
    repo_root: Path,
    *,
    known_secrets: Sequence[str] = (),
    control_token: str | None = None,
    control_bearer: str | None = None,
    privacy: bool = False,
    host_username: str | None = None,
    allowlist_path: str | Path | None = None,
    git_timeout_s: float = D8_GIT_TIMEOUT_S,
    progress_interval_s: float = D8_PROGRESS_INTERVAL_S,
    progress_sink: Callable[[str], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> D8Report:
    """Scan all git history blobs and map every finding back to its commit SHA and path.

    Routes all git invocations through :func:`harness.gitcmd.run_git` with
    *git_timeout_s* (default 300s) and emits a progress line at least every
    *progress_interval_s* seconds (default 120s, directive A6).

    Args:
        repo_root: Path to the git repository root.
        known_secrets: Optional known secret strings to match literally.
        control_token: Optional override for the synthetic TTIC control token.
        control_bearer: Optional override for the synthetic bearer control value.
        privacy: When ``True``, enable host-username and absolute-path privacy rules.
        host_username: Optional explicit host username for privacy scanning.
        allowlist_path: Optional path to a D8 exact-fingerprint allowlist JSON file.
        git_timeout_s: Timeout in seconds for each git subprocess call.
        progress_interval_s: Maximum seconds between progress lines (A6).
        progress_sink: Optional callable receiving each progress line string.
        clock: Optional monotonic clock callable returning seconds as ``float``.

    Returns:
        Frozen :class:`D8Report` with commit-mapped masked findings and fingerprints.
    """
    root = Path(repo_root)
    now = clock if clock is not None else time.monotonic
    started = now()
    last_progress = started
    emit_progress = progress_sink if progress_sink is not None else (lambda msg: print(msg, flush=True))
    secrets = tuple(s for s in known_secrets if s)

    allowlist_map: dict[str, AllowlistEntry] = {}
    if allowlist_path is not None:
        for entry in load_allowlist(allowlist_path):
            allowlist_map[entry.fingerprint] = entry

    host_user_pattern = _build_host_username_pattern(host_username) if privacy else None
    blobs = _map_history_blobs(root, git_timeout_s=git_timeout_s)

    hits: list[D8Hit] = []
    allowlisted: list[D8AllowlistedHit] = []
    total_blobs = len(blobs)
    scanned_blobs = 0

    for blob_sha, commit_sha, rel_path in blobs:
        current_t = now()
        if current_t - last_progress >= progress_interval_s:
            emit_progress(
                f"D8_HISTORY_PROGRESS scanned={scanned_blobs}/{total_blobs} "
                f"hits={len(hits)} elapsed_s={current_t - started:.1f}"
            )
            last_progress = current_t
        try:
            cat_res = run_git(
                ["git", "-C", str(root), "cat-file", "-p", blob_sha],
                cwd=root,
                timeout_s=git_timeout_s,
            )
        except (GitMissingError, GitTimeoutError, OSError) as exc:
            raise ReleaseScanError(
                f"git cat-file failed for {blob_sha}",
                reason="git_failed",
            ) from exc
        if cat_res.returncode != 0:
            continue
        scanned_blobs += 1
        _scan_text_lines_d8(
            cat_res.stdout,
            rel_path=rel_path,
            known_secrets=secrets,
            privacy=privacy,
            host_username_pattern=host_user_pattern,
            allowlist_map=allowlist_map,
            commit=commit_sha,
            hits_out=hits,
            allowlisted_out=allowlisted,
        )
        current_t = now()
        if current_t - last_progress >= progress_interval_s:
            emit_progress(
                f"D8_HISTORY_PROGRESS scanned={scanned_blobs}/{total_blobs} "
                f"hits={len(hits)} elapsed_s={current_t - started:.1f}"
            )
            last_progress = current_t

    controls, control_detected = _run_d8_controls(
        known_secrets=secrets,
        control_token=control_token,
        control_bearer=control_bearer,
    )
    hits.sort(key=lambda h: (h.commit or "", h.path, h.line, h.detector, h.fingerprint))
    allowlisted.sort(key=lambda a: (a.commit or "", a.path, a.line, a.detector, a.fingerprint))
    elapsed = round(now() - started, 3)

    return D8Report(
        mode="history",
        files_scanned=scanned_blobs,
        hits=tuple(hits),
        allowlisted=tuple(allowlisted),
        controls=controls,
        control_detected=control_detected,
        elapsed_s=elapsed,
        blobs_scanned=scanned_blobs,
    )


def d8_exit_code(report: D8Report) -> int:
    """Map a :class:`D8Report` to its process exit code (3 > 1 > 0)."""
    if not report.control_detected:
        return EXIT_CONTROL_MISSED
    if report.hits:
        return EXIT_HIT
    return EXIT_CLEAN


def d8_report_to_dict(report: D8Report) -> dict[str, object]:
    """Serialize a :class:`D8Report` to a JSON-compatible dictionary (no raw secrets)."""
    return {
        "schema": D8_REPORT_SCHEMA,
        "mode": report.mode,
        "files_scanned": report.files_scanned,
        "blobs_scanned": report.blobs_scanned,
        "scanned_files": list(report.scanned_files),
        "skipped_files": list(report.skipped_files),
        "elapsed_s": report.elapsed_s,
        "controls": dict(report.controls),
        "control_detected": report.control_detected,
        "hits": [
            {
                "path": h.path,
                "line": h.line,
                "detector": h.detector,
                "masked": h.masked,
                "fingerprint": h.fingerprint,
                **({"commit": h.commit} if h.commit is not None else {}),
            }
            for h in report.hits
        ],
        "allowlisted": [
            {
                "path": a.path,
                "line": a.line,
                "detector": a.detector,
                "masked": a.masked,
                "fingerprint": a.fingerprint,
                "reason": a.reason,
                **({"commit": a.commit} if a.commit is not None else {}),
            }
            for a in report.allowlisted
        ],
        "exit_code": d8_exit_code(report),
    }


def run_d8_cli(
    args: argparse.Namespace,
    *,
    control_token: str | None,
    control_bearer: str | None,
    clock: Callable[[], float] | None,
) -> int:
    """Dispatch ``--artifacts DIR`` and ``--history`` from ``secret_scan.main``."""
    env_value = os.environ.get(args.known_secret_env) or ""
    secrets: tuple[str, ...] = (env_value,) if env_value else ()
    allowlist = args.allowlist

    try:
        if args.artifacts is not None:
            report = scan_directory(
                Path(args.artifacts),
                known_secrets=secrets,
                control_token=control_token,
                control_bearer=control_bearer,
                privacy=bool(args.privacy),
                allowlist_path=allowlist,
                clock=clock,
            )
        else:
            repo_root = _discover_repo_root()
            report = scan_history(
                repo_root,
                known_secrets=secrets,
                control_token=control_token,
                control_bearer=control_bearer,
                privacy=bool(args.privacy),
                allowlist_path=allowlist,
                clock=clock,
            )
    except ReleaseScanError as err:
        print(f"D8_SCAN_ERROR reason={err.reason}")
        return D8_EXIT_ERROR

    code = d8_exit_code(report)
    if args.out is not None:
        write_json_lf(Path(args.out), d8_report_to_dict(report))

    controls_text = "ok" if report.control_detected else "missed"
    print(
        f"D8_SCAN mode={report.mode} files_scanned={report.files_scanned} "
        f"hits={len(report.hits)} allowlisted={len(report.allowlisted)} "
        f"controls={controls_text} exit_code={code}"
    )
    return code


@dataclass(frozen=True)
class ArchiveExtractResult:
    """Result of safely extracting a single wheel or sdist archive."""

    archive_name: str
    dest_dir: Path
    member_count: int
    extracted_files: int


def _validate_archive_member_path(raw_name: str, dest_root: Path) -> Path:
    """Validate an archive member path against traversal and escape outside *dest_root*.

    Args:
        raw_name: Raw member name as recorded in the zip or tar header.
        dest_root: Resolved destination directory root.

    Returns:
        Resolved target path guaranteed to lie inside *dest_root*.

    Raises:
        ReleaseScanError: With ``reason="unsafe_archive_member"`` if the path
            is absolute, contains drive prefixes, NUL bytes, ``..`` segments,
            or resolves outside *dest_root*.
    """
    if not raw_name or "\x00" in raw_name:
        raise ReleaseScanError(
            "archive member name is empty or contains NUL",
            reason="unsafe_archive_member",
        )
    normalized = raw_name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise ReleaseScanError(
            f"archive member has absolute or drive-prefixed path: {raw_name}",
            reason="unsafe_archive_member",
        )
    posix_path = PurePosixPath(normalized)
    if any(part == ".." for part in posix_path.parts):
        raise ReleaseScanError(
            f"archive member contains parent-directory traversal: {raw_name}",
            reason="unsafe_archive_member",
        )
    rel_parts = [part for part in posix_path.parts if part not in ("", ".")]
    target = (dest_root.joinpath(*rel_parts) if rel_parts else dest_root).resolve()
    if not target.is_relative_to(dest_root):
        raise ReleaseScanError(
            f"archive member escapes destination root: {raw_name}",
            reason="unsafe_archive_member",
        )
    return target


def extract_archive(src: str | Path, dest_dir: str | Path) -> ArchiveExtractResult:
    """Safely extract a ``.whl``/``.zip`` or ``.tar.gz``/``.tgz`` archive into *dest_dir*.

    Validates every member before writing any file, refusing path traversal,
    absolute paths, and non-regular/non-directory tar members (symlinks,
    hardlinks, device nodes, FIFOs). Stdlib only.

    Args:
        src: Path to the source archive file.
        dest_dir: Destination directory into which members are extracted.

    Returns:
        :class:`ArchiveExtractResult` with archive name, member count, and
        extracted file count.

    Raises:
        ReleaseScanError: On missing archive, unsupported format, corrupt
            archive, or unsafe member.
    """
    src_path = Path(src)
    if not src_path.is_file():
        raise ReleaseScanError(f"archive not found: {src_path}", reason="missing_archive")

    dest_root = Path(dest_dir).resolve()
    lower_name = src_path.name.lower()

    if lower_name.endswith((".whl", ".zip")):
        try:
            with zipfile.ZipFile(src_path, "r") as zf:
                infos = zf.infolist()
                validated_zip: list[tuple[zipfile.ZipInfo, Path]] = []
                for info in infos:
                    if info.is_dir():
                        _validate_archive_member_path(info.filename, dest_root)
                        continue
                    target = _validate_archive_member_path(info.filename, dest_root)
                    validated_zip.append((info, target))

                dest_root.mkdir(parents=True, exist_ok=True)
                extracted = 0
                for info, target in validated_zip:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src_stream, target.open("wb") as dst_stream:
                        shutil.copyfileobj(src_stream, dst_stream)
                    extracted += 1
        except ReleaseScanError:
            raise
        except (OSError, zipfile.BadZipFile) as exc:
            raise ReleaseScanError(
                f"failed to extract zip archive: {src_path.name}",
                reason="corrupt_archive",
            ) from exc

        return ArchiveExtractResult(
            archive_name=src_path.name,
            dest_dir=dest_root,
            member_count=len(validated_zip),
            extracted_files=extracted,
        )

    if lower_name.endswith((".tar.gz", ".tgz")):
        try:
            with tarfile.open(src_path, "r:gz") as tf:
                members = tf.getmembers()
                validated_tar: list[tuple[tarfile.TarInfo, Path]] = []
                for member in members:
                    if member.isdir():
                        _validate_archive_member_path(member.name, dest_root)
                        continue
                    if not member.isreg():
                        raise ReleaseScanError(
                            f"unsupported tar member type for {member.name}",
                            reason="unsafe_archive_member",
                        )
                    target = _validate_archive_member_path(member.name, dest_root)
                    validated_tar.append((member, target))

                dest_root.mkdir(parents=True, exist_ok=True)
                extracted = 0
                for member, target in validated_tar:
                    src_stream = tf.extractfile(member)
                    if src_stream is None:
                        raise ReleaseScanError(
                            f"could not read tar member: {member.name}",
                            reason="corrupt_archive",
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with src_stream, target.open("wb") as dst_stream:
                        shutil.copyfileobj(src_stream, dst_stream)
                    extracted += 1
        except ReleaseScanError:
            raise
        except (OSError, tarfile.TarError) as exc:
            raise ReleaseScanError(
                f"failed to extract tar archive: {src_path.name}",
                reason="corrupt_archive",
            ) from exc

        return ArchiveExtractResult(
            archive_name=src_path.name,
            dest_dir=dest_root,
            member_count=len(validated_tar),
            extracted_files=extracted,
        )

    raise ReleaseScanError(
        f"unsupported archive format: {src_path.name}",
        reason="unsupported_archive",
    )


def run_d8_extract_cli(args: argparse.Namespace) -> int:
    """Dispatch ``--extract-archive PATH ... --extract-dir DIR`` from ``secret_scan.main``."""
    base_dir = Path(args.extract_dir)
    try:
        for archive_arg in args.extract_archive:
            archive_path = Path(archive_arg)
            res = extract_archive(archive_path, base_dir / archive_path.name)
            print(
                f"D8_EXTRACT archive={res.archive_name} "
                f"members={res.member_count} extracted={res.extracted_files} "
                f"dest={res.dest_dir}"
            )
    except ReleaseScanError as err:
        print(f"D8_EXTRACT_ERROR reason={err.reason}")
        return D8_EXIT_ERROR
    return EXIT_CLEAN