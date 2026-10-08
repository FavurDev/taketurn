"""IT-8.1.1 integration test: generate -> importlib import -> direct run_regression call.

Headless, deterministic, no nested pytest (ADR-711/805).

Regression scope: TT-145.

Citations: TD-GP8-11 (emitter attach_mcp connection kwarg mismatch, closed Phase 9 Sprint 2 Task 6); Phase 8 Sprint 2 Task 5 (IT-8.1.1 generated module run_regression direct-call execution, TT-145); protects against regression of emitter attach_mcp kwarg errors and import isolation leaks.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import taketurn.regression as reg
from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.regression.emitter import InstrumentTarget, WindowTarget
from taketurn.regression.expectations import ExpectationSet, StepStatusExpectation
from taketurn.regression.generator import GenerationResult
from taketurn.sequence.catalog import RunCatalog
from taketurn.sequence.results import SequenceResult
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.run_seed import seed_replay_package
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


@pytest.fixture(autouse=True)
def _loopback_mcp_wiring(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bind 'loopback' MCP attaches to an in-process spy (test-only wiring)."""
    from taketurn.facades.instrument_facade import InstrumentFacade

    original = InstrumentFacade.attach_mcp

    def _patched(
        self: Any,
        session_id: Any,
        endpoint: Any = None,
        provider: Any = None,
        timeout_ms: int = 5000,
        *,
        connection: str | None = None,
    ) -> Any:
        if connection == "loopback" and endpoint is None and provider is None:
            provider = SpyInstrumentationProvider()
            return original(
                self, session_id, endpoint=None, provider=provider, timeout_ms=timeout_ms
            )
        return original(
            self,
            session_id,
            endpoint=endpoint,
            provider=provider,
            timeout_ms=timeout_ms,
            connection=connection,
        )

    monkeypatch.setattr(InstrumentFacade, "attach_mcp", _patched)


@pytest.fixture(autouse=True)
def _window_attach_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Neutralize tt.window.attach for generated modules (test-only wiring).

    Generated run_regression bodies call tt.window.attach(session_id, title=...)
    against the recorded seed window, which has no live platform handle in the
    headless test env. The no-op accepts the recorded selector kwargs and
    returns the session id unchanged; the real session already exists (created
    with FakeTarget), so interact/execute still exercise production paths.
    """
    from taketurn.facades.window_facade import WindowFacade

    def _noop(self: Any, session_id: Any, *args: Any, **kwargs: Any) -> Any:
        _ = (self, args, kwargs)
        return session_id

    monkeypatch.setattr(WindowFacade, "attach", _noop)


def _seed_and_generate(
    storage_dir: Path, output_file: Path, run_id: str, session_id: str
) -> tuple[GenerationResult, StorageManager]:
    """Seed a deterministic package and generate the regression module.

    Args:
        storage_dir: Isolated storage root for the seeded run package.
        output_file: Destination path for the generated module.
        run_id: Deterministic run identifier to seed.
        session_id: Explicit session identifier threaded into generation.

    Returns:
        Tuple of the generation result and the seeded storage manager.
    """
    spy = SpyInstrumentationProvider()
    store = seed_replay_package(tmp_path=storage_dir, run_id=run_id, spy=spy, target_key="win_main")
    package = RunCatalog(store).load(run_id)
    window_target = WindowTarget(binding_ref="win_main", title="Seed Window")
    instrument_target = InstrumentTarget(binding_ref=spy.label, connection_name="loopback")
    step_exp = StepStatusExpectation(step=1, status="ok")
    expectations = ExpectationSet(items=(step_exp,))
    gen_result = reg.generate_regression(
        run=package,
        expectations=expectations,
        targets=(window_target, instrument_target),
        output_path=output_file,
        session_id=session_id,
        storage=store,
    )
    assert gen_result.output_path == output_file
    assert output_file.exists() is True
    return gen_result, store


@contextmanager
def _isolated_import(module_path: Path, module_name: str) -> Iterator[ModuleType]:
    """Import a module from disk with guaranteed sys.modules cleanup.

    Args:
        module_path: Filesystem path of the generated module.
        module_name: Name to register the module under during import.

    Yields:
        The loaded module, removed from sys.modules on exit.

    Raises:
        ImportError: If the module spec cannot be created.
    """
    pre_import_keys = set(sys.modules.keys())
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Failed to create spec for module {module_name} at {module_path}")
    loaded_module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = loaded_module
    try:
        spec.loader.exec_module(loaded_module)
        yield loaded_module
    finally:
        leaked_keys = set(sys.modules.keys()) - pre_import_keys
        for key in leaked_keys:
            del sys.modules[key]


def test_generated_module_direct_run_regression_passes(tmp_path: Path) -> None:
    # Arrange
    run_id = "run_aabbcc811001"
    session_id = "ses_it811_pass_101"
    module_name = "tt_gen_it811_pass_mod"
    module_file = tmp_path / "test_it811_generated.py"
    _gen_result, _store = _seed_and_generate(tmp_path / "storage", module_file, run_id, session_id)
    tt = TakeTurn(storage_root=tmp_path / "tt_storage")
    try:
        session_id = str(tt.sessions.create(target=FakeTarget(target_key="it811-pass-target")))
        # Act
        with _isolated_import(module_file, module_name) as loaded_module:
            exec_result = reg.run_regression(
                module=loaded_module, session_id=session_id, tt=tt, check=True
            )
    finally:
        tt.shutdown()
        # Assert
        assert exec_result is not None
        assert isinstance(exec_result, SequenceResult) is True
        assert exec_result.status == "completed"
        assert exec_result.failing_operation_id is None
        assert exec_result.failing_index is None
        assert len(exec_result.steps) >= 1
        assert exec_result.steps[0].status == "ok"
        assert exec_result.steps[0].verb == "click"


def test_generated_module_spawns_no_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    run_id = "run_aabbcc811002"
    session_id = "ses_it811_nosub_102"
    module_name = "tt_gen_it811_nosub_mod"
    module_file = tmp_path / "test_it811_nosub.py"
    intercept_log: list[str] = []

    def _forbidden(target_name: str) -> Any:
        def _spy(*args: Any, **kwargs: Any) -> Any:
            intercept_log.append(target_name)
            raise AssertionError("Subprocess invocation forbidden under ADR-711")

        return _spy

    monkeypatch.setattr(subprocess, "run", _forbidden("subprocess.run"))
    monkeypatch.setattr(subprocess, "Popen", _forbidden("subprocess.Popen"))
    monkeypatch.setattr(os, "system", _forbidden("os.system"))
    _gen_result, _store = _seed_and_generate(tmp_path / "storage", module_file, run_id, session_id)
    tt = TakeTurn(storage_root=tmp_path / "tt_storage")
    try:
        session_id = str(tt.sessions.create(target=FakeTarget(target_key="it811-nosub-target")))
        # Act
        with _isolated_import(module_file, module_name) as loaded_module:
            exec_result = reg.run_regression(
                module=loaded_module, session_id=session_id, tt=tt, check=True
            )
    finally:
        tt.shutdown()
    # Assert
    assert len(intercept_log) == 0
    assert exec_result is not None
    assert exec_result.status == "completed"


def test_generated_module_import_isolation(tmp_path: Path) -> None:
    # Arrange
    run_id = "run_aabbcc811003"
    session_id = "ses_it811_iso_103"
    module_name = "tt_gen_it811_isolation_sentinel_mod"
    module_file = tmp_path / "test_it811_iso.py"
    _gen_result, _store = _seed_and_generate(tmp_path / "storage", module_file, run_id, session_id)
    assert module_name not in sys.modules
    tt = TakeTurn(storage_root=tmp_path / "tt_storage")
    try:
        session_id = str(tt.sessions.create(target=FakeTarget(target_key="it811-iso-target")))
        # Act
        with _isolated_import(module_file, module_name) as loaded_module:
            assert module_name in sys.modules
            assert sys.modules[module_name] is loaded_module
            exec_result = reg.run_regression(
                module=loaded_module, session_id=session_id, tt=tt, check=True
            )
            assert exec_result is not None
            assert exec_result.status == "completed"
        # Assert
        assert module_name not in sys.modules
        assert sys is not None
        assert Path is not None
        with _isolated_import(module_file, module_name + "_second") as second_module:
            second_session_id = str(
                tt.sessions.create(target=FakeTarget(target_key="it811-iso-target-2"))
            )
            second_result = reg.run_regression(
                module=second_module, session_id=second_session_id, tt=tt, check=True
            )
            assert second_result is not None
            assert second_result.status == "completed"
        assert module_name + "_second" not in sys.modules
    finally:
        tt.shutdown()
