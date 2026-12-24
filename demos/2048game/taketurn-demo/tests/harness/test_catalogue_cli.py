"""Headless functional, unit, and AST tests for scripts/build_clip_catalogue.py.

Exercises the CatalogueDriver CLI over isolated tmp_path copies of the committed
Phase 7 mini RunPackage v1 fixtures, ADR-703 inventory selection over a fake
TakeTurn double, output masking, and the AST no-mutable-containers guard.
"""

from __future__ import annotations

import ast
import io
import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.catalogue import get_spec
from harness.runrecord import RunRecord

DEMO_ROOT: Path = Path(__file__).resolve().parents[2]
FIXTURES_DIR: Path = Path(__file__).resolve().parent / "fixtures" / "phase7"
FORBIDDEN_TYPES: tuple[type[ast.AST], ...] = (
    ast.List,
    ast.Dict,
    ast.Set,
    ast.ListComp,
    ast.DictComp,
    ast.SetComp,
)
FORBIDDEN_CALLS: frozenset[str] = frozenset(("list", "dict", "set"))


def _copy_store(tmp_path: Path) -> Path:
    """Copy the committed Phase 7 fixtures into an isolated tmp_path store."""
    store = tmp_path / "store"
    shutil.copytree(FIXTURES_DIR, store)
    return store


def _run_cli(
    argv: Sequence[str],
    capsys: pytest.CaptureFixture[str],
    demo_root: Path,
) -> tuple[int, list[str], str]:
    """Invoke ``scripts.build_clip_catalogue.main`` in-process and capture output."""
    from scripts.build_clip_catalogue import main

    code = main(argv, demo_root=demo_root)
    captured = capsys.readouterr()
    return code, captured.out.splitlines(), captured.err


def _fake_turn(
    resolvable_ids: Sequence[str],
    status_by_id: Mapping[str, str],
    frames_by_id: Mapping[str, int],
) -> object:
    """Return an in-memory TakeTurn double exposing only ``runs.load(run_id)``."""
    resolvable = frozenset(resolvable_ids)

    class _FakeRuns:
        def load(self, run_id: str) -> object:
            if run_id not in resolvable:
                raise KeyError(run_id)
            count = frames_by_id.get(run_id, 0)
            steps = tuple(
                SimpleNamespace(
                    operation_id=f"op_{i:04d}",
                    artifact_ref=f"runs/{run_id}/observations/op_{i:04d}.png",
                )
                for i in range(count)
            )
            operations = tuple(
                SimpleNamespace(
                    position=i,
                    family="observe",
                    verb="screenshot",
                    operation_id=f"op_{i:04d}",
                    label=f"step_{i:04d}",
                    args={},
                )
                for i in range(count)
            )
            return SimpleNamespace(
                run_id=run_id,
                status=status_by_id.get(run_id, "completed"),
                steps=steps,
                operations=operations,
            )

    return SimpleNamespace(runs=_FakeRuns())


def _make_record(*, clip: str, run_id: str, status: str = "passed") -> RunRecord:
    """Build a minimal valid RunRecord for inventory unit tests."""
    return RunRecord(
        script=f"scripts/clip_{clip}.py",
        clip=clip,
        platform="linux",
        run_id=run_id,
        package_path=f"runs/{run_id}",
        status=status,
        exit_code=0 if status == "passed" else 1,
        recording={"requested": True, "used": True, "frame_count": 4},
        started_utc="2026-12-21T00:00:00Z",
        finished_utc="2026-12-21T00:00:01Z",
        taketurn_version="0.1.0",
    )


def _snapshot_tree(root: Path) -> dict[str, tuple[int, int]]:
    """Return a {rel_posix: (size, mtime_ns)} snapshot of all files under ``root``."""
    return {
        p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_raw_then_verify_over_fixture_storage_exits_0(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1, SR-2: raw then verify over fixture storage exits 0 and writes under tmp_path."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    argv_raw = [
        "raw",
        "--clip",
        "01",
        "--run-id",
        "run_0000000000a1",
        "--storage-root",
        str(store),
    ]
    argv_verify = ["verify", "--clip", "01", "--storage-root", str(store)]

    # Act
    code_raw, out_raw, _err_raw = _run_cli(argv_raw, capsys, demo)
    code_verify, out_verify, _err_verify = _run_cli(argv_verify, capsys, demo)

    # Assert
    assert code_raw == 0
    assert any(line.startswith("CATALOGUE=01 STEP=raw STATUS=ok") for line in out_raw)
    assert code_verify == 0
    assert any(line.startswith("CATALOGUE=01 STEP=verify STATUS=ok") for line in out_verify)
    assert (demo / "clips" / "raw" / "clip-01" / "SOURCE.json").exists()


def test_tampered_frame_makes_verify_exit_1_with_status_violations(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-1: Tampering with one frame makes verify exit 1 with STATUS=violations."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    code_raw, _out_raw, _err_raw = _run_cli(
        ["raw", "--clip", "01", "--run-id", "run_0000000000a1", "--storage-root", str(store)],
        capsys,
        demo,
    )
    assert code_raw == 0
    frame = min((demo / "clips" / "raw" / "clip-01" / "frames").glob("*.png"))
    frame.write_bytes(frame.read_bytes() + b"\x00")

    # Act
    code, out, err = _run_cli(
        ["verify", "--clip", "01", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 1
    assert any(line.startswith("CATALOGUE=01 STEP=verify STATUS=violations") for line in out)
    assert err.strip() != ""


def test_unknown_clip_exits_64(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1: Unknown clip id exits 64 with STATUS=error REASON=unknown_clip."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"

    # Act
    code, out, err = _run_cli(
        ["verify", "--clip", "99", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 64
    assert any("STATUS=error" in line and "REASON=unknown_clip" in line for line in out)
    assert err.strip() != ""


def test_missing_storage_exits_2_storage_unavailable(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1: Missing storage root exits 2 with REASON=storage_unavailable."""
    # Arrange
    missing = tmp_path / "nope"
    demo = tmp_path / "demo"

    # Act
    code, out, err = _run_cli(
        ["inventory", "--all", "--storage-root", str(missing)],
        capsys,
        demo,
    )

    # Assert
    assert code == 2
    assert any("STATUS=error" in line and "REASON=storage_unavailable" in line for line in out)
    assert err.strip() != ""


def test_usage_error_without_selector_exits_64(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1: Missing --clip/--all selector exits 64 with usage hint and no CATALOGUE line."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"

    # Act
    code, out, err = _run_cli(["raw", "--storage-root", str(store)], capsys, demo)

    # Assert
    assert code == 64
    assert not any(line.startswith("CATALOGUE=") for line in out)
    assert err.strip() != ""


def test_both_clip_and_all_is_usage_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1: Passing both --clip and --all exits 64."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"

    # Act
    code, _out, err = _run_cli(
        ["verify", "--clip", "01", "--all", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 64
    assert err.strip() != ""


def test_inventory_all_over_fixture_storage_yields_12_rows_with_tier_reason(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-2, SR-4: inventory --all yields 12 rows each naming its ADR-703 tier and is read-only."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    before = _snapshot_tree(store)

    # Act
    code, out, _err = _run_cli(
        ["inventory", "--all", "--storage-root", str(store)],
        capsys,
        demo,
    )
    inv_path = demo / "docs" / "evidence" / "phase-7-sprint-1" / "run-inventory.json"
    payload = json.loads(inv_path.read_text(encoding="utf-8"))

    # Assert
    assert code == 0
    assert payload["schema"] == "taketurn-demo/run-inventory/1"
    assert len(payload["clips"]) == 12
    assert [row["clip_id"] for row in payload["clips"]] == [f"{i:02d}" for i in range(1, 13)]
    for row in payload["clips"]:
        assert row[
            "selection_reason"
        ].startswith(
            ("tier-1", "tier-2", "tier-3")
        ), f"Clip {row['clip_id']} selection_reason did not name a tier: {row['selection_reason']!r}"
    ok_lines = [
        line
        for line in out
        if line.startswith("CATALOGUE=") and " STEP=inventory STATUS=ok" in line
    ]
    assert len(ok_lines) == 12
    assert _snapshot_tree(store) == before


def test_inventory_selection_prefers_tier1_fresh_over_tier2_retained() -> None:
    """SR-4: Fresh passed candidate (tier-1) wins over retained passed candidate (tier-2)."""
    # Arrange
    from scripts.build_clip_catalogue import _candidates_for_clip, _select_for_clip

    turn = _fake_turn(
        resolvable_ids=("run_fresh", "run_4396864306fe37f8"),
        status_by_id={"run_fresh": "completed", "run_4396864306fe37f8": "completed"},
        frames_by_id={"run_fresh": 4, "run_4396864306fe37f8": 4},
    )
    records = (_make_record(clip="02", run_id="run_fresh", status="passed"),)
    spec = get_spec("02")
    candidates = _candidates_for_clip(turn, spec, records, ())

    # Act
    selected, reason = _select_for_clip(spec, candidates)

    # Assert
    assert selected == ("run_fresh",)
    assert reason.startswith("tier-1")


def test_inventory_selection_falls_back_to_tier2_retained() -> None:
    """SR-4: When no fresh candidate exists, tier-2 retained candidate is selected."""
    # Arrange
    from scripts.build_clip_catalogue import _candidates_for_clip, _select_for_clip

    turn = _fake_turn(
        resolvable_ids=("run_4396864306fe37f8",),
        status_by_id={"run_4396864306fe37f8": "completed"},
        frames_by_id={"run_4396864306fe37f8": 4},
    )
    spec = get_spec("02")
    candidates = _candidates_for_clip(turn, spec, (), ())

    # Act
    selected, reason = _select_for_clip(spec, candidates)

    # Assert
    assert selected == ("run_4396864306fe37f8",)
    assert reason.startswith("tier-2")


def test_inventory_selection_reports_tier3_for_failed_only_candidate() -> None:
    """SR-4: A resolvable failed-only candidate yields None selection with tier-3 reason."""
    # Arrange
    from scripts.build_clip_catalogue import _select_for_clip

    candidates = (
        {
            "run_id": "run_x",
            "tier": "fresh",
            "status": "failed",
            "frame_count": 0,
            "resolvable": True,
            "source_commit": None,
        },
    )

    # Act
    selected, reason = _select_for_clip(get_spec("02"), candidates)

    # Assert
    assert selected is None
    assert reason.startswith("tier-3")


def test_inventory_selection_with_no_candidates_reports_tier3_disclosed_gap() -> None:
    """SR-4: Empty candidate list yields None selection with tier-3 disclosed gap reason."""
    # Arrange
    from scripts.build_clip_catalogue import _select_for_clip

    # Act
    selected, reason = _select_for_clip(get_spec("07"), ())

    # Assert
    assert selected is None
    assert reason.startswith("tier-3")
    assert "disclosed gap" in reason


def test_unreadable_harness_record_becomes_resolvable_false(tmp_path: Path) -> None:
    """SR-4: Unreadable harness record is reported without aborting inventory."""
    # Arrange
    from scripts.build_clip_catalogue import _build_inventory, _load_harness_records

    store = tmp_path / "store"
    records_dir = store / "harness-records"
    records_dir.mkdir(parents=True)
    (records_dir / "bad.json").write_text("{not json", encoding="utf-8")
    turn = _fake_turn(resolvable_ids=(), status_by_id={}, frames_by_id={})

    # Act
    records, unreadable = _load_harness_records(store)
    payload = _build_inventory(turn, store)

    # Assert
    assert records == ()
    assert len(unreadable) == 1
    assert "bad.json" in unreadable[0][0]
    assert len(payload["clips"]) == 12
    assert len(payload["unreadable"]) == 1


def test_raw_with_no_resolvable_run_id_exits_2_run_not_found(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1: raw without --run-id and with no resolvable candidate exits 2 run_not_found."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"

    # Act
    code, out, _err = _run_cli(
        ["raw", "--clip", "07", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 2
    assert any("STATUS=error" in line and "REASON=run_not_found" in line for line in out)


def test_raw_over_existing_differing_dir_without_replace_exits_2_raw_exists(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1: raw over a differing existing raw dir without --replace exits 2 raw_exists."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    code_first, _out, _err = _run_cli(
        ["raw", "--clip", "01", "--run-id", "run_0000000000a1", "--storage-root", str(store)],
        capsys,
        demo,
    )
    assert code_first == 0
    frame = min((demo / "clips" / "raw" / "clip-01" / "frames").glob("*.png"))
    frame.write_bytes(frame.read_bytes() + b"\x00")

    # Act
    code, out, _err = _run_cli(
        ["raw", "--clip", "01", "--run-id", "run_0000000000a1", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 2
    assert any("REASON=raw_exists" in line for line in out)


def test_raw_with_replace_reexports_clip(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-1: raw with --replace removes only clips/raw/clip-01 and re-exports cleanly."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    code_first, _out, _err = _run_cli(
        ["raw", "--clip", "01", "--run-id", "run_0000000000a1", "--storage-root", str(store)],
        capsys,
        demo,
    )
    assert code_first == 0
    frame = min((demo / "clips" / "raw" / "clip-01" / "frames").glob("*.png"))
    frame.write_bytes(frame.read_bytes() + b"\x00")

    # Act
    code, out, _err = _run_cli(
        [
            "raw",
            "--clip",
            "01",
            "--run-id",
            "run_0000000000a1",
            "--replace",
            "--storage-root",
            str(store),
        ],
        capsys,
        demo,
    )

    # Assert
    assert code == 0
    assert any("STEP=raw STATUS=ok" in line for line in out)


def test_no_module_level_mutable_containers() -> None:
    """SR-7: No module-level mutable containers in the Phase 7 harness modules or driver."""
    # Arrange
    paths = (
        DEMO_ROOT / "scripts" / "build_clip_catalogue.py",
        DEMO_ROOT / "harness" / "catalogue.py",
        DEMO_ROOT / "harness" / "captions.py",
        DEMO_ROOT / "harness" / "cuts.py",
        DEMO_ROOT / "harness" / "manifest.py",
        DEMO_ROOT / "harness" / "rawcopy.py",
    )

    # Act
    violations: list[str] = []
    for path in paths:
        if not path.exists():
            violations.append(f"{path.relative_to(DEMO_ROOT).as_posix()}: file missing")
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(DEMO_ROOT).as_posix()
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            for node in ast.walk(stmt):
                if isinstance(node, FORBIDDEN_TYPES):
                    violations.append(f"{rel}:{node.lineno}: {type(node).__name__}")
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in FORBIDDEN_CALLS
                ):
                    violations.append(f"{rel}:{node.lineno}: call {node.func.id}()")

    # Assert
    assert violations == [], f"Mutable containers at module level: {violations}"


def test_masked_emission_never_leaks_absolute_paths() -> None:
    """SR-3: _hint strips the absolute demo-root prefix so paths read repo-relative."""
    # Arrange
    from scripts.build_clip_catalogue import _hint

    stream = io.StringIO()
    message = f"cannot read {DEMO_ROOT / 'clips' / 'raw' / 'clip-01' / 'SOURCE.json'}"

    # Act
    _hint(message, stream=stream)

    # Assert
    output = stream.getvalue()
    assert str(DEMO_ROOT) not in output
    assert "clips/raw/clip-01/SOURCE.json" in output.replace("\\", "/")


def test_emit_masks_secret_shaped_values() -> None:
    """SR-3: _emit masks secret-shaped values and formats ELAPSED_S to one decimal."""
    # Arrange
    from scripts.build_clip_catalogue import _emit

    stream = io.StringIO()
    token = "A" * 43

    # Act
    _emit(
        "verify",
        "01",
        "error",
        reason="unknown_clip",
        run_id=token,
        elapsed_s=1.25,
        stream=stream,
    )

    # Assert
    output = stream.getvalue()
    assert token not in output
    assert "CATALOGUE=01 STEP=verify STATUS=error" in output
    assert "ELAPSED_S=1.2" in output


def _export_all_clips(
    store: Path,
    demo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Export all 12 clips from fixture storage using ``run_0000000000a1``."""
    for idx in range(1, 13):
        clip_id = f"{idx:02d}"
        code, out, _err = _run_cli(
            [
                "raw",
                "--clip",
                clip_id,
                "--run-id",
                "run_0000000000a1",
                "--storage-root",
                str(store),
            ],
            capsys,
            demo,
        )
        assert code == 0, f"raw export failed for clip {clip_id}"
        assert any("STEP=raw STATUS=ok" in line for line in out)


def _write_twelve_entry_manifest(demo: Path, *, status: str) -> None:
    """Write a minimal 12-entry ``clips/MANIFEST.md`` with the given status."""
    clips_dir = demo / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    sections = [
        f"## Clip {i:02d} — title\n\n| Field | Value |\n| --- | --- |\n| Status | {status} |\n"
        for i in range(1, 13)
    ]
    (clips_dir / "MANIFEST.md").write_text("\n".join(sections), encoding="utf-8")


def test_verify_all_default_exits_0_with_twelve_ok_lines_after_all_raws(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-4: Default verify --all over 12 valid raws exits 0 with 12 STATUS=ok lines."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    _export_all_clips(store, demo, capsys)

    # Act
    code, out, _err = _run_cli(
        ["verify", "--all", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 0
    ok_lines = [
        line for line in out if line.startswith("CATALOGUE=") and " STEP=verify STATUS=ok" in line
    ]
    assert len(ok_lines) == 12
    assert [line.split()[0] for line in ok_lines] == [f"CATALOGUE={i:02d}" for i in range(1, 13)]
    assert not any("STATUS=violations" in line for line in out)
    assert not any("STATUS=error" in line for line in out)


def test_verify_all_default_reports_cut_watch_pending_on_stderr_without_violations(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-5: Default verify --all reports cut/watch pending on one stderr hint line."""
    # Arrange
    from scripts.build_clip_catalogue import _PENDING_HINT

    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    _export_all_clips(store, demo, capsys)

    # Act
    code, out, err = _run_cli(
        ["verify", "--all", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 0
    assert len(out) == 12
    assert all(line.startswith("CATALOGUE=") and "STATUS=ok" in line for line in out)
    assert err.splitlines() == [_PENDING_HINT]
    assert "pending" in err.lower()


def test_verify_clip_default_ignores_stub_manifest(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-5: Default verify --clip 01 ignores a stub MANIFEST.md and emits the pending hint."""
    # Arrange
    from scripts.build_clip_catalogue import _PENDING_HINT

    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    code_raw, _out_raw, _err_raw = _run_cli(
        ["raw", "--clip", "01", "--run-id", "run_0000000000a1", "--storage-root", str(store)],
        capsys,
        demo,
    )
    assert code_raw == 0
    (demo / "clips").mkdir(parents=True, exist_ok=True)
    (demo / "clips" / "MANIFEST.md").write_text(
        "# Clip Manifest — PROVISIONAL STUB\n", encoding="utf-8"
    )

    # Act
    code, out, err = _run_cli(
        ["verify", "--clip", "01", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 0
    assert any(line.startswith("CATALOGUE=01 STEP=verify STATUS=ok") for line in out)
    assert not any("STATUS=violations" in line for line in out)
    assert err.splitlines() == [_PENDING_HINT]


def test_verify_all_require_watch_missing_manifest_exits_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-6: Strict verify --all --require-watch with missing MANIFEST.md exits 1."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    _export_all_clips(store, demo, capsys)

    # Act
    code, out, err = _run_cli(
        ["verify", "--all", "--require-watch", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 1
    assert any(
        line.startswith("CATALOGUE=ALL STEP=verify STATUS=violations REASON=manifest")
        for line in out
    )
    assert "clips/MANIFEST.md missing" in err


def test_verify_all_require_watch_missing_watch_records_exits_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-6: Strict verify --all --require-watch with pending entries and no watch records exits 1."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"
    _export_all_clips(store, demo, capsys)
    code_m, _out_m, _err_m = _run_cli(
        ["manifest", "--all", "--storage-root", str(store)],
        capsys,
        demo,
    )
    assert code_m == 0
    assert (demo / "clips" / "MANIFEST.md").is_file()

    # Act
    code, out, err = _run_cli(
        ["verify", "--all", "--require-watch", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 1
    assert any("STATUS=violations" in line and "REASON=manifest" in line for line in out)
    assert any("missing watch record" in line for line in err.splitlines())


def test_verify_clip_require_watch_is_usage_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-9: Passing --require-watch with --clip is a usage error (exit 64)."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"

    # Act
    code, out, err = _run_cli(
        ["verify", "--clip", "01", "--require-watch", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 64
    assert not any(line.startswith("CATALOGUE=") for line in out)
    assert err.strip() != ""


def test_require_watch_on_other_subcommand_is_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SR-9: Passing --require-watch on a non-verify subcommand exits 64."""
    # Arrange
    store = _copy_store(tmp_path)
    demo = tmp_path / "demo"

    # Act
    code, out, err = _run_cli(
        ["inventory", "--all", "--require-watch", "--storage-root", str(store)],
        capsys,
        demo,
    )

    # Assert
    assert code == 64
    assert not any(line.startswith("CATALOGUE=") for line in out)
    assert err.strip() != ""


def test_cut_stage_pending_detection_cases(tmp_path: Path) -> None:
    """AC-5: _cut_stage_pending returns True until manifest, cut, and watch are complete."""
    # Arrange
    from scripts.build_clip_catalogue import _cut_stage_pending

    demo_a = tmp_path / "a"
    (demo_a / "clips").mkdir(parents=True)

    demo_b = tmp_path / "b"
    (demo_b / "clips").mkdir(parents=True)
    (demo_b / "clips" / "MANIFEST.md").write_text(
        "# Clip Manifest — PROVISIONAL STUB\n", encoding="utf-8"
    )

    demo_c = tmp_path / "c"
    _write_twelve_entry_manifest(demo_c, status="pending")

    demo_d = tmp_path / "d"
    _write_twelve_entry_manifest(demo_d, status="passed")
    (demo_d / "clips" / "cuts").mkdir(parents=True)
    for idx in range(1, 13):
        (demo_d / "clips" / "cuts" / f"clip-{idx:02d}.webp").write_bytes(b"RIFF")

    demo_e = tmp_path / "e"
    _write_twelve_entry_manifest(demo_e, status="passed")
    (demo_e / "clips" / "cuts").mkdir(parents=True)
    (demo_e / "clips" / "watch").mkdir(parents=True)
    (demo_e / "clips" / "cuts" / "clip-01.webp").write_bytes(b"RIFF")
    (demo_e / "clips" / "watch" / "clip-01.md").write_text("# watch\n", encoding="utf-8")

    # Act
    result_a = _cut_stage_pending(demo_a, ("01",))
    result_b = _cut_stage_pending(demo_b, ("01",))
    result_c = _cut_stage_pending(demo_c, ("01",))
    result_d = _cut_stage_pending(demo_d, ("01",))
    result_e = _cut_stage_pending(demo_e, ("01",))

    # Assert
    assert result_a is True
    assert result_b is True
    assert result_c is True
    assert result_d is True
    assert result_e is False


def test_raw_pairs_repeatable_storage_root_with_run_id(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """raw pairs repeatable --storage-root options by position with --run-id."""
    # Arrange
    run_a = "run_0000000000a1"
    run_b = "run_0000000000a2"
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    shutil.copytree(FIXTURES_DIR / "runs" / run_a, root_a / "runs" / run_a)
    shutil.copytree(FIXTURES_DIR / "runs" / run_b, root_b / "runs" / run_b)
    demo = tmp_path / "demo"
    argv = [
        "raw",
        "--clip",
        "10",
        "--run-id",
        run_a,
        "--storage-root",
        str(root_a),
        "--run-id",
        run_b,
        "--storage-root",
        str(root_b),
    ]

    # Act
    code, out, _err = _run_cli(argv, capsys, demo)

    # Assert
    assert code == 0
    assert any(line.startswith("CATALOGUE=10 STEP=raw STATUS=ok") for line in out)
    source_path = demo / "clips" / "raw" / "clip-10" / "SOURCE.json"
    assert source_path.is_file()
    payload = json.loads(source_path.read_text(encoding="utf-8"))
    assert payload["run_ids"] == [run_a, run_b]


def test_verify_resolves_multi_root_clip_10(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """verify with two storage roots reports clip 10 ok while a single root reports violations."""
    # Arrange
    run_a = "run_0000000000a1"
    run_b = "run_0000000000a2"
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    shutil.copytree(FIXTURES_DIR / "runs" / run_a, root_a / "runs" / run_a)
    shutil.copytree(FIXTURES_DIR / "runs" / run_b, root_b / "runs" / run_b)
    demo = tmp_path / "demo"
    raw_code, _raw_out, _raw_err = _run_cli(
        [
            "raw",
            "--clip",
            "10",
            "--run-id",
            run_a,
            "--storage-root",
            str(root_a),
            "--run-id",
            run_b,
            "--storage-root",
            str(root_b),
        ],
        capsys,
        demo,
    )
    assert raw_code == 0

    # Act
    single_code, single_out, _single_err = _run_cli(
        ["verify", "--clip", "10", "--storage-root", str(root_a)],
        capsys,
        demo,
    )
    multi_code, multi_out, _multi_err = _run_cli(
        [
            "verify",
            "--clip",
            "10",
            "--storage-root",
            str(root_a),
            "--storage-root",
            str(root_b),
        ],
        capsys,
        demo,
    )

    # Assert
    assert single_code == 1
    assert any(line.startswith("CATALOGUE=10 STEP=verify STATUS=violations") for line in single_out)
    assert multi_code == 0
    assert any(line.startswith("CATALOGUE=10 STEP=verify STATUS=ok") for line in multi_out)


def test_raw_rejects_mismatched_storage_root_and_run_id_counts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """raw refuses repeated --storage-root when count differs from --run-id count (exit 64)."""
    # Arrange
    run_a = "run_0000000000a1"
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir()
    root_b.mkdir()
    demo = tmp_path / "demo"
    argv = [
        "raw",
        "--clip",
        "10",
        "--run-id",
        run_a,
        "--storage-root",
        str(root_a),
        "--storage-root",
        str(root_b),
    ]

    # Act
    code, _out, err = _run_cli(argv, capsys, demo)

    # Assert
    assert code == 64
    assert "--storage-root count must match --run-id count" in err
