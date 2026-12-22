"""Phase 1 Sprint 1 Task 4 red-phase suite for spikes._common."""

from __future__ import annotations

from collections.abc import Callable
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


class _FakeStderr:
    def __init__(self, text: str) -> None:
        self._text = text
        self.closed = False

    def read(self) -> str:
        return self._text

    def close(self) -> None:
        self.closed = True


class _FakeStdout:
    def __init__(self, lines: list[str] | None = None) -> None:
        self._lines: list[str] = list(lines) if lines else []
        self.closed = False

    def readline(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        return ""

    def close(self) -> None:
        self.closed = True


class _FakeProc:
    def __init__(
        self, stderr_text: str = "", fail_wait: bool = True, stdout_lines: list[str] | None = None
    ) -> None:
        self.calls: list[str] = []
        self.stderr = _FakeStderr(stderr_text)
        self.stdout = _FakeStdout(stdout_lines)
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
    def __init__(self, stderr_text: str = "boom", stdout_lines: list[str] | None = None) -> None:
        self.instances: list[_FakeProc] = []
        self.argv: list[str] | None = None
        self.kwargs: dict = {}
        self.stderr_text = stderr_text
        self.stdout_lines = stdout_lines
        self.constructed = False

    def __call__(self, argv: list[str], **kwargs: object) -> _FakeProc:
        self.constructed = True
        self.argv = list(argv)
        self.kwargs = dict(kwargs)
        proc = _FakeProc(stderr_text=self.stderr_text, stdout_lines=self.stdout_lines)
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
    # Panel-inclusive board region per discovery.md s1.6: (87-15, 120-15, 4*120+5*15, same).
    assert common.BOARD_REGION == (72, 105, 555, 555)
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


def test_gameprocess_default_argv_unchanged(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert
    assert factory.argv == [sys.executable, "-m", "src.game.main"]
    assert gp._extra_env == {}


def test_gameprocess_default_env_redirect_unchanged(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert
    env = factory.kwargs["env"]
    assert env["HOME"] == env["USERPROFILE"] == str(gp._home)
    assert env["HOME"] != os.environ.get("HOME")
    assert gp._extra_env == {}


def test_gameprocess_interpreter_and_argv_override(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(
        factory,
        True,
        interpreter="X",
        argv=["spikes/game_side/s3_mcp_server.py"],
        out_dir=str(tmp_path),
    )
    # Act
    gp.start()
    # Assert
    assert factory.argv == ["X", "spikes/game_side/s3_mcp_server.py"]


def test_gameprocess_extra_env_merged_into_child_env(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, extra_env={"TAKETURN_TTIC_TOKEN": "t0k"}, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert
    env = factory.kwargs["env"]
    assert env["TAKETURN_TTIC_TOKEN"] == "t0k"
    assert env["HOME"] == str(gp._home)


def test_gameprocess_extra_env_token_masked_in_repr(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, extra_env={"TAKETURN_TTIC_TOKEN": "t0k"}, out_dir=str(tmp_path))
    gp.start()
    # Act
    r1 = repr(gp)
    r2 = repr(factory.instances[0])
    # Assert
    assert "t0k" not in r1
    assert "t0k" not in r2


def test_gameprocess_extra_env_token_absent_from_stderr_dump(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory(stderr_text="child failed")
    gp = _make_gp(
        factory, False, timeout_s=0, extra_env={"TAKETURN_TTIC_TOKEN": "t0k"}, out_dir=str(tmp_path)
    )
    # Act
    with pytest.raises(LaunchTimeoutError):
        gp.start()
    # Assert
    assert "t0k" not in gp.stderr_path.read_text(encoding="utf-8")


def test_gameprocess_extra_env_home_cannot_override_redirect(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(
        factory,
        True,
        extra_env={"HOME": "/tmp/evil", "USERPROFILE": "/tmp/evil"},
        out_dir=str(tmp_path),
    )
    # Act
    gp.start()
    # Assert
    env = factory.kwargs["env"]
    assert env["HOME"] == str(gp._home)
    assert env["USERPROFILE"] == str(gp._home)
    assert env["HOME"] != "/tmp/evil"


def test_stdout_line_returns_matching_line(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory(stdout_lines=["noise\n", "MCP_PORT=51234\n"])
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    # Act
    line = gp.stdout_line(r"^MCP_PORT=\d+$", timeout_s=0.1)
    # Assert
    assert line == "MCP_PORT=51234\n"
    assert factory.instances[0].calls == []


def test_stdout_line_timeout_raises_sp_e01_and_reaps(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory(stdout_lines=["noise\n"])
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    # Act
    with pytest.raises(LaunchTimeoutError) as ei:
        gp.stdout_line(r"^MCP_PORT=\d+$", timeout_s=0.1)
    # Assert
    assert ei.value.spike_code == "SP-E01"
    assert factory.instances[0].calls == ["terminate", "wait", "kill", "wait"]


def test_stdout_line_before_start_raises(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    with pytest.raises(LaunchTimeoutError) as ei:
        gp.stdout_line(r"^MCP_PORT=\d+$", timeout_s=0.1)
    # Assert
    assert ei.value.spike_code == "SP-E01"
    assert factory.instances == []


def test_gameprocess_ready_callable_used_when_supplied(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, ready=lambda: True, out_dir=str(tmp_path))
    # Act
    result = gp.start()
    # Assert
    assert result is gp
    assert factory.instances[0].calls == []


def test_gameprocess_ready_none_uses_existing_probe(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, False, timeout_s=0, out_dir=str(tmp_path))
    # Act
    with pytest.raises(LaunchTimeoutError) as ei:
        gp.start()
    # Assert
    assert ei.value.spike_code == "SP-E01"
    assert factory.instances[0].calls == ["terminate", "wait", "kill", "wait"]
    assert hasattr(gp, "stdout_line")


def test_extended_suite_has_no_module_load_side_effects() -> None:
    # Arrange
    src = Path(__file__).read_text(encoding="utf-8")
    # Act
    lines = src.splitlines()
    top = lines[:40]
    bad = [ln for ln in top if "subprocess.Popen(" in ln or "subprocess.run(" in ln]
    # Assert
    assert bad == []
    assert hasattr(common.GameProcess, "stdout_line")


def test_board_region_derivation_consistency() -> None:
    # Arrange
    grid_origin_x = 87
    grid_origin_y = 120
    tile_size = 120
    gutter = 15
    expected = (
        grid_origin_x - gutter,
        grid_origin_y - gutter,
        4 * tile_size + 5 * gutter,
        4 * tile_size + 5 * gutter,
    )
    # Act
    actual = common.BOARD_REGION
    # Assert
    assert expected == (72, 105, 555, 555)
    assert actual == expected


def test_gutter_change_detection(blank_image: Image.Image) -> None:
    # Arrange
    after = blank_image.copy()
    after.putpixel((75, 108), (255, 0, 0))
    # Act
    d = board_delta(blank_image, after)
    # Assert
    assert d.changed is True
    assert d.changed_pixels_ratio > 0.0


def test_hud_exclusion_no_change(blank_image: Image.Image) -> None:
    # Arrange
    after = blank_image.copy()
    after.putpixel((10, 10), (255, 0, 0))
    # Act
    d = board_delta(blank_image, after)
    # Assert
    assert d.changed is False
    assert d.changed_pixels_ratio == 0.0


def test_start_uses_new_session_and_job_object(tmp_path: Path) -> None:
    # Arrange (AC-1)
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert: POSIX new session or Windows job/process-group signalling present
    kw = factory.kwargs
    posix_ok = kw.get("start_new_session") is True
    win_ok = (
        "creationflags" in kw
        or hasattr(gp, "_tree_handle")
        and getattr(gp, "_tree_handle") is not None
    )
    assert posix_ok or win_ok, f"no process-tree ownership in Popen kwargs: {sorted(kw)}"


def test_stop_kills_process_tree(tmp_path: Path) -> None:
    # Arrange (AC-1)
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    # Act
    gp.stop()
    # Assert: terminate precedes kill with waits
    calls = factory.instances[0].calls
    assert calls.index("terminate") < calls.index("kill"), f"order wrong: {calls}"
    assert calls.count("wait") >= 2, f"expected 2 waits: {calls}"


@pytest.mark.parametrize("path", ["success", "exception", "timeout", "interrupt"])
def test_stop_closes_pipes_and_removes_home(tmp_path: Path, path: str) -> None:
    # Arrange (AC-2) parametrised over four exit paths
    fac = _FakePopenFactory()
    gp = _make_gp(fac, True, out_dir=str(tmp_path))
    gp.start()
    home = str(gp._home)
    # Act
    if path == "exception":
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            pass
        finally:
            gp.stop()
    else:
        gp.stop()
    # Assert
    proc = fac.instances[0]
    assert proc.stdout.closed is True
    assert proc.stderr.closed is True
    assert gp._proc is None
    import os as _os

    assert not _os.path.exists(home), f"home not removed: {home}"
    gp.stop()  # idempotent no-op


def test_stdout_line_respects_timeout_without_output(tmp_path: Path) -> None:
    # Arrange (AC-3)
    factory = _FakePopenFactory(stdout_lines=[])
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    # Act
    res = gp.stdout_line(r"^NEVER$", timeout_s=0.1)
    # Assert
    assert res is None
    assert getattr(gp, "_stdout_queue", None) is not None, "no bounded stdout queue (R1.5 missing)"


def test_popen_pins_utf8_encoding(tmp_path: Path) -> None:
    # Arrange (AC-4)
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert
    assert factory.kwargs.get("encoding") == "utf-8", f"kwargs: {factory.kwargs}"
    assert factory.kwargs.get("errors") == "replace"
    assert factory.kwargs.get("text") is True


def test_reap_terminate_then_kill_sequence(tmp_path: Path) -> None:
    # Arrange (AC-5)
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    proc = factory.instances[0]
    # Act
    gp._reap(proc)
    # Assert
    assert proc.calls == ["terminate", "wait", "kill", "wait"], f"got {proc.calls}"


def test_write_evidence_fsyncs_before_replace(tmp_path: Path, monkeypatch) -> None:
    # Arrange (AC-12)
    import os as _os

    order: list[str] = []
    real_fsync = _os.fsync
    real_replace = _os.replace

    def _fsync(fd) -> None:
        order.append("fsync")
        return real_fsync(fd)

    def _replace(a, b) -> None:
        order.append("replace")
        return real_replace(a, b)

    monkeypatch.setattr(_os, "fsync", _fsync)
    monkeypatch.setattr(_os, "replace", _replace)
    target = tmp_path / "ev.json"
    # Act
    write_evidence(target, {"a": 1})
    # Assert
    assert order.index("fsync") < order.index("replace"), f"order: {order}"


def _assert_dr005(pred: Callable[[str], bool]) -> None:
    """Assert the full DR-005 rule table against a path predicate callable.

    Args:
        pred: A callable taking a path string and returning bool. The shipped
            guard is spikes._common.path_permitted_by_dr005; the mutation test
            passes defective callables instead.

    Returns:
        None. Raises AssertionError on the first rule-table row that fails.
    """
    # Arrange
    # Act / Assert: permitted rows must evaluate to True
    assert pred("src/taketurn/window/adapters") is True
    assert pred("src/taketurn/window/adapters/") is True
    assert pred("src/taketurn/window/adapters/linux_x11.py") is True
    assert pred("src\\taketurn\\window\\adapters\\linux_x11.py") is True
    assert pred("./src/taketurn/window/adapters/linux_x11.py") is True
    # Act / Assert: refused rows must evaluate to False
    assert pred("src/taketurn/window") is False
    assert pred("src/taketurn/window/adapters_x/foo.py") is False
    assert pred("src/taketurn/session.py") is False
    assert pred("demos/2048game/src/game/board.py") is False
    assert pred("demos/2048game/requirements.txt") is False


def test_dr005_path_permission_predicate() -> None:
    # Arrange (AC-18)
    guard = common.path_permitted_by_dr005
    # Act / Assert
    _assert_dr005(guard)


def test_dr005_pin_detects_permissive_mutation() -> None:
    # Arrange: mutant 1 always returns True
    def always_true(path: str) -> bool:
        return True

    # Arrange: mutant 2 only checks the parent prefix
    def prefix_only(path: str) -> bool:
        return path.startswith("src/taketurn/window")

    # Act / Assert: each mutant must be rejected
    with pytest.raises(AssertionError):
        _assert_dr005(always_true)
    with pytest.raises(AssertionError):
        _assert_dr005(prefix_only)


def test_stop_without_start_does_not_create_home(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    def _boom(*a, **k):
        raise AssertionError("mkdtemp must not be called")

    monkeypatch.setattr(common.tempfile, "mkdtemp", _boom)
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Assert
    assert gp._home is None
    # Act
    gp.stop()
    # Assert
    assert gp._home is None


def test_start_creates_home_lazily(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    assert gp._home is None
    # Act
    gp.start()
    # Assert
    assert gp._home is not None
    assert factory.kwargs["env"]["HOME"] == str(gp._home)


def test_start_rolls_back_on_popen_failure(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    created: list = []
    _real_mkdtemp = common.tempfile.mkdtemp

    def _mkdtemp(*a, **k):
        p = _real_mkdtemp(*a, **k)
        created.append(p)
        return p

    monkeypatch.setattr(common.tempfile, "mkdtemp", _mkdtemp)

    def _boom(argv, **kwargs):
        raise OSError("nope")

    gp = _make_gp(_boom, True, out_dir=str(tmp_path))
    # Act
    with pytest.raises(OSError):
        gp.start()
    # Assert
    import os as _os

    assert created and not _os.path.exists(created[0])
    assert gp._proc is None
    assert gp._home is None


def test_context_manager_stops_on_exit(tmp_path: Path) -> None:
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    with gp as active:
        active.start()
    # Assert
    assert "terminate" in factory.instances[0].calls
    assert gp._proc is None
    assert gp._home is None


def test_child_env_preserves_display_and_profile_vars(monkeypatch) -> None:
    # Arrange
    keys = [
        "DISPLAY",
        "XAUTHORITY",
        "XAUTHORITY_EXTRA",
        "WAYLAND_DISPLAY",
        "SDL_VIDEODRIVER",
        "XDG_RUNTIME_DIR",
        "APPDATA",
        "LOCALAPPDATA",
        "HOMEDRIVE",
        "HOMEPATH",
        "USERNAME",
        "USERDOMAIN",
    ]
    for key in keys:
        monkeypatch.setenv(key, f"v-{key}")
    monkeypatch.setenv("FAVUR_TEST_SECRET", "shh")
    # Act
    env = common._build_child_env({}, "/home/x")
    # Assert
    for key in keys:
        assert env[key] == f"v-{key}"
    assert env["HOME"] == env["USERPROFILE"] == "/home/x"
    assert "FAVUR_TEST_SECRET" not in env


def test_dr005_pin_makes_no_subprocess_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange: recording spies
    recorded_calls: list = []
    git_argv_seen: list = []

    def spy_for(entry_name: str):  # type: ignore[no-untyped-def]
        def _spy(*args: object, **kwargs: object) -> object:
            recorded_calls.append({"entry": entry_name, "argv": args})
            for arg in args:
                texts = arg if isinstance(arg, list) else [arg]
                for text in texts:
                    if isinstance(text, str) and "git" in text:
                        git_argv_seen.append(text)
            raise AssertionError(f"subprocess.{entry_name} must not be called")

        return _spy

    monkeypatch.setattr(subprocess, "Popen", spy_for("Popen"))
    monkeypatch.setattr(subprocess, "run", spy_for("run"))
    monkeypatch.setattr(subprocess, "check_output", spy_for("check_output"))
    # Act: run the pin's assertion path
    _assert_dr005(common.path_permitted_by_dr005)
    src = Path(__file__).read_text(encoding="utf-8")
    # Assert: zero calls, no git argv, unused constant removed
    assert recorded_calls == []
    assert git_argv_seen == []
    assert "SKIP_NO_" + "GIT =" not in src
