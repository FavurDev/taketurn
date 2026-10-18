"""TD-P2S3-5 red-phase hardening tests for the dependency-guard child script.

Stdlib + pytest only. Headless, deterministic, AAA-structured.
These tests assert the hardened markers in the generated child-script
text and the origin-bearing assertion message; they FAIL against the
current unhardened (deny-list) guard and PASS after hardening.
"""

import importlib.util
import inspect
from pathlib import Path

_GUARD_PATH = Path(__file__).resolve().with_name("test_dependency_guard.py")


def _load_guard():
    spec = importlib.util.spec_from_file_location("guard_under_test", str(_GUARD_PATH))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load_guard()


def _helper_source() -> str:
    # Arrange helper: return helper source text.
    return inspect.getsource(guard._taketurn_spec_in_clean_subprocess)


def test_child_script_uses_allow_list_with_stdlib_bases() -> None:
    # Arrange
    source = _helper_source()
    # Act: check for allow-list markers.
    has_sysconfig = "sysconfig" in source
    has_prefix = "sys.prefix" in source and "sys.base_prefix" in source
    # Assert
    assert has_sysconfig and has_prefix, "child script lacks allow-list stdlib bases"


def test_child_script_strips_site_packages_and_sentinels() -> None:
    # Arrange
    source = _helper_source()
    # Act
    strips_site_packages = "site-packages" in source and "dist-packages" in source
    strips_sentinel = '""' in source or '"\\."' in source or '== "."' in source or '"." ' in source
    # Assert
    assert strips_site_packages, "child script does not strip site-packages under sys.prefix"
    assert strips_sentinel, "child script does not strip empty-string/dot entries"


def test_child_script_origin_fallback_chain() -> None:
    # Arrange
    source = _helper_source()
    # Act
    has_file_fallback = "__file__" in source
    has_repr_fallback = "repr(spec)" in source
    # Assert
    assert has_file_fallback and has_repr_fallback, "child script lacks origin fallback chain"


def test_failure_message_reports_resolved_origin() -> None:
    # Arrange
    source = inspect.getsource(guard.test_taketurn_not_importable)
    # Act
    names_origin = "resolved origin" in source.lower()
    embeds_stdout = "result.stdout" in source
    # Assert
    assert names_origin and embeds_stdout, "assertion message does not surface resolved origin"


def test_exit_code_contract_preserved(tmp_path: Path) -> None:
    # Arrange
    repo_root = guard.GAME_ROOT.parents[1]
    # Act
    result = guard._taketurn_spec_in_clean_subprocess(repo_root, tmp_path)
    # Assert: contract holds AND script is hardened (second half keeps this red).
    assert result.returncode == 0, f"guard failed: {result.stdout!r}{result.stderr!r}"
    assert result.stdout.strip() == "NOT_FOUND", f"unexpected stdout: {result.stdout!r}"
    assert "sysconfig" in _helper_source(), "exit-code contract unhardened script"
