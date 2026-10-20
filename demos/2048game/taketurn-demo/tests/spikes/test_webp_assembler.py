"""Red-phase headless suite for the future spikes.webp_assembler (Sprint 3 Task 1)."""

from __future__ import annotations

import dataclasses
import random
import struct
from pathlib import Path

import pytest
from PIL import Image

from spikes.webp_assembler import AssemblyReport, WebpAssembler


def _make_frame(seed: int, width: int = 700, height: int = 800) -> Image.Image:
    img = Image.new(
        "RGB", (width, height), ((seed * 37) % 256, (seed * 91) % 256, (seed * 53) % 256)
    )
    img.putpixel((seed % width, seed % height), (255, 0, 0))
    return img


def _make_frames(n: int) -> list[Image.Image]:
    return [_make_frame(i) for i in range(n)]


def _make_noisy_frame(seed: int, width: int = 700, height: int = 800) -> Image.Image:
    # Deterministic high-entropy frame: flat fills compress identically at every
    # quality rung under Pillow 12, so ladder step-down tests need noisy frames
    # whose encoded size strictly decreases as quality drops.
    rng = random.Random(seed)
    img = Image.new("RGB", (width, height))
    px = img.load()
    for y in range(0, height, 4):
        for x in range(0, width, 4):
            colour = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
            for dy in range(4):
                for dx in range(4):
                    px[x + dx, y + dy] = colour
    return img


def _make_noisy_frames(n: int) -> list[Image.Image]:
    return [_make_noisy_frame(i) for i in range(n)]


def _anmf_durations(path: Path) -> list[int]:
    # Read per-frame durations (ms) from the raw WebP container: Pillow 12 does
    # not surface WebP frame duration via Image.info, so parse the ANMF chunks
    # directly (duration is a 24-bit LE value at offset 12 of each ANMF payload).
    raw = path.read_bytes()
    assert raw[0:4] == b"RIFF" and raw[8:12] == b"WEBP"
    durations: list[int] = []
    pos = 12
    while pos + 8 <= len(raw):
        fourcc = raw[pos : pos + 4]
        (size,) = struct.unpack_from("<I", raw, pos + 4)
        payload = pos + 8
        if fourcc == b"ANMF":
            (duration,) = struct.unpack_from("<I", raw, payload + 12)
            durations.append(duration & 0xFFFFFF)
        pos = payload + size + (size % 2)
    return durations


def _tmp_files(parent: Path) -> list[Path]:
    return [p for p in parent.iterdir() if p.is_file()]


# Arrange helpers above; Act/Assert inside each test below.


def test_default_round_trip(tmp_path: Path) -> None:
    # Arrange
    frames = _make_frames(10)
    out = tmp_path / "anim.webp"
    asm = WebpAssembler()
    # Act
    report = asm.assemble(frames, out)
    # Assert
    assert report.frame_count == 10
    assert report.quality_used == 90
    assert report.within_cap is True
    assert report.path == out
    assert out.exists() and out.stat().st_size > 0
    with Image.open(out) as reopened:
        assert reopened.n_frames == 10
        assert reopened.info.get("loop") == 0
    durations = _anmf_durations(out)
    assert durations, "expected ANMF frame chunks in animated WebP"
    assert all(d == 40 for d in durations), f"expected 40ms per frame, got {durations}"


def test_single_frame_round_trip(tmp_path: Path) -> None:
    # Arrange
    frames = _make_frames(1)
    out = tmp_path / "single.webp"
    # Act
    report = WebpAssembler().assemble(frames, out)
    # Assert
    assert report.frame_count == 1
    assert out.exists() and out.stat().st_size > 0


def test_assembly_report_is_frozen() -> None:
    # Arrange
    report = AssemblyReport(
        path="x", frame_count=1, quality_used=90, bytes=10, within_cap=True, attempts=((90, 10),)
    )
    # Act / Assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.quality_used = 80  # type: ignore[misc]
    assert isinstance(report.attempts, tuple)


def test_within_cap_is_bool(tmp_path: Path) -> None:
    # Arrange
    out = tmp_path / "b.webp"
    # Act
    report = WebpAssembler().assemble(_make_frames(2), out)
    # Assert
    assert type(report.within_cap) is bool


def test_ladder_steps_down_under_tiny_cap(tmp_path: Path) -> None:
    # Arrange
    frames = _make_noisy_frames(3)
    probe = tmp_path / "probe.webp"
    asm = WebpAssembler()
    q90 = asm.assemble(frames, probe).bytes
    q85 = asm.assemble(frames, probe, ladder=(85, 80, 75)).bytes
    q80 = asm.assemble(frames, probe, ladder=(80, 75)).bytes
    assert q80 < q85 < q90
    cap = (q85 + q80) // 2
    out = tmp_path / "ladder.webp"
    # Act
    report = asm.assemble(frames, out, max_bytes=cap)
    # Assert
    assert [q for q, _ in report.attempts] == [90, 85, 80]
    assert report.quality_used == 80
    assert report.within_cap is True
    assert out.stat().st_size == q80


def test_over_cap_reports_without_raising(tmp_path: Path) -> None:
    # Arrange
    frames = _make_frames(3)
    out = tmp_path / "over.webp"
    # Act
    report = WebpAssembler().assemble(frames, out, max_bytes=1)
    # Assert
    assert report.within_cap is False
    assert report.quality_used == 75
    assert len(report.attempts) == 4
    assert [q for q, _ in report.attempts] == [90, 85, 80, 75]
    assert out.exists()


def test_accepts_rung_at_exact_cap(tmp_path: Path) -> None:
    # Arrange
    frames = _make_frames(2)
    asm = WebpAssembler()
    probe = tmp_path / "p.webp"
    size90 = asm.assemble(frames, probe).bytes
    out = tmp_path / "exact.webp"
    # Act
    report = asm.assemble(frames, out, max_bytes=size90)
    # Assert
    assert report.quality_used == 90
    assert report.within_cap is True


def test_custom_ladder_is_honoured(tmp_path: Path) -> None:
    # Arrange
    frames = _make_frames(2)
    out = tmp_path / "custom.webp"
    # Act
    report = WebpAssembler().assemble(frames, out, ladder=(85, 75), max_bytes=1)
    # Assert
    assert len(report.attempts) == 2
    assert report.quality_used in (85, 75)


def test_attempts_are_ordered_by_ladder_position(tmp_path: Path) -> None:
    # Arrange
    out = tmp_path / "ord.webp"
    # Act
    report = WebpAssembler().assemble(_make_frames(2), out, max_bytes=1)
    # Assert
    assert [q for q, _ in report.attempts] == [90, 85, 80, 75]


def test_rejects_empty_frame_list(tmp_path: Path) -> None:
    # Arrange
    out = tmp_path / "empty.webp"
    before = set(_tmp_files(tmp_path))
    # Act
    with pytest.raises(ValueError):
        WebpAssembler().assemble([], out)
    # Assert
    assert not out.exists()
    assert set(_tmp_files(tmp_path)) == before


def test_rejects_wrong_size_frame(tmp_path: Path) -> None:
    # Arrange
    frames = [_make_frame(0), _make_frame(1), Image.new("RGB", (640, 480), (1, 2, 3))]
    out = tmp_path / "bad.webp"
    before = set(_tmp_files(tmp_path))
    # Act
    with pytest.raises(ValueError) as ei:
        WebpAssembler().assemble(frames, out)
    # Assert
    assert "2" in str(ei.value)
    assert "640" in str(ei.value) and "480" in str(ei.value)
    assert not out.exists()
    assert set(_tmp_files(tmp_path)) == before


def test_rejects_wrong_height_only(tmp_path: Path) -> None:
    # Arrange
    frames = [Image.new("RGB", (700, 480), (1, 2, 3))]
    out = tmp_path / "badh.webp"
    # Act
    with pytest.raises(ValueError) as ei:
        WebpAssembler().assemble(frames, out)
    # Assert
    assert "0" in str(ei.value) and "700" in str(ei.value) and "480" in str(ei.value)
    assert not out.exists()


def test_validation_failure_preserves_existing_out(tmp_path: Path) -> None:
    # Arrange
    out = tmp_path / "sent.webp"
    out.write_bytes(b"sentinel")
    # Act
    with pytest.raises(ValueError):
        WebpAssembler().assemble([Image.new("RGB", (640, 480), (0, 0, 0))], out)
    # Assert
    assert out.read_bytes() == b"sentinel"


def test_encode_failure_leaves_no_partial_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    frames = _make_frames(2)
    out = tmp_path / "fail.webp"
    monkeypatch.setattr(Image.Image, "save", _boom_save)
    before = set(_tmp_files(tmp_path))
    # Act
    with pytest.raises(RuntimeError):
        WebpAssembler().assemble(frames, out)
    # Assert
    assert not out.exists()
    assert set(_tmp_files(tmp_path)) == before


def _boom_save(self: Image.Image, *args: object, **kwargs: object) -> None:
    raise RuntimeError("boom")


def test_module_imports_are_stdlib_and_pillow() -> None:
    # Arrange
    import spikes.webp_assembler as mod

    src = Path(mod.__file__).read_text(encoding="utf-8")
    # Act
    assert "taketurn" not in src
    # Assert
    assert "PIL" in src or "Pillow" in src
