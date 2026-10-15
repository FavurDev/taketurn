"""Headless TDD red-phase suite for spikes.s6_per_move_capture (stub facade + fake psutil)."""

from __future__ import annotations

import re
from pathlib import Path

import spikes.s6_per_move_capture as s6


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


def test_main_accepts_webp_as_noop(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=4)
    argv = ["--moves", "4", "--webp", "--out-dir", str(tmp_path)]
    # Act
    code = s6.main(argv, turn=stub)
    # Assert
    assert code == 0


def test_rss_cadence_1000_moves_is_ten_rows(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=1000)
    run = s6.PerMoveCaptureRun(turn=stub, moves=1000, out_dir=tmp_path, proc_factory=fake_proc_factory)
    # Act
    run.run()
    # Assert
    rows = (tmp_path / "s6_metrics.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) - 1 == 10


def test_frames_jsonl_holds_1000_labelled_entries(tmp_path: Path) -> None:
    # Arrange
    stub = _stub_facade(moves=1000)
    run = s6.PerMoveCaptureRun(turn=stub, moves=1000, out_dir=tmp_path, proc_factory=fake_proc_factory)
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
        turn=stub, moves=8, out_dir=tmp_path, board_delta_fn=lambda a, b, r=None: BoardDelta(0.0, False)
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
        turn=stub, moves=8, out_dir=tmp_path, board_delta_fn=lambda a, b, r=None: BoardDelta(0.0, False)
    )
    # Act
    run.run()
    # Assert
    import json

    labels = [json.loads(line)["label"] for line in (tmp_path / "frames.jsonl").read_text(encoding="utf-8").splitlines()]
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
    for key in ("move_count", "chunk_run_ids", "restarts", "frame_count", "metrics_path", "frames_path"):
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
    """Build a minimal stub facade double recording sent keys."""

    class _Window:
        def find_windows(self, **kw):
            return ["w"]

        def attach_window(self, **kw):
            return "w"

    class _Runs:
        pass

    class _Turn:
        def __init__(self) -> None:
            self.sent_keys: list[str] = []
            self.window = _Window()
            self.runs = _Runs()

        def interact(self, *ops, **kw):
            for op in ops if ops else []:
                key = getattr(op, "key", None) or (op.get("key") if isinstance(op, dict) else None)
                if key:
                    self.sent_keys.append(str(key))
            label = f"move-{len(self.sent_keys) + 1:05d}"
            self.sent_keys.append(label)
            return {"run_id": f"run-{len(self.sent_keys)}", "label": label, "path": f"frames/{label}.png"}

        def shutdown(self, **kw):
            return None

    return _Turn()
