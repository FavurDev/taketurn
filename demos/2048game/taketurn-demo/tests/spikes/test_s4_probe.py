"""Phase 1 Sprint 2 Task 7 red-phase headless TTIC probe suite (stub facade)."""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path
from typing import ClassVar

import pytest

import spikes.s4_ttic_probe as probe


SENTINEL = "tok-sentinel-123"
MAX_STILL = 300 * 1024


class _Endpoint:
    def __init__(self, token: str = SENTINEL) -> None:
        self.url = "ws://127.0.0.1:0"
        self._token = token

    def reveal_token(self) -> str:
        return self._token


class _Result:
    def __init__(self, structured: dict | None = None, code: int | None = None) -> None:
        self.structured = structured or {}
        self.content = [type("C", (), {"text": json.dumps(self.structured)})()]
        self.code = code


class _Instrument:
    def __init__(self, **over: object) -> None:
        self._over: dict = dict(over)
        self.shutdown_calls = 0

    def start_ttic_listener(self, **kw: object) -> object:
        class H:
            def stop(self) -> None:
                pass

        return H()

    def ttic_endpoint(self, session_id: str) -> _Endpoint:
        return _Endpoint()

    def await_ttic(self, session_id: str, timeout_ms: int = 0) -> object:
        if self._over.get("await_timeout"):
            raise TimeoutError("no registration")
        return type("H", (), {"protocol_version": 1})()

    def call(
        self, session_id: str, name: str, arguments: dict | None = None, timeout_ms: int = 0
    ) -> _Result:
        if name == "spike.whoami":
            return _Result({"is_main_thread": True})
        if name == "spike.stall":
            if self._over.get("stall_success"):
                return _Result({"ok": True}, code=0)
            return _Result({"error_code": -32001}, code=-32001)
        return _Result({})

    def detach(self, session_id: str) -> object:
        return None


class _Sessions:
    def create(self, target: object) -> str:
        key = target.target_key() if callable(getattr(target, "target_key", None)) else None
        assert isinstance(key, str) and key.strip(), "target_key() must return non-empty str"
        caps = (
            target.required_capabilities()
            if callable(getattr(target, "required_capabilities", None))
            else None
        )
        assert caps is not None, "required_capabilities() must be callable"
        return "sess-1"


class _StubTurn:
    def __init__(self, **over: object) -> None:
        self.instrument = _Instrument(**over)
        self.sessions = _Sessions()
        self.shutdown_calls = 0

    def shutdown(self, timeout_s: int = 5) -> None:
        self.shutdown_calls += 1

    def interact(self) -> object:
        raise AssertionError("interact stubbed via run_spike collaborators")


class _StubGameProcess:
    instances: ClassVar[list] = []

    def __init__(self, **kw: object) -> None:
        self.kw = kw
        self.extra_env = dict(kw.get("extra_env", {}))
        self.stopped = 0
        _StubGameProcess.instances.append(self)

    def stdout_line(self, pattern: str, timeout_s: float) -> str:
        return "listening\n"

    def stop(self) -> None:
        self.stopped += 1


@pytest.fixture(autouse=True)
def _reset_stub_game_process_instances() -> Iterator[None]:
    _StubGameProcess.instances.clear()
    yield
    _StubGameProcess.instances.clear()


def _run(stub: _StubTurn, tmp_path: Path, **over: object) -> tuple[int, dict, Path, Path]:
    captured: dict = {}
    transcript = tmp_path / "s4_transcript.json"
    still = tmp_path / "s4-post-detach.png"
    mode = over.pop("assert_mode", True)

    def evidence_writer(path: object, record: dict) -> Path:
        captured.update(record)
        Path(str(path)).write_text(json.dumps(record), encoding="utf-8")
        return Path(str(path))

    code = probe.run_spike(
        assert_mode=mode,
        turn_factory=lambda **kw: stub,
        game_process_factory=lambda **kw: _StubGameProcess(**kw),
        screenshot_loader=lambda p: None,
        evidence_writer=evidence_writer,
        still_exporter=lambda **kw: 10,
        transcript_path=transcript,
        still_path=still,
        bridge_script="bridge.py",
        bridge_interpreter="python",
        storage_root=".taketurn",
        window_title="Favur 2048",
        register_timeout_ms=1000,
        stall_ms=3000,
        stall_budget_ms=2500,
        shutdown_timeout_s=5,
        **over,
    )
    return int(code), captured, transcript, still


def test_assert_pass_path_exits_zero_and_writes_all_transcript_fields(tmp_path: Path) -> None:
    # Arrange
    stub = _StubTurn()
    # Act
    code, rec, _, _ = _run(stub, tmp_path)
    # Assert
    assert code == 0
    assert "registration" in rec
    assert rec["whoami"]["is_main_thread"] is True
    assert rec["stall"]["error_code"] == -32001
    assert isinstance(rec["stall"]["elapsed_ms"], (int, float))
    assert rec["detach"]["confirmed"] is True
    assert "run_id" in rec["post_detach"]
    assert "board_delta_ratio" in rec["post_detach"]
    assert _StubGameProcess.instances[-1].stopped == 1


def test_transcript_token_is_redacted_and_raw_token_never_appears(tmp_path: Path) -> None:
    # Arrange
    stub = _StubTurn()
    # Act
    _, rec, transcript, _ = _run(stub, tmp_path)
    # Assert
    assert rec["endpoint"]["token"] == "<redacted>"
    assert SENTINEL not in transcript.read_text(encoding="utf-8")
    assert _StubGameProcess.instances[-1].extra_env.get("TAKETURN_TTIC_TOKEN") == SENTINEL


def test_stall_success_instead_of_timeout_exits_nonzero_but_still_writes_transcript(
    tmp_path: Path,
) -> None:
    # Arrange
    stub = _StubTurn(stall_success=True)
    # Act
    code, rec, transcript, _ = _run(stub, tmp_path)
    # Assert
    assert code != 0
    assert transcript.exists()
    assert rec["stall"]["error_code"] != -32001
    assert _StubGameProcess.instances[-1].stopped == 1


def test_registration_timeout_raises_sp_e11_and_reaps_bridge(tmp_path: Path) -> None:
    # Arrange
    stub = _StubTurn(await_timeout=True)
    before = len(_StubGameProcess.instances)
    # Act
    with pytest.raises(probe.RegistrationTimeoutError) as ei:
        _run(stub, tmp_path)
    # Assert
    assert ei.value.spike_code == "SP-E11"
    assert _StubGameProcess.instances[before].stopped == 1
    assert stub.shutdown_calls == 1


def test_still_export_over_300kb_is_shrunk_under_the_ceiling(tmp_path: Path) -> None:
    # Arrange
    still = tmp_path / "still.png"
    # Act
    size = probe.export_still_under_max(image=object(), out_path=still, max_bytes=MAX_STILL)
    # Assert
    assert size <= MAX_STILL
    assert still.exists() and still.stat().st_size <= MAX_STILL


def test_still_export_raises_when_it_cannot_get_under_the_ceiling(tmp_path: Path) -> None:
    # Arrange
    still = tmp_path / "still.png"
    # Act
    with pytest.raises(RuntimeError):
        probe.export_still_under_max(image=None, out_path=still, max_bytes=0)
    # Assert
    assert not still.exists() or still.stat().st_size <= 0


def test_still_export_none_image_writes_placeholder_without_raising(tmp_path: Path) -> None:
    # Arrange
    still = tmp_path / "still-none.png"
    # Act
    size = probe.export_still_under_max(image=None, out_path=still, max_bytes=MAX_STILL)
    # Assert
    assert size <= MAX_STILL
    assert still.exists() and still.stat().st_size == size


def test_run_spike_with_none_screenshots_still_writes_transcript_with_still_outcome(
    tmp_path: Path,
) -> None:
    # Arrange
    stub = _StubTurn()
    # Act
    code, rec, transcript, _ = _run(stub, tmp_path)
    # Assert
    assert transcript.exists()
    assert rec["still"]["status"] == "exported"
    assert rec["still"]["size_bytes"] == 10


def test_board_delta_unchanged_is_recorded_as_a_failure(tmp_path: Path) -> None:
    # Arrange
    stub = _StubTurn()
    # Act
    code, rec, transcript, _ = _run(stub, tmp_path, board_unchanged=True)
    # Assert
    assert code != 0
    assert transcript.exists()
    assert "board_delta_ratio" in rec["post_detach"]


def test_assert_flag_defaults_to_report_only_mode(tmp_path: Path) -> None:
    # Arrange
    stub = _StubTurn(stall_success=True)
    # Act
    code, _, transcript, _ = _run(stub, tmp_path, assert_mode=False)
    # Assert
    assert code == 0
    assert transcript.exists()


def test_probe_module_imports_only_public_taketurn_plus_stdlib_plus_common() -> None:
    # Arrange
    src = Path(probe.__file__).read_text(encoding="utf-8")
    # Act
    tree = ast.parse(src)
    imports = [
        ast.unparse(n) for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
    ]
    # Assert
    assert "SPIKE" in src
    assert not any("taketurn._" in i or "taketurn.instrument" in i for i in imports)
    assert any("from taketurn import TakeTurn" in i for i in imports)


def test_probe_target_satisfies_real_session_target_protocol() -> None:
    # Arrange
    import asyncio

    from taketurn.session_registry import SessionRegistry
    from taketurn.session_target import SessionTarget

    target = probe.TticProbeTarget(target_key="s4-probe", required_capabilities=[])
    # Act
    key = target.target_key()
    caps = target.required_capabilities()
    exec_result = asyncio.run(target.execute("op", {}))
    asyncio.run(target.release())
    registry = SessionRegistry()
    session_id = registry.create(target)  # type: ignore[arg-type]
    # Assert
    assert isinstance(target, SessionTarget)
    assert key == "s4-probe"
    assert caps == frozenset()
    assert exec_result == {"ok": True}
    assert str(session_id)


def test_parse_args_accepts_assert_flag() -> None:
    # Arrange
    # Act
    on = probe.parse_args(["--assert"])
    off = probe.parse_args([])
    # Assert
    assert on.assert_mode is True
    assert off.assert_mode is False


def test_post_detach_presses_run_between_screenshots_through_facade(tmp_path: Path) -> None:
    # Arrange
    from spikes._common import MIN_ARROW_KEYS

    events: list[str] = []

    class _Window:
        def key(self, name: str) -> None:
            events.append(f"key:{name}")

        def focus_ok(self) -> bool:
            events.append("focus_ok")
            return True

    class _Observe:
        def screenshot(self, label: str = "") -> None:
            events.append(f"shot:{label}")

    class _Builder:
        def __init__(self) -> None:
            self.observe = _Observe()
            self.window = _Window()

        def run(self) -> object:
            events.append("run")
            return type("R", (), {"run_id": "run-42"})()

    class _InteractTurn(_StubTurn):
        def interact(self, *args: object, **kwargs: object) -> _Builder:
            events.append("interact")
            return _Builder()

    stub = _InteractTurn()
    # Act
    code, rec, _, _ = _run(stub, tmp_path)
    # Assert
    assert code == 0
    assert rec["post_detach"]["run_id"] == "run-42"
    assert "interact" in events
    presses = [e for e in events if e.startswith("key:")]
    assert len(presses) >= MIN_ARROW_KEYS
    assert "focus_ok" in events
    before = events.index("shot:before")
    after = events.index("shot:after")
    first_press = events.index(presses[0])
    last_press = events.index(presses[-1])
    assert before < first_press <= last_press < after


def test_resolve_bridge_interpreter_prefers_platform_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    import sys as _sys

    venv = tmp_path / ".venv-spike"
    win = venv / "Scripts" / "python.exe"
    posix = venv / "bin" / "python"
    win.parent.mkdir(parents=True)
    posix.parent.mkdir(parents=True)
    win.write_bytes(b"x")
    posix.write_bytes(b"x")
    # Act / Assert
    monkeypatch.setattr(_sys, "platform", "win32")
    assert probe.resolve_bridge_interpreter(venv) == str(win)
    monkeypatch.setattr(_sys, "platform", "linux")
    assert probe.resolve_bridge_interpreter(venv) == str(posix)


def test_resolve_bridge_interpreter_falls_back_to_existing_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    import sys as _sys

    venv = tmp_path / ".venv-spike"
    posix = venv / "bin" / "python"
    posix.parent.mkdir(parents=True)
    posix.write_bytes(b"x")
    # Act
    monkeypatch.setattr(_sys, "platform", "win32")
    resolved = probe.resolve_bridge_interpreter(venv)
    # Assert
    assert resolved == str(posix)


def test_resolve_bridge_interpreter_raises_when_neither_exists(tmp_path: Path) -> None:
    # Arrange
    venv = tmp_path / ".venv-spike"
    venv.mkdir()
    # Act / Assert
    with pytest.raises(FileNotFoundError, match="no bridge interpreter"):
        probe.resolve_bridge_interpreter(venv)


# --- Phase 1 Sprint 2 Task 7 red-phase still-capture tests (must FAIL pre-fix) ---


def test_coerce_capture_result_passthrough_pil_image(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image as _PILImage

    img = _PILImage.new("RGB", (4, 4))
    out_path = tmp_path / "out.png"
    # Act
    result = probe._coerce_capture_result(img, out_path)
    # Assert
    assert result is img


def test_coerce_capture_result_resolves_mapping_image_key(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image as _PILImage

    existing = tmp_path / "existing.png"
    _PILImage.new("RGB", (4, 4)).save(str(existing), format="PNG")
    payload = {"image_ref": str(existing)}
    # Act
    result = probe._coerce_capture_result(payload, tmp_path / "out.png")
    # Assert
    assert result == str(existing)


def test_coerce_capture_result_returns_none_for_empty_payload(tmp_path: Path) -> None:
    # Arrange
    payload: dict = {}
    out_path = tmp_path / "out.png"
    # Act
    result = probe._coerce_capture_result(payload, out_path)
    # Assert
    assert result is None


def test_coerce_capture_result_handles_bytes_payload(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image as _PILImage

    src = tmp_path / "src.png"
    _PILImage.new("RGB", (4, 4)).save(str(src), format="PNG")
    png_bytes = src.read_bytes()
    out_path = tmp_path / "out.png"
    # Act
    result = probe._coerce_capture_result(png_bytes, out_path)
    # Assert
    assert out_path.exists() and out_path.stat().st_size > 0
    assert result is not None


def test_capture_direct_still_returns_none_when_no_verb_callable(tmp_path: Path) -> None:
    # Arrange
    stub = _StubTurn()
    # Act
    result = probe._capture_direct_still(stub, tmp_path / "out.png")
    # Assert
    assert result is None


def test_capture_direct_still_uses_facade_screenshot_verb(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image as _PILImage

    out_path = tmp_path / "out.png"

    class _ShotTurn(_StubTurn):
        def screenshot(self, **kw: object) -> str:
            dest = Path(str(kw.get("out_path", str(out_path))))
            _PILImage.new("RGB", (4, 4)).save(str(dest), format="PNG")
            return str(dest)

    # Act
    result = probe._capture_direct_still(_ShotTurn(), out_path)
    # Assert
    assert result == str(out_path)
    assert out_path.exists()


def test_capture_direct_still_skips_raising_verb_and_tries_next(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image as _PILImage

    img = _PILImage.new("RGB", (4, 4))

    class _FlakyTurn(_StubTurn):
        def screenshot(self, **kw: object) -> object:
            raise RuntimeError("boom")

        def capture(self, **kw: object) -> object:
            return img

    # Act
    result = probe._capture_direct_still(_FlakyTurn(), tmp_path / "out.png")
    # Assert
    assert result is img


def test_resolve_hold_seconds_defaults_to_zero() -> None:
    # Arrange
    env: dict = {}
    # Act
    value = probe._resolve_hold_seconds(env)
    # Assert
    assert value == 0.0


def test_resolve_hold_seconds_parses_positive_and_rejects_negative() -> None:
    # Arrange / Act / Assert
    assert probe._resolve_hold_seconds({"S4_HOLD_SECONDS": "0.25"}) == 0.25
    assert probe._resolve_hold_seconds({"S4_HOLD_SECONDS": "-1"}) == 0.0
    assert probe._resolve_hold_seconds({"S4_HOLD_SECONDS": "abc"}) == 0.0


def test_run_spike_uses_direct_still_when_candidates_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    from PIL import Image as _PILImage

    stub = _StubTurn()
    direct = _PILImage.new("RGB", (4, 4))
    seen: dict = {}
    monkeypatch.setattr(
        probe, "_drive_post_detach_presses", lambda turn, sid: ("run-9", [], direct)
    )

    def fake_exporter(**kw: object) -> int:
        seen["image"] = kw.get("image")
        return 1234

    captured: dict = {}
    transcript = tmp_path / "s4_transcript.json"
    still = tmp_path / "s4-post-detach.png"

    def evidence_writer(path: object, record: dict) -> Path:
        captured.update(record)
        Path(str(path)).write_text(json.dumps(record), encoding="utf-8")
        return Path(str(path))

    # Act
    code = probe.run_spike(
        assert_mode=True,
        turn_factory=lambda **kw: stub,
        game_process_factory=lambda **kw: _StubGameProcess(**kw),
        screenshot_loader=lambda p: None,
        evidence_writer=evidence_writer,
        still_exporter=fake_exporter,
        transcript_path=transcript,
        still_path=still,
        bridge_script="bridge.py",
        bridge_interpreter="python",
        storage_root=".taketurn",
        window_title="Favur 2048",
        register_timeout_ms=1000,
        stall_ms=3000,
        stall_budget_ms=2500,
        shutdown_timeout_s=5,
    )
    # Assert
    assert code == 0
    assert seen["image"] is direct
    assert captured["still"]["status"] == "exported"
    assert captured["still"]["size_bytes"] == 1234
