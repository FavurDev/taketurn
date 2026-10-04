"""Unit suite for the shared run-seed helper (TD-SP7S3-005).

Covers package determinism, store layout, alias identity, and the
migration guard over the replay suites. Headless, deterministic.
"""

from __future__ import annotations

import ast
from pathlib import Path

from taketurn.sequence.catalog import RunCatalog
from tests.fixtures.run_seed import __all__ as run_seed_all
from tests.fixtures.run_seed import seed_mixed_package, seed_replay_package, seed_window_package
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


def test_seed_replay_package_determinism(tmp_path: Path) -> None:
    """Seeded packages from identical inputs carry equivalent contents."""
    # Arrange: two isolated stores, identical run id, key, and spy configs.
    tmp_path_1 = tmp_path / "env1"
    tmp_path_2 = tmp_path / "env2"
    run_id = "run_5eed000100aa"
    spy_1 = SpyInstrumentationProvider("mcp", "fixture")
    spy_2 = SpyInstrumentationProvider("mcp", "fixture")
    # Act: seed both stores and load the persisted packages.
    store_1 = seed_replay_package(tmp_path_1, run_id, spy_1, "target_det_key")
    store_2 = seed_replay_package(tmp_path_2, run_id, spy_2, "target_det_key")
    pkg_1 = RunCatalog(store_1).load(run_id)
    pkg_2 = RunCatalog(store_2).load(run_id)
    # Assert: step and binding contents match, plus baseline literals.
    assert pkg_1.interaction_id == pkg_2.interaction_id == "int_5eed000100aa"
    assert pkg_1.session_id == pkg_2.session_id == "ses_seed_0001"
    assert pkg_1.operations == pkg_2.operations
    assert pkg_1.status == pkg_2.status == "completed"
    assert pkg_1.steps == pkg_2.steps
    assert pkg_1.window_target == pkg_2.window_target
    assert pkg_1.bindings == pkg_2.bindings
    assert pkg_1.started_utc == pkg_2.started_utc == "2026-10-03T12:00:00+00:00"
    assert pkg_1.ended_utc == pkg_2.ended_utc == "2026-10-03T12:00:05+00:00"


def test_seed_replay_package_creates_valid_run_files(tmp_path: Path) -> None:
    """Seeded store contains the run package files loadable via RunCatalog."""
    # Arrange: run id and a ttic spy.
    run_id = "run_5eed000200bb"
    spy = SpyInstrumentationProvider("ttic", "ttic-fixture")
    # Act: seed the store.
    store = seed_replay_package(tmp_path, run_id, spy, "target_struct")
    # Assert: run files exist and the catalog lists the run.
    assert (tmp_path / "store" / "runs" / run_id / "manifest.json").is_file()
    assert (tmp_path / "store" / "runs" / run_id / "steps.json").is_file()
    assert (tmp_path / "store" / "runs" / run_id / "operations.json").is_file()
    assert store.resolve("runs/" + run_id).is_dir()
    assert RunCatalog(store).load(run_id).run_id == run_id


def test_seed_aliases_identity() -> None:
    """Domain aliases are the same callable as the canonical helper."""
    # Arrange: imports already bound at module scope.
    # Act: evaluate identity and export membership.
    # Assert: aliases are identical and exported.
    assert seed_mixed_package is seed_replay_package
    assert seed_window_package is seed_replay_package
    assert run_seed_all == ["seed_replay_package", "seed_mixed_package", "seed_window_package"]


def test_no_local_seeder_functions_remain() -> None:
    """Neither integration suite retains a local seeder definition."""
    # Arrange: read both integration suite sources.
    replay_text = Path("tests/integration/test_replay_headless.py").read_text(encoding="utf-8")
    refusal_text = Path("tests/integration/test_schema_drift_refusal.py").read_text(
        encoding="utf-8"
    )
    # Act: collect all function definition names via AST.
    replay_funcs = [
        n.name for n in ast.walk(ast.parse(replay_text)) if isinstance(n, ast.FunctionDef)
    ]
    refusal_funcs = [
        n.name for n in ast.walk(ast.parse(refusal_text)) if isinstance(n, ast.FunctionDef)
    ]
    # Assert: no local seeder definitions remain.
    assert "_seed_mixed_package" not in replay_funcs
    assert "_seed_window_package" not in refusal_funcs
