"""Headless TDD unit tests for Phase 7 CutBuilder, PacingFitter, and WebpProbe (``harness.cuts``).

Exercises ``fit_pacing``, ``probe_webp``, ``build_cut`` (with fake image module and
fake TakeTurn facade doubles), and AST hygiene invariants without launching a GUI,
subprocess, or real Pillow encoder.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

import pytest
from taketurn.errors import (
    AnimationInputError,
    AnimationOutputError,
    AnimationSizeBudgetError,
    MediaDependencyMissingError,
)

from harness.catalogue import get_spec
from harness.errors import CatalogueError

ALLOWED_TAKETURN_MODULES = frozenset(
    {"errors", "models", "instrument", "window", "timing", "regression"}
)


class _FakeImage:
    """Context-managed fake Pillow image double for ``probe_webp`` unit tests."""

    def __init__(
        self,
        *,
        n_frames: int,
        size: tuple[int, int],
        durations: list[int],
        seek_error_at: int | None = None,
    ) -> None:
        self.n_frames = n_frames
        self.size = size
        self._durations = list(durations)
        self._seek_error_at = seek_error_at
        self.closed = False
        self.seek_calls: list[int] = []
        self.info: dict[str, Any] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.closed = True

    def seek(self, index: int) -> None:
        self.seek_calls.append(index)
        if self._seek_error_at is not None and index == self._seek_error_at:
            raise ValueError(f"corrupt frame at index {index}")
        self.info = {"duration": self._durations[index]}


class _FakeImageModule:
    """Fake ``PIL.Image`` module double returning scripted ``_FakeImage`` instances."""

    def __init__(
        self,
        duration_sequences: list[list[int]] | None = None,
        *,
        open_error: Exception | None = None,
        seek_error_at: int | None = None,
    ) -> None:
        self._sequences = [list(seq) for seq in (duration_sequences or [])]
        self._open_error = open_error
        self._seek_error_at = seek_error_at
        self.opened_paths: list[Path] = []
        self.images: list[_FakeImage] = []

    def open(self, path: Path) -> _FakeImage:
        self.opened_paths.append(Path(path))
        if self._open_error is not None:
            raise self._open_error
        next_durations = self._sequences.pop(0) if self._sequences else [1000]
        image = _FakeImage(
            n_frames=len(next_durations),
            size=(700, 800),
            durations=next_durations,
            seek_error_at=self._seek_error_at,
        )
        self.images.append(image)
        return image


@dataclass(frozen=True, slots=True)
class _FakeAnimationExport:
    """Minimal duck-typed substitute for ``AnimationExport``."""

    webp_path: Path
    poster_path: Path
    sidecar_path: Path
    bytes: int
    frames: int
    width: int
    height: int
    quality: int
    decimation: int


@dataclass(frozen=True, slots=True)
class _RawStub:
    """Minimal duck-typed substitute for ``harness.rawcopy.RawSource``."""

    run_ids: tuple[str, ...]
    frame_count: int


class _FakeRunsNamespace:
    """Recording fake ``turn.runs`` namespace for ``build_cut`` unit tests."""

    def __init__(self, handler: Callable[..., Any]) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def export_animation(
        self,
        run_ids: Any,
        *,
        preset: str = "social",
        labels: Any = None,
        pacing: Any = None,
        captions: Any = None,
        stop_reason: str | None = None,
        output_dir: Any = None,
    ) -> Any:
        call = {
            "run_ids": tuple(run_ids),
            "preset": preset,
            "labels": labels,
            "pacing": pacing,
            "captions": captions,
            "stop_reason": stop_reason,
            "output_dir": output_dir,
        }
        self.calls.append(call)
        return self._handler(**call)


class _FakeTurn:
    """Minimal fake ``TakeTurn`` facade exposing ``.runs``."""

    def __init__(self, handler: Callable[..., Any]) -> None:
        self.runs = _FakeRunsNamespace(handler)


def _write_fake_export(
    out_dir: Path,
    labels: list[str],
    *,
    decimation: int = 1,
    quality: int = 90,
    webp_bytes: bytes = b"RIFF0000WEBP",
) -> _FakeAnimationExport:
    """Write deterministic fake animation export artifacts and return a handle."""
    out_dir.mkdir(parents=True, exist_ok=True)
    webp_path = out_dir / "animation.webp"
    poster_path = out_dir / "animation-poster.png"
    sidecar_path = out_dir / "animation-sidecar.json"

    webp_path.write_bytes(webp_bytes)
    poster_path.write_bytes(b"\x89PNG\r\n\x1a\n")
    sidecar_payload = {
        "schema": "taketurn-demo/animation-export/1",
        "width": 700,
        "height": 800,
        "frames": len(labels),
        "planned_frames": len(labels) * decimation,
        "bytes": len(webp_bytes),
        "quality": quality,
        "decimation": decimation,
        "durations_ms": [1000] * len(labels),
        "labels": list(labels),
        "webp": webp_path.name,
        "poster": poster_path.name,
    }
    sidecar_path.write_text(
        json.dumps(sidecar_payload, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return _FakeAnimationExport(
        webp_path=webp_path,
        poster_path=poster_path,
        sidecar_path=sidecar_path,
        bytes=len(webp_bytes),
        frames=len(labels),
        width=700,
        height=800,
        quality=quality,
        decimation=decimation,
    )


@pytest.mark.parametrize("frame_count", [1, 2, 5, 40, 300, 1200])
def test_fit_pacing_total_within_window_for_frame_counts(frame_count: int) -> None:
    """AC-1: fit_pacing lands in [30, 90] s with shipped hold and frame floors."""
    # Arrange
    from harness.cuts import fit_pacing

    min_s = 30.0
    max_s = 90.0

    # Act
    policy = fit_pacing(frame_count, min_s=min_s, max_s=max_s)
    durations = policy.plan(frame_count)

    # Assert
    assert len(durations) == frame_count
    assert 30_000 <= sum(durations) <= 90_000
    assert policy.start_hold_ms >= 1500
    assert policy.end_hold_ms >= 3000
    assert policy.fast_ms >= 40
    assert policy.base_ms >= policy.fast_ms
    assert durations[0] == policy.start_hold_ms
    if frame_count >= 2:
        assert durations[-1] == policy.end_hold_ms


def test_fit_pacing_zero_frame_count_raises_unfittable_frame_count() -> None:
    """AC-4: frame_count == 0 raises CatalogueError(reason='unfittable_frame_count')."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        fit_pacing(0, min_s=30.0, max_s=90.0)
    assert exc_info.value.reason == "unfittable_frame_count"


def test_fit_pacing_negative_frame_count_raises_unfittable_frame_count() -> None:
    """AC-4: negative frame_count raises CatalogueError(reason='unfittable_frame_count')."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        fit_pacing(-3, min_s=30.0, max_s=90.0)
    assert exc_info.value.reason == "unfittable_frame_count"


def test_fit_pacing_over_bound_frame_count_raises_unfittable_frame_count() -> None:
    """AC-4: 2200 frames exceed 90 s at 40 ms + holds and raise unfittable_frame_count."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        fit_pacing(2200, min_s=30.0, max_s=90.0)
    assert exc_info.value.reason == "unfittable_frame_count"


def test_fit_pacing_2100_frames_still_fits() -> None:
    """AC-1 boundary: 2100 frames still fit inside the 30/90 s window."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act
    policy = fit_pacing(2100, min_s=30.0, max_s=90.0)

    # Assert
    assert 30_000 <= sum(policy.plan(2100)) <= 90_000


def test_fit_pacing_invalid_window_raises_unfittable_frame_count() -> None:
    """AC-4: inverted window (min_s > max_s) raises unfittable_frame_count."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        fit_pacing(40, min_s=90.0, max_s=30.0)
    assert exc_info.value.reason == "unfittable_frame_count"


def test_fit_pacing_honours_explicit_target_s() -> None:
    """AC-1: explicit target_s guides the fitted total within rounding tolerance."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act
    policy = fit_pacing(300, min_s=30.0, max_s=90.0, target_s=45.0)
    total = sum(policy.plan(300))

    # Assert
    assert 30_000 <= total <= 90_000
    assert abs(total - 45_000) <= 30


def test_fit_pacing_reproduces_shipped_schedule_semantics() -> None:
    """AC-1: HarnessPacingPolicy reproduces shipped ramp/middle/tail positions."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act
    policy = fit_pacing(40, min_s=30.0, max_s=90.0)
    durations = policy.plan(40)
    small = fit_pacing(5, min_s=30.0, max_s=90.0)
    small_durations = small.plan(5)

    # Assert
    assert durations[0] == policy.start_hold_ms
    assert durations[39] == policy.end_hold_ms
    assert durations[1] == policy.base_ms
    assert durations[20] == policy.fast_ms
    assert all(value == policy.fast_ms for value in durations[21:29])
    assert durations[29] == policy.fast_ms
    assert durations[38] == policy.base_ms

    assert len(small_durations) == 5
    assert small_durations[1] == small.base_ms
    assert small_durations[2] == 40
    assert small_durations[3] == 40
    assert small_durations[4] == small.end_hold_ms


def test_fit_pacing_single_frame_uses_start_hold_only() -> None:
    """AC-1: single-frame clip uses start_hold_ms inside the window."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act
    policy = fit_pacing(1, min_s=30.0, max_s=90.0)
    durations = policy.plan(1)

    # Assert
    assert durations == (policy.start_hold_ms,)
    assert 30_000 <= durations[0] <= 90_000
    assert durations[0] >= 1500


def test_fit_pacing_two_frames_keep_both_hold_floors() -> None:
    """AC-1: two-frame clip preserves 1.5 s start hold and >= 3 s end hold."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act
    policy = fit_pacing(2, min_s=30.0, max_s=90.0)
    durations = policy.plan(2)

    # Assert
    assert len(durations) == 2
    assert durations[0] == 1500
    assert durations[1] >= 3000
    assert 30_000 <= sum(durations) <= 90_000


def test_fit_pacing_narrow_window_exact_fit() -> None:
    """AC-1: narrow min_s == max_s window lands exactly on 30000 ms for 3 frames."""
    # Arrange
    from harness.cuts import fit_pacing

    # Act
    policy = fit_pacing(3, min_s=30.0, max_s=30.0)

    # Assert
    assert sum(policy.plan(3)) == 30_000


def test_probe_webp_with_fake_image_module_sums_per_frame_durations(
    tmp_path: Path,
) -> None:
    """AC-5: probe_webp sums per-frame durations, reports bytes/size, and closes image."""
    # Arrange
    from harness.cuts import probe_webp

    webp_path = tmp_path / "sample.webp"
    webp_path.write_bytes(b"0123456789")
    fake = _FakeImageModule([[1500, 3000, 1000]])

    # Act
    result = probe_webp(webp_path, image_module=fake)

    # Assert
    assert result.frames == 3
    assert result.duration_ms == 5500
    assert result.bytes == 10
    assert result.size == (700, 800)
    assert fake.opened_paths == [webp_path]
    assert len(fake.images) == 1
    assert fake.images[0].closed is True


def test_probe_webp_decode_error_raises_probe_failed(tmp_path: Path) -> None:
    """AC-5: decode error from image_module.open raises CatalogueError(reason='probe_failed')."""
    # Arrange
    from harness.cuts import probe_webp

    webp_path = tmp_path / "corrupt.webp"
    webp_path.write_bytes(b"not-a-webp")
    fake = _FakeImageModule(open_error=OSError("cannot identify image file"))

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        probe_webp(webp_path, image_module=fake)
    assert exc_info.value.reason == "probe_failed"


def test_probe_webp_missing_file_raises_probe_failed(tmp_path: Path) -> None:
    """AC-5: missing WebP file raises CatalogueError(reason='probe_failed')."""
    # Arrange
    from harness.cuts import probe_webp

    missing = tmp_path / "missing.webp"

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        probe_webp(missing, image_module=_FakeImageModule())
    assert exc_info.value.reason == "probe_failed"


def test_probe_webp_closes_the_image_on_decode_error(tmp_path: Path) -> None:
    """AC-5: seek error raises probe_failed and still closes the image via context manager."""
    # Arrange
    from harness.cuts import probe_webp

    webp_path = tmp_path / "corrupt_seek.webp"
    webp_path.write_bytes(b"RIFF0000WEBP")
    fake = _FakeImageModule([[1500, 3000]], seek_error_at=1)

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        probe_webp(webp_path, image_module=fake)
    assert exc_info.value.reason == "probe_failed"
    assert len(fake.images) == 1
    assert fake.images[0].closed is True


def test_build_cut_refit_scales_by_planned_over_probed_and_is_bounded_at_one_refit(
    tmp_path: Path,
) -> None:
    """AC-6: out-of-window probe triggers one deterministic refit scaled by planned/probed."""
    # Arrange
    from harness.cuts import build_cut

    export_dir = tmp_path / "storage" / "exports" / "phase-7" / "clip-01"
    dest_root = tmp_path / "cuts"
    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)
    captions = {"frame_0": "c0", "frame_1": "c1"}
    fake_img = _FakeImageModule([[50_000, 50_000], [18_000, 18_000]])
    fake_turn = _FakeTurn(
        lambda **kwargs: _write_fake_export(export_dir, ["frame_0", "frame_1"], decimation=1)
    )

    # Act
    result = build_cut(
        fake_turn,
        spec,
        raw,
        captions,
        "PASSED",
        dest_root=dest_root,
        image_module=fake_img,
    )

    # Assert
    assert len(fake_turn.runs.calls) == 2
    assert sum(fake_turn.runs.calls[0]["pacing"].plan(2)) == 60_000
    assert sum(fake_turn.runs.calls[1]["pacing"].plan(2)) == 36_000
    assert result.refits == 1
    assert result.probe.duration_ms == 36_000
    assert result.webp_path == dest_root / "clip-01.webp"
    for name in (
        "clip-01.webp",
        "clip-01.poster.png",
        "clip-01.export.json",
        "clip-01.captions.json",
    ):
        assert (dest_root / name).is_file()
    assert result.audio == "none"
    assert result.github_compatible is True


def test_build_cut_raises_duration_out_of_window_after_one_refit_and_copies_nothing(
    tmp_path: Path,
) -> None:
    """AC-6: still out-of-window after 1 refit raises duration_out_of_window and copies nothing."""
    # Arrange
    from harness.cuts import build_cut

    export_dir = tmp_path / "storage" / "exports" / "phase-7" / "clip-01"
    dest_root = tmp_path / "cuts"
    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)
    captions = {"frame_0": "c0", "frame_1": "c1"}
    fake_img = _FakeImageModule([[5000, 5000], [5000, 5000]])
    fake_turn = _FakeTurn(
        lambda **kwargs: _write_fake_export(export_dir, ["frame_0", "frame_1"], decimation=1)
    )

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            fake_turn,
            spec,
            raw,
            captions,
            "PASSED",
            dest_root=dest_root,
            image_module=fake_img,
        )
    assert exc_info.value.reason == "duration_out_of_window"
    assert len(fake_turn.runs.calls) == 2
    assert not dest_root.exists() or list(dest_root.iterdir()) == []


def test_build_cut_maps_tt_161_to_media_dependency_missing(tmp_path: Path) -> None:
    """AC-7: TT-161 MediaDependencyMissingError maps to reason='media_dependency_missing'."""
    # Arrange
    from harness.cuts import build_cut

    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)

    def _raise(**kwargs: Any) -> Any:
        raise MediaDependencyMissingError()

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            _FakeTurn(_raise),
            spec,
            raw,
            {"frame_0": "c0", "frame_1": "c1"},
            "PASSED",
            dest_root=tmp_path / "cuts",
            image_module=_FakeImageModule(),
        )
    assert exc_info.value.reason == "media_dependency_missing"
    assert exc_info.value.tt_code == "TT-161"
    assert exc_info.value.clip_id == "01"


def test_build_cut_maps_tt_162_to_export_input(tmp_path: Path) -> None:
    """AC-7: TT-162 AnimationInputError maps to reason='export_input' and preserves TT reason."""
    # Arrange
    from harness.cuts import build_cut

    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)

    def _raise(**kwargs: Any) -> Any:
        raise AnimationInputError(reason="run_has_no_screenshots")

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            _FakeTurn(_raise),
            spec,
            raw,
            {"frame_0": "c0", "frame_1": "c1"},
            "PASSED",
            dest_root=tmp_path / "cuts",
            image_module=_FakeImageModule(),
        )
    assert exc_info.value.reason == "export_input"
    assert exc_info.value.tt_code == "TT-162"
    assert "run_has_no_screenshots" in str(exc_info.value)


def test_build_cut_maps_tt_163_to_size_budget(tmp_path: Path) -> None:
    """AC-7: TT-163 AnimationSizeBudgetError maps to reason='size_budget'."""
    # Arrange
    from harness.cuts import build_cut

    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)

    def _raise(**kwargs: Any) -> Any:
        raise AnimationSizeBudgetError(
            reason="budget_exceeded",
            smallest_bytes=16_000_000,
            max_bytes=15_728_640,
        )

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            _FakeTurn(_raise),
            spec,
            raw,
            {"frame_0": "c0", "frame_1": "c1"},
            "PASSED",
            dest_root=tmp_path / "cuts",
            image_module=_FakeImageModule(),
        )
    assert exc_info.value.reason == "size_budget"
    assert exc_info.value.tt_code == "TT-163"


def test_build_cut_maps_tt_164_to_export_output(tmp_path: Path) -> None:
    """AC-7: TT-164 AnimationOutputError maps to reason='export_output'."""
    # Arrange
    from harness.cuts import build_cut

    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)

    def _raise(**kwargs: Any) -> Any:
        raise AnimationOutputError(reason="write_failed")

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            _FakeTurn(_raise),
            spec,
            raw,
            {"frame_0": "c0", "frame_1": "c1"},
            "PASSED",
            dest_root=tmp_path / "cuts",
            image_module=_FakeImageModule(),
        )
    assert exc_info.value.reason == "export_output"
    assert exc_info.value.tt_code == "TT-164"


def test_build_cut_rejects_caption_keys_that_miss_export_labels(tmp_path: Path) -> None:
    """A-7: missing export frame label in captions raises export_input and copies nothing."""
    # Arrange
    from harness.cuts import build_cut

    export_dir = tmp_path / "storage" / "exports" / "phase-7" / "clip-01"
    dest_root = tmp_path / "cuts"
    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)
    fake_img = _FakeImageModule([[30_000, 30_000]])
    fake_turn = _FakeTurn(
        lambda **kwargs: _write_fake_export(export_dir, ["frame_0", "frame_1"], decimation=1)
    )

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            fake_turn,
            spec,
            raw,
            {"frame_0": "c0"},
            "PASSED",
            dest_root=dest_root,
            image_module=fake_img,
        )
    assert exc_info.value.reason == "export_input"
    assert not dest_root.exists() or list(dest_root.iterdir()) == []


def test_build_cut_rejects_extra_caption_keys_when_decimation_is_one(
    tmp_path: Path,
) -> None:
    """A-7: extra caption key when decimation == 1 raises export_input and copies nothing."""
    # Arrange
    from harness.cuts import build_cut

    export_dir = tmp_path / "storage" / "exports" / "phase-7" / "clip-01"
    dest_root = tmp_path / "cuts"
    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)
    fake_img = _FakeImageModule([[30_000, 30_000]])
    fake_turn = _FakeTurn(
        lambda **kwargs: _write_fake_export(export_dir, ["frame_0"], decimation=1)
    )

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            fake_turn,
            spec,
            raw,
            {"frame_0": "c0", "frame_1": "c1"},
            "PASSED",
            dest_root=dest_root,
            image_module=fake_img,
        )
    assert exc_info.value.reason == "export_input"
    assert not dest_root.exists() or list(dest_root.iterdir()) == []


def test_build_cut_accepts_caption_superset_when_decimation_gt_one(
    tmp_path: Path,
) -> None:
    """A-7: decimation > 1 accepts a caption superset and writes all provided captions."""
    # Arrange
    from harness.cuts import build_cut

    export_dir = tmp_path / "storage" / "exports" / "phase-7" / "clip-01"
    dest_root = tmp_path / "cuts"
    spec = get_spec("01")
    raw = _RawStub(run_ids=("run_x",), frame_count=2)
    captions = {"frame_0": "c0", "frame_1": "c1"}
    fake_img = _FakeImageModule([[60_000]])
    fake_turn = _FakeTurn(
        lambda **kwargs: _write_fake_export(export_dir, ["frame_0"], decimation=2)
    )

    # Act
    result = build_cut(
        fake_turn,
        spec,
        raw,
        captions,
        "PASSED",
        dest_root=dest_root,
        image_module=fake_img,
    )

    # Assert
    assert result.decimation == 2
    captions_payload = json.loads(result.captions_path.read_text(encoding="utf-8"))
    assert captions_payload["captions"] == captions


def test_cuts_module_has_no_forbidden_imports_and_no_module_level_mutable_containers() -> None:
    """Hygiene: harness/cuts.py has no forbidden taketurn imports, no encode_webp, and no mutable globals."""
    # Arrange
    cuts_path = Path(__file__).resolve().parents[2] / "harness" / "cuts.py"
    source = cuts_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(cuts_path))

    # Act
    forbidden_imports: list[str] = []
    encode_webp_refs: list[str] = []
    mutable_globals: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if (
                    parts[0] == "taketurn"
                    and len(parts) > 1
                    and parts[1] not in ALLOWED_TAKETURN_MODULES
                ):
                    forbidden_imports.append(alias.name)
                if "encode_webp" in parts:
                    encode_webp_refs.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if (
                parts[0] == "taketurn"
                and len(parts) > 1
                and parts[1] not in ALLOWED_TAKETURN_MODULES
            ):
                forbidden_imports.append(node.module)
            if "encode_webp" in parts:
                encode_webp_refs.append(node.module)
            for alias in node.names:
                if alias.name == "encode_webp":
                    encode_webp_refs.append(f"{node.module}.{alias.name}")
        elif isinstance(node, ast.Attribute) and node.attr == "encode_webp":
            encode_webp_refs.append(f"attr:{node.attr}")

    for stmt in tree.body:
        value: ast.expr | None = (
            stmt.value if isinstance(stmt, (ast.Assign, ast.AnnAssign)) else None
        )
        if isinstance(value, (ast.List, ast.Dict, ast.Set)):
            mutable_globals.append(type(value).__name__)
        elif (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr == "count"
            and isinstance(value.func.value, ast.Name)
            and value.func.value.id == "itertools"
        ):
            mutable_globals.append("itertools.count")

    # Assert
    assert forbidden_imports == []
    assert encode_webp_refs == []
    assert mutable_globals == []
