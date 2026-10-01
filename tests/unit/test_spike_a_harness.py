"""Red-phase headless suite for the Spike A capture-reality harness (Phase 4 Sprint 1 Task 4).

Covers the TDD Test Structure of the approved pseudocode using the
authoritative Unit 1-3 signatures and the frozen contract field names.
Headless, deterministic, AAA-structured; no GUI, no live Win32 calls.

Red-phase expectation: collection fails because
probes/spikes/spike_a_capture.py does not exist yet.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from probes.spikes._contract import (
    EvidenceBundle,
    HostConfiguration,
    SpikeFinding,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
)
from probes.spikes.spike_a_capture import (
    _is_detached_refusal,
    evaluate_feasibility,
    execute_spike_a,
    map_capability_error,
    map_observation_error,
    measure_cadence,
    verify_raw_pixels,
)
from taketurn.errors import CapabilityUnavailableError, ObservationError

HARNESS_PATH = Path("probes/spikes/spike_a_capture.py")
BASELINE_GDI_MS = 19.61


def _host(**overrides: object) -> HostConfiguration:
    """Build a valid HostConfiguration with optional overrides."""
    kwargs: dict[str, object] = {
        "os_name": "Windows",
        "os_build": "22631",
        "cpu": "AMD64",
        "gpu": "NVIDIA RTX 4090",
        "interactive_desktop": True,
    }
    kwargs.update(overrides)
    return HostConfiguration(**kwargs)  # type: ignore[arg-type]


def _bgra_buffer(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """Build a uniform BGRA buffer for the given RGB triple."""
    r, g, b = rgb
    return bytes([b, g, r, 255] * (width * height))


def _quadrant_buffer() -> tuple[bytes, dict[str, tuple[int, int, int]]]:
    """Build a 4x4 BGRA buffer with distinct quadrant colors."""
    # Arrange helper: quadrants red/green/blue/yellow.
    width, height = 4, 4
    quads = {
        "top_left": (255, 0, 0),
        "top_right": (0, 255, 0),
        "bottom_left": (0, 0, 255),
        "bottom_right": (255, 255, 0),
    }
    buf = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            rgb = (
                quads["top_left"]
                if x < 2 and y < 2
                else (
                    quads["top_right"]
                    if x >= 2 and y < 2
                    else (quads["bottom_left"] if x < 2 else quads["bottom_right"])
                )
            )
            off = (y * width + x) * 4
            buf[off] = rgb[2]
            buf[off + 1] = rgb[1]
            buf[off + 2] = rgb[0]
            buf[off + 3] = 255
    return bytes(buf), quads


def test_harness_not_pytest_collected() -> None:
    # Arrange
    source = HARNESS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    func_names = [
        n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    class_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    # Assert
    assert not any(name.startswith("test_") or name.startswith("test") for name in func_names)
    assert not any(name.startswith("Test") for name in class_names)


def test_harness_imports_public_package_only() -> None:
    # Arrange
    source = HARNESS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    froms = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
    calls = [
        n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    ]
    # Assert: static from-imports stay public-only
    for node in froms:
        module = node.module or ""
        if module.startswith("taketurn"):
            assert module in (
                "taketurn",
                "taketurn.models",
                "taketurn.errors",
                "taketurn.config",
            ), module
            assert "taketurn.window.adapters" not in module
            assert "taketurn.window.observer" not in module
            assert "taketurn.window.management" not in module
        if module.startswith("probes"):
            assert module in ("probes.spikes._contract", "probes.spikes._png_codec"), module
    # Assert: dynamic import is the single documented MEDIUM-005 exception
    dyn_targets = [
        c.args[0].value
        for c in calls
        if getattr(c.func, "attr", "") == "import_module"
        and c.args
        and isinstance(c.args[0], ast.Constant)
        and isinstance(c.args[0].value, str)
    ]
    assert dyn_targets == ["taketurn.window.adapters.windows"], dyn_targets


def test_verify_raw_pixels_black_frame_rejected() -> None:
    # Arrange
    width, height = 10, 100
    black = bytes([0, 0, 0, 255] * (width * height))
    # Act
    verified, reason, metrics = verify_raw_pixels(black, width, height)
    # Assert
    assert verified is False
    assert reason == "BLACK_FRAME_REJECTED"
    assert metrics["black_ratio"] >= 0.99


def test_verify_raw_pixels_truncated_buffer_refused() -> None:
    # Arrange
    short = b"\x01\x02\x03" * 10
    # Act
    verified, reason, metrics = verify_raw_pixels(short, 10, 10)
    # Assert
    assert verified is False
    assert reason == "BUFFER_TRUNCATED"
    assert metrics == {}


def test_verify_raw_pixels_uniform_dark_rejected() -> None:
    # Arrange
    dark = _bgra_buffer(8, 8, (1, 1, 1))
    # Act
    verified, reason, metrics = verify_raw_pixels(dark, 8, 8)
    # Assert
    assert verified is False
    assert reason == "UNIFORM_DARK_REJECTED"
    assert metrics["mean_r"] + metrics["mean_g"] + metrics["mean_b"] < 5.0


def test_verify_raw_pixels_non_black_accepted() -> None:
    # Arrange
    buf, _ = _quadrant_buffer()
    # Act
    verified, reason, metrics = verify_raw_pixels(buf, 4, 4)
    # Assert
    assert verified is True
    assert reason == "VERIFIED_NON_BLACK"
    assert metrics["black_ratio"] < 0.99


def test_verify_raw_pixels_quadrant_match_and_mismatch() -> None:
    # Arrange
    buf, quads = _quadrant_buffer()
    # Act
    ok, ok_reason, _ = verify_raw_pixels(buf, 4, 4, expected_quadrants=quads, pixel_format="BGRA")
    bad = dict(quads, bottom_right=(255, 0, 255))
    bad_ok, bad_reason, _ = verify_raw_pixels(
        buf, 4, 4, expected_quadrants=bad, pixel_format="BGRA"
    )
    # Assert
    assert ok is True
    assert ok_reason == "CONFIRMED_MATCH"
    assert bad_ok is False
    assert bad_reason == "CONTENT_MISMATCH"


def test_measure_cadence_table_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    import time

    ticks = iter(range(10000))
    monkeypatch.setattr(time, "perf_counter", lambda: float(next(ticks)))
    calls = {"n": 0}

    def mock_capture() -> tuple[float, bytes]:
        calls["n"] += 1
        return 15.0 + (calls["n"] % 5), b"frame_bytes"

    # Act
    results = measure_cadence(mock_capture, sample_count=30)
    # Assert
    assert calls["n"] == 31  # 1 warm-up + 30 samples
    assert results["sample_count"] == 30
    assert results["completed_samples"] == 30
    assert results["dropped_samples"] == 0
    for key in (
        "adapter_median_ms",
        "adapter_min_ms",
        "adapter_max_ms",
        "e2e_median_ms",
        "e2e_min_ms",
        "e2e_max_ms",
        "effective_fps",
    ):
        assert key in results


def test_evaluate_feasibility_rules() -> None:
    # Arrange: fast / caveated / moderate / slow / missing-accel cases
    # Act
    fast, fast_c = evaluate_feasibility(12.0, 12.0, baseline_gdi_ms=BASELINE_GDI_MS)
    fast_obs, fast_obs_c = evaluate_feasibility(
        12.0, 12.0, observer_caveats=["observer adds 4.2ms"]
    )
    moderate, mod_c = evaluate_feasibility(19.61, 30.0)
    slow, slow_c = evaluate_feasibility(19.61, 65.0)
    missing, miss_c = evaluate_feasibility(12.0, None)
    # Assert
    assert fast == VerdictLabel.FEASIBLE and fast_c == []
    assert fast_obs == VerdictLabel.FEASIBLE_WITH_CAVEATS and len(fast_obs_c) >= 1
    assert moderate == VerdictLabel.FEASIBLE_WITH_CAVEATS and len(mod_c) >= 1
    assert slow == VerdictLabel.NOT_FEASIBLE and len(slow_c) >= 1
    assert missing == VerdictLabel.FEASIBLE_WITH_CAVEATS and len(miss_c) >= 1


def test_harness_refusal_mapping_capability_unavailable() -> None:
    # Arrange: TT-090 refusal naming capture_accelerated, as the harness records it
    err = CapabilityUnavailableError(
        capability="capture_accelerated",
        platform="windows",
        backend="fake",
        operation="capture",
        verdict="NEGATIVE_RESULT",
        evidence="Direct3D refused TT-090",
    )
    # Act: drive the real harness mapper
    verdict = map_capability_error(err, ["probes/spikes/reports/spike_a/report.md"])
    # Assert
    assert verdict.verdict == VerdictLabel.NEGATIVE_RESULT
    assert "capture_accelerated" in (verdict.diagnostic_verbatim or "")
    assert "TT-090" in (verdict.diagnostic_verbatim or "")
    assert verdict.evidence_refs != ()


def test_harness_refusal_mapping_observation_error() -> None:
    # Arrange: black/stale frame ObservationError
    err = ObservationError(backend="fake", reason="black frame detected", handle="w-1")
    # Act: drive the real harness mapper
    verdict = map_observation_error(err, ["probes/spikes/reports/spike_a/report.md"])
    # Assert
    assert verdict.verdict == VerdictLabel.NEGATIVE_RESULT
    assert "black frame detected" in (verdict.diagnostic_verbatim or "")


def test_is_detached_refusal_markers() -> None:
    # Arrange
    detached = ObservationError(
        backend="windows", reason="WinSta0 detached session_attached", handle="h"
    )
    plain = ObservationError(backend="fake", reason="black frame detected", handle="w-1")
    # Act
    is_detached = _is_detached_refusal(detached)
    is_plain = _is_detached_refusal(plain)
    # Assert
    assert is_detached is True
    assert is_plain is False


def test_environment_limited_verdict_construction(tmp_path: Path) -> None:
    # Arrange: forced non-interactive close writes real evidence under tmp roots
    # Act: drive the real honest-close path
    a1, a2, _findings = execute_spike_a(
        report_root=tmp_path, visual_root=tmp_path, interactive_check_override=False
    )
    # Assert
    assert a1.verdict == VerdictLabel.ENVIRONMENT_LIMITED
    assert a2.verdict == VerdictLabel.ENVIRONMENT_LIMITED
    assert a1.diagnostic_verbatim and "Session 0 non-interactive" in a1.diagnostic_verbatim
    assert a1.rerun_instructions and "WinSta0" in a1.rerun_instructions
    assert a2.rerun_instructions and "WinSta0" in a2.rerun_instructions
    assert a1.evidence_refs != () and a2.evidence_refs != ()


def test_live_a1_confirmed_reachable_with_quadrants(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange: real quadrant frame encoded to PNG, mocked live adapter + facade
    import types

    import probes.spikes.spike_a_capture as harness

    buf, quads = _quadrant_buffer()
    png = harness._encode_png_rgba(buf, 4, 4)
    info = types.SimpleNamespace(title="Accel App", handle="h-1", process_id=123, is_visible=True)
    adapter = types.SimpleNamespace(enumerate_windows=lambda _sel: [info])
    monkeypatch.setattr(harness, "_load_live_adapter", lambda: adapter)
    monkeypatch.setattr(harness, "_interactive_available", lambda _o: (True, ""))
    sessions: dict[str, str] = {}

    class _Window:
        def attach(self, platform: str, pid: int, handle: str, adapter: object) -> str:
            sessions["s"] = handle
            return "sess-1"

        def bind(self, session: str, selector: object) -> None:
            return None

        def close(self, session: str) -> None:
            sessions.pop("s", None)

    class _Observe:
        def capture(self, session: str, label: str, inline_bytes: bool) -> object:
            return types.SimpleNamespace(image_bytes=png)

    fake_tt = types.SimpleNamespace(window=_Window(), observe=_Observe(), shutdown=lambda: None)
    monkeypatch.setattr(harness, "TakeTurn", lambda storage_root: fake_tt)
    # Act: run the extracted live A1 helper with real expected quadrants
    label, diag, _png, _w, _h, _note = harness._run_live_a1_capture(fake_tt, None, quads)
    # Assert: genuine pixel comparison reaches CONFIRMED
    assert label == VerdictLabel.CONFIRMED
    assert "CONFIRMED_MATCH" in diag


def test_verdict_line_generation() -> None:
    # Arrange
    verdict = SpikeVerdict(
        spike_id="A",
        question_id="A1-accelerated-capture",
        question="Does accelerated capture work?",
        verdict=VerdictLabel.CONFIRMED,
        evidence_refs=["probes/spikes/reports/spike_a/report.md"],
        host_config=_host(),
        contract_change="no change required",
        absorbing_phase="none",
    )
    # Act
    line = format_verdict_line(verdict)
    # Assert
    assert line == "VERDICT spike=A question=A1-accelerated-capture result=CONFIRMED"
    assert re.match(r"^VERDICT spike=[ABCD] question=[a-zA-Z0-9_\-]+ result=[A-Z_]+$", line)


def test_spike_finding_projection() -> None:
    # Arrange
    verdict = SpikeVerdict(
        spike_id="A",
        question_id="A2-video-feasibility",
        question="Is per-interaction video feasible?",
        verdict=VerdictLabel.FEASIBLE_WITH_CAVEATS,
        evidence_refs=["probes/spikes/reports/spike_a/report.md"],
        host_config=_host(),
        contract_change="no change required",
        absorbing_phase="Phase 6",
    )
    # Act
    finding = SpikeFinding.from_verdict("FINDING-SPIKE-A-A2", verdict)
    # Assert
    assert finding.source_question_id == "A2-video-feasibility"
    assert finding.contract_change == "no change required"
    assert finding.absorbing_phase == "Phase 6"
    assert finding.verdict == VerdictLabel.FEASIBLE_WITH_CAVEATS


def test_evidence_bundle_emission(tmp_path: Path) -> None:
    # Arrange
    bundle = EvidenceBundle(
        spike_id="A",
        question_id="A1-accelerated-capture",
        artifacts={"spike_a/report.md": "# Spike A", "spike_a/diagnostic.txt": "diag"},
        root="probes/spikes/reports",
    )
    # Act
    written = bundle.write(base_dir=tmp_path)
    # Assert
    assert written == [
        "probes/spikes/reports/spike_a/report.md",
        "probes/spikes/reports/spike_a/diagnostic.txt",
    ]
    assert (tmp_path / "probes/spikes/reports/spike_a/report.md").is_file()


def test_execute_spike_a_entry_point_exists() -> None:
    # Arrange & Act: entry point importable (red until harness lands)
    # Assert
    assert callable(execute_spike_a)


def test_a2_single_session_verdict_schema_confirmed(tmp_path: Path) -> None:
    # Arrange
    import json

    from probes.spikes.spike_a_capture import write_a2_single_session_verdict

    metrics = {
        "p50_ms": 42.5,
        "p95_ms": 85.0,
        "effective_fps": 11.8,
        "completed_samples": 30.0,
        "total_duration_s": 2.54,
    }
    report_root = tmp_path
    # Act
    verdict = write_a2_single_session_verdict(
        report_root, VerdictLabel.CONFIRMED, metrics, "CONFIRMED: sustained 11.8 fps"
    )
    # Assert
    assert verdict.verdict == VerdictLabel.CONFIRMED
    assert verdict.question_id == "A2-single-session-cadence"
    assert verdict.measured["p50_ms"] == 42.5
    assert verdict.measured["p95_ms"] == 85.0
    assert verdict.measured["effective_fps"] == 11.8
    target = tmp_path / "spike_a" / "a2_single_session.json"
    assert target.is_file()
    json.loads(target.read_text(encoding="utf-8"))


def test_a2_single_session_verdict_schema_negative(tmp_path: Path) -> None:
    # Arrange
    import json

    from probes.spikes.spike_a_capture import write_a2_single_session_verdict

    metrics = {
        "p50_ms": 115.0,
        "p95_ms": 160.0,
        "effective_fps": 6.2,
        "completed_samples": 30.0,
        "total_duration_s": 4.84,
    }
    report_root = tmp_path
    # Act
    verdict = write_a2_single_session_verdict(
        report_root, VerdictLabel.NEGATIVE_RESULT, metrics, "NEGATIVE_RESULT: effective_fps=6.2"
    )
    # Assert
    assert verdict.verdict == VerdictLabel.NEGATIVE_RESULT
    target = tmp_path / "spike_a" / "a2_single_session.json"
    assert target.is_file()
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["measured"]["effective_fps"] == 6.2


def test_a2_single_session_environment_limited_headless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    import probes.spikes.spike_a_capture as harness

    monkeypatch.setattr(
        "probes.spikes.spike_a_capture._interactive_available",
        lambda override=None: (False, "Session 0 non-interactive service window station"),
    )
    report_root = tmp_path
    # Act
    verdict = harness.execute_single_session_cadence(sample_count=5, report_root=report_root)
    # Assert
    assert verdict.verdict == VerdictLabel.ENVIRONMENT_LIMITED
    assert verdict.diagnostic_verbatim and "Session 0" in verdict.diagnostic_verbatim
    assert verdict.rerun_instructions and "WinSta0" in verdict.rerun_instructions
    assert verdict.measured is None
    assert (tmp_path / "spike_a" / "a2_single_session.json").is_file()


def test_a2_single_session_detached_refusal_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    import probes.spikes.spike_a_capture as harness

    monkeypatch.setattr(
        "probes.spikes.spike_a_capture._interactive_available", lambda override=None: (True, "")
    )
    monkeypatch.setattr(
        "probes.spikes.spike_a_capture.measure_single_session_cadence",
        lambda tt, count, query: (
            {},
            [],
            "Refusal: WinSta0 interactive desktop session unavailable on host",
        ),
    )
    report_root = tmp_path
    # Act
    verdict = harness.execute_single_session_cadence(sample_count=5, report_root=report_root)
    # Assert
    assert verdict.verdict == VerdictLabel.ENVIRONMENT_LIMITED
    assert verdict.rerun_instructions is not None


def test_a2_single_session_verdict_determinism_seam(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    import json

    from probes.spikes.spike_a_capture import write_a2_single_session_verdict

    fixed_ts = "2026-09-25T12:00:00+00:00"
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", fixed_ts)
    metrics = {
        "p50_ms": 50.0,
        "p95_ms": 90.0,
        "effective_fps": 11.0,
        "completed_samples": 10.0,
        "total_duration_s": 0.9,
    }
    dir1 = tmp_path / "run1"
    dir2 = tmp_path / "run2"
    # Act
    write_a2_single_session_verdict(dir1, VerdictLabel.CONFIRMED, metrics, "CONFIRMED")
    write_a2_single_session_verdict(dir2, VerdictLabel.CONFIRMED, metrics, "CONFIRMED")
    bytes1 = (dir1 / "spike_a" / "a2_single_session.json").read_bytes()
    bytes2 = (dir2 / "spike_a" / "a2_single_session.json").read_bytes()
    # Assert
    assert bytes1 == bytes2
    assert json.loads(bytes1)["recorded_at"] == fixed_ts


def test_cadence_percentile_computation() -> None:
    # Arrange
    import statistics

    samples = [10.0 + i for i in range(100)]
    # Act
    p50 = statistics.median(samples)
    p95 = statistics.quantiles(samples, n=100)[94]
    # Assert
    assert p50 == 59.5
    assert 104.0 <= p95 <= 106.0
