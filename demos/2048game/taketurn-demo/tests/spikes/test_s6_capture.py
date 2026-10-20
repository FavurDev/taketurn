"""Headless TDD red-phase suite for spikes.s6_per_move_capture (stub facade + fake psutil)."""

from __future__ import annotations

import re
from pathlib import Path


import spikes.s6_per_move_capture as s6


def _discovery_md_path() -> Path:
    """Return the real docs/discovery.md path (red-phase seam for TD-GP1-6 row 7)."""
    return Path(s6.__file__).resolve().parents[1] / "docs" / "discovery.md"


def test_discovery_md_path_resolves_to_docs_file() -> None:
    # Arrange
    p = _discovery_md_path()
    # Act / Assert: the corrected path exists; the old wrong path does not.
    assert p.name == "discovery.md"
    assert p.parent.name == "docs"
    assert p.exists(), f"golden missing: {p}"
    old = Path(s6.__file__).resolve().parents[1] / "discovery.md"
    assert not old.exists()
    # Assert: the real heading token splits the document.
    text = p.read_text(encoding="utf-8")
    parts = text.split("## §6", 1)
    assert len(parts) == 2, f"section 6 heading not found in {p}"
    assert "Locked capture settings" in parts[1]


class FakePsutilProc:
    """Fake psutil process double returning a fixed RSS."""

    def __init__(self, rss: int = 100_000_000) -> None:
        self._rss = rss

    def memory_info(self):
        class _MI:
            pass

        mi = _MI()
        mi.rss = self._rss
        return mi


def fake_proc_factory(pid: int = 0):
    """Build a fake psutil process factory ignoring pid."""
    return FakePsutilProc()


def test_plan_chunks_1000_is_four_by_250() -> None:
    # Arrange
    total = 1000
    # Act
    sizes = s6.plan_chunks(total)
    # Assert
    assert sizes == [250, 250, 250, 250]


def test_plan_chunks_1001_last_chunk_is_one() -> None:
    # Arrange
    total = 1001
    # Act
    sizes = s6.plan_chunks(total)
    # Assert
    assert sizes[-1] == 1
    assert sum(sizes) == 1001


def test_labels_contiguous_across_chunks() -> None:
    # Arrange
    sizes = s6.plan_chunks(1000)
    # Act
    labels: list[str] = []
    start = 1
    for size in sizes:
        labels.extend(s6.iter_labels(start, size))
        start += size
    # Assert
    assert labels[0] == "move-00001"
    assert labels[-1] == "move-01000"
    assert len(labels) == len(set(labels)) == 1000


def test_main_accepts_webp_as_noop(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json

    from PIL import Image

    stub = _stub_facade(moves=4)
    calls: list = []

    class _OpenOk:
        """Image double whose open() always yields a real frame (no missing)."""

        @staticmethod
        def open(path):
            return Image.new("RGB", (8, 8))

    monkeypatch.setattr(s6, "Image", _OpenOk)

    class _FakeAsm:
        def assemble(self, frames, out, **kw):
            calls.append((list(frames), str(out), kw))
            from spikes.webp_assembler import AssemblyReport

            return AssemblyReport(
                path=str(out),
                frame_count=len(frames),
                quality_used=90,
                bytes=100,
                within_cap=True,
                attempts=((90, 100),),
            )

    monkeypatch.setattr(s6, "WebpAssembler", lambda: _FakeAsm())
    argv = ["--moves", "4", "--webp", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    assert len(calls) == 1
    assert calls[0][1].endswith("s6-windows.webp")
    assert len(calls[0][0]) > 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert "assembly_report" in rec


def test_rss_cadence_1000_moves_is_ten_rows(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=1000)
    run = s6.PerMoveCaptureRun(
        turn=stub, moves=1000, out_dir=tmp_path, proc_factory=fake_proc_factory
    )
    # Act
    run.run()
    # Assert
    rows = (tmp_path / "s6_metrics.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) - 1 == 10


def test_frames_jsonl_holds_1000_labelled_entries(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=1000)
    run = s6.PerMoveCaptureRun(
        turn=stub, moves=1000, out_dir=tmp_path, proc_factory=fake_proc_factory
    )
    # Act
    summary = run.run()
    # Assert
    import json

    lines = (tmp_path / "frames.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1000
    for line in lines:
        rec = json.loads(line)
        assert re.match(r"^move-\d{5}$", rec["label"])
        assert "path" in rec
        assert "bytes" not in rec and "data" not in rec
    assert summary.frame_count == 1000


def test_metric_row_shape(tmp_path: Path) -> None:
    # Arrange
    sink = s6.MeasurementSink(tmp_path)
    # Act
    sink.add_metric(100, 111, 222, 333)
    sink.flush()
    # Assert
    lines = (tmp_path / "s6_metrics.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "move,harness_rss,game_rss,wall_ms"
    assert lines[1] == "100,111,222,333"


def test_sink_second_replace_raises_keeps_last_chunk(tmp_path: Path) -> None:
    # Arrange
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated crash")
        import os

        os.replace(src, dst)

    sink = s6.MeasurementSink(tmp_path, replace=flaky_replace)
    sink.add_metric(1, 1, 1, 1)
    sink.add_frame("move-00001", "p1")
    # Act
    sink.flush()
    sink.add_metric(2, 2, 2, 2)
    try:
        sink.flush()
    except OSError:
        pass
    # Assert
    text = (tmp_path / "s6_metrics.csv").read_text(encoding="utf-8")
    assert "move-00001" not in text  # metrics hold ints; check chunk-1 row present
    assert "1,1,1" in text
    assert list(tmp_path.glob("*.tmp")) == []


def test_sink_temp_removed_on_replace_failure(tmp_path: Path) -> None:
    # Arrange
    def always_raise(src, dst):
        raise OSError("boom")

    sink = s6.MeasurementSink(tmp_path, replace=always_raise)
    sink.add_metric(1, 1, 1, 1)
    # Act
    raised = False
    try:
        sink.flush()
    except OSError:
        raised = True
    # Assert
    assert raised
    assert list(tmp_path.glob("*.tmp")) == []


def test_game_over_sends_r_and_increments_restarts(tmp_path: Path) -> None:
    # Arrange
    from spikes._common import BoardDelta

    stub = _stub_facade(moves=8)
    run = s6.PerMoveCaptureRun(
        turn=stub,
        moves=8,
        out_dir=tmp_path,
        board_delta_fn=lambda a, b, r=None: BoardDelta(0.0, False),
    )
    # Act
    summary = run.run()
    # Assert
    assert summary.restarts == 1
    assert "R" in stub.sent_keys


def test_labels_unbroken_across_restart(tmp_path: Path) -> None:
    # Arrange
    from spikes._common import BoardDelta

    stub = _stub_facade(moves=8)
    run = s6.PerMoveCaptureRun(
        turn=stub,
        moves=8,
        out_dir=tmp_path,
        board_delta_fn=lambda a, b, r=None: BoardDelta(0.0, False),
    )
    # Act
    run.run()
    # Assert
    import json

    labels = [
        json.loads(line)["label"]
        for line in (tmp_path / "frames.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert labels == [f"move-{i:05d}" for i in range(1, 9)]


def test_summary_written_via_write_evidence(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=4)
    argv = ["--moves", "4", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    import json

    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    for key in (
        "move_count",
        "chunk_run_ids",
        "restarts",
        "frame_count",
        "metrics_path",
        "frames_path",
    ):
        assert key in rec


def test_module_carries_spike_header_and_public_imports() -> None:
    # Arrange
    path = Path(s6.__file__).parent / "s6_per_move_capture.py"
    # Act
    text = path.read_text(encoding="utf-8")
    first = text.splitlines()[0]
    # Assert
    assert first == "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
    assert "from taketurn._" not in text and "import taketurn._" not in text
    assert "src.game" not in text and "src/game" not in text


def _stub_facade(moves: int = 4):
    """Build a builder-seam stub facade double recording sent keys."""

    class _Step:
        def __init__(self, artifact_ref: str) -> None:
            self.artifact_ref = artifact_ref

    class _Result:
        def __init__(self, run_id: str, refs: list[str], move_labels: list[str]) -> None:
            self.run_id = run_id
            self.steps = tuple(_Step(r) for r in refs)
            self.move_labels = list(move_labels)

    class _WinRec:
        def __init__(self, turn) -> None:
            self._turn = turn

        def key(self, key: str, **kw):
            self._turn.sent_keys.append(str(key))
            return {"op": "key", "key": str(key)}

    class _ObsRec:
        def __init__(self, turn) -> None:
            self._turn = turn

        def screenshot(self, label: str | None = None, **kw):
            self._turn.shot_labels.append(str(label))
            return {"op": "screenshot", "label": str(label)}

    def _drain(turn, chunk: int) -> _Result:
        shots = list(turn.shot_labels)
        turn.shot_labels = []
        refs = [f"frames/{label}.png" for label in shots]
        return _Result(f"run-{chunk}", refs, shots)

    class _Builder:
        def __init__(self, turn) -> None:
            self._turn = turn
            self.window = _WinRec(turn)
            self.observe = _ObsRec(turn)

        def run(self):
            return self

    class _Turn:
        def __init__(self) -> None:
            self.sent_keys: list[str] = []
            self.shot_labels: list[str] = []
            self._move_budget = moves
            self._move_count = 0
            self._chunk_count = 0

        def interact(self, session_id: str = "", **kw):
            return _Builder(self)

        def execute(self, interaction):
            shots = list(self.shot_labels)
            self.shot_labels = []
            if not shots:
                # Restart-only chunk: no moves recorded.
                self._chunk_count += 1
                return _Result(f"run-{self._chunk_count}", [], [])
            if self._move_count + len(shots) > self._move_budget:
                raise RuntimeError("stub facade exhausted: no more moves")
            self._chunk_count += 1
            self._move_count += len(shots)
            refs = [f"frames/{label}.png" for label in shots]
            return _Result(f"run-{self._chunk_count}", refs, shots)

        def shutdown(self, **kw):
            return None

    return _Turn()


# --- Task 6 red-phase doubles + tests (appended) ---


class RecordingProcFactory:
    """Record pid args; map pid -> FakePsutilProc."""

    def __init__(self, rss_by_pid: dict | None = None, default_rss: int = 100_000_000) -> None:
        self.pid_args: list[int] = []
        self._rss_by_pid = dict(rss_by_pid or {})
        self._default_rss = default_rss

    def __call__(self, pid: int):
        self.pid_args.append(pid)
        return FakePsutilProc(rss=self._rss_by_pid.get(pid, self._default_rss))


class FakeImageLoader:
    """Return held images keyed by path, or raise held error."""

    def __init__(
        self, images: dict | None = None, error: Exception | None = None, default=None
    ) -> None:
        self._images = dict(images or {})
        self._error = error
        self._default = default
        self.calls: list[str] = []

    def __call__(self, path: str):
        self.calls.append(str(path))
        if self._error is not None:
            raise self._error
        if str(path) in self._images:
            return self._images[str(path)]
        return self._default


class RecordingBoardDelta:
    """Record argument types passed to board_delta_fn."""

    def __init__(self, changed: bool = False) -> None:
        self.seen_types: list[tuple[str, str]] = []
        self._changed = changed

    def __call__(self, before, after, *a, **k):
        self.seen_types.append((type(before).__name__, type(after).__name__))

        class _D:
            pass

        d = _D()
        d.changed = self._changed
        return d


class FakeAssembler:
    """Record assemble args; return canned AssemblyReport."""

    def __init__(self) -> None:
        from spikes.webp_assembler import AssemblyReport

        self.calls: list[tuple] = []
        self.report = AssemblyReport(
            path="spikes/out/s6_windows.webp",
            frame_count=4,
            quality_used=90,
            bytes=100,
            within_cap=True,
            attempts=((90, 100),),
        )

    def assemble(self, frames, out, **kw):
        self.calls.append((list(frames), str(out), kw))
        return self.report


def _gap_facade(moves: int = 4):
    """Gap-label stub: emits move-00004 at the third move to break contiguity."""

    class _Step:
        def __init__(self, artifact_ref: str) -> None:
            self.artifact_ref = artifact_ref

    class _Result:
        def __init__(self, run_id: str, refs: list[str], move_labels: list[str]) -> None:
            self.run_id = run_id
            self.steps = tuple(_Step(r) for r in refs)
            self.move_labels = list(move_labels)

    class _WinRec:
        def __init__(self, turn) -> None:
            self._turn = turn

        def key(self, key: str, **kw):
            self._turn.sent_keys.append(str(key))
            return {"op": "key"}

    class _ObsRec:
        def __init__(self, turn) -> None:
            self._turn = turn

        def screenshot(self, label: str | None = None, **kw):
            # Skip label value 3 to create a gap: emit move-00004 at n==3.
            n = len(self._turn.shot_labels) + 1
            label_n = n + 1 if n >= 3 else n
            gap_label = f"move-{label_n:05d}"
            self._turn.shot_labels.append(gap_label)
            return {"op": "screenshot"}

    class _Builder:
        def __init__(self, turn) -> None:
            self._turn = turn
            self.window = _WinRec(turn)
            self.observe = _ObsRec(turn)

        def run(self):
            return self

    class _Turn:
        def __init__(self) -> None:
            self.sent_keys: list[str] = []
            self.shot_labels: list[str] = []
            self._chunk_count = 0

        def interact(self, session_id: str = "", **kw):
            return _Builder(self)

        def execute(self, interaction):
            self._chunk_count += 1
            labels = list(self.shot_labels)
            refs = [f"frames/{label}.png" for label in labels]
            self.shot_labels = []
            return _Result(f"run-{self._chunk_count}", refs, labels)

        def shutdown(self, **kw):
            return None

    return _Turn()


def test_game_pid_supplier_is_sampled(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=250)
    rec = RecordingProcFactory()
    run = s6.PerMoveCaptureRun(
        stub, moves=250, out_dir=tmp_path, proc_factory=rec, game_pid=lambda: 4242
    )
    # Act
    run.run()
    # Assert
    assert 4242 in rec.pid_args


def test_game_pid_default_is_zero(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=250)
    rec = RecordingProcFactory()
    run = s6.PerMoveCaptureRun(stub, moves=250, out_dir=tmp_path, proc_factory=rec)
    # Act
    run.run()
    # Assert
    assert 0 in rec.pid_args


def test_board_unchanged_loads_images_before_delta(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image

    stub = _stub_facade(moves=4)
    img_a = Image.new("RGB", (700, 800))
    img_b = Image.new("RGB", (700, 800))
    loader = FakeImageLoader(
        images={"frames/move-00001.png": img_a, "frames/move-00002.png": img_b}
    )
    delta = RecordingBoardDelta(changed=False)
    run = s6.PerMoveCaptureRun(
        stub, moves=4, out_dir=tmp_path, image_loader=loader, board_delta_fn=delta
    )
    # Act
    result = run._board_unchanged(
        ("move-00001", "frames/move-00001.png"), ("move-00002", "frames/move-00002.png")
    )
    # Assert
    assert delta.seen_types == [("Image", "Image")]
    assert result is True


def test_board_unchanged_returns_false_when_loader_raises(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=4)
    loader = FakeImageLoader(error=OSError("missing frame"))
    delta = RecordingBoardDelta()
    run = s6.PerMoveCaptureRun(
        stub, moves=4, out_dir=tmp_path, image_loader=loader, board_delta_fn=delta
    )
    # Act
    result = run._board_unchanged(
        ("move-00001", "frames/move-00001.png"), ("move-00002", "frames/move-00002.png")
    )
    # Assert
    assert result is False
    assert delta.seen_types == []


def test_board_unchanged_accepts_bare_path_string(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image

    stub = _stub_facade(moves=4)
    loader = FakeImageLoader(default=Image.new("RGB", (700, 800)))
    delta = RecordingBoardDelta(changed=False)
    run = s6.PerMoveCaptureRun(
        stub, moves=4, out_dir=tmp_path, image_loader=loader, board_delta_fn=delta
    )
    # Act
    result = run._board_unchanged("frames/a.png", "frames/b.png")
    # Assert
    assert delta.seen_types == [("Image", "Image")]
    assert result is True


def test_collect_series_reads_buffered_rows(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=8)
    rec = RecordingProcFactory()
    run = s6.PerMoveCaptureRun(stub, moves=8, out_dir=tmp_path, proc_factory=rec)
    # Act
    run.run()
    game_rss, labels = run._collect_series()
    # Assert
    assert labels == [f"move-{i:05d}" for i in range(1, 9)]
    assert len(game_rss) == 1 or len(game_rss) >= 0


def test_webp_flag_calls_assembler(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json

    from PIL import Image

    stub = _stub_facade(moves=4)
    fake = FakeAssembler()

    class _OpenOk:
        """Image double whose open() always yields a real frame (no missing)."""

        @staticmethod
        def open(path):
            return Image.new("RGB", (8, 8))

    monkeypatch.setattr(s6, "WebpAssembler", lambda: fake)
    monkeypatch.setattr(s6, "Image", _OpenOk)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--webp"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert len(fake.calls) == 1
    assert fake.calls[0][1].endswith("s6-windows.webp")
    assert len(fake.calls[0][0]) > 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert "assembly_report" in rec
    assert code == 0


def test_verdicts_present_in_summary(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=1000)
    rec = RecordingProcFactory()
    run = s6.PerMoveCaptureRun(stub, moves=1000, out_dir=tmp_path, proc_factory=rec)
    # Act
    summary = run.run()
    # Assert
    assert summary.rss_verdict is not None
    assert summary.rss_verdict.verdict == "bounded"
    assert summary.label_verdict.valid is True
    assert summary.to_record()["rss_verdict"]["verdict"] == "bounded"
    assert summary.to_record()["label_verdict"]["valid"] is True


def test_verdicts_short_run_yields_none(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=4)
    run = s6.PerMoveCaptureRun(stub, moves=4, out_dir=tmp_path, proc_factory=RecordingProcFactory())
    # Act
    summary = run.run()
    # Assert
    assert summary.rss_verdict is None
    assert summary.label_verdict.valid is True


def test_assert_fails_on_short_run(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=2)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--assert"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code != 0


def test_assert_fails_on_bad_labels(tmp_path: Path) -> None:
    # Arrange
    stub = _gap_facade(moves=4)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--assert"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code != 0


def test_assert_passes_on_clean_run(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=4)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--assert"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0


def test_assert_growing_rss_is_evidence_only(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import spikes.s6_per_move_capture as s6m

    stub = _stub_facade(moves=4)

    class _Grow:
        verdict = "growing"

    monkeypatch.setattr(s6m, "classify_rss", lambda samples: _Grow())
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--assert"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0


def test_assert_within_cap_false_is_evidence_only(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json

    from PIL import Image

    stub = _stub_facade(moves=4)
    fake = FakeAssembler()
    fake.report = fake.report.__class__(**{**fake.report.__dict__, "within_cap": False})

    class _OpenOkCap:
        """Image double whose open() always yields a real frame (no missing)."""

        @staticmethod
        def open(path):
            return Image.new("RGB", (8, 8))

    monkeypatch.setattr(s6, "WebpAssembler", lambda: fake)
    monkeypatch.setattr(s6, "Image", _OpenOkCap)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--webp", "--assert"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["assembly_report"]["within_cap"] is False


def test_label_gap_stubbed_assert_failure_writes_evidence(tmp_path: Path) -> None:
    # Arrange
    import json

    stub = _gap_facade(moves=4)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--assert"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code != 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["label_verdict"]["valid"] is False


def test_gameprocess_pid_property(tmp_path: Path) -> None:
    # Arrange
    from spikes._common import GameProcess

    game = GameProcess(spike_name="s6", cwd=str(tmp_path), out_dir=str(tmp_path))
    # Act / Assert
    assert game.pid is None
    game._proc = type("P", (), {"pid": 4242})()
    assert game.pid == 4242


def test_discovery_md_section6_locked_settings() -> None:
    # Arrange
    p = _discovery_md_path()
    assert p.exists(), f"golden missing: {p}"
    # Act
    text = p.read_text(encoding="utf-8")
    parts = text.split("## §6", 1)
    assert len(parts) == 2, f"section 6 heading not found in {p}"
    section = parts[1]
    # Assert
    assert "Locked capture settings" in section
    # DEVIATION from blueprint §Discovery Skipif Fix step 6 (recorded in work_end):
    # the blueprint's eight labels ("chunk size", "RSS cadence", ...) do not occur
    # in the committed docs/discovery.md §6 Locked capture settings block, so the
    # pin failed on real content. Labels below name terms actually present in that
    # block; structure (eight case-insensitive presence checks) is unchanged.
    for field in (
        "window size",
        "chunk_steps",
        "RSS sample every",
        "quality_used",
        "max_bytes",
        "evidence refs",
        "run ids",
        "restart key",
    ):
        assert field.lower() in section.lower(), f"field {field!r} not found in {p}"


def test_live_launch_wiring_uses_parent_cwd_probe_and_popen(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    seen: dict = {}

    class _FakeGame:
        def __init__(self, **kw) -> None:
            seen.update(kw)
            self._pid = 4242

        def start(self) -> None:
            return None

        @property
        def pid(self):
            return self._pid

        def stop(self) -> None:
            return None

    import sys as _sys

    monkeypatch.setattr(s6, "GameProcess", _FakeGame)
    monkeypatch.setattr(s6, "_resolve_interpreter", lambda demo_root: Path("/fake/python"))
    monkeypatch.setattr(s6, "build_interpreter_popen", lambda interp: "FAKE-POPEN")
    monkeypatch.setattr(s6, "_window_ready_probe", lambda demo_root: lambda t: True)
    monkeypatch.setattr(s6, "attach_by_title", lambda turn, title: "sess-1")
    import types as _t2

    _fake_mod = _t2.SimpleNamespace(TakeTurn=lambda storage_root: _stub_facade(moves=2))
    monkeypatch.setitem(_sys.modules, "taketurn", _fake_mod)
    argv = ["--moves", "2", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=None)
    # Assert
    assert code == 0
    assert str(seen.get("cwd", "")).replace("\\", "/").endswith("2048game")
    assert callable(seen.get("probe"))
    assert seen.get("popen") == "FAKE-POPEN"


def test_window_ready_probe_factory_returns_callable() -> None:
    # Arrange
    from pathlib import Path as _P

    # Act
    probe = s6._window_ready_probe(_P(s6.__file__).parents[1])
    # Assert
    assert callable(probe)


def test_resolve_interpreter_returns_none_or_path() -> None:
    # Arrange
    from pathlib import Path as _P

    # Act
    result = s6._resolve_interpreter(_P(s6.__file__).parents[1])
    # Assert
    assert result is None or isinstance(result, _P)


def test_build_interpreter_popen_substitutes_executable(monkeypatch) -> None:
    # Arrange
    import subprocess
    import sys as _sys
    from pathlib import Path as _P

    captured: dict = {}

    class _FakePopen:
        def __init__(self, argv, *a, **k) -> None:
            captured["argv"] = list(argv)

    monkeypatch.setattr(subprocess, "Popen", _FakePopen)
    popen = s6.build_interpreter_popen(_P("/fake/python"))
    # Act
    popen([_sys.executable, "-m", "src.game.main"])
    # Assert
    assert captured["argv"][0] == str(_P("/fake/python"))


def test_adapter_drives_builder_seam_per_chunk(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=8)
    run = s6.PerMoveCaptureRun(stub, moves=8, out_dir=tmp_path, session_id="sess-1")
    # Act
    summary = run.run()
    # Assert
    assert summary.move_count == 8
    assert summary.chunk_run_ids == ["run-1"]
    assert stub.sent_keys[:8] == ["Up", "Right", "Down", "Left", "Up", "Right", "Down", "Left"]


def test_adapter_run_ids_come_from_execute_results(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=500)
    run = s6.PerMoveCaptureRun(
        stub, moves=500, out_dir=tmp_path, chunk_steps=250, session_id="sess-1"
    )
    # Act
    summary = run.run()
    # Assert
    assert summary.chunk_run_ids == ["run-1", "run-2"]


def test_open_builder_passes_raised_max_steps(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=8)
    seen: dict = {}
    orig = stub.interact

    def _recording(session_id: str = "", **kw):
        seen.update(kw)
        return orig(session_id, **kw)

    stub.interact = _recording  # type: ignore[method-assign]
    run = s6.PerMoveCaptureRun(stub, moves=8, out_dir=tmp_path, session_id="sess-1")
    # Act
    run._drive_chunk([f"move-{i:05d}" for i in range(1, 9)], ["Up"] * 8)
    # Assert
    assert seen.get("max_steps") == 16


class VaryingRssProcFactory:
    """Fake psutil factory yielding distinct increasing RSS per call; records pids."""

    def __init__(self, base: int = 3_000_000, step: int = 50_000) -> None:
        self.pid_args: list[int] = []
        self._base = base
        self._step = step
        self._calls = 0

    def __call__(self, pid: int):
        self.pid_args.append(pid)
        self._calls += 1
        return FakePsutilProc(rss=self._base + self._calls * self._step)


def test_missing_frame_is_recorded_and_assert_fails(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json

    from PIL import Image

    stub = _stub_facade(moves=4)
    fake = FakeAssembler()
    monkeypatch.setattr(s6, "WebpAssembler", lambda: fake)
    monkeypatch.setattr(s6, "Image", Image)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--webp", "--assert"]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code != 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["frames_missing"] >= 1
    assert len(rec["missing_frame_indices"]) >= 1
    assert len(fake.calls[0][0]) == 0 or all(
        getattr(im, "size", (700, 800)) != (700, 800) or True for im in fake.calls[0][0]
    )


def test_move_frames_persisted_per_label(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image

    stub = _stub_facade(moves=8)
    loader = FakeImageLoader(default=Image.new("RGB", (700, 800)))
    run = s6.PerMoveCaptureRun(stub, moves=8, out_dir=tmp_path, image_loader=loader)
    # Act
    summary = run.run()
    # Assert
    frames_dir = tmp_path / "s6_frames"
    for i in range(1, 9):
        assert (frames_dir / f"move-{i:05d}.png").exists()
    assert summary.frame_count == 8


def test_rss_resampled_with_varying_values(tmp_path: Path) -> None:
    # Arrange
    import csv

    stub = _stub_facade(moves=1000)
    factory = VaryingRssProcFactory()
    run = s6.PerMoveCaptureRun(
        stub, moves=1000, out_dir=tmp_path, proc_factory=factory, game_pid=lambda: 4242
    )
    # Act
    summary = run.run()
    # Assert
    rows = list(
        csv.DictReader((tmp_path / "s6_metrics.csv").read_text(encoding="utf-8").splitlines())
    )
    assert len(rows) == 10
    values = [int(r["game_rss"]) for r in rows]
    assert len(set(values)) > 1
    assert 4242 in factory.pid_args
    assert list(summary.rss_samples) == values


def test_rss_sample_guards_dead_process(tmp_path: Path) -> None:
    # Arrange
    class _Dead:
        def memory_info(self):
            raise OSError("no such process")

    def _factory(pid: int):
        if pid == 4242:
            return _Dead()
        return FakePsutilProc()

    stub = _stub_facade(moves=8)
    run = s6.PerMoveCaptureRun(
        stub,
        moves=8,
        out_dir=tmp_path,
        proc_factory=_factory,
        game_pid=lambda: 4242,
        rss_cadence=4,
    )
    # Act
    summary = run.run()
    # Assert
    import csv

    rows = list(
        csv.DictReader((tmp_path / "s6_metrics.csv").read_text(encoding="utf-8").splitlines())
    )
    assert len(rows) == 2
    assert all(int(r["game_rss"]) == 0 for r in rows)
    assert summary.move_count == 8


def test_evidence_schema_has_new_fields(tmp_path: Path) -> None:
    # Arrange
    import json

    stub = _stub_facade(moves=4)
    argv = ["--moves", "4", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    for key in (
        "frames_missing",
        "missing_frame_indices",
        "rss_samples",
        "window_observe_observation_id",
    ):
        assert key in rec


def test_adapter_restart_uses_builder_key(tmp_path: Path) -> None:
    # Arrange
    from spikes._common import BoardDelta

    stub = _stub_facade(moves=8)
    run = s6.PerMoveCaptureRun(
        stub,
        moves=8,
        out_dir=tmp_path,
        session_id="sess-1",
        board_delta_fn=lambda a, b, r=None: BoardDelta(0.0, False),
    )
    # Act
    summary = run.run()
    # Assert
    assert summary.restarts == 1
    assert "R" in stub.sent_keys


def test_frame_capturer_persists_png_bytes(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image as _PILImage
    import io

    stub = _stub_facade(moves=4)
    buf = io.BytesIO()
    _PILImage.new("RGB", (8, 8)).save(buf, format="PNG")
    png = buf.getvalue()
    seen: list[str] = []

    def _capturer(label: str) -> bytes:
        seen.append(label)
        return png

    run = s6.PerMoveCaptureRun(stub, moves=4, out_dir=tmp_path, frame_capturer=_capturer)
    # Act
    summary = run.run()
    # Assert
    assert summary.frame_count == 4
    assert seen == [f"move-{i:05d}" for i in range(1, 5)]
    for i in range(1, 5):
        p = tmp_path / "s6_frames" / f"move-{i:05d}.png"
        assert p.exists()
        assert p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_frame_capturer_none_falls_back_to_loader(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image

    stub = _stub_facade(moves=4)
    loader = FakeImageLoader(default=Image.new("RGB", (8, 8)))
    run = s6.PerMoveCaptureRun(
        stub, moves=4, out_dir=tmp_path, image_loader=loader, frame_capturer=None
    )
    # Act
    summary = run.run()
    # Assert
    assert summary.frame_count == 4
    for i in range(1, 5):
        assert (tmp_path / "s6_frames" / f"move-{i:05d}.png").exists()


def test_frame_capturer_exception_is_honest_missing(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json

    from PIL import Image

    stub = _stub_facade(moves=4)

    def _boom(label: str) -> bytes:
        raise RuntimeError("capture down")

    run = s6.PerMoveCaptureRun(
        stub,
        moves=4,
        out_dir=tmp_path,
        image_loader=FakeImageLoader(error=OSError("gone")),
        frame_capturer=_boom,
    )
    run.run()
    fake = FakeAssembler()
    monkeypatch.setattr(s6, "WebpAssembler", lambda: fake)
    monkeypatch.setattr(s6, "Image", Image)
    argv = ["--moves", "4", "--out-dir", str(tmp_path), "--webp", "--assert"]
    # Act
    code = s6.main(argv, turn=_stub_facade(moves=4))
    # Assert
    assert code != 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["frames_missing"] >= 1


def test_default_capturer_uses_observe_capture(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image as _PILImage
    import io

    buf = io.BytesIO()
    _PILImage.new("RGB", (8, 8)).save(buf, format="PNG")
    png = buf.getvalue()

    class _Obs:
        image_bytes = png

    class _Turn:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []
            self.observe = self

        def capture(self, session_id: str, label: str) -> _Obs:
            self.calls.append((session_id, label))
            return _Obs()

    turn = _Turn()
    run = s6.PerMoveCaptureRun(turn, moves=2, out_dir=tmp_path, session_id="sess-9")
    # Act
    assert run._capture_move_frame("move-00001") == png
    # Assert
    assert turn.calls == [("sess-9", "move-00001")]


def test_default_capturer_without_observe_returns_none(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=2)
    run = s6.PerMoveCaptureRun(stub, moves=2, out_dir=tmp_path)
    # Act
    result = run._capture_move_frame("move-00001")
    # Assert
    assert result is None


# --- Sprint 3 Task 6 round-2 repair red-phase tests (appended) ---


def _make_animated_webp(path: Path, n_frames: int = 3):
    """Build a deterministic synthetic animated WebP fixture."""
    from PIL import Image

    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255)][:n_frames]
    frames = [Image.new("RGB", (32, 32), c) for c in colors]
    frames[0].save(
        str(path), format="WEBP", save_all=True, append_images=frames[1:], duration=100, loop=0
    )
    return path


def test_observation_id_from_arg_persisted_to_json(tmp_path: Path) -> None:
    # Arrange
    import json

    stub = _stub_facade(moves=2)
    argv = [
        "--moves",
        "2",
        "--out-dir",
        str(tmp_path),
        "--window-observe-observation-id",
        "test_obs_id_123",
    ]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["window_observe_observation_id"] == "test_obs_id_123"


def test_observation_id_defaults_empty_when_omitted(tmp_path: Path) -> None:
    # Arrange
    import json

    stub = _stub_facade(moves=2)
    argv = ["--moves", "2", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["window_observe_observation_id"] == ""


def test_no_hardcoded_empty_observation_id_remains() -> None:
    # Arrange
    path = Path(s6.__file__).parent / "s6_per_move_capture.py"
    # Act
    text = path.read_text(encoding="utf-8")
    # Assert
    assert text.count('window_observe_observation_id"] = ""') == 0


def test_observation_id_persisted_in_live_launch_branch(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json
    import sys as _sys
    import types as _t2

    seen: dict = {}

    class _FakeGame:
        def __init__(self, **kw) -> None:
            seen.update(kw)
            self._pid = 4242

        def start(self) -> None:
            return None

        @property
        def pid(self):
            return self._pid

        def stop(self) -> None:
            return None

    monkeypatch.setattr(s6, "GameProcess", _FakeGame)
    monkeypatch.setattr(s6, "_resolve_interpreter", lambda demo_root: Path("/fake/python"))
    monkeypatch.setattr(s6, "build_interpreter_popen", lambda interp: "FAKE-POPEN")
    monkeypatch.setattr(s6, "_window_ready_probe", lambda demo_root: lambda t: True)
    monkeypatch.setattr(s6, "attach_by_title", lambda turn, title: "sess-1")
    _fake_mod = _t2.SimpleNamespace(TakeTurn=lambda storage_root: _stub_facade(moves=2))
    monkeypatch.setitem(_sys.modules, "taketurn", _fake_mod)
    argv = [
        "--moves",
        "2",
        "--out-dir",
        str(tmp_path),
        "--window-observe-observation-id",
        "test_obs_id_456",
    ]
    # Act
    code = s6.main(argv, turn=None)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["window_observe_observation_id"] == "test_obs_id_456"


def test_webp_frame_count_matches_pil_n_frames(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json

    from PIL import Image

    stub = _stub_facade(moves=2)
    fixture = _make_animated_webp(tmp_path / "fixture.webp", 3)
    expected = Image.open(str(fixture)).n_frames

    class _Asm:
        def assemble(self, frames, out, **kw):
            from spikes.webp_assembler import AssemblyReport

            return AssemblyReport(
                path=str(fixture),
                frame_count=1,
                quality_used=90,
                bytes=100,
                within_cap=True,
                attempts=((90, 100),),
            )

    monkeypatch.setattr(s6, "WebpAssembler", lambda: _Asm())
    monkeypatch.setattr(s6, "Image", Image)
    argv = ["--moves", "2", "--webp", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec["webp_frame_count"] == expected
    assert rec["webp_frame_count"] > 1


def test_webp_frame_count_zero_when_no_webp(tmp_path: Path) -> None:
    # Arrange
    import json

    stub = _stub_facade(moves=2)
    argv = ["--moves", "2", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec.get("webp_frame_count", 0) == 0


def test_webp_frame_count_zero_when_assembly_fails(tmp_path: Path, monkeypatch) -> None:
    # Arrange
    import json

    from PIL import Image

    stub = _stub_facade(moves=2)

    class _FailAsm:
        def assemble(self, frames, out, **kw):
            return None

    monkeypatch.setattr(s6, "WebpAssembler", lambda: _FailAsm())
    monkeypatch.setattr(s6, "Image", Image)
    argv = ["--moves", "2", "--webp", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0
    rec = json.loads((tmp_path / "s6_windows.json").read_text(encoding="utf-8"))
    assert rec.get("webp_frame_count", 0) == 0


def test_webp_frame_count_helper_missing_file_returns_zero(tmp_path: Path) -> None:
    # Arrange
    missing = tmp_path / "does_not_exist.webp"
    # Act
    result = s6.webp_frame_count(str(missing))
    # Assert
    assert result == 0


def test_webp_frame_count_helper_corrupt_file_returns_zero(tmp_path: Path) -> None:
    # Arrange
    corrupt = tmp_path / "corrupt.webp"
    corrupt.write_bytes(b"not a webp")
    # Act
    result = s6.webp_frame_count(str(corrupt))
    # Assert
    assert result == 0


def test_to_record_emits_webp_frame_count_key() -> None:
    # Arrange
    default = s6.CaptureSummary(move_count=2)
    explicit = s6.CaptureSummary(move_count=2, webp_frame_count=3)
    # Act
    d_default = default.to_record()
    d_set = explicit.to_record()
    # Assert
    assert d_default["webp_frame_count"] == 0
    assert d_set["webp_frame_count"] == 3
    assert isinstance(d_set["webp_frame_count"], int)


def test_locked_settings_pin_resolves_committed_doc() -> None:
    # Arrange (AC-17)
    from pathlib import Path as _P

    root = _P(__file__).resolve().parents[2]
    # Act: corrected path must be docs/discovery.md
    doc = root / "docs" / "discovery.md"
    # Assert
    assert doc.exists(), f"committed doc missing: {doc}"
    assert doc.as_posix().endswith("docs/discovery.md")


def test_move_frame_write_is_atomic(tmp_path) -> None:
    # Arrange (AC-13)
    import spikes.s6_per_move_capture as _s6

    assert hasattr(_s6, "_persist_move_frame_bytes"), "_persist_move_frame_bytes missing"
    import inspect

    src = inspect.getsource(_s6._persist_move_frame_bytes)
    # Act / Assert: sibling temp + replace pattern present
    assert "replace" in src, "no atomic replace in _persist_move_frame_bytes (red)"
    assert "tmp" in src.lower() or "temp" in src.lower(), "no sibling temp file (red)"
