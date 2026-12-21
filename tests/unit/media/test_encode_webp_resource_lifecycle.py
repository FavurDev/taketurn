"""Headless TDD red-phase resource-lifecycle tests for taketurn.media.encode_webp."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

import pytest

from taketurn.media.encode_webp import (
    AnimationSizeBudgetError,
    ExportPreset,
    FrameRef,
    _build_single_frame,
    _letterbox,
    _StreamingAppendImage,
    encode_webp,
)


class _FakeDraw:
    def rectangle(self, xy: list[int], fill: tuple[int, int, int]) -> None:
        return None

    def text(
        self,
        xy: tuple[int, int],
        text: str,
        fill: tuple[int, int, int],
        font: Any = None,
    ) -> None:
        return None


class _FakeImageDraw:
    @staticmethod
    def Draw(image: Any) -> _FakeDraw:
        return _FakeDraw()


class _FakeImageFont:
    @staticmethod
    def load_default() -> object:
        return object()


class _RecordingImage:
    """Fake PIL Image that records distinct derived instances and close() calls."""

    def __init__(
        self,
        size: tuple[int, int],
        module: _RecordingImageModule,
        *,
        role: str,
        loop: int = 1,
        durations: list[int] | None = None,
    ) -> None:
        self.size = size
        self.mode = "RGB"
        self.role = role
        self._module = module
        self._loop = loop
        self._durations = durations or [100]
        self.n_frames = len(self._durations)
        self.info: dict[str, Any] = {"loop": loop, "duration": self._durations[0]}
        self.closed = False
        self.close_count = 0
        self._module.images.append(self)

    def load(self) -> None:
        return None

    def convert(self, mode: str) -> _RecordingImage:
        return _RecordingImage(
            self.size,
            self._module,
            role="converted",
            loop=self._loop,
            durations=self._durations,
        )

    def resize(self, size: tuple[int, int]) -> _RecordingImage:
        return _RecordingImage(
            size,
            self._module,
            role="resized",
            loop=self._loop,
            durations=self._durations,
        )

    def paste(self, im: _RecordingImage, box: tuple[int, int]) -> None:
        return None

    def seek(self, frame: int) -> None:
        self.info["duration"] = self._durations[frame]

    def getim(self) -> object:
        return object()

    def close(self) -> None:
        self.closed = True
        self.close_count += 1

    def save(self, fp: str | Path, **kwargs: Any) -> None:
        fmt = kwargs.get("format")
        if fmt == "WEBP":
            quality = int(kwargs.get("quality", 80))
            append_images = kwargs.get("append_images", [])
            frame_count = 1 + len(append_images)
            size_bytes = self._module.size_fn(quality, frame_count)
            Path(fp).write_bytes(b"W" * size_bytes)
            self._module.last_durations = list(kwargs.get("duration", []))
        else:
            Path(fp).write_bytes(b"PNG")

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class _RecordingImageModule:
    """Fake PIL.Image module seam tracking every created and closed image."""

    ImageDraw = _FakeImageDraw
    ImageFont = _FakeImageFont

    def __init__(
        self,
        *,
        size_fn: Any = None,
        decode_loop: int = 1,
        decode_size: tuple[int, int] = (700, 800),
    ) -> None:
        self.size_fn = size_fn or (lambda quality, frame_count: 1024)
        self.decode_loop = decode_loop
        self.decode_size = decode_size
        self.images: list[_RecordingImage] = []
        self.last_durations: list[int] = []

    def new(
        self,
        mode: str,
        size: tuple[int, int],
        color: tuple[int, int, int],
    ) -> _RecordingImage:
        return _RecordingImage(size, self, role="canvas")

    def open(self, fp: str | Path) -> _RecordingImage:
        if str(fp).endswith(".webp"):
            durations = self.last_durations if self.last_durations else [100]
            return _RecordingImage(
                self.decode_size,
                self,
                role="opened",
                loop=self.decode_loop,
                durations=durations,
            )
        return _RecordingImage((700, 800), self, role="opened")

    def by_role(self, role: str) -> list[_RecordingImage]:
        return [img for img in self.images if img.role == role]


def _test_preset(*, max_bytes: int = 1024) -> ExportPreset:
    return ExportPreset(
        name="test",
        size=(700, 800),
        max_bytes=max_bytes,
        quality_ladder=(80, 75),
        decimate_steps=(2, 3),
    )


def _sample_frames(
    count: int = 3,
) -> tuple[list[FrameRef], tuple[int, ...], tuple[str, ...]]:
    frames = [
        FrameRef(label=f"f{i}", path=f"frame_{i}.png", index=i)
        for i in range(count)
    ]
    durations = tuple([1500] + [40] * max(0, count - 2) + ([3000] if count >= 2 else []))
    captions = tuple(frame.label for frame in frames)
    return frames, durations, captions


def test_build_single_frame_closes_converted_rgb_image() -> None:
    # Arrange
    fake = _RecordingImageModule()
    frame = FrameRef(label="f0", path="frame_0.png", index=0)
    preset = _test_preset()

    # Act
    canvas = _build_single_frame(fake, frame, "caption", preset, None)

    # Assert
    opened_images = fake.by_role("opened")
    converted_images = fake.by_role("converted")
    assert len(opened_images) == 1
    assert opened_images[0].closed is True, "Opened source image must be closed"
    assert len(converted_images) == 1
    assert converted_images[0].closed is True, (
        "RGB-converted intermediate image from opened.convert('RGB') must be closed"
    )
    assert canvas.closed is False, "Returned canvas image must remain open for caller"


def test_letterbox_closes_intermediate_resized_image() -> None:
    # Arrange
    fake = _RecordingImageModule()
    source = _RecordingImage((350, 400), fake, role="source")

    # Act
    canvas = _letterbox(fake, source, (700, 800))

    # Assert
    resized_images = fake.by_role("resized")
    assert len(resized_images) == 1
    assert resized_images[0].closed is True, (
        "Intermediate resized image produced in _letterbox must be closed"
    )
    assert canvas.closed is False, "Returned canvas image must remain open for caller"


def test_streaming_append_image_seek_closes_previous_frame() -> None:
    # Arrange
    fake = _RecordingImageModule()
    frames, _durations, captions = _sample_frames(3)
    preset = _test_preset()
    adapter = _StreamingAppendImage(
        fake,
        frames,
        captions,
        indices=(0, 1, 2),
        preset=preset,
        stop_reason=None,
        last_global_index=2,
    )
    adapter.seek(0)
    first_frame = adapter._current
    assert first_frame is not None

    # Act
    adapter.seek(1)
    second_frame = adapter._current

    # Assert
    assert second_frame is not first_frame
    assert first_frame.closed is True, (
        "_StreamingAppendImage.seek() must close the previously held _current frame"
    )
    assert second_frame is not None and second_frame.closed is False


def test_budget_error_leaves_no_target_or_temp_files(tmp_path: Path) -> None:
    # Arrange
    fake = _RecordingImageModule(size_fn=lambda quality, frame_count: 10_000_000)
    output_dir = tmp_path / "out"
    frames, durations, captions = _sample_frames(6)
    preset = _test_preset(max_bytes=1024)
    stem = "clip"

    # Act
    with pytest.raises(AnimationSizeBudgetError) as exc_info:
        encode_webp(
            frames,
            durations,
            captions,
            preset,
            output_dir,
            stem=stem,
            image_module=fake,
        )

    # Assert
    assert exc_info.value.code == "TT-163"
    assert not (output_dir / f"{stem}.webp").exists()
    assert not (output_dir / f"{stem}-poster.png").exists()
    assert not (output_dir / f"{stem}-sidecar.json").exists()
    assert list(output_dir.iterdir()) == [], "No leftover temp files may remain in output_dir"
