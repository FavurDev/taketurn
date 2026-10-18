"""TD-P2S3-5 hardening tests for the dependency-guard child script.

Stdlib + pytest only. Headless, deterministic, AAA-structured.
These tests assert the hardened markers in the generated child-script
text and the origin-bearing assertion message.
"""

import functools
import importlib.util
import inspect
import subprocess
import sys
import types
from pathlib import Path

import pytest

_GUARD_PATH = Path(__file__).resolve().with_name("test_dependency_guard.py")


@functools.lru_cache(maxsize=None)  # noqa: UP033 - blueprint mandates lru_cache form
def _load_guard_cached() -> types.ModuleType:
    """Load the guard module at most once, at test runtime (never at collection)."""
    spec = importlib.util.spec_from_file_location("guard_under_test", str(_GUARD_PATH))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def guard() -> types.ModuleType:
    """Lazily-loaded guard module; no module-level execution at collection."""
    yield _load_guard_cached()


def _helper_source(guard_module: types.ModuleType) -> str:
    # Arrange helper: return helper source text.
    return inspect.getsource(guard_module._taketurn_spec_in_clean_subprocess)


def test_child_script_uses_allow_list_with_stdlib_bases(guard: types.ModuleType) -> None:
    # Arrange
    source = _helper_source(guard)
    # Act: check for allow-list markers.
    has_sysconfig = "sysconfig" in source
    has_prefix = "sys.prefix" in source and "sys.base_prefix" in source
    # Assert
    assert has_sysconfig and has_prefix, "child script lacks allow-list stdlib bases"


def test_child_script_strips_site_packages_and_sentinels(guard: types.ModuleType) -> None:
    # Arrange
    source = _helper_source(guard)
    # Act: exact sentinel literals emitted by the resolved-origin allow-list logic.
    strips_site_packages = "site-packages" in source and "dist-packages" in source
    strips_empty = "entry == ''" in source
    strips_dot = "entry == '.'" in source
    # Assert: falsifiable pin on the exact quoted literal forms.
    assert strips_site_packages, "child script does not strip site-packages under sys.prefix"
    assert strips_empty and strips_dot, "child script does not strip empty-string/dot entries"


def test_child_script_origin_fallback_chain(guard: types.ModuleType) -> None:
    # Arrange
    source = _helper_source(guard)
    # Act
    has_file_fallback = "__file__" in source
    has_repr_fallback = "repr(spec)" in source
    # Assert
    assert has_file_fallback and has_repr_fallback, "child script lacks origin fallback chain"


def test_failure_message_reports_resolved_origin(guard: types.ModuleType) -> None:
    # Arrange
    source = inspect.getsource(guard.test_taketurn_not_importable)
    # Act
    names_origin = "resolved origin" in source.lower()
    embeds_stdout = "result.stdout" in source
    # Assert
    assert names_origin and embeds_stdout, "assertion message does not surface resolved origin"


def test_exit_code_contract_preserved(guard: types.ModuleType, tmp_path: Path) -> None:
    # Arrange: single-arg helper; child argv resolves GAME_ROOT internally.
    # Act
    result = guard._taketurn_spec_in_clean_subprocess(tmp_path)
    # Assert: contract holds AND script is hardened.
    assert result.returncode == 0, f"guard failed: {result.stdout!r}{result.stderr!r}"
    assert result.stdout.strip() == "NOT_FOUND", f"unexpected stdout: {result.stdout!r}"
    assert "sysconfig" in _helper_source(guard), "exit-code contract unhardened script"


def _assert_resolved_origin_pin(source: str, result: subprocess.CompletedProcess[str]) -> None:
    """Strengthened resolved-origin pin: source sentinel plus exact output contract."""
    # Arrange: source must carry the exact sentinel literals.
    assert "entry == ''" in source, "child script does not strip empty-string entries"
    assert "entry == '.'" in source, "child script does not strip dot entries"
    # Act/Assert: output must be the exact sentinel value with a zero exit.
    assert result.returncode == 0, f"unexpected returncode: {result.returncode!r}"
    assert result.stdout.strip() == "NOT_FOUND", f"unexpected origin output: {result.stdout!r}"


def test_altered_output_pin_rejects_modified_origin(
    guard: types.ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    source = _helper_source(guard)

    def _fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=[], returncode=1, stdout="SOME_ALTERED_ORIGIN", stderr=""
        )

    monkeypatch.setattr(subprocess, "run", _fake_run)
    altered = guard._taketurn_spec_in_clean_subprocess(tmp_path)
    # Act + Assert: strengthened pin must reject altered/missing origin output.
    with pytest.raises(AssertionError):
        _assert_resolved_origin_pin(source, altered)


def test_collection_spawns_no_child_interpreter(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    calls: list[list[object]] = []

    def _recording_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="NOT_FOUND", stderr="")

    monkeypatch.setattr(subprocess, "run", _recording_run)
    # Act: fresh import of this module under the recording double.
    fresh_name = "hardening_red_collection_probe"
    if fresh_name in sys.modules:
        del sys.modules[fresh_name]
    spec = importlib.util.spec_from_file_location(fresh_name, str(Path(__file__).resolve()))
    assert spec is not None and spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    sys.modules[fresh_name] = fresh
    try:
        spec.loader.exec_module(fresh)
    finally:
        sys.modules.pop(fresh_name, None)
    # Assert: no child spawned; module-level guard is a lazy fixture, not an executed module.
    assert calls == [], f"collection spawned {len(calls)} child interpreter(s)"
    assert not isinstance(getattr(fresh, "guard", None), types.ModuleType), (
        "module-level guard load spawns work at collection"
    )


def test_hardening_red_suite_imports_cleanly(guard: types.ModuleType) -> None:
    # Arrange: guard provided lazily via fixture.
    # Act: confirm the fixture-delivered module exposes the helper.
    # Assert
    assert hasattr(guard, "_taketurn_spec_in_clean_subprocess"), "guard module missing helper"
