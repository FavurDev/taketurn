"""Headless TDD unit and integration tests for harness.release_scan (Phase 7 Sprint 3 Task 2).

Covers deterministic sharding, target resolution without filesystem-walk fallback,
shard execution with all three positive controls, completeness-checked merge with
exit-code precedence (3 > 4 > 1 > 0), legacy-41 disposition, and CLI wiring.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

_HARNESS_ROOT = Path(__file__).resolve().parents[2] / "harness"

_SEEDED_PATHS: tuple[str, ...] = (
    ".taketurn/harness-records/run-01.json",
    ".taketurn/runs/r1/events.jsonl",
    ".taketurn/runs/r1/meta.json",
    ".taketurn/runs/r2/events.jsonl",
    ".taketurn/runs/r2/meta.json",
    "README.md",
    "clips/MANIFEST.md",
    "clips/cuts/clip-01.webp",
    "clips/cuts/clip-02.webp",
    "clips/raw/clip-01.webp",
    "clips/watch/clip-01.webp",
    "demos/2048game/README.md",
    "demos/2048game/src/game/app.py",
    "demos/2048game/src/game/board.py",
    "demos/2048game/src/game/rules.py",
    "demos/2048game/taketurn-demo/harness/config.py",
    "demos/2048game/taketurn-demo/harness/errors.py",
    "demos/2048game/taketurn-demo/harness/gitcmd.py",
    "demos/2048game/taketurn-demo/harness/release_scan.py",
    "demos/2048game/taketurn-demo/harness/scan_precision.py",
    "demos/2048game/taketurn-demo/harness/secret_scan.py",
    "demos/2048game/taketurn-demo/poetry.lock",
    "demos/2048game/taketurn-demo/pyproject.toml",
    "docs/evidence/phase-7-sprint-2/legacy-hit-inventory.json",
    "docs/evidence/phase-7-sprint-3/report.txt",
    "docs/evidence/phase-7-sprint-3/stdout-01.txt",
    "docs/img/phase-7/overview.png",
    "docs/index.md",
    "docs/integration-guide.md",
    "poetry.lock",
    "pyproject.toml",
    "src/taketurn/__init__.py",
    "src/taketurn/cli.py",
    "src/taketurn/config.py",
    "src/taketurn/errors.py",
    "src/taketurn/models.py",
    "tests/unit/test_config.py",
    "tests/unit/test_errors.py",
    "tests/unit/test_models.py",
    "tests/unit/test_timing.py",
)


def _release_scan() -> ModuleType:
    """Import harness.release_scan lazily so red-phase collection counts every test."""
    return importlib.import_module("harness.release_scan")


def _secret_scan() -> ModuleType:
    """Import harness.secret_scan lazily."""
    return importlib.import_module("harness.secret_scan")


def _write_tree(base: Path, files: dict[str, str | bytes]) -> Path:
    """Materialize a fixture directory tree under *base*."""
    base.mkdir(parents=True, exist_ok=True)
    for rel_path, content in files.items():
        target = base / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8", newline="\n")
    return base


def _fake_git_runner(paths: list[str]) -> Callable[[list[str]], tuple[int, bytes]]:
    """Build a fake git runner returning NUL-delimited *paths* for ls-files."""
    payload = ("\x00".join(paths).encode("utf-8") + b"\x00") if paths else b""

    def _runner(argv: list[str]) -> tuple[int, bytes]:
        if argv and argv[0] == "git" and "ls-files" in argv:
            return (0, payload)
        return (1, b"")

    return _runner


def _failing_git_runner(argv: list[str]) -> tuple[int, bytes]:
    """Fake git runner that always fails with exit code 1."""
    del argv
    return (1, b"")


def _fake_clock(values: list[float]) -> Callable[[], float]:
    """Build a deterministic clock yielding successive values from *values*."""
    iterator = iter(values)
    last = values[-1] if values else 0.0

    def _now() -> float:
        return next(iterator, last)

    return _now


def _write_shard(shard_dir: Path, filename: str, payload: dict[str, object]) -> Path:
    """Write a shard report JSON file with LF line endings."""
    shard_dir.mkdir(parents=True, exist_ok=True)
    target = shard_dir / filename
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return target


def _write_baseline(path: Path, entries: list[dict[str, str]] | None = None) -> Path:
    """Write a schema-v1 baseline JSON file with LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "taketurn-demo/scan-baseline/1",
        "entries": entries if entries is not None else [],
    }
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return path


def _make_token() -> str:
    """Build a 43-char real-shaped TTIC token by concatenation (never self-hits)."""
    return ("Ab3_" * 10) + "xyz"


def _make_identifier_shaped() -> str:
    """Build a 43-char lowercase identifier-shaped string (PR-1 benign)."""
    return ("a" * 21) + "_" + ("a" * 21)


def _make_lockfile_hash_line() -> str:
    """Build a poetry.lock-style hash line containing a 43-char segment (PR-4 benign)."""
    return (
        '    {file = "pkg.'
        + ("Ab3_" * 10)
        + 'uvw.whl", hash = "sha256:'
        + ("01234567" * 8)
        + '"},\n'
    )


def _make_placeholder_markdown() -> str:
    """Build a Markdown line with a ${TOKEN}-style placeholder (PR-2 benign)."""
    return "Header: " + "Authorization: " + "Bearer " + "${" + "TAKETURN_TOKEN}\n"


def _make_masked_evidence_line() -> str:
    """Build a text line with a masked U+2026 value (PR-2 benign)."""
    return "Authorization" + ": " + "abcd\u2026efgh\n"


def _make_pr5_benign_literal() -> str:
    """Build a 43-char uppercase constant literal for PR-5 baseline seeding."""
    return ("JOB_OBJ_" * 5) + "XYZ"


def _make_shard_payload(
    *,
    k: int,
    n: int,
    target_digest: str = "a" * 64,
    target_total: int = 4,
    files_assigned: int = 1,
    files_scanned: int = 1,
    elapsed_s: float = 0.25,
    controls: dict[str, bool] | None = None,
    baseline_ok: bool = True,
    hits: list[dict[str, object]] | None = None,
    suppressed: list[dict[str, object]] | None = None,
    groups: dict[str, int] | None = None,
) -> dict[str, object]:
    """Construct a synthetic shard report JSON payload for merge unit tests."""
    ctrl = (
        dict(controls)
        if controls is not None
        else {"ttic_token": True, "mcp_bearer": True, "png_text_chunk": True}
    )
    return {
        "schema": "taketurn-demo/shard-report/1",
        "profile": "release",
        "shard": {"k": k, "n": n},
        "target_digest": target_digest,
        "target_total": target_total,
        "groups": groups
        if groups is not None
        else {"tracked": files_assigned, "run_packages": 0, "clips": 0, "logs": 0, "evidence": 0},
        "files_assigned": files_assigned,
        "files_scanned": files_scanned,
        "elapsed_s": elapsed_s,
        "controls": ctrl,
        "control_detected": all(ctrl.values()) and baseline_ok,
        "baseline_ok": baseline_ok,
        "excluded_identifier_shaped": 0,
        "hits": list(hits) if hits is not None else [],
        "suppressed": list(suppressed) if suppressed is not None else [],
    }


# ---------------------------------------------------------------------------
# Unit tests (UT-1 .. UT-16)
# ---------------------------------------------------------------------------


def test_partition_assigns_every_path_to_exactly_one_shard_for_n_1_4_16() -> None:
    """UT-1 (AC-1): partition assigns every path to exactly one shard for N in {1, 4, 16}."""
    # Arrange
    mod = _release_scan()
    paths = list(_SEEDED_PATHS)
    expected_set = set(paths)

    # Act & Assert
    for n in (1, 4, 16):
        seen: list[str] = []
        for k in range(1, n + 1):
            assigned = mod.partition_paths(paths, k, n)
            assert list(assigned) == sorted(assigned), f"Shard {k}/{n} is not sorted"
            seen.extend(assigned)
        assert len(seen) == len(paths), f"Duplicate or missing paths for N={n}"
        assert set(seen) == expected_set, f"Union mismatch for N={n}"
        if n == 1:
            assert set(mod.partition_paths(paths, 1, 1)) == expected_set


def test_partition_is_deterministic_across_repeat_runs_and_matches_the_sha256_formula() -> None:
    """UT-2 (AC-1): partition is deterministic across repeat runs and matches sha256 formula."""
    # Arrange
    mod = _release_scan()
    paths = list(_SEEDED_PATHS)

    # Act & Assert
    for n in (4, 16):
        first = [mod.partition_paths(paths, k, n) for k in range(1, n + 1)]
        second = [mod.partition_paths(paths, k, n) for k in range(1, n + 1)]
        assert first == second
        for relpath in paths:
            expected_idx = int(hashlib.sha256(relpath.encode("utf-8")).hexdigest()[:8], 16) % n
            assert mod.shard_index(relpath, n) == expected_idx
    for relpath in paths:
        assert mod.shard_index(relpath, 1) == 0


def test_parse_shard_spec_rejects_malformed_specs() -> None:
    """UT-3: parse_shard_spec rejects malformed specs and accepts valid K/N."""
    # Arrange
    mod = _release_scan()
    malformed = ["0/4", "5/4", "a/b", "1", "1/2/3", ""]

    # Act & Assert
    for raw in malformed:
        with pytest.raises(mod.ReleaseScanError) as exc_info:
            mod.parse_shard_spec(raw)
        assert exc_info.value.reason == "bad_shard_spec"

    spec = mod.parse_shard_spec("1/1")
    assert spec == mod.ShardSpec(k=1, n=1)


def test_resolve_release_targets_raises_on_git_failure_and_never_walks_the_filesystem(
    tmp_path: Path,
) -> None:
    """UT-4 (AC-3): resolve_release_targets raises on git failure with no walk fallback."""
    # Arrange
    mod = _release_scan()
    repo = _write_tree(tmp_path / "repo", {"src/a.txt": "hello\n", ".git/config": "[core]\n"})

    # Act & Assert
    with pytest.raises(mod.ReleaseScanError) as exc_info:
        mod.resolve_release_targets(repo, git_runner=_failing_git_runner)
    assert exc_info.value.reason == "git_failed"


def test_resolve_release_targets_de_duplicates_sorts_groups_by_priority_and_digests(
    tmp_path: Path,
) -> None:
    """UT-5: resolve_release_targets de-duplicates, sorts, groups by priority, and digests."""
    # Arrange
    mod = _release_scan()
    repo = _write_tree(
        tmp_path / "repo",
        {
            "src/a.txt": "tracked\n",
            "clips/c1.txt": "both tracked and clips\n",
            ".taketurn/runs/r1/p.json": "{}\n",
            "clips/c2.txt": "untracked clip\n",
            "docs/evidence/x/report.txt": "evidence\n",
            "docs/evidence/x/stdout-1.txt": "log\n",
        },
    )
    fake_git = _fake_git_runner(["src/a.txt", "clips/c1.txt"])

    # Act
    targets = mod.resolve_release_targets(repo, git_runner=fake_git)

    # Assert
    assert list(targets.paths) == sorted(set(targets.paths))
    assert targets.groups["tracked"] == 2
    assert targets.groups["run_packages"] == 1
    assert targets.groups["clips"] == 1
    assert targets.groups["logs"] == 1
    assert targets.groups["evidence"] == 1
    assert sum(targets.groups.values()) == len(targets.paths)
    expected_digest = hashlib.sha256("\n".join(targets.paths).encode("utf-8")).hexdigest()
    assert targets.target_digest == expected_digest
    for relpath in targets.paths:
        assert "\\" not in relpath
        assert ":" not in relpath
        assert not relpath.startswith("/")


def test_run_shard_records_shard_metadata_relative_masked_hits_suppressed_rules_and_all_three_controls(
    tmp_path: Path,
) -> None:
    """UT-6 (AC-2): run_shard records metadata, relative masked hits, and all three controls."""
    # Arrange
    mod = _release_scan()
    sec = _secret_scan()
    token = _make_token()
    repo = _write_tree(tmp_path / "repo", {"pkg/mod.py": f"token={token}\n"})
    baseline = _write_baseline(tmp_path / "baseline.json")
    fake_git = _fake_git_runner(["pkg/mod.py"])
    clock = _fake_clock([10.0, 12.5])

    # Act
    report = mod.run_shard(
        repo,
        mod.ShardSpec(k=1, n=1),
        git_runner=fake_git,
        clock=clock,
        baseline_path=baseline,
    )
    serialized = json.dumps(mod.shard_report_to_dict(report))

    # Assert
    assert report.shard == {"k": 1, "n": 1}
    assert report.files_assigned == 1
    assert report.elapsed_s == 2.5
    assert report.controls == {"ttic_token": True, "mcp_bearer": True, "png_text_chunk": True}
    assert report.control_detected is True
    assert len(report.hits) == 1
    assert report.hits[0].path == "pkg/mod.py"
    assert report.hits[0].masked == sec.mask_value(token)
    assert token not in serialized


def test_merge_exit_precedence_is_3_over_4_over_1_over_0() -> None:
    """UT-7 (AC-4): release_exit_code enforces precedence 3 > 4 > 1 > 0."""
    # Arrange
    mod = _release_scan()
    base_kwargs: dict[str, object] = {
        "schema": mod.RELEASE_SCHEMA,
        "profile": "release",
        "target_digest": "a" * 64,
        "target_total": 4,
        "shards": [],
        "shard_errors": [],
        "groups": {"tracked": 4, "run_packages": 0, "clips": 0, "logs": 0, "evidence": 0},
        "files_scanned": 4,
        "suppressed": (),
        "suppressed_by_rule": {},
        "controls": {"ttic_token": True, "mcp_bearer": True, "png_text_chunk": True},
        "legacy_41_disposition": {"available": False},
    }
    clean = mod.ReleaseReport(**base_kwargs, shards_complete=True, hits=(), control_detected=True)
    hits_only = mod.ReleaseReport(
        **base_kwargs,
        shards_complete=True,
        hits=({"path": "a.py", "line": 1, "detector": "ttic_token", "masked": "Ab3_\u2026_xyz"},),
        control_detected=True,
    )
    incomplete_only = mod.ReleaseReport(
        **base_kwargs, shards_complete=False, hits=(), control_detected=True
    )
    control_false_all = mod.ReleaseReport(
        **base_kwargs,
        shards_complete=False,
        hits=({"path": "a.py", "line": 1, "detector": "ttic_token", "masked": "Ab3_\u2026_xyz"},),
        control_detected=False,
    )

    # Act & Assert
    assert mod.release_exit_code(clean) == 0
    assert mod.release_exit_code(hits_only) == 1
    assert mod.release_exit_code(incomplete_only) == 4
    assert mod.release_exit_code(control_false_all) == 3


def test_merge_with_a_missing_shard_exits_4_and_names_the_missing_shard(tmp_path: Path) -> None:
    """UT-8 (AC-3): merge with a missing shard exits 4 and names the missing shard."""
    # Arrange
    mod = _release_scan()
    shard_dir = tmp_path / "shards"
    for k in (1, 2, 4):
        _write_shard(
            shard_dir,
            f"shard-{k}-of-4.json",
            _make_shard_payload(k=k, n=4, target_total=4, files_assigned=1),
        )

    # Act
    report = mod.merge_shards(shard_dir, known_secrets=[])

    # Assert
    assert report.shards_complete is False
    assert {"shard": "3/4", "reason": "missing"} in report.shard_errors
    assert mod.release_exit_code(report) == 4


def test_merge_with_a_digest_mismatch_exits_4_and_names_the_offending_shard(
    tmp_path: Path,
) -> None:
    """UT-9 (AC-3): merge with a digest mismatch exits 4 and names the offending shard."""
    # Arrange
    mod = _release_scan()
    shard_dir = tmp_path / "shards"
    for k in range(1, 5):
        digest = "b" * 64 if k == 3 else "a" * 64
        _write_shard(
            shard_dir,
            f"shard-{k}-of-4.json",
            _make_shard_payload(k=k, n=4, target_digest=digest, target_total=4, files_assigned=1),
        )

    # Act
    report = mod.merge_shards(shard_dir, known_secrets=[])

    # Assert
    assert {"shard": "3/4", "reason": "digest_mismatch"} in report.shard_errors
    assert mod.release_exit_code(report) == 4


def test_merge_with_a_count_mismatch_exits_4(tmp_path: Path) -> None:
    """UT-10 (AC-3): merge with a files_assigned sum mismatch exits 4."""
    # Arrange
    mod = _release_scan()
    shard_dir = tmp_path / "shards"
    assigned_counts = {1: 3, 2: 2, 3: 2, 4: 2}
    for k, assigned in assigned_counts.items():
        _write_shard(
            shard_dir,
            f"shard-{k}-of-4.json",
            _make_shard_payload(k=k, n=4, target_total=10, files_assigned=assigned),
        )

    # Act
    report = mod.merge_shards(shard_dir, known_secrets=[])

    # Assert
    assert {"shard": "all", "reason": "count_mismatch"} in report.shard_errors
    assert mod.release_exit_code(report) == 4


def test_merge_with_any_shard_control_false_exits_3_even_when_hits_exist(tmp_path: Path) -> None:
    """UT-11 (AC-4): any shard with a false control forces merge exit 3 even when hits exist."""
    # Arrange
    mod = _release_scan()
    shard_dir = tmp_path / "shards"
    for k in range(1, 5):
        controls = (
            {"ttic_token": True, "mcp_bearer": True, "png_text_chunk": False}
            if k == 2
            else {"ttic_token": True, "mcp_bearer": True, "png_text_chunk": True}
        )
        hits = (
            [
                {
                    "path": "pkg/mod.py",
                    "line": 1,
                    "detector": "ttic_token",
                    "masked": "Ab3_\u2026_xyz",
                }
            ]
            if k == 1
            else []
        )
        _write_shard(
            shard_dir,
            f"shard-{k}-of-4.json",
            _make_shard_payload(
                k=k, n=4, target_total=4, files_assigned=1, controls=controls, hits=hits
            ),
        )

    # Act
    report = mod.merge_shards(shard_dir, known_secrets=[])

    # Assert
    assert report.control_detected is False
    assert len(report.hits) == 1
    assert mod.release_exit_code(report) == 3


def test_merge_re_runs_the_three_controls_itself(tmp_path: Path) -> None:
    """UT-12 (AC-4): merge re-runs all three positive controls itself."""
    # Arrange
    mod = _release_scan()
    shard_dir = tmp_path / "shards"
    for k in range(1, 5):
        _write_shard(
            shard_dir,
            f"shard-{k}-of-4.json",
            _make_shard_payload(k=k, n=4, target_total=4, files_assigned=1),
        )

    # Act
    report = mod.merge_shards(shard_dir, known_secrets=[], control_token="short")

    # Assert
    assert report.controls["ttic_token"] is False
    assert report.control_detected is False
    assert mod.release_exit_code(report) == 3


def test_merge_emits_suppressed_by_rule_and_legacy_41_disposition_from_the_inventory(
    tmp_path: Path,
) -> None:
    """UT-13 (AC-2): merge emits suppressed_by_rule and legacy_41_disposition excluding PR-1."""
    # Arrange
    mod = _release_scan()
    shard_dir = tmp_path / "shards"
    suppressed_entries = [
        {
            "path": "src/ident.py",
            "line": 1,
            "detector": "ttic_token",
            "masked": "aaaa\u2026aaaa",
            "rule": "PR-1",
        },
        {
            "path": "docs/notes.md",
            "line": 2,
            "detector": "auth_header",
            "masked": "${TA\u2026KEN}",
            "rule": "PR-2",
        },
        {
            "path": "poetry.lock",
            "line": 3,
            "detector": "ttic_token",
            "masked": "Ab3_\u2026_uvw",
            "rule": "PR-4",
        },
    ]
    _write_shard(
        shard_dir,
        "shard-1-of-1.json",
        _make_shard_payload(
            k=1, n=1, target_total=3, files_assigned=3, suppressed=suppressed_entries
        ),
    )
    inventory_path = tmp_path / "legacy-hit-inventory.json"
    inventory_payload = {
        "schema": "taketurn-demo/legacy-hit-inventory/1",
        "recorded_legacy_count": 2,
        "hits": [
            {
                "path": "src/a.py",
                "line": 1,
                "detector": "ttic_token",
                "masked": "test\u2026name",
                "rule_id": "PR-1",
                "disposition": "suppressed",
            },
            {
                "path": "poetry.lock",
                "line": 10,
                "detector": "ttic_token",
                "masked": "0-pp\u2026ch64",
                "rule_id": "PR-4",
                "disposition": "suppressed",
            },
            {
                "path": "harness/secret_scan.py",
                "line": 559,
                "detector": "auth_header",
                "masked": "auth\u2026tion",
                "rule_id": "PR-5",
                "disposition": "suppressed",
            },
        ],
    }
    inventory_path.write_text(json.dumps(inventory_payload, indent=2) + "\n", encoding="utf-8")

    # Act
    report = mod.merge_shards(shard_dir, known_secrets=[], legacy_inventory_path=inventory_path)

    # Assert
    assert report.suppressed_by_rule == {"PR-1": 1, "PR-2": 1, "PR-4": 1}
    disp = report.legacy_41_disposition
    assert disp["available"] is True
    assert disp["recorded_legacy_count"] == 2
    assert disp["dispositioned"] == 2
    assert disp["by_rule"] == {"PR-4": 1, "PR-5": 1}
    assert all(item["rule_id"] != "PR-1" for item in disp["hits"])


def test_legacy_inventory_missing_does_not_change_the_exit_code(tmp_path: Path) -> None:
    """UT-14: missing legacy inventory records available=False without altering exit code."""
    # Arrange
    mod = _release_scan()
    shard_dir = tmp_path / "shards"
    _write_shard(
        shard_dir,
        "shard-1-of-1.json",
        _make_shard_payload(k=1, n=1, target_total=1, files_assigned=1),
    )
    missing_inventory = tmp_path / "does-not-exist.json"

    # Act
    report = mod.merge_shards(shard_dir, known_secrets=[], legacy_inventory_path=missing_inventory)

    # Assert
    assert report.legacy_41_disposition["available"] is False
    assert mod.release_exit_code(report) == 0


def test_release_scan_module_has_no_module_level_mutable_state() -> None:
    """UT-15: harness/release_scan.py defines no module-level mutable containers."""
    # Arrange
    source_path = _HARNESS_ROOT / "release_scan.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    mutable_constructors = {"list", "dict", "set"}

    # Act
    mutable_assigns: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            value = node.value
            is_mutable = isinstance(value, (ast.List, ast.Dict, ast.Set)) or (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id in mutable_constructors
            )
            if is_mutable:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        mutable_assigns.append(target.id)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            value = node.value
            is_mutable = isinstance(value, (ast.List, ast.Dict, ast.Set)) or (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id in mutable_constructors
            )
            if is_mutable and isinstance(node.target, ast.Name):
                mutable_assigns.append(node.target.id)

    # Assert
    assert mutable_assigns == [], f"Found module-level mutable state: {mutable_assigns}"


def test_shard_report_and_merge_report_serialise_with_lf_and_relative_paths(
    tmp_path: Path,
) -> None:
    """UT-16: write_json_lf writes LF-only JSON with relative paths and round-trips cleanly."""
    # Arrange
    mod = _release_scan()
    token = _make_token()
    repo = _write_tree(tmp_path / "repo", {"pkg/mod.py": f"token={token}\n"})
    baseline = _write_baseline(tmp_path / "baseline.json")
    fake_git = _fake_git_runner(["pkg/mod.py"])
    shard_report = mod.run_shard(
        repo,
        mod.ShardSpec(k=1, n=1),
        git_runner=fake_git,
        clock=_fake_clock([1.0, 1.5]),
        baseline_path=baseline,
    )
    shard_dir = tmp_path / "shards"
    shard_file = shard_dir / "shard-1-of-1.json"

    # Act
    mod.write_json_lf(shard_file, mod.shard_report_to_dict(shard_report))
    merged = mod.merge_shards(shard_dir, known_secrets=[])
    merged_file = tmp_path / "merged.json"
    mod.write_json_lf(
        merged_file,
        mod.release_report_to_dict(merged, exit_code=mod.release_exit_code(merged)),
    )
    shard_bytes = shard_file.read_bytes()
    merged_bytes = merged_file.read_bytes()
    shard_data = json.loads(shard_bytes.decode("utf-8"))
    merged_data = json.loads(merged_bytes.decode("utf-8"))

    # Assert
    assert b"\r\n" not in shard_bytes
    assert b"\r\n" not in merged_bytes
    for payload in (shard_data, merged_data):
        for entry in list(payload["hits"]) + list(payload["suppressed"]):
            rel = str(entry["path"])
            assert not rel.startswith("/")
            assert ":" not in rel
            assert "\\" not in rel


# ---------------------------------------------------------------------------
# Integration tests (IT-1 .. IT-6)
# ---------------------------------------------------------------------------


def _build_it1_fixture(tmp_path: Path) -> tuple[Path, Path, list[str], str]:
    """Build the shared IT-1/IT-2/IT-3 tmp repo, baseline (with PR-5), paths, and token."""
    token = _make_token()
    pr5_literal = _make_pr5_benign_literal()
    pr5_sha256 = hashlib.sha256(pr5_literal.encode("utf-8")).hexdigest()
    files: dict[str, str] = {
        "pkg/mod.py": f"token={token}\n",
        "docs/notes.md": _make_placeholder_markdown(),
        "poetry.lock": _make_lockfile_hash_line(),
        "src/ident.py": f"def {_make_identifier_shaped()}():\n    pass\n",
        "docs/evidence/x/report.txt": _make_masked_evidence_line(),
        "src/benign_const.py": f"CONST = {pr5_literal!r}\n",
    }
    repo = _write_tree(tmp_path / "repo", files)
    baseline = _write_baseline(
        tmp_path / "baseline.json",
        entries=[
            {
                "path": "src/benign_const.py",
                "detector": "ttic_token",
                "value_sha256": pr5_sha256,
                "rule": "PR-5",
                "justification": "Seeded benign constant literal for IT-1 legacy category coverage",
                "reviewed_in": "phase-7-sprint-3",
            }
        ],
    )
    return repo, baseline, sorted(files.keys()), token


def test_four_shard_scan_plus_merge_over_a_tmp_tree_exits_1_with_the_token_reported_and_benign_hits_suppressed(
    tmp_path: Path,
) -> None:
    """IT-1 (AC-2): 4-shard scan + merge exits 1, masks token, suppresses PR-1/PR-2/PR-4/PR-5."""
    # Arrange
    mod = _release_scan()
    sec = _secret_scan()
    repo, baseline, tracked_paths, token = _build_it1_fixture(tmp_path)
    fake_git = _fake_git_runner(tracked_paths)
    shard_dir = tmp_path / "shards"

    # Act
    for k in range(1, 5):
        report = mod.run_shard(
            repo,
            mod.ShardSpec(k=k, n=4),
            git_runner=fake_git,
            clock=_fake_clock([float(k), float(k) + 0.1]),
            baseline_path=baseline,
        )
        mod.write_json_lf(
            shard_dir / f"shard-{k}-of-4.json",
            mod.shard_report_to_dict(report),
        )
    merged = mod.merge_shards(shard_dir, known_secrets=[])
    code = mod.release_exit_code(merged)
    serialized = json.dumps(mod.release_report_to_dict(merged, exit_code=code))

    # Assert
    assert code == 1
    assert merged.shards_complete is True
    assert merged.control_detected is True
    assert merged.controls == {"ttic_token": True, "mcp_bearer": True, "png_text_chunk": True}
    assert len(merged.hits) == 1
    assert merged.hits[0]["path"] == "pkg/mod.py"
    assert merged.hits[0]["detector"] == "ttic_token"
    assert merged.hits[0]["masked"] == sec.mask_value(token)
    assert token not in serialized
    for rule_id in ("PR-1", "PR-2", "PR-4", "PR-5"):
        assert (
            merged.suppressed_by_rule.get(rule_id, 0) > 0
        ), f"Expected suppressed_by_rule[{rule_id!r}] > 0, got {merged.suppressed_by_rule}"
    for entry in list(merged.hits) + list(merged.suppressed):
        rel = str(entry["path"])
        assert not rel.startswith("/")
        assert ":" not in rel
        assert "\\" not in rel


def test_deleting_one_shard_report_before_the_merge_exits_4_and_names_the_missing_shard(
    tmp_path: Path,
) -> None:
    """IT-2 (AC-3): deleting shard 3/4 before merge exits 4 and names 3/4."""
    # Arrange
    mod = _release_scan()
    repo, baseline, tracked_paths, _token = _build_it1_fixture(tmp_path)
    fake_git = _fake_git_runner(tracked_paths)
    shard_dir = tmp_path / "shards"
    for k in range(1, 5):
        report = mod.run_shard(
            repo,
            mod.ShardSpec(k=k, n=4),
            git_runner=fake_git,
            clock=_fake_clock([float(k), float(k) + 0.1]),
            baseline_path=baseline,
        )
        mod.write_json_lf(
            shard_dir / f"shard-{k}-of-4.json",
            mod.shard_report_to_dict(report),
        )
    (shard_dir / "shard-3-of-4.json").unlink()

    # Act
    merged = mod.merge_shards(shard_dir, known_secrets=[])
    code = mod.release_exit_code(merged)

    # Assert
    assert code == 4
    assert merged.shards_complete is False
    assert {"shard": "3/4", "reason": "missing"} in merged.shard_errors


def test_cli_shard_mode_emits_the_scan_shard_line_and_writes_the_shard_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """IT-3 (AC-2): CLI --release --shard emits SCAN_SHARD line and LF-only shard JSON."""
    # Arrange
    sec = _secret_scan()
    repo, baseline, tracked_paths, token = _build_it1_fixture(tmp_path)
    fake_git = _fake_git_runner(tracked_paths)
    out_path = tmp_path / "shard-1-of-1.json"
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TAKETURN_SCAN_SECRET", "")

    # Act
    code = sec.main(
        [
            "--release",
            "--shard",
            "1/1",
            "--baseline",
            str(baseline),
            "--out",
            str(out_path),
        ],
        git_runner=fake_git,
        clock=_fake_clock([5.0, 5.5]),
    )
    captured = capsys.readouterr()

    # Assert
    assert code == 1
    shard_lines = [
        line for line in captured.out.splitlines() if line.startswith("SCAN_SHARD=1/1 FILES=")
    ]
    assert len(shard_lines) == 1
    assert "CONTROLS=ok ELAPSED_S=" in shard_lines[0]
    assert out_path.is_file()
    raw_bytes = out_path.read_bytes()
    assert b"\r\n" not in raw_bytes
    assert token not in captured.out
    assert token.encode("utf-8") not in raw_bytes


def test_cli_merge_mode_writes_the_merged_report_and_prints_scan_merge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """IT-4 (AC-2): CLI --release-merge writes merged JSON and prints SCAN_MERGE."""
    # Arrange
    mod = _release_scan()
    sec = _secret_scan()
    repo, baseline, tracked_paths, _token = _build_it1_fixture(tmp_path)
    fake_git = _fake_git_runner(tracked_paths)
    shard_dir = tmp_path / "shards"
    for k in range(1, 5):
        report = mod.run_shard(
            repo,
            mod.ShardSpec(k=k, n=4),
            git_runner=fake_git,
            clock=_fake_clock([float(k), float(k) + 0.1]),
            baseline_path=baseline,
        )
        mod.write_json_lf(
            shard_dir / f"shard-{k}-of-4.json",
            mod.shard_report_to_dict(report),
        )
    merged_out = tmp_path / "secret-scan-release.json"
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TAKETURN_SCAN_SECRET", "")

    # Act
    code = sec.main(["--release-merge", str(shard_dir), "--out", str(merged_out)])
    captured = capsys.readouterr()
    data = json.loads(merged_out.read_text(encoding="utf-8"))

    # Assert
    assert code == 1
    assert "SCAN_MERGE SHARDS_COMPLETE=true" in captured.out
    assert data["shards_complete"] is True
    assert data["suppressed_by_rule"]
    assert "legacy_41_disposition" in data
    assert data["exit_code"] == 1


def test_cli_rejects_release_without_shard_or_merge_and_rejects_combining_with_phase5() -> None:
    """IT-5: CLI exits 2 for --release without --shard/--release-merge or combined with --phase5."""
    # Arrange
    sec = _secret_scan()

    # Act & Assert
    with pytest.raises(SystemExit) as exc1:
        sec.main(["--release"])
    assert exc1.value.code == 2

    with pytest.raises(SystemExit) as exc2:
        sec.main(["--release", "--shard", "1/1", "--phase5"])
    assert exc2.value.code == 2


def test_existing_parser_defaults_are_unchanged() -> None:
    """IT-6 (AC-6): existing parser defaults remain unchanged alongside new release flags."""
    # Arrange
    sec = _secret_scan()
    parser = sec.build_parser()

    # Act
    args = parser.parse_args([])

    # Assert
    assert args.release is False
    assert args.shard is None
    assert args.release_merge is None
    assert args.phase5 is False
    assert args.phase4 is False
    assert args.precision is False
    assert args.baseline is None
    assert args.tracked_only is False


# ---------------------------------------------------------------------------
# Phase 9 Sprint 3 Task 3 (D8, P9.11) — archive-dir, privacy, allowlist, history
# ---------------------------------------------------------------------------


def _git_checked(repo: Path, *args: str) -> str:
    """Run a bounded git command in *repo* and return stripped stdout."""
    import subprocess

    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return completed.stdout.strip()


def _write_allowlist(path: Path, entries: list[dict[str, object]]) -> Path:
    """Write a D8 exact-fingerprint allowlist JSON file with LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "taketurn-demo/d8-allowlist/1",
        "entries": entries,
    }
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return path


def test_d8_archive_dir_scan_reports_seeded_synthetic_token_with_relative_path_and_masked_value(
    tmp_path: Path,
) -> None:
    """D8-UT-1 (P9.11): archive-dir scan reports seeded token with relative path and masked value."""
    # Arrange
    mod = _release_scan()
    sec = _secret_scan()
    token = _make_token()
    archive_dir = _write_tree(
        tmp_path / "extracted_archive",
        {
            "pkg/clean.py": "VALUE = 42\n",
            "pkg/mod.py": f"token = {token!r}\n",
        },
    )

    # Act
    report = mod.scan_directory(archive_dir)
    serialized = json.dumps(mod.d8_report_to_dict(report))

    # Assert
    assert report.files_scanned == 2
    assert report.control_detected is True
    assert len(report.hits) == 1
    assert report.hits[0].path == "pkg/mod.py"
    assert report.hits[0].masked == sec.mask_value(token)
    assert token not in serialized


def test_d8_privacy_rules_report_host_username_and_absolute_windows_and_posix_paths(
    tmp_path: Path,
) -> None:
    """D8-UT-2 (P9.11): privacy rules report host username and absolute Windows/POSIX paths."""
    # Arrange
    mod = _release_scan()
    fake_user = "testuser_d8"
    win_path = "C:\\Users\\alice\\work\\file.txt"
    posix_path = "/home/alice/work/file.txt"
    archive_dir = _write_tree(
        tmp_path / "privacy_dir",
        {
            "notes/env.txt": (
                f"owner={fake_user}\n"
                f"win={win_path}\n"
                f"posix={posix_path}\n"
            ),
        },
    )

    # Act
    report = mod.scan_directory(archive_dir, privacy=True, host_username=fake_user)
    serialized = json.dumps(mod.d8_report_to_dict(report))
    detectors = {hit.detector for hit in report.hits}

    # Assert
    assert report.control_detected is True
    assert len(report.hits) >= 3
    assert all(hit.path == "notes/env.txt" for hit in report.hits)
    assert any("user" in det or "privacy" in det for det in detectors)
    assert any("path" in det or "privacy" in det for det in detectors)
    assert fake_user not in serialized
    assert win_path not in serialized
    assert posix_path not in serialized


def test_d8_allowlist_suppresses_exact_fingerprint_but_reports_one_char_change(
    tmp_path: Path,
) -> None:
    """D8-UT-3 (P9.11): exact-fingerprint allowlist suppresses match; 1-char change still reports."""
    # Arrange
    mod = _release_scan()
    token = _make_token()
    mutated_token = token[:-1] + ("A" if token[-1] != "A" else "B")
    archive_dir = _write_tree(tmp_path / "allowlist_dir", {"pkg/mod.py": f"token = {token!r}\n"})
    fingerprint = mod.compute_fingerprint("pkg/mod.py", "ttic_token", token)
    allowlist_path = _write_allowlist(
        tmp_path / "allowlist.json",
        [
            {
                "fingerprint": fingerprint,
                "path": "pkg/mod.py",
                "rule_id": "ttic_token",
                "reason": "Synthetic test token allowlisted for D8 unit test",
            }
        ],
    )

    # Act
    suppressed_report = mod.scan_directory(archive_dir, allowlist_path=allowlist_path)
    (archive_dir / "pkg/mod.py").write_text(f"token = {mutated_token!r}\n", encoding="utf-8")
    mutated_report = mod.scan_directory(archive_dir, allowlist_path=allowlist_path)

    # Assert
    assert suppressed_report.control_detected is True
    assert len(suppressed_report.hits) == 0
    assert len(suppressed_report.allowlisted) == 1
    assert mutated_report.control_detected is True
    assert len(mutated_report.hits) == 1
    assert mutated_report.hits[0].path == "pkg/mod.py"


def test_d8_allowlist_rejects_missing_reason_and_wildcard_entries(tmp_path: Path) -> None:
    """D8-UT-4 (P9.11): allowlist loader rejects entries missing a reason or using wildcards/globs."""
    # Arrange
    mod = _release_scan()
    valid_fp = hashlib.sha256(b"pkg/mod.py:ttic_token:sample").hexdigest()
    missing_reason_path = _write_allowlist(
        tmp_path / "no_reason.json",
        [
            {
                "fingerprint": valid_fp,
                "path": "pkg/mod.py",
                "rule_id": "ttic_token",
                "reason": "",
            }
        ],
    )
    wildcard_path = _write_allowlist(
        tmp_path / "wildcard.json",
        [
            {
                "fingerprint": valid_fp,
                "path": "pkg/*.py",
                "rule_id": "ttic_token",
                "reason": "Wildcard path must be rejected",
            }
        ],
    )

    # Act & Assert
    with pytest.raises((ValueError, mod.ReleaseScanError)):
        mod.load_allowlist(missing_reason_path)

    with pytest.raises((ValueError, mod.ReleaseScanError)):
        mod.load_allowlist(wildcard_path)


def test_d8_history_scan_maps_deleted_secret_to_commit_sha_and_path(tmp_path: Path) -> None:
    """D8-IT-1 (P9.11): history mode reports a committed-then-deleted secret with commit sha and path."""
    # Arrange
    mod = _release_scan()
    sec = _secret_scan()
    token = _make_token()
    repo = tmp_path / "hist_repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git_checked(repo, "init")
    _git_checked(repo, "config", "user.name", "D8 Test Author")
    _git_checked(repo, "config", "user.email", "d8-test@example.invalid")

    secret_file = repo / "leaked" / "secret.txt"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    secret_file.write_text(f"token={token}\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "leaked/secret.txt")
    _git_checked(repo, "commit", "-m", "Add synthetic secret")
    commit1_sha = _git_checked(repo, "rev-parse", "HEAD")

    secret_file.unlink()
    _git_checked(repo, "add", "-u")
    _git_checked(repo, "commit", "-m", "Delete synthetic secret")

    # Act
    report = mod.scan_history(repo)
    serialized = json.dumps(mod.d8_report_to_dict(report))

    # Assert
    assert report.control_detected is True
    assert len(report.hits) == 1
    assert report.hits[0].commit == commit1_sha
    assert report.hits[0].path == "leaked/secret.txt"
    assert report.hits[0].masked == sec.mask_value(token)
    assert token not in serialized


def test_d8_positive_controls_fire_in_directory_and_history_modes_and_disabled_control_exits_3(
    tmp_path: Path,
) -> None:
    """D8-UT-5 (P9.11): positive controls fire in each mode; disabled control exits EXIT_CONTROL_MISSED."""
    # Arrange
    mod = _release_scan()
    sec = _secret_scan()
    archive_dir = _write_tree(tmp_path / "ctrl_dir", {"clean.txt": "hello world\n"})
    repo = tmp_path / "ctrl_repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git_checked(repo, "init")
    _git_checked(repo, "config", "user.name", "D8 Test Author")
    _git_checked(repo, "config", "user.email", "d8-test@example.invalid")
    (repo / "clean.txt").write_text("hello world\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "clean.txt")
    _git_checked(repo, "commit", "-m", "Initial clean commit")

    # Act
    dir_ok = mod.scan_directory(archive_dir)
    hist_ok = mod.scan_history(repo)
    dir_disabled = mod.scan_directory(archive_dir, control_token="short")
    hist_disabled = mod.scan_history(repo, control_token="short")

    # Assert
    assert dir_ok.control_detected is True
    assert mod.d8_exit_code(dir_ok) == sec.EXIT_CLEAN
    assert hist_ok.control_detected is True
    assert mod.d8_exit_code(hist_ok) == sec.EXIT_CLEAN
    assert dir_disabled.control_detected is False
    assert mod.d8_exit_code(dir_disabled) == sec.EXIT_CONTROL_MISSED
    assert hist_disabled.control_detected is False
    assert mod.d8_exit_code(hist_disabled) == sec.EXIT_CONTROL_MISSED


def test_d8_cli_artifacts_and_history_modes_emit_summary_and_write_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """D8-IT-2 (P9.11): CLI --artifacts and --history emit summary lines and write LF JSON reports."""
    # Arrange
    sec = _secret_scan()
    archive_dir = _write_tree(tmp_path / "dist_extracted", {"pkg/a.py": "x = 1\n"})
    artifacts_out = tmp_path / "artifacts-report.json"

    repo = tmp_path / "cli_hist_repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git_checked(repo, "init")
    _git_checked(repo, "config", "user.name", "D8 Test Author")
    _git_checked(repo, "config", "user.email", "d8-test@example.invalid")
    (repo / "clean.py").write_text("y = 2\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "clean.py")
    _git_checked(repo, "commit", "-m", "Clean commit")
    history_out = tmp_path / "history-report.json"

    monkeypatch.chdir(repo)
    monkeypatch.setenv("TAKETURN_SCAN_SECRET", "")

    # Act
    code_art = sec.main(["--artifacts", str(archive_dir), "--out", str(artifacts_out)])
    out_art = capsys.readouterr().out
    code_hist = sec.main(["--history", "--out", str(history_out)])
    out_hist = capsys.readouterr().out

    # Assert
    assert code_art == sec.EXIT_CLEAN
    assert "D8_SCAN mode=directory" in out_art
    assert "files_scanned=1" in out_art
    assert "hits=0" in out_art
    assert "controls=ok" in out_art
    assert artifacts_out.is_file()
    assert b"\r\n" not in artifacts_out.read_bytes()

    assert code_hist == sec.EXIT_CLEAN
    assert "D8_SCAN mode=history" in out_hist
    assert "hits=0" in out_hist
    assert "controls=ok" in out_hist
    assert history_out.is_file()
    assert b"\r\n" not in history_out.read_bytes()


def test_d8_history_scan_emits_progress_line_when_interval_elapses(tmp_path: Path) -> None:
    """D8-UT-6 (A6): history scan emits a progress line whenever progress_interval_s elapses."""
    # Arrange
    mod = _release_scan()
    repo = tmp_path / "prog_repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git_checked(repo, "init")
    _git_checked(repo, "config", "user.name", "D8 Test Author")
    _git_checked(repo, "config", "user.email", "d8-test@example.invalid")
    (repo / "a.txt").write_text("alpha\n", encoding="utf-8", newline="\n")
    (repo / "b.txt").write_text("beta\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "a.txt", "b.txt")
    _git_checked(repo, "commit", "-m", "Two files")

    progress_lines: list[str] = []
    # Clock advances by 130s between ticks so the 120s interval triggers.
    ticks = iter([0.0, 130.0, 260.0, 390.0, 520.0])

    # Act
    report = mod.scan_history(
        repo,
        progress_interval_s=120.0,
        progress_sink=progress_lines.append,
        clock=lambda: next(ticks, 520.0),
    )

    # Assert
    assert report.control_detected is True
    assert len(progress_lines) >= 1
    assert any("D8_HISTORY_PROGRESS" in line for line in progress_lines)


def test_d8_history_scan_reports_secret_introduced_only_by_merge_commit(tmp_path: Path) -> None:
    """D8-IT-3 (RF-b9f50c09): history mode reports a secret introduced only in a merge commit."""
    # Arrange
    mod = _release_scan()
    sec = _secret_scan()
    token = _make_token()
    repo = tmp_path / "merge_hist_repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git_checked(repo, "init")
    _git_checked(repo, "config", "user.name", "D8 Test Author")
    _git_checked(repo, "config", "user.email", "d8-test@example.invalid")

    (repo / "base.txt").write_text("base\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "base.txt")
    _git_checked(repo, "commit", "-m", "Base commit")
    default_branch = _git_checked(repo, "rev-parse", "--abbrev-ref", "HEAD")

    _git_checked(repo, "checkout", "-b", "side")
    (repo / "side.txt").write_text("side\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "side.txt")
    _git_checked(repo, "commit", "-m", "Side commit")

    _git_checked(repo, "checkout", default_branch)
    (repo / "main.txt").write_text("main\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "main.txt")
    _git_checked(repo, "commit", "-m", "Main commit")

    _git_checked(repo, "merge", "--no-ff", "--no-commit", "side")
    merge_secret = repo / "merge_only" / "secret.txt"
    merge_secret.parent.mkdir(parents=True, exist_ok=True)
    merge_secret.write_text(f"token={token}\n", encoding="utf-8", newline="\n")
    _git_checked(repo, "add", "merge_only/secret.txt")
    _git_checked(repo, "commit", "-m", "Merge side with merge-only secret")
    merge_sha = _git_checked(repo, "rev-parse", "HEAD")

    # Act
    report = mod.scan_history(repo)
    serialized = json.dumps(mod.d8_report_to_dict(report))

    # Assert
    assert report.control_detected is True
    assert len(report.hits) == 1
    assert report.hits[0].commit == merge_sha
    assert report.hits[0].path == "merge_only/secret.txt"
    assert report.hits[0].masked == sec.mask_value(token)
    assert token not in serialized


def _make_tiny_wheel(path: Path, members: dict[str, bytes]) -> Path:
    """Create a minimal .whl (zip) archive at *path* with the given member map."""
    import zipfile

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def _make_tiny_sdist(path: Path, members: dict[str, bytes]) -> Path:
    """Create a minimal .tar.gz sdist archive at *path* with the given member map."""
    import io
    import tarfile

    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def test_d8_extract_archive_extracts_wheel_and_sdist_members(tmp_path: Path) -> None:
    """D8-UT-7 (P9.11): extract_archive unpacks .whl and .tar.gz members and reports counts."""
    # Arrange
    mod = _release_scan()
    whl_path = _make_tiny_wheel(
        tmp_path / "dist" / "sample-1.0.0-py3-none-any.whl",
        {
            "sample/__init__.py": b"__version__ = '1.0.0'\n",
            "sample-1.0.0.dist-info/METADATA": b"Name: sample\nVersion: 1.0.0\n",
        },
    )
    sdist_path = _make_tiny_sdist(
        tmp_path / "dist" / "sample-1.0.0.tar.gz",
        {
            "sample-1.0.0/pyproject.toml": b"[project]\nname = 'sample'\n",
            "sample-1.0.0/src/sample/__init__.py": b"VALUE = 1\n",
            "sample-1.0.0/PKG-INFO": b"Name: sample\n",
        },
    )
    whl_dest = tmp_path / "out" / "wheel"
    sdist_dest = tmp_path / "out" / "sdist"

    # Act
    whl_res = mod.extract_archive(whl_path, whl_dest)
    sdist_res = mod.extract_archive(sdist_path, sdist_dest)

    # Assert
    assert whl_res.member_count == 2
    assert whl_res.extracted_files == 2
    assert (whl_dest / "sample" / "__init__.py").read_text(encoding="utf-8") == "__version__ = '1.0.0'\n"
    assert (whl_dest / "sample-1.0.0.dist-info" / "METADATA").is_file()

    assert sdist_res.member_count == 3
    assert sdist_res.extracted_files == 3
    assert (sdist_dest / "sample-1.0.0" / "pyproject.toml").is_file()
    assert (sdist_dest / "sample-1.0.0" / "src" / "sample" / "__init__.py").read_text(
        encoding="utf-8"
    ) == "VALUE = 1\n"


def test_d8_extract_archive_refuses_path_traversal_in_zip_and_tar(tmp_path: Path) -> None:
    """D8-UT-8 (P9.11): extract_archive refuses path-traversal members in .whl and .tar.gz."""
    # Arrange
    mod = _release_scan()
    bad_whl = _make_tiny_wheel(
        tmp_path / "bad.whl",
        {
            "safe/ok.py": b"x = 1\n",
            "../escape_zip.txt": b"pwned\n",
        },
    )
    bad_sdist = _make_tiny_sdist(
        tmp_path / "bad.tar.gz",
        {
            "safe/ok.py": b"x = 1\n",
            "../escape_tar.txt": b"pwned\n",
        },
    )
    zip_dest = tmp_path / "zip_dest"
    tar_dest = tmp_path / "tar_dest"

    # Act & Assert
    with pytest.raises(mod.ReleaseScanError) as zip_exc:
        mod.extract_archive(bad_whl, zip_dest)
    assert zip_exc.value.reason == "unsafe_archive_member"
    assert not (tmp_path / "escape_zip.txt").exists()

    with pytest.raises(mod.ReleaseScanError) as tar_exc:
        mod.extract_archive(bad_sdist, tar_dest)
    assert tar_exc.value.reason == "unsafe_archive_member"
    assert not (tmp_path / "escape_tar.txt").exists()


def test_d8_cli_extract_archive_extracts_multiple_archives_and_prints_summary(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """D8-IT-4 (P9.11): CLI --extract-archive (repeatable) extracts archives and prints counts."""
    # Arrange
    sec = _secret_scan()
    whl_path = _make_tiny_wheel(
        tmp_path / "pkg-1.0.0-py3-none-any.whl",
        {"pkg/__init__.py": b"x = 1\n"},
    )
    sdist_path = _make_tiny_sdist(
        tmp_path / "pkg-1.0.0.tar.gz",
        {"pkg-1.0.0/README.md": b"# pkg\n", "pkg-1.0.0/PKG-INFO": b"Name: pkg\n"},
    )
    extract_dir = tmp_path / "d8_extract"

    # Act
    code = sec.main(
        [
            "--extract-archive",
            str(whl_path),
            "--extract-archive",
            str(sdist_path),
            "--extract-dir",
            str(extract_dir),
        ]
    )
    out = capsys.readouterr().out

    # Assert
    assert code == sec.EXIT_CLEAN
    assert "D8_EXTRACT archive=pkg-1.0.0-py3-none-any.whl members=1 extracted=1" in out
    assert "D8_EXTRACT archive=pkg-1.0.0.tar.gz members=2 extracted=2" in out
    assert (extract_dir / "pkg-1.0.0-py3-none-any.whl" / "pkg" / "__init__.py").is_file()
    assert (extract_dir / "pkg-1.0.0.tar.gz" / "pkg-1.0.0" / "README.md").is_file()