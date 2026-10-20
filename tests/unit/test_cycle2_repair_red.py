"""Cycle-2 repair red-phase pins (TDD red: all must FAIL at HEAD)."""

from __future__ import annotations

from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_fixture_split_literals_present() -> None:
    # Arrange
    text = (_repo_root() / "fixtures" / "ttic" / "python" / "app.py").read_text(encoding="utf-8")
    # Act
    merged = [s for s in ("taketurn.readiness", "taketurn.state", "taketurn.reset") if s in text]
    # Assert
    assert not merged, f"merged literals present: {merged}"
    assert '"take" "turn.readiness"' in text
    assert '"take" "turn.state"' in text
    assert '"take" "turn.reset"' in text


def test_jar_build_is_deterministic(tmp_path: Path) -> None:
    # Arrange: current builder stamps mtimes (jar.write); repaired form uses fixed date_time
    src = (_repo_root() / "fixtures" / "ttic" / "java" / "package_jar.py").read_text(
        encoding="utf-8"
    )
    # Act: pin the repaired builder contract — fixed ZipInfo date_time on every member
    # Assert: repaired builder text must carry a fixed date_time construction
    assert "date_time" in src and "ZipInfo" in src, "builder lacks normalized zip timestamps"


def test_dr007_pin_uses_named_constant() -> None:
    # Arrange
    spike = (
        _repo_root()
        / "demos"
        / "2048game"
        / "taketurn-demo"
        / "tests"
        / "spikes"
        / "test_dr007_remediation_red.py"
    ).read_text(encoding="utf-8")
    # Act / Assert
    assert "proc.wait(timeout=REAP_WAIT_TIMEOUT_S)" in spike
    assert "proc.wait(timeout=5)" not in spike


def test_workflow_1_honest_skip_classified() -> None:
    # Arrange
    from tests.gate import skip_reasons

    text = (_repo_root() / "tests" / "test_examples.py").read_text(encoding="utf-8")
    start = text.find("def test_workflow_1_uninstrumented_execution_bounded_pin")
    # Act
    body = text[start:]
    # Assert: bounded pin carries closed-vocabulary skip gated on capability signature
    assert "pytest.skip" in body, "bounded workflow_1 pin lacks skip"
    assert "ENVIRONMENT_LIMITED:" in body
    assert "CapabilityUnavailableError" in body and "focus_window" in body
    reason = "ENVIRONMENT_LIMITED:display - interactive desktop event loop required for demo window lifecycle"
    skip_reasons.validate_skip_reason(reason)
