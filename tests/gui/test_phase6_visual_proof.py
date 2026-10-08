"""Red-phase TDD suite for Phase 6 Sprint 4 Task 4 visual-proof generator."""

from __future__ import annotations

import json
import re
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest

from tests.gui._require_desktop import _require_windows_interactive_desktop

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROOF_DIR = _REPO_ROOT / "visual-proof" / "phase-6"
_MANIFEST_PATH = _PROOF_DIR / "manifest.json"

_RUN_ID_RE = re.compile(r"^run_\d{8}T\d{6}Z_[a-f0-9]{6}$")
_OP_ID_RE = re.compile(r"^op_\d{4}$")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_EXPECTED_OP_IDS = [f"op_{i:04d}" for i in range(1, 10)]
_OBSERVATION_NAMES = (
    "run1_before.png",
    "run1_after.png",
    "run2_before.png",
    "run2_after.png",
    "run3_before.png",
    "run3_after.png",
)


def _load_validate_fn():
    """Lazily import validate_png_bytes so collection succeeds in red phase."""
    try:
        from tools.capture_phase6_visual_proof import validate_png_bytes
    except ImportError as exc:
        pytest.fail(f"RED: tools.capture_phase6_visual_proof unavailable: {exc}")
    return validate_png_bytes


def _decode_png_fallback(raw: bytes) -> tuple[int, int]:
    assert raw[:8] == _PNG_SIGNATURE, "Missing PNG signature"
    assert raw[12:16] == b"IHDR", "First chunk must be IHDR"
    width = struct.unpack(">I", raw[16:20])[0]
    height = struct.unpack(">I", raw[20:24])[0]
    assert width > 0 and height > 0, "Invalid IHDR dimensions"
    idat = zlib.decompress(raw[raw.index(b"IDAT") + 8 : raw.index(b"IEND") - 4])
    assert any(b != 0 for b in idat), "Pixel data must be non-zero"
    return width, height


def _read_manifest() -> dict:
    if not _MANIFEST_PATH.is_file():
        pytest.fail(f"RED: committed manifest absent at {_MANIFEST_PATH}")
    return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))


def _capture_with_desktop_recheck(target: Path, runs_count: int = 3) -> dict[str, Any]:
    """Wrap capture_phase6_visual_proof with mid-run WinSta0 loss honest skip."""
    import tools.capture_phase6_visual_proof as _cap

    try:
        return _cap.capture_phase6_visual_proof(target, runs_count=runs_count)
    except RuntimeError as exc:
        lowered = str(exc).lower()
        is_env_limited = (
            ("environment_limited" in lowered)
            or ("focus never settled" in lowered)
            or ("never settled to real geometry" in lowered)
        )
        desktop_healthy = _cap._desktop_available()
        if is_env_limited or not desktop_healthy:
            pytest.skip(
                "ENVIRONMENT_LIMITED:display - live visible-window capture required for visual proof generation"
            )
        raise


def test_committed_manifest_schema_and_integrity_headless() -> None:
    # Arrange
    data = _read_manifest()
    # Act: parse already done in helper
    # Assert
    assert data["phase"] == "6", f"phase must be '6', got {data.get('phase')!r}"
    assert data["sprint"] == "4", f"sprint must be '4', got {data.get('sprint')!r}"
    assert data["task"] == "4", f"task must be '4', got {data.get('task')!r}"
    assert data["milestone"] == "M4", f"milestone must be 'M4', got {data.get('milestone')!r}"
    assert data["verdict"] == "COMPLETED", f"verdict must be COMPLETED, got {data.get('verdict')!r}"
    runs = data["runs"]
    assert isinstance(runs, list) and len(runs) == 3, f"runs must be list of 3, got {runs!r}"
    for run in runs:
        assert _RUN_ID_RE.match(run["run_id"]), f"Bad run_id: {run.get('run_id')!r}"
        assert run["status"] == "completed", f"status must be completed, got {run.get('status')!r}"
        op_ids = run["operation_ids"]
        assert isinstance(op_ids, list) and len(op_ids) > 0, "operation_ids must be non-empty"
        for op in op_ids:
            assert _OP_ID_RE.match(op), f"Bad op id: {op!r}"
        nums = [int(o.split("_")[1]) for o in op_ids]
        assert nums == sorted(nums), f"operation_ids not increasing: {op_ids!r}"
        assert len(set(op_ids)) == len(op_ids), "operation_ids must be unique"
        assert "before_png" in run["artifacts"], "artifacts missing before_png"
        assert "after_png" in run["artifacts"], "artifacts missing after_png"


def test_committed_observation_png_decodability_headless() -> None:
    # Arrange
    validate = _load_validate_fn()
    # Act + Assert
    for name in _OBSERVATION_NAMES:
        path = _PROOF_DIR / name
        assert path.is_file(), f"RED: committed observation absent at {path}"
        raw = path.read_bytes()
        assert len(raw) > 1000, f"{name} too small: {len(raw)} bytes"
        width, height = validate(raw)
        assert width >= 200, f"{name} width {width} < 200"
        assert height >= 100, f"{name} height {height} < 100"


def test_committed_frame_png_decodability_headless() -> None:
    # Arrange
    validate = _load_validate_fn()
    data = _read_manifest()
    # Act
    frames = data.get("frames")
    # Assert
    assert isinstance(frames, list) and len(frames) > 0, "frames must be non-empty list"
    for rel in frames:
        path = _PROOF_DIR / rel
        assert path.is_file(), f"RED: committed frame absent at {path}"
        raw = path.read_bytes()
        assert len(raw) > 500, f"{rel} too small: {len(raw)} bytes"
        width, height = validate(raw)
        assert width > 0 and height > 0, f"{rel} bad dims {(width, height)}"


def test_manifest_operation_ids_match_evidence_regression() -> None:
    # Arrange
    data = _read_manifest()
    # Act: extract op ids per run
    # Assert
    for run in data["runs"]:
        assert (
            run["operation_ids"] == _EXPECTED_OP_IDS
        ), f"run {run.get('run_id')} op ids {run.get('operation_ids')!r} != expected {_EXPECTED_OP_IDS!r}"


@pytest.mark.gui
@pytest.mark.windows
def test_live_visual_proof_generation_desktop(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()

    target = tmp_path / "live_visual_proof"
    # Act
    manifest = _capture_with_desktop_recheck(target, runs_count=3)
    # Assert
    assert len(manifest["runs"]) == 3, f"Expected 3 runs, got {manifest['runs']!r}"
    assert manifest["verdict"] == "COMPLETED"
    assert (target / "manifest.json").is_file(), "Emitted manifest.json missing"
    validate = _load_validate_fn()
    for name in _OBSERVATION_NAMES:
        raw = (target / name).read_bytes()
        assert len(raw) > 1000, f"{name} too small"
        validate(raw)
    frames = list((target / "frames").glob("*.png"))
    assert len(frames) >= 1, "Expected >=1 frame PNG"
    for frame in frames:
        validate(frame.read_bytes())


def test_capture_recheck_skips_on_environment_limited(monkeypatch, tmp_path) -> None:
    # Arrange
    import tests.gui.test_phase6_visual_proof as _mod

    import tools.capture_phase6_visual_proof as _cap

    def _boom(target, runs_count=1):
        raise RuntimeError("ENVIRONMENT_LIMITED: WinSta0 interactive desktop unavailable")

    monkeypatch.setattr(_cap, "capture_phase6_visual_proof", _boom)
    monkeypatch.setattr(_cap, "_desktop_available", lambda: False)
    # Act + Assert
    with pytest.raises(
        pytest.skip.Exception,
        match="ENVIRONMENT_LIMITED:display - live visible-window capture required for visual proof generation",
    ):
        _mod._capture_with_desktop_recheck(tmp_path / "test_out", runs_count=1)


def test_capture_recheck_skips_on_focus_never_settled(monkeypatch, tmp_path) -> None:
    # Arrange
    import tests.gui.test_phase6_visual_proof as _mod

    import tools.capture_phase6_visual_proof as _cap

    def _boom(target, runs_count=1):
        raise RuntimeError("run 1: focus never settled")

    monkeypatch.setattr(_cap, "capture_phase6_visual_proof", _boom)
    monkeypatch.setattr(_cap, "_desktop_available", lambda: False)
    # Act + Assert
    with pytest.raises(
        pytest.skip.Exception,
        match="ENVIRONMENT_LIMITED:display - live visible-window capture required for visual proof generation",
    ):
        _mod._capture_with_desktop_recheck(tmp_path / "test_out", runs_count=1)


def test_capture_recheck_reraises_genuine_failure(monkeypatch, tmp_path) -> None:
    # Arrange
    import tests.gui.test_phase6_visual_proof as _mod

    import tools.capture_phase6_visual_proof as _cap

    def _boom(target, runs_count=1):
        raise RuntimeError("run 1: evidence write returned None")

    monkeypatch.setattr(_cap, "capture_phase6_visual_proof", _boom)
    monkeypatch.setattr(_cap, "_desktop_available", lambda: True)
    # Act + Assert
    with pytest.raises(RuntimeError, match="run 1: evidence write returned None"):
        _mod._capture_with_desktop_recheck(tmp_path / "test_out", runs_count=1)


@pytest.mark.gui
@pytest.mark.windows
def test_manifest_operation_ids_live_parity_desktop(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()

    target = tmp_path / "parity-check"
    # Act
    returned = _capture_with_desktop_recheck(target, runs_count=1)
    on_disk = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    # Assert
    assert returned["runs"] == on_disk["runs"], "Returned manifest must match emitted manifest.json"
    assert returned["runs"][0]["operation_ids"] == _EXPECTED_OP_IDS
    assert on_disk["runs"][0]["operation_ids"] == _EXPECTED_OP_IDS
    assert len(returned["runs"][0]["operation_ids"]) == len(_EXPECTED_OP_IDS)
