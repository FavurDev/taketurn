"""Fix 5 red-phase tests (TEST 1-11 per blueprint). Headless, deterministic, AAA."""

import importlib.util
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
COMPARE = REPO_ROOT / "scripts" / "fix5_baseline_compare.py"
PYI_VERIFY = REPO_ROOT / "demos" / "2048game" / "scripts" / "pyi_verify.py"
CONFTEST = pathlib.Path(__file__).resolve().parent / "conftest.py"


def _load(path, name):
    # Arrange helper: load production module from blueprint path; fails red if missing.
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"missing module: {path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fix5_t1_baseline_failure_list_recorded(tmp_path):
    # Arrange
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    out = tmp_path / "baseline_failures.txt"
    mod.write_failure_list(["b::t2", "a::t1"], out)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines == ["a::t1", "b::t2"]


def test_fix5_t2_head_failure_list_recorded(tmp_path):
    # Arrange
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    out = tmp_path / "head_failures.txt"
    mod.write_failure_list(["h::t1", "h::t1", "h::t0"], out)
    assert out.read_text(encoding="utf-8").splitlines() == ["h::t0", "h::t1"]


def test_fix5_t3_classification_pre_existing():
    # Arrange
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    table = mod.classify({"A", "B"}, {"A", "B", "C"})
    by_id = {row[0]: row[1] for row in table}
    assert by_id == {"A": "pre-existing", "B": "pre-existing", "C": "refactor-introduced"}


def test_fix5_t4_exit_nonzero_on_refactor_introduced():
    # Arrange
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    assert mod.main(["--baseline", "a", "--head", "a,b"]) == 1


def test_fix5_t5_exit_zero_when_all_pre_existing():
    # Arrange
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    assert mod.main(["--baseline", "a,b,c", "--head", "a,b"]) == 0


def test_fix5_t6_pyi_verify_integrity_tokens():
    # Arrange
    src = PYI_VERIFY.read_text(encoding="utf-8")
    low = src.lower()
    # Act
    has_hash = "hashlib" in low and "sha256" in low
    has_sig = ".sig" in low
    has_layout = "onedir" in low and "onefile" in low
    # Assert
    assert has_hash and has_sig and has_layout


def test_fix5_t7_pyi_verify_false_on_missing_or_empty_sig(tmp_path):
    # Arrange
    dist = tmp_path / "dist.bin"
    dist.write_bytes(b"gauntlet-fixture-bytes")
    # Act
    mod = _load(PYI_VERIFY, "pyi_verify")
    # Assert
    assert mod.verify_signature(dist, tmp_path / "nope.sig") is False
    empty = tmp_path / "empty.sig"
    empty.write_text("", encoding="utf-8")
    assert mod.verify_signature(dist, empty) is False


def test_fix5_t8_conftest_i001_clean_and_fixtures():
    # Arrange
    text = CONFTEST.read_text(encoding="utf-8")
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    assert mod.lint_conftest_clean(text) is True
    assert mod.conftest_fixtures(text) == {"seeded_rng", "load_spike"}


def test_fix5_t9_no_touch_exclusion_list():
    # Arrange
    changed = ["scripts/fix5_baseline_compare.py"]
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    assert mod.check_no_touch(changed) is True


def test_fix5_t10_final_counts_recorded(tmp_path):
    # Arrange
    summary = "10 passed, 22 failed, 1 skipped"
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    counts = mod.parse_summary(summary)
    assert counts == {"passed": 10, "failed": 22, "skipped": 1}
    assert mod.record_counts(counts, tmp_path / "decision_log.md") is True


def test_fix5_t11_waiver_rows_complete(tmp_path):
    # Arrange
    rows = [{"test_id": "a::t1", "reason": "r", "headless_why": "w", "evidence": "a::t1"}]
    # Act
    mod = _load(COMPARE, "fix5_baseline_compare")
    # Assert
    assert mod.validate_waivers(rows, {"a::t1"}, set()) is True
