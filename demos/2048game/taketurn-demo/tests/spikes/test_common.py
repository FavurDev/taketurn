"""Phase 1 Sprint 1 Task 4 red-phase suite for spikes._common."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image
from taketurn.errors import WindowNotFoundError

import spikes._common as common
from spikes._common import (
    AttachFailedError,
    ClientBounds,
    GameProcess,
    LaunchTimeoutError,
    attach_by_title,
    board_delta,
    write_evidence,
)

HEADER = "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
SKIP_NO_GIT = "ENVIRONMENT_LIMITED:toolchain - not a git checkout; git unavailable"


class _FakeStderr:
    def __init__(self, text: str) -> None:
        self._text = text

    def read(self) -> str:
        return self._text


class _FakeProc:
    def __init__(self, stderr_text: str = "", fail_wait: bool = True) -> None:
        self.calls: list[str] = []
        self.stderr = _FakeStderr(stderr_text)
        self._fail_wait = fail_wait

    def poll(self) -> None | int:
        return None

    def terminate(self) -> None:
        self.calls.append("terminate")

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        if timeout is not None and self._fail_wait:
            raise subprocess.TimeoutExpired("fake", 1)
        return 0

    def kill(self) -> None:
        self.calls.append("kill")


class _FakePopenFactory:
    def __init__(self, stderr_text: str = "boom") -> None:
        self.instances: list[_FakeProc] = []
        self.argv: list[str] | None = None
        self.kwargs: dict = {}
        self.stderr_text = stderr_text
        self.constructed = False

    def __call__(self, argv: list[str], **kwargs: object) -> _FakeProc:
        self.constructed = True
        self.argv = list(argv)
        self.kwargs = dict(kwargs)
        proc = _FakeProc(stderr_text=self.stderr_text)
        self.instances.append(proc)
        return proc  # type: ignore[return-value]


class _StubWindow:
    def __init__(self, find_result: object = None, attach_exc: BaseException | None = None) -> None:
        self.find_result = find_result if find_result is not None else [{"id": 1}]
        self.attach_exc = attach_exc
        self.find_kwargs: dict = {}
        self.attach_kwargs: dict = {}

    def find_windows(self, **kwargs: object) -> object:
        self.find_kwargs = dict(kwargs)
        return self.find_result

    def attach_window(self, **kwargs: object) -> str:
        self.attach_kwargs = dict(kwargs)
        if self.attach_exc is not None:
            raise self.attach_exc
        return "sess-1"


class _StubTurn:
    def __init__(self, window: _StubWindow) -> None:
        self.window = window


@pytest.fixture()
def blank_image() -> Image.Image:
    return Image.new("RGB", (700, 800), (10, 20, 30))


@pytest.fixture()
def tmp_out_dir(tmp_path: Path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d


def _make_gp(factory: _FakePopenFactory, probe_val: bool, **kw: object) -> GameProcess:
    def probe(_t: float) -> bool:
        return probe_val

    params: dict = {"spike_name": "s", "cwd": "demos/2048game", "popen": factory, "probe": probe}
    params.update(kw)
    return GameProcess(**params)  # type: ignore[arg-type]


def test_module_first_line_is_spike_header() -> None:
    # Arrange
    path = Path(common.__file__)
    # Act
    first = path.read_text(encoding="utf-8").splitlines()[0]
    # Assert
    assert first == HEADER


def test_constants_exact_values() -> None:
    # Arrange
    # Act
    # Assert
    assert common.WINDOW_TITLE == "Favur 2048"
    assert common.CLIENT_SIZE == (700, 800)
    assert common.STORAGE_ROOT == ".taketurn"
    assert common.LAUNCH_TIMEOUT_S == 15
    assert common.MIN_ARROW_KEYS == 4
    assert common.BOARD_REGION == (5, 105, 690, 690)
    assert common.HUD_BAND == (0, 0, 700, 120)


def test_gameprocess_builds_expected_argv_and_cwd(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, cwd=str(tmp_path / "demos" / "2048game"), out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert
    assert factory.argv == [sys.executable, "-m", "src.game.main"]
    assert factory.kwargs["cwd"] == str(tmp_path / "demos" / "2048game")


def test_gameprocess_redirects_home_and_userprofile(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert
    env = factory.kwargs["env"]
    assert env["HOME"] == str(gp._home)
    assert env["USERPROFILE"] == str(gp._home)
    assert env["HOME"] != os.environ.get("HOME")


def test_gameprocess_timeout_writes_stderr_and_raises_sp_e01(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory(stderr_text="boom")
    gp = _make_gp(factory, False, timeout_s=0, out_dir=str(tmp_path))
    # Act
    with pytest.raises(LaunchTimeoutError) as ei:
        gp.start()
    # Assert
    assert ei.value.spike_code == "SP-E01"
    assert ei.value.tt_code is None
    assert Path(gp.stderr_path).read_text(encoding="utf-8") == "boom"


def test_gameprocess_timeout_reaps_child_in_order(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, False, timeout_s=0, out_dir=str(tmp_path))
    # Act
    with pytest.raises(LaunchTimeoutError):
        gp.start()
    # Assert
    assert factory.instances[0].calls == ["terminate", "wait", "kill", "wait"]


def test_gameprocess_stop_reaps_and_is_idempotent(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    # Act
    gp.stop()
    gp.stop()
    # Assert
    assert factory.instances[0].calls.count("terminate") == 1


def test_gameprocess_stop_without_start_is_noop(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    gp.stop()
    # Assert
    assert factory.constructed is False


def test_attach_by_title_returns_session_id() -> None:
    # Arrange
    stub = _StubTurn(_StubWindow())
    # Act
    result = attach_by_title(stub, "Favur 2048")  # type: ignore[arg-type]
    # Assert
    assert result == "sess-1"
    assert stub.window.find_kwargs == {"title_contains": "Favur 2048"}
    assert stub.window.attach_kwargs == {"title_contains": "Favur 2048", "assume_ownership": True}


def test_attach_by_title_no_match_raises_sp_e02() -> None:
    # Arrange
    stub = _StubTurn(_StubWindow(find_result=[]))
    # Act
    with pytest.raises(AttachFailedError) as ei:
        attach_by_title(stub, "Favur 2048")  # type: ignore[arg-type]
    # Assert
    assert ei.value.spike_code == "SP-E02"
    assert ei.value.tt_code is None


def test_attach_by_title_maps_window_not_found_tt_code() -> None:
    # Arrange
    stub = _StubTurn(_StubWindow(attach_exc=WindowNotFoundError("gone")))
    # Act
    with pytest.raises(AttachFailedError) as ei:
        attach_by_title(stub, "Favur 2048")  # type: ignore[arg-type]
    # Assert
    assert ei.value.spike_code == "SP-E02"
    assert ei.value.tt_code == "TT-010"
    assert ei.value.__cause__ is not None


def test_client_bounds_native_match() -> None:
    # Arrange
    # Act
    b = ClientBounds.from_report(700, 800, 1.0)
    # Assert
    assert (b.width, b.height) == (700, 800)
    assert b.matches_native is True
    assert b.reason is None


def test_client_bounds_dpi_normalised_match() -> None:
    # Arrange
    # Act
    b = ClientBounds.from_report(560, 640, 1.25)
    # Assert
    assert (b.width, b.height) == (700, 800)
    assert b.matches_native is True
    assert b.reason is None


def test_client_bounds_height_mismatch_reason_names_height() -> None:
    # Arrange
    # Act
    b = ClientBounds.from_report(700, 780, 1.0)
    # Assert
    assert b.matches_native is False
    assert b.reason is not None and "height" in b.reason


def test_board_delta_identical_images_is_unchanged(blank_image: Image.Image) -> None:
    # Arrange
    other = blank_image.copy()
    # Act
    d = board_delta(blank_image, other)
    # Assert
    assert d.changed is False
    assert d.changed_pixels_ratio == 0.0


def test_board_delta_one_tile_change_is_detected(blank_image: Image.Image) -> None:
    # Arrange
    after = blank_image.copy()
    for x in range(50, 100):
        for y in range(200, 250):
            after.putpixel((x, y), (255, 0, 0))
    # Act
    d = board_delta(blank_image, after)
    # Assert
    assert d.changed is True
    assert 0.0 < d.changed_pixels_ratio < 1.0


def test_board_delta_hud_only_change_is_ignored(blank_image: Image.Image) -> None:
    # Arrange
    after = blank_image.copy()
    for x in range(700):
        for y in range(50):
            after.putpixel((x, y), (255, 0, 0))
    # Act
    d = board_delta(blank_image, after)
    # Assert
    assert d.changed is False
    assert d.changed_pixels_ratio == 0.0


def test_write_evidence_writes_json_atomically(tmp_out_dir: Path) -> None:
    # Arrange
    target = tmp_out_dir / "rec.json"
    # Act
    write_evidence(target, {"a": 1})
    # Assert
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert list(tmp_out_dir.glob("*.tmp")) == []


def test_write_evidence_preserves_existing_target_on_failure(tmp_out_dir: Path) -> None:
    # Arrange
    target = tmp_out_dir / "rec.json"
    target.write_text('{"a": 1}', encoding="utf-8")
    before = target.read_bytes()
    # Act
    with pytest.raises(TypeError):
        write_evidence(target, {"bad": object()})
    # Assert
    assert target.read_bytes() == before
    assert list(tmp_out_dir.glob("*.tmp")) == []


def test_suite_is_headless_and_imports_no_private_taketurn() -> None:
    # Arrange
    src = Path(common.__file__).read_text(encoding="utf-8")
    # Act
    bad = [ln for ln in src.splitlines() if "taketurn." in ln and "taketurn.errors" not in ln]
    # Assert
    assert bad == []


def test_no_forbidden_paths_modified() -> None:
    # Arrange
    try:
        r = subprocess.run(  # noqa: PLW1510
            ["git", "status", "--porcelain"], capture_output=True, text=True, timeout=30
        )
    except OSError:
        pytest.skip(SKIP_NO_GIT)
    if r.returncode != 0:
        pytest.skip(SKIP_NO_GIT)
    # Act
    lines = r.stdout.splitlines()
    # Assert
    # DR-005 retroactively authorizes narrowly-scoped remediation of
    # src/taketurn/window/adapters/ (TD-001/TD-002). All other src/taketurn/
    # paths, demos/2048game/src/game/, and demos/2048game/requirements.txt
    # remain forbidden.
    forbidden = ("demos/2048game/src/game/", "demos/2048game/requirements.txt")
    assert not any(any(f in ln for f in forbidden) for ln in lines)
    assert not any(
        "src/taketurn/" in ln and "src/taketurn/window/adapters/" not in ln for ln in lines
    )
