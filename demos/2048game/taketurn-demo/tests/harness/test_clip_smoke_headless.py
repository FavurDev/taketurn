"""Headless smoke tests for clips 01-12 driven through a fake TakeTurn facade.

Phase 8 Sprint 2 Task 6: one smoke test per clip script asserting that the
script records its run inside a package resolvable via ``turn.runs.load`` and
prints a resolvable ``RUN_ID=<id>`` when driven with a fake TakeTurn facade
(no live game window, no real game subprocess).
"""

from __future__ import annotations

import contextlib
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from autoplayer.player import GameOutcome
from autoplayer.replay import ReplayRecord
from harness import HarnessConfig, LaunchMode
from scripts import (
    clip_01_blackbox,
    clip_02_ttic_setup,
    clip_03_mcp_setup,
    clip_04_achievement,
    clip_05_twist,
    clip_06_undo_gameover,
    clip_07_package_tour,
    clip_08_regression,
    clip_09_replay_drift,
    clip_10_concurrency,
    clip_11_autoplayer,
    clip_12_head_to_head,
)
from scripts._clip_common import SEEDED_BOARD

RUN_ID_LINE_RE = re.compile(r"^RUN_ID=(?P<run_id>\S+)$", re.MULTILINE)
STAGE_RUN_ID_RE = re.compile(r"STAGE=\S+\s+RUN_ID=(?P<run_id>run_[0-9a-f]+)")


def _make_png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (700, 800)) -> bytes:
    """Encode a solid RGB PNG image in memory for headless observation stubs."""
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@dataclass
class _FakeObservation:
    """Minimal Observation stub carrying inline PNG bytes and client bounds."""

    observation_id: str
    label: str | None
    image_bytes: bytes
    client_bounds: dict[str, int] = field(default_factory=lambda: {"width": 700, "height": 800})


@dataclass
class _FakeSequenceResult:
    """Minimal SequenceResult stub returned by ``_SmokeFakeTurn.execute``."""

    run_id: str
    session_id: str
    status: str = "completed"
    frames_captured: int = 2
    video: Any = None
    package_path: str | None = None
    steps: list[Any] = field(default_factory=list)


@dataclass
class _FakeRunSummary:
    """Minimal RunSummary stub returned by ``_SmokeFakeTurn.runs.list``."""

    run_id: str
    status: str = "completed"
    package_path: str | None = None


@dataclass
class _FakeRunPackage:
    """Minimal RunPackage stub returned by ``_SmokeFakeTurn.runs.load``."""

    run_id: str
    package_path: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    manifest: dict[str, Any] = field(default_factory=dict)


class _FakeInteractionBuilder:
    """Minimal InteractionBuilder stub recording window/observe/instrument ops."""

    def __init__(self, session_id: str) -> None:
        self._session_id = session_id
        self.ops: list[dict[str, Any]] = []
        self.observe = SimpleNamespace(screenshot=self._screenshot)
        self.window = SimpleNamespace(key=self._key, wait=self._wait)
        self.instrument = SimpleNamespace(call=self._instrument_call)

    def wait(self, duration_ms: int = 0, **_kwargs: Any) -> None:
        self._wait(duration_ms)

    def _wait(self, duration_ms: int = 0, **_kwargs: Any) -> None:
        self.ops.append({"family": "window", "verb": "wait", "duration_ms": duration_ms})

    def _screenshot(self, *, label: str | None = None, **_kwargs: Any) -> None:
        self.ops.append({"family": "observe", "verb": "screenshot", "label": label})

    def _key(
        self, key: str, *, after_ms: int = 0, label: str | None = None, **_kwargs: Any
    ) -> None:
        self.ops.append(
            {"family": "window", "verb": "key", "key": key, "after_ms": after_ms, "label": label}
        )

    def _instrument_call(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        instrument: str | None = None,
        **_kwargs: Any,
    ) -> None:
        self.ops.append(
            {
                "family": "instrument",
                "verb": "call",
                "tool": tool_name,
                "arguments": dict(arguments or {}),
                "instrument": instrument,
            }
        )

    def run(self) -> SimpleNamespace:
        """Finalize and return a lightweight interaction object."""
        return SimpleNamespace(session_id=self._session_id, ops=list(self.ops))


class _FakeGameState:
    """Deterministic in-memory 2048 game state for clip smoke tests."""

    def __init__(self) -> None:
        self.seed: int = 42
        self.board: list[list[int]] = [row[:] for row in SEEDED_BOARD]
        self.score: int = 0
        self.move_count: int = 0
        self.game_over: bool = False
        self.achievements_unlocked: list[str] = []
        self.preview: dict[str, int] | None = {"value": 2, "row": 0, "col": 3}
        self._history: list[tuple[list[list[int]], int, int]] = []
        self._capture_index: int = 0

    def reset(self, seed: int) -> None:
        """Reset game state for a new seed."""
        self.seed = seed
        self.board = [
            [2, 0, 0, 0],
            [0, 2, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
        ]
        self.score = 0
        self.move_count = 0
        self.game_over = False
        self.achievements_unlocked = []
        self._history.clear()

    def load_board(self, grid: list[list[int]], score: int = 0) -> None:
        """Load an explicit 4x4 board and score."""
        self.board = [row[:] for row in grid]
        self.score = score
        self.move_count = 0
        self.game_over = False
        self._history.clear()

    def apply_key(self, key: str) -> None:
        """Apply a physical arrow or undo key to the in-memory board."""
        low = key.lower()
        if low == "u":
            if self._history:
                prev_board, prev_score, prev_moves = self._history.pop()
                self.board = prev_board
                self.score = prev_score
                self.move_count = prev_moves
            return

        self._history.append(([row[:] for row in self.board], self.score, self.move_count))
        self.move_count += 1
        # Near-unlock board (clip 04): [64, 64, 0, 0] -> Tile 128 unlock
        if self.board[0][0] == 64 and self.board[0][1] == 64:
            self.board[0][0] = 128
            self.board[0][1] = 0
            self.score += 128
            if "Tile 128" not in self.achievements_unlocked:
                self.achievements_unlocked.append("Tile 128")
            return
        # Near-gameover board (clip 06): row 3 starts with 0
        if self.board[3][0] == 0 and self.board[0] == [8, 8, 16, 8]:
            self.board[3][0] = 2
            self.game_over = True
            return
        # Twist clip 05: compute deterministic post-slide + spawn
        if low == "left":
            expected = clip_05_twist._expected_spawn_after_reset_move(self.seed, "left")
            post_slide = [row[:] for row in expected["post_slide"]]
            preview = expected["preview"]
            if preview is not None:
                post_slide[preview["row"]][preview["col"]] = preview["value"]
            self.board = post_slide
            self.score += int(expected["delta"])
            self.preview = preview
            return
        # Generic non-noop board mutation for clips 01-03, 07, 10
        self.board[0][0] = (self.board[0][0] or 2) + 2
        self.score += 4

    def get_state(self) -> dict[str, Any]:
        """Return a normalized ``get_state`` payload."""
        return {
            "board": [row[:] for row in self.board],
            "score": self.score,
            "move_count": self.move_count,
            "game_over": self.game_over,
            "achievements_unlocked": list(self.achievements_unlocked),
            "twist": {"preview": self.preview},
        }


class _SmokeFakeTurn:
    """Headless fake TakeTurn facade with a real in-memory + tmp_path run store."""

    def __init__(
        self, storage_root: Path, *, shared_packages: dict[str, _FakeRunPackage] | None = None
    ) -> None:
        self.storage_root = Path(storage_root)
        self._packages: dict[str, _FakeRunPackage] = (
            shared_packages if shared_packages is not None else {}
        )
        self._run_counter = 0
        self._session_counter = 0
        self._obs_counter = 0
        self._rect: dict[str, int] = {"x": 0, "y": 0, "width": 700, "height": 800}
        self.game = _FakeGameState()
        self.sessions = SimpleNamespace(
            create=self._create_session,
            close=self._close_session,
            list=list,
        )
        self.window = SimpleNamespace(
            focus=self._focus,
            bounds=self._bounds,
            move=self._move,
            key=self._window_key,
        )
        self.observe = SimpleNamespace(capture=self._capture, crop=self._crop)
        self.instrument = SimpleNamespace(call=self._instrument_call, detach=self._detach)
        self.runs = SimpleNamespace(list=self._runs_list, load=self._runs_load)

    def _create_session(self, _target: Any) -> str:
        self._session_counter += 1
        return f"sess_{self._session_counter:04d}"

    def _close_session(self, _session_id: str) -> None:
        return None

    def _focus(self, _session_id: str) -> None:
        return None

    def _bounds(self, _session_id: str) -> dict[str, int]:
        return dict(self._rect)

    def _move(
        self, _session_id: str, x: int | None = None, y: int | None = None, **_kwargs: Any
    ) -> None:
        if x is not None:
            self._rect["x"] = int(x)
        if y is not None:
            self._rect["y"] = int(y)

    def _window_key(self, _session_id: str, key: str, **_kwargs: Any) -> None:
        self.game.apply_key(key)

    def _capture(
        self, _session_id: str, *, label: str | None = None, **_kwargs: Any
    ) -> _FakeObservation:
        self._obs_counter += 1
        # Vary color per capture so pixel-diff assertions observe a real change.
        color = (20 + (self._obs_counter * 40) % 200, 40, 60)
        return _FakeObservation(
            observation_id=f"obs_{self._obs_counter:06d}",
            label=label,
            image_bytes=_make_png_bytes(color),
        )

    def _crop(self, *args: Any, **kwargs: Any) -> _FakeObservation:
        if len(args) == 3:
            _session_id, observation, region = args
        elif len(args) == 2:
            observation, region = args
        else:
            observation = kwargs["observation"]
            region = kwargs["region"]
        with Image.open(io.BytesIO(observation.image_bytes)) as img:
            box = (
                int(region["x"]),
                int(region["y"]),
                int(region["x"]) + int(region["width"]),
                int(region["y"]) + int(region["height"]),
            )
            cropped = img.crop(box)
            buf = io.BytesIO()
            cropped.save(buf, format="PNG")
            return _FakeObservation(
                observation_id=f"{observation.observation_id}_crop",
                label=observation.label,
                image_bytes=buf.getvalue(),
                client_bounds={"width": int(region["width"]), "height": int(region["height"])},
            )

    def _instrument_call(
        self,
        _session_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        instrument: str | None = None,
        raise_on_error: bool = False,
    ) -> SimpleNamespace:
        _ = (instrument, raise_on_error)
        args = dict(arguments or {})
        if tool_name == "reset":
            self.game.reset(int(args.get("seed", 42)))
            return SimpleNamespace(structured={"ok": True}, is_error=False)
        if tool_name == "load_board":
            raw_grid = args.get("grid", args.get("board", args.get("cells")))
            self.game.load_board(raw_grid, int(args.get("score", 0)))
            return SimpleNamespace(structured={"ok": True}, is_error=False)
        if tool_name == "get_state":
            return SimpleNamespace(structured=self.game.get_state(), is_error=False)
        return SimpleNamespace(structured={}, is_error=False)

    def _detach(self, _session_id: str, _instrument_id: str) -> None:
        return None

    def interact(
        self,
        session_id: str,
        *,
        recording: Any = None,
        evidence: Any = None,
    ) -> _FakeInteractionBuilder:
        """Create a fake interaction builder."""
        _ = (recording, evidence)
        return _FakeInteractionBuilder(session_id)

    def register_package(self, run_id: str, *, steps: list[dict[str, Any]] | None = None) -> Path:
        """Create a minimal on-disk run package directory and register it in ``runs.load``."""
        pkg_dir = self.storage_root / "runs" / run_id
        frames_dir = pkg_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        (frames_dir / "frame-00001.png").write_bytes(_make_png_bytes((100, 120, 140), (32, 32)))
        self._packages[run_id] = _FakeRunPackage(
            run_id=run_id,
            package_path=str(pkg_dir),
            steps=list(steps or []),
            manifest={"run_id": run_id, "schema_version": 1},
        )
        return pkg_dir

    def execute(self, interaction: Any) -> _FakeSequenceResult:
        """Execute a fake interaction, mutate game state, and persist a loadable package."""
        self._run_counter += 1
        run_id = f"run_{len(self._packages) + self._run_counter:016x}"
        ops = list(getattr(interaction, "ops", ()))
        for op in ops:
            if op.get("family") == "window" and op.get("verb") == "key":
                self.game.apply_key(str(op["key"]))
            elif op.get("family") == "instrument" and op.get("verb") == "call":
                self._instrument_call(
                    getattr(interaction, "session_id", "sess_0001"),
                    str(op["tool"]),
                    dict(op.get("arguments") or {}),
                )
        pkg_dir = self.register_package(run_id, steps=ops)
        return _FakeSequenceResult(
            run_id=run_id,
            session_id=str(getattr(interaction, "session_id", "sess_0001")),
            frames_captured=max(1, len(ops)),
            package_path=str(pkg_dir),
        )

    def _runs_list(self) -> list[_FakeRunSummary]:
        return [
            _FakeRunSummary(run_id=pkg.run_id, package_path=pkg.package_path)
            for pkg in self._packages.values()
        ]

    def _runs_load(self, run_id: str) -> _FakeRunPackage:
        if run_id not in self._packages:
            raise KeyError(f"Run package not found: {run_id}")
        return self._packages[run_id]

    def get_library_version(self) -> str:
        """Return a deterministic library version string."""
        return "1.0.0-fake"

    def shutdown(self, *, timeout_s: float = 5.0) -> None:
        """No-op shutdown."""
        _ = timeout_s


def _make_config(tmp_path: Path) -> HarnessConfig:
    """Build a HarnessConfig rooted in ``tmp_path``."""
    return HarnessConfig(
        game_root=tmp_path / "game",
        game_python=tmp_path / "python.exe",
        storage_root=tmp_path,
        window_title="Favur 2048",
        launch_timeout_s=5.0,
        teardown_budget_s=2.0,
        platform="windows",
    )


@contextlib.contextmanager
def _fake_launch_game(*_args: Any, **_kwargs: Any) -> Iterator[SimpleNamespace]:
    """Context manager yielding a dummy GameProcess stand-in."""
    yield SimpleNamespace(
        pid=12345,
        mode=LaunchMode.PLAIN,
        mcp_port=None,
        ttic_token="tok",
        alive=lambda: False,
    )


def _extract_run_id(stdout: str) -> str:
    """Extract the printed ``RUN_ID=<id>`` value from script stdout."""
    match = RUN_ID_LINE_RE.search(stdout)
    assert match is not None, f"Expected RUN_ID=<id> line in stdout, got:\n{stdout}"
    return match.group("run_id")


def _patch_standard_clip(
    monkeypatch: pytest.MonkeyPatch,
    module: Any,
    tmp_path: Path,
    fake_turn: _SmokeFakeTurn,
) -> list[int]:
    """Patch harness seams on a standard single-run clip module and capture exit codes."""
    config = _make_config(tmp_path)
    exit_codes: list[int] = []

    monkeypatch.setattr(module, "load_config", lambda **_kw: config)
    monkeypatch.setattr(module, "ensure_game_env", lambda _cfg: None)
    monkeypatch.setattr(module, "launch_game", _fake_launch_game)
    monkeypatch.setattr(module, "attach_game", lambda _turn, _proc, **_kw: "sess_win_01")
    monkeypatch.setattr(module, "bounded_teardown", lambda *_a, **_kw: None)
    if hasattr(module, "ttic_prepare"):
        monkeypatch.setattr(
            module,
            "ttic_prepare",
            lambda _turn, *, session_id: SimpleNamespace(
                session_id=session_id, url="ws://127.0.0.1:0", token="tok"
            ),
        )
    if hasattr(module, "bind_instrument"):
        monkeypatch.setattr(
            module,
            "bind_instrument",
            lambda _turn, _sid, *, instrument_id, **_kw: SimpleNamespace(
                instrument_id=instrument_id
            ),
        )

    orig_run_script = module.run_script

    def _wrapped_run_script(*args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("turn_factory", lambda **_kw: fake_turn)
        kwargs.setdefault("exit", exit_codes.append)
        return orig_run_script(*args, **kwargs)

    monkeypatch.setattr(module, "run_script", _wrapped_run_script)
    return exit_codes


def test_clip_01_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 01 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    exit_codes = _patch_standard_clip(monkeypatch, clip_01_blackbox, tmp_path, fake_turn)

    # Act
    clip_01_blackbox.main(["--platform", "windows"])

    # Assert
    captured = capsys.readouterr()
    assert exit_codes == [
        0
    ], f"Expected exit 0, got {exit_codes!r}; stdout:\n{captured.out}\nstderr:\n{captured.err}"
    run_id = _extract_run_id(captured.out)
    loaded = fake_turn.runs.load(run_id)
    assert loaded.run_id == run_id


def test_clip_02_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 02 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    exit_codes = _patch_standard_clip(monkeypatch, clip_02_ttic_setup, tmp_path, fake_turn)

    # Act
    clip_02_ttic_setup.main(["--platform", "windows"])

    # Assert
    captured = capsys.readouterr()
    assert exit_codes == [
        0
    ], f"Expected exit 0, got {exit_codes!r}; stdout:\n{captured.out}\nstderr:\n{captured.err}"
    run_id = _extract_run_id(captured.out)
    loaded = fake_turn.runs.load(run_id)
    assert loaded.run_id == run_id


def test_clip_03_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 03 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    exit_codes = _patch_standard_clip(monkeypatch, clip_03_mcp_setup, tmp_path, fake_turn)

    # Act
    clip_03_mcp_setup.main(["--platform", "windows"])

    # Assert
    stdout = capsys.readouterr().out
    run_id = _extract_run_id(stdout)
    loaded = fake_turn.runs.load(run_id)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert loaded.run_id == run_id


def test_clip_04_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 04 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    exit_codes = _patch_standard_clip(monkeypatch, clip_04_achievement, tmp_path, fake_turn)

    # Act
    clip_04_achievement.main(["--platform", "windows"])

    # Assert
    stdout = capsys.readouterr().out
    run_id = _extract_run_id(stdout)
    loaded = fake_turn.runs.load(run_id)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert loaded.run_id == run_id


def test_clip_05_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 05 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    exit_codes = _patch_standard_clip(monkeypatch, clip_05_twist, tmp_path, fake_turn)

    # Act
    clip_05_twist.main(["--platform", "windows"])

    # Assert
    stdout = capsys.readouterr().out
    run_id = _extract_run_id(stdout)
    loaded = fake_turn.runs.load(run_id)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert loaded.run_id == run_id


def test_clip_06_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 06 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    exit_codes = _patch_standard_clip(monkeypatch, clip_06_undo_gameover, tmp_path, fake_turn)

    # Act
    clip_06_undo_gameover.main(["--platform", "windows"])

    # Assert
    stdout = capsys.readouterr().out
    run_id = _extract_run_id(stdout)
    loaded = fake_turn.runs.load(run_id)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert loaded.run_id == run_id


def test_clip_07_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 07 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    exit_codes = _patch_standard_clip(monkeypatch, clip_07_package_tour, tmp_path, fake_turn)

    # Act
    clip_07_package_tour.main(["--platform", "windows"])

    # Assert
    stdout = capsys.readouterr().out
    run_id = _extract_run_id(stdout)
    loaded = fake_turn.runs.load(run_id)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert loaded.run_id == run_id


def test_clip_08_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clip 08 records stage runs in packages and prints resolvable run IDs with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    config = _make_config(tmp_path)
    exit_codes: list[int] = []
    buf = io.StringIO()
    stage_counter = {"n": 0}

    def _run_regression(turn: Any, session_id: str, **_kwargs: Any) -> Any:
        stage_counter["n"] += 1
        builder = turn.interact(session_id)
        builder.observe.screenshot(label="start")
        res = turn.execute(builder.run())
        if stage_counter["n"] == 1:
            return SimpleNamespace(
                run_id=res.run_id, passed=True, status="passed", frames_captured=1
            )
        return SimpleNamespace(run_id=res.run_id, passed=False, status="failed", frames_captured=1)

    @contextlib.contextmanager
    def _fake_prepare_build(_cfg: Any, build_name: str, **_kw: Any) -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(
            name=build_name,
            build_id=build_name,
            root=tmp_path / build_name,
            patch_sha256="abc",
            config=config,
        )

    collaborators = clip_08_regression.StageCollaborators(
        prepare_build=_fake_prepare_build,
        launch_game=_fake_launch_game,
        attach_game=lambda _turn, _proc, **_kw: "sess_08",
        bind_instrument=lambda _turn, _sid, *, instrument_id, **_kw: SimpleNamespace(
            instrument_id=instrument_id
        ),
        load_module=lambda _path: SimpleNamespace(
            run_regression=_run_regression,
            check_expectations=lambda _res: (
                None
                if stage_counter["n"] == 1
                else (_ for _ in ()).throw(AssertionError("double_merge mismatch"))
            ),
        ),
        teardown=lambda *_a, **_kw: None,
        now=lambda: "2026-12-23T00:00:00Z",
    )
    monkeypatch.setattr(clip_08_regression, "load_config", lambda **_kw: config)

    # Act
    clip_08_regression.main(
        ["--platform", "windows"],
        collaborators=collaborators,
        turn_factory=lambda **_kw: fake_turn,
        run_git=lambda *_a, **_kw: (0, "", ""),
        exit_fn=exit_codes.append,
        stdout=buf,
    )

    # Assert
    stdout = buf.getvalue()
    parent_id = _extract_run_id(stdout)
    stage_ids = STAGE_RUN_ID_RE.findall(stdout)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert parent_id.startswith("run_")
    assert len(stage_ids) == 2, f"Expected 2 stage run IDs, got {stage_ids!r}"
    for stage_id in stage_ids:
        assert fake_turn.runs.load(stage_id).run_id == stage_id


def test_clip_09_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clip 09 records replay runs in packages and prints resolvable run IDs with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    source_run_id = "run_0000000000000001"
    fake_turn.register_package(source_run_id)
    config = _make_config(tmp_path)
    source_index = tmp_path / "regression-sources.json"
    source_index.write_text(
        f'{{"scenarios": {{"double_merge": {{"run_id": "{source_run_id}"}}}}}}\n',
        encoding="utf-8",
    )
    exit_codes: list[int] = []
    buf = io.StringIO()
    stage_counter = {"n": 0}

    def _replay_run(turn: Any, _source_id: str, session_id: str) -> Any:
        stage_counter["n"] += 1
        builder = turn.interact(session_id)
        builder.observe.screenshot(label="start")
        res = turn.execute(builder.run())
        return SimpleNamespace(
            replay_run_id=res.run_id,
            run_id=res.run_id,
            status="completed",
            frames_captured=1,
            steps=[],
        )

    def _compare_payloads(_src_pkg: Any, _rep_pkg: Any, **_kw: Any) -> SimpleNamespace:
        if stage_counter["n"] == 1:
            return SimpleNamespace(
                equal=True,
                matched=True,
                diffs=(),
                differences=(),
                divergences=(),
                to_dict=lambda: {"equal": True, "divergences": []},
            )
        diff = SimpleNamespace(path="/score", pointer="/score", expected=8, actual=16)
        return SimpleNamespace(
            equal=False,
            matched=False,
            diffs=(diff,),
            differences=(diff,),
            divergences=(diff,),
            to_dict=lambda: {
                "equal": False,
                "divergences": [{"pointer": "/score", "expected": 8, "actual": 16}],
            },
        )

    @contextlib.contextmanager
    def _fake_prepare_build(_cfg: Any, build_name: str, **_kw: Any) -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(
            name=build_name,
            build_id=build_name,
            root=tmp_path / build_name,
            patch_sha256="abc",
            config=config,
        )

    collaborators = clip_09_replay_drift.StageCollaborators(
        prepare_build=_fake_prepare_build,
        launch_game=_fake_launch_game,
        attach_game=lambda _turn, _proc, **_kw: "sess_09",
        bind_instrument=lambda _turn, _sid, *, instrument_id, **_kw: SimpleNamespace(
            instrument_id=instrument_id
        ),
        teardown=lambda *_a, **_kw: None,
        now=lambda: "2026-12-23T00:00:00Z",
        load_package=lambda turn, run_id: turn.runs.load(run_id),
        replay_run=_replay_run,
        compare_runs=lambda _turn, _src, _rep: SimpleNamespace(
            equivalent=True,
            matched=True,
            diffs=(),
            differences=(),
        ),
        compare_payloads=_compare_payloads,
    )
    monkeypatch.setattr(clip_09_replay_drift, "load_config", lambda **_kw: config)
    monkeypatch.setattr(clip_09_replay_drift, "ensure_game_env", lambda _cfg: None)

    # Act
    clip_09_replay_drift.main(
        ["--platform", "windows", "--source-run", source_run_id],
        collaborators=collaborators,
        turn_factory=lambda **_kw: fake_turn,
        run_git=lambda *_a, **_kw: (0, "", ""),
        exit_fn=exit_codes.append,
        stdout=buf,
    )

    # Assert
    stdout = buf.getvalue()
    parent_id = _extract_run_id(stdout)
    stage_ids = STAGE_RUN_ID_RE.findall(stdout)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert parent_id.startswith("run_")
    assert len(stage_ids) == 2, f"Expected 2 stage run IDs, got {stage_ids!r}"
    for stage_id in stage_ids:
        assert fake_turn.runs.load(stage_id).run_id == stage_id


def test_clip_10_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Clip 10 records child packages and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    shared_packages: dict[str, _FakeRunPackage] = {}
    root_turn = _SmokeFakeTurn(tmp_path, shared_packages=shared_packages)
    config = _make_config(tmp_path)
    exit_codes: list[int] = []

    turn_idx = {"n": 0}

    def _turn_factory(*, storage_root: Path | str) -> _SmokeFakeTurn:
        idx = turn_idx["n"]
        turn_idx["n"] += 1
        t = _SmokeFakeTurn(Path(storage_root), shared_packages=shared_packages)
        t._run_counter = idx * 10
        t.window.bounds = lambda _sid, _x=idx * 760: {"x": _x, "y": 40, "width": 700, "height": 800}
        return t

    monkeypatch.setattr(clip_10_concurrency, "load_config", lambda **_kw: config)
    monkeypatch.setattr(clip_10_concurrency, "ensure_game_env", lambda _cfg: None)
    monkeypatch.setattr(clip_10_concurrency, "launch_game", _fake_launch_game)
    monkeypatch.setattr(clip_10_concurrency, "attach_game", lambda _turn, _proc, **_kw: "sess_10")
    monkeypatch.setattr(
        clip_10_concurrency,
        "bounded_teardown",
        lambda *_a, **_kw: SimpleNamespace(leftover_pids=(), leftover_sessions=(), errors=()),
    )
    monkeypatch.setattr(clip_10_concurrency, "_default_turn_factory", _turn_factory)

    orig_run_script = clip_10_concurrency.run_script

    def _wrapped_run_script(*args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("turn_factory", lambda **_kw: root_turn)
        kwargs.setdefault("exit", exit_codes.append)
        return orig_run_script(*args, **kwargs)

    monkeypatch.setattr(clip_10_concurrency, "run_script", _wrapped_run_script)

    # Act
    clip_10_concurrency.main(["--platform", "windows", "--hold-ms", "0"])

    # Assert
    captured = capsys.readouterr()
    assert exit_codes == [
        0
    ], f"Expected exit 0, got {exit_codes!r}; stdout:\n{captured.out}\nstderr:\n{captured.err}"
    parent_id = _extract_run_id(captured.out)
    assert parent_id.startswith("run_")
    assert (
        len(shared_packages) >= 2
    ), f"Expected child run packages recorded, got {list(shared_packages)!r}"
    for child_id in shared_packages:
        assert root_turn.runs.load(child_id).run_id == child_id


def test_clip_11_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
) -> None:
    """Clip 11 records its run in a package and prints a resolvable RUN_ID with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    builder = fake_turn.interact("sess_11")
    builder.observe.screenshot(label="start")
    seq_res = fake_turn.execute(builder.run())
    run_id = seq_res.run_id
    webp_path = tmp_path / "replay.webp"
    poster_path = tmp_path / "poster.png"
    webp_path.write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
    poster_path.write_bytes(_make_png_bytes((10, 20, 30), (32, 32)))
    replay = ReplayRecord(webp=str(webp_path), poster=str(poster_path), bytes=12, frames=2)
    outcome = GameOutcome(
        status="completed",
        exit_code=0,
        moves=12,
        final_score=128,
        max_tile=64,
        run_ids=(run_id,),
        halt=None,
        stop_reason="game_over",
        terminal_label="terminal",
        terminal_path=None,
        terminal_run_id=run_id,
        game_json=str(tmp_path / "game.json"),
    )
    exit_codes: list[int] = []
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf):
        clip_11_autoplayer.main(
            ["--platform", "windows"],
            player_factory=lambda _seed, _settle, _force: SimpleNamespace(play=lambda: outcome),
            replay_fn=lambda _game_json, _turn: replay,
            exit_fn=exit_codes.append,
            stdout=buf,
            storage_root=tmp_path,
        )

    # Assert
    stdout = buf.getvalue()
    printed_run_id = _extract_run_id(stdout)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert printed_run_id == run_id
    assert fake_turn.runs.load(printed_run_id).run_id == printed_run_id


def test_clip_12_records_package_and_prints_resolvable_run_id(
    tmp_path: Path,
) -> None:
    """Clip 12 records both stage runs in packages and prints resolvable run IDs with the fake facade."""
    # Arrange
    fake_turn = _SmokeFakeTurn(tmp_path)
    stage_runs: dict[str, str] = {}
    for stage in ("expectimax", "baseline"):
        builder = fake_turn.interact(f"sess_12_{stage}")
        builder.observe.screenshot(label="start")
        res = fake_turn.execute(builder.run())
        stage_runs[stage] = res.run_id

    def _game_runner(stage: str, seed: int, _force: str | None, _max_moves: int | None) -> Any:
        rid = stage_runs[stage]
        pkg_path = str(tmp_path / "runs" / rid)
        return SimpleNamespace(
            stage=stage,
            run_id=rid,
            package_path=pkg_path,
            status="passed",
            exit_code=0,
            failure=None,
            frame_count=2,
            score=512 if stage == "expectimax" else 64,
            max_tile=128 if stage == "expectimax" else 32,
            moves=20,
            game_json=str(tmp_path / f"{stage}_game.json"),
            seed=seed,
            started_utc="2026-12-23T00:00:00Z",
            finished_utc="2026-12-23T00:00:02Z",
        )

    exit_codes: list[int] = []
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf):
        clip_12_head_to_head.main(
            ["--platform", "windows"],
            game_runner=_game_runner,
            exit_fn=exit_codes.append,
            stdout=buf,
            storage_root=tmp_path,
        )

    # Assert
    stdout = buf.getvalue()
    parent_id = _extract_run_id(stdout)
    assert exit_codes == [0], f"Expected exit 0, got {exit_codes!r}; stdout:\n{stdout}"
    assert parent_id.startswith("run_")
    for stage, rid in stage_runs.items():
        assert rid in stdout, f"Expected {stage} run_id {rid} in stdout:\n{stdout}"
        assert fake_turn.runs.load(rid).run_id == rid
