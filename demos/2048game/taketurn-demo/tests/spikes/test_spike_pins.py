# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Provenance pins: mcp pin plus live S3/S4 evidence values (TDD red phase)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from spikes._common import load_json_evidence, parse_requirements_pin

EXPECTED_MCP_PIN = "mcp==2.2.0"
EXPECTED_MCP_VERSION = "2.2.0"
EXPECTED_REVISION = "2026-07-28"
EXPECTED_GREETING = "hello, taketurn"
EXPECTED_REGISTRATION = "ttic/1"
EXPECTED_STALL_CODE = -32001
EXPECTED_STALL_MS = 1999.8
STALL_MS_LO = 1500.0
STALL_MS_HI = 2500.0


def _demo_root() -> Path:
    # TEST FIX (Task 10 repair): parents[2] == taketurn-demo/; parents[3]
    # resolves to 2048game/ where the evidence files do not exist.
    return Path(__file__).resolve().parents[2]


@pytest.mark.provenance
def test_requirements_spike_pins_mcp_exact() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "game_side" / "requirements-spike.txt"
    assert path.exists(), f"golden missing: {path}"
    text = path.read_text(encoding="utf-8")
    # Act
    pin = parse_requirements_pin(text, "mcp")
    # Assert
    assert pin == EXPECTED_MCP_PIN


@pytest.mark.provenance
def test_s3_env_pins_mcp_version() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s3_env.json"
    assert path.exists(), f"golden missing: {path}"
    data = load_json_evidence(path)
    # Act
    value = data["mcp_version"]
    # Assert
    assert value == EXPECTED_MCP_VERSION


@pytest.mark.provenance
def test_s3_transcript_pins_revision_and_greeting() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s3_transcript.json"
    assert path.exists(), f"golden missing: {path}"
    data = load_json_evidence(path)
    # Act
    revision = data["negotiated_revision"]
    greeting = json.loads(data["tools_call_response"]["text"])["greeting"]
    # Assert
    assert revision == EXPECTED_REVISION
    assert greeting == EXPECTED_GREETING


@pytest.mark.provenance
def test_s4_transcript_pins_ttic1_registration() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s4_transcript.json"
    assert path.exists(), f"golden missing: {path}"
    data = load_json_evidence(path)
    # Act
    registration = data["registration"]["protocol_version"]
    # Assert
    assert registration == EXPECTED_REGISTRATION


@pytest.mark.provenance
def test_s4_transcript_pins_stall_code_and_elapsed() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s4_transcript.json"
    assert path.exists(), f"golden missing: {path}"
    data = load_json_evidence(path)
    # Act
    code = data["stall"]["error_code"]
    elapsed = data["stall"]["elapsed_ms"]
    # Assert
    assert code == EXPECTED_STALL_CODE
    assert STALL_MS_LO <= elapsed <= STALL_MS_HI


@pytest.mark.provenance
def test_s4_transcript_pins_post_detach_board_delta() -> None:
    # Arrange
    path = _demo_root() / "spikes" / "out" / "s4_transcript.json"
    assert path.exists(), f"golden missing: {path}"
    data = load_json_evidence(path)
    # Act
    ratio = data["post_detach"]["board_delta_ratio"]
    changed = ratio > 0
    # Assert
    assert changed is True


@pytest.mark.provenance
def test_parse_requirements_pin_flags_range_pin(tmp_path: Path) -> None:
    # Arrange
    seeded = tmp_path / "requirements-spike.txt"
    seeded.write_text("mcp>=2.2\n", encoding="utf-8")
    text = seeded.read_text(encoding="utf-8")
    # Act
    pin = parse_requirements_pin(text, "mcp")
    # Assert
    assert pin != EXPECTED_MCP_PIN


@pytest.mark.provenance
def test_parse_requirements_pin_reports_missing_pin(tmp_path: Path) -> None:
    # Arrange
    seeded = tmp_path / "requirements-spike.txt"
    seeded.write_text("websockets==12.0\n", encoding="utf-8")
    text = seeded.read_text(encoding="utf-8")
    # Act
    pin = parse_requirements_pin(text, "mcp")
    # Assert
    assert pin == "MISSING"


def _resolve_s6_pin():
    # Arrange helper: resolve the s6 discovery pin without duplicating its body.
    import sys

    for module in sys.modules.values():
        name = getattr(module, "__name__", "")
        if name.endswith("test_s6_capture"):
            pin = getattr(module, "test_discovery_md_section6_locked_settings", None)
            if pin is not None:
                return module, pin
    import importlib

    module = importlib.import_module("tests.spikes.test_s6_capture")
    return module, module.test_discovery_md_section6_locked_settings


def _corrupt_golden(source: Path, destination: Path, strategy: str) -> None:
    # Arrange helper: copy golden bytes then apply the named corruption.
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(source.read_bytes())
    if strategy == "txt_pin_range":
        # Arrange
        text = destination.read_text(encoding="utf-8")
        lines = text.splitlines(keepends=True)
        replaced = False
        out = []
        for line in lines:
            # Act
            if line.strip().startswith("mcp=="):
                out.append("mcp>=2.2.0\n")
                replaced = True
            else:
                out.append(line)
        # Assert
        assert replaced, f"fixture has no mcp== line: {destination}"
        destination.write_text("".join(out), encoding="utf-8")
    elif strategy == "json_invalid":
        # Act
        destination.write_bytes(b"{ this is not valid json")
    elif strategy == "md_drop_locked_settings":
        # Arrange: drop every line containing the phrase (the heading at
        # "### Locked capture settings" plus the "Status: ACTIVE — Locked
        # capture settings recorded ..." line, both inside §6), so the pin
        # fails on its own content assertion rather than passing on residue.
        text = destination.read_text(encoding="utf-8")
        kept = [
            line for line in text.splitlines(keepends=True) if "Locked capture settings" not in line
        ]
        # Act
        destination.write_text("".join(kept), encoding="utf-8")
        # Assert
        assert "## §6" in destination.read_text(encoding="utf-8"), f"heading lost in {destination}"
    else:  # pragma: no cover
        raise AssertionError(f"unknown corruption strategy: {strategy}")


_S6_MODULE, _S6_PIN = _resolve_s6_pin()

_GOLDEN_PIN_CASES = [
    (
        "requirements_mcp_exact",
        test_requirements_spike_pins_mcp_exact,
        "spikes/game_side/requirements-spike.txt",
        "txt_pin_range",
    ),
    ("s3_env_mcp_version", test_s3_env_pins_mcp_version, "spikes/out/s3_env.json", "json_invalid"),
    (
        "s3_transcript_revision_greeting",
        test_s3_transcript_pins_revision_and_greeting,
        "spikes/out/s3_transcript.json",
        "json_invalid",
    ),
    (
        "s4_transcript_ttic1_registration",
        test_s4_transcript_pins_ttic1_registration,
        "spikes/out/s4_transcript.json",
        "json_invalid",
    ),
    (
        "s4_transcript_stall_code_elapsed",
        test_s4_transcript_pins_stall_code_and_elapsed,
        "spikes/out/s4_transcript.json",
        "json_invalid",
    ),
    (
        "s4_transcript_post_detach_board_delta",
        test_s4_transcript_pins_post_detach_board_delta,
        "spikes/out/s4_transcript.json",
        "json_invalid",
    ),
    (
        "discovery_md_section6_locked_settings",
        _S6_PIN,
        "docs/discovery.md",
        "md_drop_locked_settings",
    ),
]

_CASE_IDS = [case[0] for case in _GOLDEN_PIN_CASES]


def _is_s6_pin(pin) -> bool:
    # Arrange
    return pin is _S6_PIN


@pytest.mark.provenance
@pytest.mark.parametrize(
    "case_id,pin,golden_relpath,strategy",
    _GOLDEN_PIN_CASES,
    ids=_CASE_IDS,
)
def test_golden_pin_fails_on_corrupt_golden(
    case_id, pin, golden_relpath, strategy, tmp_path, monkeypatch
) -> None:
    # Arrange: resolve the real golden and guard the fixture itself.
    import sys as _sys

    real_golden = _demo_root() / golden_relpath
    assert real_golden.exists(), f"golden missing: {real_golden}"
    # Arrange: build the corrupted copy inside this test's own temporary tree.
    corrupted = tmp_path / golden_relpath
    _corrupt_golden(real_golden, corrupted, strategy)
    assert corrupted.exists()
    # Arrange: point the pin at the corrupted copy.
    if _is_s6_pin(pin):
        module = _sys.modules.get(_S6_MODULE.__name__, _S6_MODULE)
        monkeypatch.setattr(
            module, "_discovery_md_path", lambda: tmp_path / "docs" / "discovery.md"
        )
    else:
        import sys as _s2

        current = _s2.modules[__name__]
        monkeypatch.setattr(current, "_demo_root", lambda: tmp_path)
    # Act
    with pytest.raises(AssertionError) as excinfo:
        try:
            pin()
        except pytest.skip.Exception as skip_exc:
            pytest.fail(f"pin skipped instead of failing: {skip_exc}", pytrace=False)
    # Assert: a real failure, never a skip, with a diagnostic message.
    assert not isinstance(excinfo.value, pytest.skip.Exception)
    if strategy == "txt_pin_range":
        # Arrange note: pin 1 asserts bare `pin == EXPECTED_MCP_PIN` with no
        # message, so an empty message still proves the documented failure.
        assert True
    else:
        assert str(excinfo.value)
        assert any(
            token in str(excinfo.value).lower()
            for token in ("golden", "missing", "malformed", "not found", "locked capture")
        )


@pytest.mark.provenance
@pytest.mark.parametrize(
    "case_id,pin,golden_relpath,strategy",
    _GOLDEN_PIN_CASES,
    ids=_CASE_IDS,
)
def test_pins_fail_on_absent_golden(
    case_id, pin, golden_relpath, strategy, tmp_path, monkeypatch
) -> None:
    # Arrange: point the pin at an empty temporary tree; create nothing.
    import sys as _sys

    if _is_s6_pin(pin):
        module = _sys.modules.get(_S6_MODULE.__name__, _S6_MODULE)
        monkeypatch.setattr(
            module, "_discovery_md_path", lambda: tmp_path / "docs" / "discovery.md"
        )
    else:
        import sys as _s2

        current = _s2.modules[__name__]
        monkeypatch.setattr(current, "_demo_root", lambda: tmp_path)
    # Assert the precondition: no golden exists.
    assert list(tmp_path.rglob("*")) == []
    # Act / Assert: the pin must fail naming the golden, never skip.
    with pytest.raises(AssertionError) as excinfo:
        try:
            pin()
        except pytest.skip.Exception as skip_exc:
            pytest.fail(f"pin skipped instead of failing: {skip_exc}", pytrace=False)
    assert not isinstance(excinfo.value, pytest.skip.Exception)
    assert "golden missing" in str(excinfo.value).lower()
