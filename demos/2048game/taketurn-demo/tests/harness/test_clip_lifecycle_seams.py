"""Headless lifecycle seam tests for GR-ace8aea2.3.4 (Clip 11 and Clip 12)."""

from __future__ import annotations

import ast
import io
import logging
import re
import types
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from autoplayer.player import GameOutcome
from scripts import clip_11_autoplayer, clip_12_head_to_head


class _LifecycleTurn:
    """Fake TakeTurn facade recording shutdown and session/replay activity."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.shutdown_count = 0
        self.sessions = types.SimpleNamespace(close=self._close_session, list=list)
        self.runs = types.SimpleNamespace(
            list=list,
            export_animation=self._export_animation,
        )

    def _close_session(self, session_id: str) -> None:
        self.events.append(f"session_close:{session_id}")

    def _export_animation(self, *args: Any, **kwargs: Any) -> Any:
        if self.shutdown_count > 0:
            raise RuntimeError("export_animation called after TakeTurn.shutdown()")
        self.events.append("export_animation")
        return types.SimpleNamespace(output_path="replay.webp")

    def shutdown(self, **_kwargs: Any) -> None:
        self.shutdown_count += 1
        self.events.append("shutdown")


def _make_outcome(game_json: str, run_id: str = "run_test_0001") -> GameOutcome:
    return GameOutcome(
        status="completed",
        exit_code=0,
        stop_reason="game_over",
        moves=1,
        final_score=4,
        max_tile=4,
        game_json=game_json,
        run_ids=(run_id,),
        terminal_run_id=run_id,
    )


def _seed_package(storage_root: Path, run_id: str) -> Path:
    pkg = storage_root / "runs" / run_id
    (pkg / "frames").mkdir(parents=True, exist_ok=True)
    (pkg / "frames" / "frame.png").write_bytes(b"\x89PNG")
    return pkg


def test_clip11_no_shutdown_before_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clip 11 must not call TakeTurn.shutdown() before assemble_replay runs."""
    events: list[str] = []
    turn = _LifecycleTurn(events)
    storage_root = tmp_path / "storage"
    _seed_package(storage_root, "run_c11_0001")
    webp_path = tmp_path / "replay.webp"
    webp_path.write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
    game_json = str(tmp_path / "game.json")
    Path(game_json).write_text("{}", encoding="utf-8")

    @contextmanager
    def fake_launch(*args: Any, **kwargs: Any) -> Any:
        proc = types.SimpleNamespace(pid=1234, reap=lambda timeout=5.0: True, alive=lambda: False)
        yield proc

    class _FakePlayer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def play(self) -> GameOutcome:
            events.append("play")
            return _make_outcome(game_json, "run_c11_0001")

    monkeypatch.setattr(clip_11_autoplayer, "GAMES_DIR", tmp_path / "games")
    monkeypatch.setattr(clip_11_autoplayer, "launch_game", fake_launch)
    monkeypatch.setattr(clip_11_autoplayer, "attach_game", lambda _t, _p: "sess-1")
    monkeypatch.setattr(clip_11_autoplayer, "bind_instrument", lambda *_a, **_kw: None)
    monkeypatch.setattr(clip_11_autoplayer, "ClosedLoopPlayer", _FakePlayer)

    def fake_replay(gjson: str, t: Any) -> Any:
        assert t is turn
        assert turn.shutdown_count == 0, "shutdown() was called before replay"
        events.append("replay")
        return types.SimpleNamespace(
            webp=str(webp_path),
            preset="demo-preview",
            frame_count=3,
            byte_size=webp_path.stat().st_size,
        )

    exit_codes: list[int] = []
    clip_11_autoplayer.main(
        argv=["--seed", "42"],
        replay_fn=fake_replay,
        ensure_env_fn=lambda _cfg: None,
        exit_fn=exit_codes.append,
        stdout=io.StringIO(),
        storage_root=storage_root,
        turn_factory=lambda **kw: turn,
    )

    assert exit_codes == [0]
    assert "replay" in events
    assert "shutdown" in events
    assert events.index("replay") < events.index("shutdown")
    assert turn.shutdown_count >= 1


def test_clip12_no_shutdown_before_stage2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clip 12 must not call TakeTurn.shutdown() during Stage 1 before Stage 2 runs."""
    events: list[str] = []
    turn = _LifecycleTurn(events)
    storage_root = tmp_path / "storage"
    _seed_package(storage_root, "run_expectimax")
    _seed_package(storage_root, "run_baseline")
    stage_idx = [0]

    @contextmanager
    def fake_launch(*args: Any, **kwargs: Any) -> Any:
        proc = types.SimpleNamespace(pid=1234, reap=lambda timeout=5.0: True, alive=lambda: False)
        yield proc

    class _FakePlayer:
        def __init__(self, _turn: Any, _sid: str, policy: Any, **kwargs: Any) -> None:
            self.stage = "expectimax" if stage_idx[0] == 0 else "baseline"
            stage_idx[0] += 1

        def play(self) -> GameOutcome:
            assert turn.shutdown_count == 0, f"shutdown() called before stage {self.stage}"
            events.append(f"stage:{self.stage}")
            score = 100 if self.stage == "expectimax" else 20
            return GameOutcome(
                status="completed",
                exit_code=0,
                stop_reason="game_over",
                moves=2,
                final_score=score,
                max_tile=16,
                game_json=str(tmp_path / f"{self.stage}.json"),
                run_ids=(f"run_{self.stage}",),
                terminal_run_id=f"run_{self.stage}",
            )

    monkeypatch.setattr(clip_12_head_to_head, "GAMES_DIR", tmp_path / "games")
    monkeypatch.setattr(clip_12_head_to_head, "launch_game", fake_launch)
    monkeypatch.setattr(clip_12_head_to_head, "attach_game", lambda _t, _p: "sess-1")
    monkeypatch.setattr(clip_12_head_to_head, "bind_instrument", lambda *_a, **_kw: None)
    monkeypatch.setattr(clip_12_head_to_head, "ClosedLoopPlayer", _FakePlayer)

    exit_codes: list[int] = []
    clip_12_head_to_head.main(
        argv=["--seed", "42"],
        ensure_env_fn=lambda _cfg: None,
        exit_fn=exit_codes.append,
        stdout=io.StringIO(),
        storage_root=storage_root,
        turn_factory=lambda **kw: turn,
    )

    assert exit_codes == [0]
    assert "stage:expectimax" in events
    assert "stage:baseline" in events
    assert "shutdown" in events
    assert events.index("stage:expectimax") < events.index("stage:baseline")
    assert events.index("stage:baseline") < events.index("shutdown")
    assert turn.shutdown_count >= 1


def test_clip11_12_output_dirs_use_unique_nonce(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two back-to-back Clip 11 runs in the same second get distinct nonced directories."""
    seen_dirs: list[Path] = []
    storage_root = tmp_path / "storage"
    _seed_package(storage_root, "run_nonce_0001")
    webp_path = tmp_path / "replay.webp"
    webp_path.write_bytes(b"RIFF\x00\x00\x00\x00WEBP")

    class _FixedDatetime:
        @classmethod
        def now(cls, tz: Any = None) -> Any:
            return types.SimpleNamespace(strftime=lambda _fmt: "20260101T000000Z")

    monkeypatch.setattr(clip_11_autoplayer, "datetime", _FixedDatetime)
    monkeypatch.setattr(clip_11_autoplayer, "GAMES_DIR", tmp_path / "games")

    @contextmanager
    def fake_launch(*args: Any, **kwargs: Any) -> Any:
        proc = types.SimpleNamespace(pid=1234, reap=lambda timeout=5.0: True, alive=lambda: False)
        yield proc

    class _RecordingCapture:
        def __init__(self, game_dir: Path, **kwargs: Any) -> None:
            seen_dirs.append(Path(game_dir))

    class _FakePlayer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def play(self) -> GameOutcome:
            return _make_outcome(str(seen_dirs[-1] / "game.json"), "run_nonce_0001")

    monkeypatch.setattr(clip_11_autoplayer, "launch_game", fake_launch)
    monkeypatch.setattr(clip_11_autoplayer, "attach_game", lambda _t, _p: "sess-1")
    monkeypatch.setattr(clip_11_autoplayer, "bind_instrument", lambda *_a, **_kw: None)
    monkeypatch.setattr(clip_11_autoplayer, "GameCapture", _RecordingCapture)
    monkeypatch.setattr(clip_11_autoplayer, "ClosedLoopPlayer", _FakePlayer)

    def fake_replay(gjson: str, _t: Any) -> Any:
        return types.SimpleNamespace(
            webp=str(webp_path),
            preset="demo-preview",
            frame_count=3,
            byte_size=webp_path.stat().st_size,
        )

    for _ in range(2):
        turn = _LifecycleTurn([])
        clip_11_autoplayer.main(
            argv=["--seed", "42"],
            replay_fn=fake_replay,
            ensure_env_fn=lambda _cfg: None,
            exit_fn=lambda _c: None,
            stdout=io.StringIO(),
            storage_root=storage_root,
            turn_factory=lambda _t=turn, **kw: _t,
        )

    assert len(seen_dirs) == 2
    assert seen_dirs[0] != seen_dirs[1]
    assert re.search(r"-[0-9a-f]{8}$", seen_dirs[0].name)
    assert re.search(r"-[0-9a-f]{8}$", seen_dirs[1].name)


def test_clip11_12_no_silent_except_pass() -> None:
    """AST scan: neither clip_11_autoplayer.py nor clip_12_head_to_head.py has except Exception: pass."""
    for mod in (clip_11_autoplayer, clip_12_head_to_head):
        path = Path(mod.__file__)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                is_bare_or_exc = node.type is None or (
                    isinstance(node.type, ast.Name) and node.type.id == "Exception"
                )
                is_pass_only = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                assert not (is_bare_or_exc and is_pass_only), (
                    f"{path.name}:{node.lineno} has silent except-pass"
                )


def test_clip11_12_teardown_failure_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If bounded_teardown raises in finally, Clip 12 logs a warning instead of swallowing silently."""
    turn = _LifecycleTurn([])
    cfg = clip_12_head_to_head.load_config(storage_root=tmp_path / "storage")

    def boom_teardown(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("boom teardown")

    @contextmanager
    def fake_launch(*args: Any, **kwargs: Any) -> Any:
        proc = types.SimpleNamespace(pid=1234, reap=lambda timeout=5.0: True, alive=lambda: False)
        yield proc

    monkeypatch.setattr(clip_12_head_to_head, "launch_game", fake_launch)
    monkeypatch.setattr(clip_12_head_to_head, "attach_game", lambda _t, _p: "sess-1")
    monkeypatch.setattr(
        clip_12_head_to_head,
        "bind_instrument",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("stage boom")),
    )
    monkeypatch.setattr(clip_12_head_to_head, "bounded_teardown", boom_teardown)

    with caplog.at_level(logging.WARNING):
        outcome = clip_12_head_to_head._play_stage(
            "expectimax",
            42,
            100,
            cfg,
            turn,
            force_failure_value=None,
            max_moves=1,
            game_dir=tmp_path / "g",
        )

    assert outcome.status == "failed"
    assert any("boom teardown" in rec.getMessage() for rec in caplog.records)
