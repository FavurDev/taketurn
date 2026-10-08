"""Lifecycle integration tests: AC-3 pass/detach, AC-4 failure artifacts, AC-5 honest reporting.

Headless, deterministic, no nested pytest (ADR-711/805).

Regression scope: TT-120, TT-126.

Citations: TD-GP8-11 (emitter attach_mcp connection kwarg mismatch, closed Phase 9 Sprint 2 Task 6); Phase 8 Sprint 2 Task 3 (lifecycle integration: AC-3 pass/detach, AC-4 failure artifacts, AC-5 honest reporting, TT-120, TT-126); protects against regression of emitter attach signature mismatches and missing lifecycle failure evidence.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

import pytest

import taketurn.regression as reg
from taketurn import TakeTurn
from tests.fixtures.fake_target import FakeTarget
from taketurn._logging import REDACTION_MASK
from taketurn.artifacts import StorageManager
from taketurn.errors import OutputPathRefusedError
from taketurn.regression.emitter import InstrumentTarget, WindowTarget
from taketurn.regression.expectations import ExpectationSet, StepStatusExpectation
from taketurn.regression.failures import FailureEvidenceRecorder, FailureSummary
from taketurn.regression.generator import GenerationResult
from taketurn.sequence.catalog import RunCatalog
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
    storage_dir: Path,
    output_file: Path,
    run_id: str,
    session_id: str,
    expectations: ExpectationSet | None = None,
    session_mode: Literal["create", "attach"] = "create",
) -> tuple[GenerationResult, StorageManager]:
    """Seed a deterministic package and generate the regression module.

    Args:
        storage_dir: Isolated storage root for the seeded run package.
        output_file: Destination path for the generated module.
        run_id: Deterministic run identifier to seed (hex suffix).
        session_id: Explicit session identifier threaded into generation.
        expectations: Caller-selected assertions; defaults to step-1 ok.
        session_mode: Session lifecycle mode ('create' or 'attach').

    Returns:
        Tuple of the generation result and the seeded storage manager.
    """
    spy = SpyInstrumentationProvider()
    store = seed_replay_package(tmp_path=storage_dir, run_id=run_id, spy=spy, target_key="win_main")
    package = RunCatalog(store).load(run_id)
    window_target = WindowTarget(binding_ref="win_main", title="Seed Window")
    instrument_target = InstrumentTarget(binding_ref=spy.label, connection_name="loopback")
    if expectations is None:
        default_exp = StepStatusExpectation(step=1, status="ok")
        expectation_set = ExpectationSet(items=(default_exp,))
    else:
        expectation_set = expectations
    gen_result = reg.generate_regression(
        run=package,
        expectations=expectation_set,
        targets=(window_target, instrument_target),
        output_path=output_file,
        session_mode=session_mode,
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


def test_headless_regression_pass_and_detach_create_mode(tmp_path: Path) -> None:
    # Arrange
    run_id = "run_aabbcc701001"
    session_id = "ses_ac3_pass_create_01"
    module_name = "tt_gen_ac3_pass_create"
    module_file = tmp_path / "test_ac3_create.py"
    _gen_result, _store = _seed_and_generate(
        tmp_path / "storage", module_file, run_id, session_id, session_mode="create"
    )
    # Act: create a real session (TD-GP8-11 remainder recipe) and run the
    # generated body against it, then close to prove the detach end-state.
    tt = TakeTurn(storage_root=tmp_path / "tt_storage")
    try:
        session_id = str(tt.sessions.create(target=FakeTarget(target_key="ac3-create-target")))
        with _isolated_import(module_file, module_name) as loaded_module:
            exec_result = reg.run_regression(
                module=loaded_module, session_id=session_id, tt=tt, check=True
            )
        tt.sessions.close(session_id)
        remaining = [s.session_id for s in tt.sessions.list()]
    finally:
        tt.shutdown()
    # Assert
    assert exec_result is not None
    assert exec_result.status == "completed"
    assert exec_result.failing_operation_id is None
    assert exec_result.failing_index is None
    assert len(exec_result.steps) >= 1
    assert exec_result.steps[0].status == "ok"
    assert session_id not in remaining


def test_headless_regression_pass_and_detach_attach_mode(tmp_path: Path) -> None:
    # Arrange
    run_id = "run_aabbcc701002"
    session_id = "ses_ac3_pass_attach_02"
    module_name = "tt_gen_ac3_pass_attach"
    module_file = tmp_path / "test_ac3_attach.py"
    _gen_result, _store = _seed_and_generate(
        tmp_path / "storage", module_file, run_id, session_id, session_mode="attach"
    )
    # Act: create a real session (TD-GP8-11 remainder recipe) and run the
    # generated body against it.
    tt = TakeTurn(storage_root=tmp_path / "tt_storage")
    try:
        session_id = str(tt.sessions.create(target=FakeTarget(target_key="ac3-attach-target")))
        with _isolated_import(module_file, module_name) as loaded_module:
            exec_result = reg.run_regression(
                module=loaded_module, session_id=session_id, tt=tt, check=True
            )
    finally:
        tt.shutdown()
    # Assert
    assert exec_result is not None
    assert exec_result.status == "completed"
    assert exec_result.failing_index is None


def test_failing_regression_writes_redacted_evidence_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.chdir(tmp_path)
    run_id = "run_aabbcc702001"
    session_id = "ses_ac4_fail_01"
    module_name = "tt_gen_ac4_fail"
    module_file = tmp_path / "test_ac4_fail.py"
    failing_exp = StepStatusExpectation(step=1, status="failed")
    expectations = ExpectationSet(items=(failing_exp,))
    _gen_result, _store = _seed_and_generate(
        tmp_path / "storage",
        module_file,
        run_id,
        session_id,
        expectations=expectations,
        session_mode="create",
    )
    # Act: create a real session (TD-GP8-11 remainder recipe) and run the
    # generated body against it.
    tt = TakeTurn(storage_root=tmp_path / "tt_storage")
    try:
        session_id = str(tt.sessions.create(target=FakeTarget(target_key="ac4-fail-target")))
        with _isolated_import(module_file, module_name) as loaded_module:
            with pytest.raises(AssertionError):
                reg.run_regression(module=loaded_module, session_id=session_id, tt=tt, check=True)
    finally:
        tt.shutdown()
    # Assert: baseline artifact from the failing run exists with expected schema.
    artifact_dest = tmp_path / f"failure_evidence_{session_id}.json"
    assert artifact_dest.exists() is True
    raw_json_text = artifact_dest.read_text(encoding="utf-8")
    artifact_payload = json.loads(raw_json_text)
    assert artifact_payload["session_id"] == session_id
    assert artifact_payload["schema"] == "tt-regression-failure/1"
    assert "message" in artifact_payload
    assert "context" in artifact_payload
    # Arrange: drive the real failure_evidence SUT path with secret-shaped content.
    raw_token = "tok_ABCDEFGH12345678"
    raw_password_fragment = "password hunter2-secret-value"
    secret_dest = tmp_path / f"failure_evidence_{session_id}_secret.json"
    # Act: raise through reg.failure_evidence so the SUT redacts via _redact_value.
    with pytest.raises(AssertionError):
        with reg.failure_evidence(
            session_id,
            source_run_id=run_id,
            destination_path=secret_dest,
        ):
            raise AssertionError(f"step 1 mismatch token {raw_token} {raw_password_fragment}")
    # Assert: inspect the artifact payload fields directly, not just raw text.
    assert secret_dest.exists() is True
    secret_text = secret_dest.read_text(encoding="utf-8")
    secret_payload = json.loads(secret_text)
    assert REDACTION_MASK in secret_text
    assert REDACTION_MASK in secret_payload["message"]
    assert raw_token not in secret_text
    assert raw_token not in secret_payload["message"]
    assert "hunter2-secret-value" not in secret_text
    assert "hunter2-secret-value" not in secret_payload["message"]


def test_failing_regression_preserves_run_package_immutability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.chdir(tmp_path)
    run_id = "run_aabbcc702002"
    session_id = "ses_ac4_immutable_02"
    module_file = tmp_path / "test_ac4_immutable.py"
    failing_exp = StepStatusExpectation(step=1, status="failed")
    _gen_result, _store = _seed_and_generate(
        tmp_path / "storage",
        module_file,
        run_id,
        session_id,
        expectations=ExpectationSet(items=(failing_exp,)),
    )
    run_dir = _store.resolve(f"runs/{run_id}")
    assert run_dir.is_dir() is True
    original_snapshot = {p.name: p.read_bytes() for p in sorted(run_dir.iterdir()) if p.is_file()}
    assert len(original_snapshot) >= 1
    # Act: create a real session (TD-GP8-11 remainder recipe) and run the
    # generated body against it.
    tt = TakeTurn(storage_root=_store.storage_root)
    try:
        session_id = str(tt.sessions.create(target=FakeTarget(target_key="ac4-immut-target")))
        with _isolated_import(module_file, "tt_gen_ac4_immut") as loaded_module:
            with pytest.raises(AssertionError):
                reg.run_regression(module=loaded_module, session_id=session_id, tt=tt, check=True)
    finally:
        tt.shutdown()
    # Assert
    post_snapshot = {p.name: p.read_bytes() for p in sorted(run_dir.iterdir()) if p.is_file()}
    assert post_snapshot == original_snapshot


def test_environment_limited_reported_honestly_when_constrained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: architecture defines ENVIRONMENT_LIMITED only at the
    # CleanVenvProofRecord/tool level (no runtime regression seam), so exercise
    # the real constrained-path honest refusal in the SUT: refuse-before-write.
    _ = monkeypatch
    session_id = "ses_ac5_constrained_01"
    recorder = FailureEvidenceRecorder()
    summary = FailureSummary(session_id=session_id, message="constrained write probe")
    missing_parent_dest = tmp_path / "no_such_dir" / f"failure_evidence_{session_id}.json"
    # Act: drive the real SUT write path through a constrained scenario.
    # Assert: the SUT names the limitation honestly instead of passing silently.
    with pytest.raises(OutputPathRefusedError) as exc_info:
        recorder.write_evidence(missing_parent_dest, summary)
    assert exc_info.value.reason == "missing_parent"
    assert str(missing_parent_dest) in str(exc_info.value)
    assert missing_parent_dest.exists() is False
