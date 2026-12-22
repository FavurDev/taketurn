"""Phase 7 release-wide secret scan profile: deterministic shards, merge and calibration (ADR-709, ADR-711). Stdlib only."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from harness.errors import HarnessError
from harness.gitcmd import GitMissingError, GitTimeoutError
from harness.secret_scan import (
    CONTROL_BEARER,
    CONTROL_TOKEN,
    EXIT_CLEAN,
    EXIT_CONTROL_MISSED,
    EXIT_HIT,
    ScanHit,
    SuppressedHit,
    _default_git_runner,
    _discover_repo_root,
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
