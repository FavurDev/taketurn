"""Headless fake-image-module unit tests for taketurn.media.encode_webp (AC-3, AC-7, AC-8)."""

from __future__ import annotations

import ast
import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from taketurn.errors import (
    AnimationOutputError,
    AnimationSizeBudgetError,
    MediaDependencyMissingError,
)
from taketurn.media.encode_webp import encode_webp
from taketurn.media.plan import FrameRef
from taketurn.media.presets import get_preset


class _FakeDraw:
    def rectangle(self, xy: list[int], fill: tuple[int, int, int]) -> None:
        return None

    def text(
        self, xy: tuple[int, int], text: str, fill: tuple[int, int, int], font: Any = None
    ) -> None:
        return None


class _FakeImageDraw:
    @staticmethod
    def Draw(image: Any) -> _FakeDraw:  # noqa: N802
        return _FakeDraw()


class _FakeImageFont:
    @staticmethod
    def load_default() -> object:
        return object()


class _FakeImage:
    def __init__(
        self,
        size: tuple[int, int],
        module: _FakeImageModule,
        *,
        loop: int = 1,
        durations: list[int] | None = None,
    ) -> None:
        self.size = size
        self._module = module
        self._loop = loop
        self._durations = durations or [100]
        self.n_frames = len(self._durations)
        self.info: dict[str, Any] = {"loop": loop, "duration": self._durations[0]}

    def load(self) -> None:
        return None

    def convert(self, mode: str) -> _FakeImage:
        return self

    def resize(self, size: tuple[int, int]) -> _FakeImage:
        return _FakeImage(size, self._module, loop=self._loop, durations=self._durations)

    def paste(self, im: _FakeImage, box: tuple[int, int]) -> None:
        return None

    def seek(self, frame: int) -> None:
        self.info["duration"] = self._durations[frame]

    def save(self, fp: str | Path, **kwargs: Any) -> None:
        fmt = kwargs.get("format")
        if fmt == "WEBP":
            self._module.save_calls.append(dict(kwargs))
            if self._module.save_error is not None:
                raise self._module.save_error
            quality = int(kwargs.get("quality", 80))
            append_images = kwargs.get("append_images", [])
            frame_count = 1 + len(append_images)
            size_bytes = self._module.size_fn(quality, frame_count)
            Path(fp).write_bytes(b"W" * size_bytes)
            self._module.last_durations = list(kwargs.get("duration", []))
        else:
            Path(fp).write_bytes(b"PNG")

    def __enter__(self) -> _FakeImage:
        return self

    def __exit__(self, *args: Any) -> None:
        return None


class _FakeImageModule:
    ImageDraw = _FakeImageDraw
    ImageFont = _FakeImageFont

    def __init__(
        self,
        *,
        size_fn: Any = None,
        save_error: Exception | None = None,
        decode_loop: int = 1,
        decode_size: tuple[int, int] = (700, 800),
    ) -> None:
        self.size_fn = size_fn or (lambda quality, frame_count: 1024)
        self.save_error = save_error
        self.decode_loop = decode_loop
        self.decode_size = decode_size
        self.save_calls: list[dict[str, Any]] = []
        self.last_durations: list[int] = []

    def new(self, mode: str, size: tuple[int, int], color: tuple[int, int, int]) -> _FakeImage:
        return _FakeImage(size, self)

    def open(self, fp: str | Path) -> _FakeImage:
        if str(fp).endswith(".webp"):
            durations = self.last_durations if self.last_durations else [100]
            return _FakeImage(
                self.decode_size,
                self,
                loop=self.decode_loop,
                durations=durations,
            )
        return _FakeImage((700, 800), self)


def _sample_frames(count: int = 3) -> tuple[list[FrameRef], tuple[int, ...], tuple[str, ...]]:
    frames = [FrameRef(label=f"f{i}", path=f"frame_{i}.png", index=i) for i in range(count)]
    durations = tuple([1500] + [40] * max(0, count - 2) + ([3000] if count >= 2 else []))
    captions = tuple(f.label for f in frames)
    return frames, durations, captions


def test_tt161_when_pillow_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Arrange
    monkeypatch.setitem(sys.modules, "PIL", None)
    monkeypatch.setitem(sys.modules, "PIL.Image", None)
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(3)
    preset = get_preset("github")
    # Act / Assert
    with pytest.raises(MediaDependencyMissingError) as exc_info:
        encode_webp(frames, durations, captions, preset, output_dir)
    assert exc_info.value.code == "TT-161"
    assert 'pip install "taketurn[media]"' in str(exc_info.value)
    assert not output_dir.exists()
    assert list(tmp_path.iterdir()) == []


def test_import_taketurn_succeeds_without_pillow(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setitem(sys.modules, "PIL", None)
    monkeypatch.setitem(sys.modules, "PIL.Image", None)
    # Act
    media_pkg = importlib.import_module("taketurn.media")
    # Assert
    assert media_pkg is not None
    media_dir = Path(media_pkg.__file__ or "").parent
    for py_file in sorted(media_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(
                        "PIL"
                    ), f"Top-level PIL import in {py_file.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("PIL"), f"Top-level PIL import in {py_file.name}"


def test_tt163_budget_unmet_after_decimation(tmp_path: Path) -> None:
    # Arrange
    fake = _FakeImageModule(size_fn=lambda quality, frame_count: 10_000_000)
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(10)
    preset = get_preset("github")
    # Act / Assert
    with pytest.raises(AnimationSizeBudgetError) as exc_info:
        encode_webp(frames, durations, captions, preset, output_dir, image_module=fake)
    assert exc_info.value.code == "TT-163"
    assert exc_info.value.smallest_bytes == 10_000_000
    assert exc_info.value.max_bytes == 5 * 1024 * 1024
    assert list(output_dir.iterdir()) == []


def test_tt164_oserror_during_save(tmp_path: Path) -> None:
    # Arrange
    fake = _FakeImageModule(save_error=OSError("disk full"))
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    frames, durations, captions = _sample_frames(3)
    preset = get_preset("github")
    # Act / Assert
    with pytest.raises(AnimationOutputError) as exc_info:
        encode_webp(frames, durations, captions, preset, output_dir, image_module=fake)
    assert exc_info.value.code == "TT-164"
    assert exc_info.value.reason == "encode_failed"
    assert list(output_dir.iterdir()) == []


def test_tt164_oserror_during_replace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Arrange
    fake = _FakeImageModule()
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(3)
    preset = get_preset("github")

    def _fail_replace(src: Any, dst: Any) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", _fail_replace)
    # Act / Assert
    with pytest.raises(AnimationOutputError) as exc_info:
        encode_webp(frames, durations, captions, preset, output_dir, image_module=fake)
    assert exc_info.value.code == "TT-164"
    assert list(output_dir.iterdir()) == []


def test_save_kwargs_loop_method_duration(tmp_path: Path) -> None:
    # Arrange
    fake = _FakeImageModule()
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(4)
    preset = get_preset("github")
    # Act
    encode_webp(frames, durations, captions, preset, output_dir, image_module=fake)
    # Assert
    assert len(fake.save_calls) == 1
    kwargs = fake.save_calls[0]
    assert kwargs["loop"] == 1
    assert kwargs["method"] == 4
    assert kwargs["save_all"] is True
    assert kwargs["duration"] == list(durations)
    assert len(kwargs["append_images"]) == len(frames) - 1


def test_decode_check_failure_raises_tt164(tmp_path: Path) -> None:
    # Arrange
    fake = _FakeImageModule(decode_loop=0)
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(3)
    preset = get_preset("github")
    # Act / Assert
    with pytest.raises(AnimationOutputError) as exc_info:
        encode_webp(frames, durations, captions, preset, output_dir, image_module=fake)
    assert exc_info.value.code == "TT-164"
    assert exc_info.value.reason == "decode_check"
    assert list(output_dir.iterdir()) == []


def test_output_path_containment_raises_tt164(tmp_path: Path) -> None:
    # Arrange
    fake = _FakeImageModule()
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(3)
    preset = get_preset("github")
    # Act / Assert
    with pytest.raises(AnimationOutputError) as exc_info:
        encode_webp(
            frames, durations, captions, preset, output_dir, stem="../escape", image_module=fake
        )
    assert exc_info.value.code == "TT-164"
    assert exc_info.value.reason == "outside_output_dir"
    assert not output_dir.exists()


def test_decimation_recorded_in_sidecar(tmp_path: Path) -> None:
    # Arrange
    def _size_fn(quality: int, frame_count: int) -> int:
        if frame_count >= 10:
            return 6_000_000
        return 100_000

    fake = _FakeImageModule(size_fn=_size_fn)
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(10)
    preset = get_preset("github")
    # Act
    result = encode_webp(frames, durations, captions, preset, output_dir, image_module=fake)
    # Assert
    assert result.decimation == 2
    assert result.quality == 75
    assert result.frames < 10
    sidecar = json.loads(result.sidecar_path.read_text(encoding="utf-8"))
    assert sidecar["decimation"] == 2
    assert sidecar["quality"] == 75
    assert sidecar["frames"] == result.frames
