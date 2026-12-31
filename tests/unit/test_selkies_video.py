"""Tests of recording on the Selkies desktop, with a stand-in for its recorder."""

from __future__ import annotations

import asyncio
import stat
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from taketurn.sequence.recording import VideoBackend
from taketurn.window.selkies_video import SelkiesVideoBackend
from taketurn.window.adapters.selkies_cu import CuClient

GOOD = b"\0\0\0\x18ftypisom" + b"moov....avc1" + b"mdat"


class Recorder:
    """Answers like the recorder in the desktop's Computer Use API."""

    def __init__(self, data: bytes = GOOD) -> None:
        self.data, self.path, self.calls = data, "", list[str]()
        self.active = False
        self.start_error = ""
        self.lose: dict[str, int] = {}  # how many answers of a verb get lost on the way back

    def __call__(self, url: str, payload: dict[str, Any], _timeout: float) -> dict[str, Any]:
        verb = url.rsplit("/", 1)[-1]
        self.calls.append(verb)
        if verb == "record_start":
            if self.start_error or self.active:
                return {"error": self.start_error or "a recording is already active"}
            self.active, self.path = True, payload["path"]
            Path(self.path).write_bytes(b"")
        elif verb == "record_stop":
            if not self.active:
                return {"error": "no recording is active"}
            self.active = False
            Path(self.path).write_bytes(self.data)
        if self.lose.get(verb, 0) > 0:
            self.lose[verb] -= 1
            raise TimeoutError("no answer")
        return {"active": self.active, "path": self.path, "frames": 30, "error": None}


class Lease:
    def __init__(self, refuse: bool = False) -> None:
        self.refuse, self.log, self.good = refuse, list[str](), True

    def acquire(self, timeout_s: float) -> None:
        if self.refuse:
            raise PermissionError("not now")
        self.log.append("acquire")

    def held(self) -> bool:
        return self.good

    def release(self) -> None:
        self.log.append("release")


def backend(tmp_path: Path, recorder: Recorder, lease: Lease) -> SelkiesVideoBackend:
    return SelkiesVideoBackend(tmp_path, lease, CuClient(transport=recorder))


def test_the_lease_lasts_exactly_as_long_as_the_recording(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    assert isinstance(video, VideoBackend)
    assert video.probe().available and lease.log == []
    video.start("runs/one")
    assert lease.log == ["acquire"]
    outcome = video.stop()
    assert lease.log == ["acquire", "release"]
    assert outcome.status == "recorded"
    film = tmp_path / "runs" / "one" / "video.mp4"
    assert Path(str(outcome.path)) == film.resolve()
    if sys.platform != "win32":
        assert stat.S_IMODE(film.stat().st_mode) == 0o600


def test_without_a_lease_nothing_is_recorded(tmp_path: Path) -> None:
    recorder = Recorder()
    with pytest.raises(PermissionError):
        backend(tmp_path, recorder, Lease(refuse=True)).start("runs/one")
    assert "record_start" not in recorder.calls


def test_a_recorder_that_does_not_start_gives_the_lease_back(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    recorder.start_error = "disk full"
    with pytest.raises(Exception, match="disk full"):
        backend(tmp_path, recorder, lease).start("runs/one")
    assert lease.log == ["acquire", "release"]
    assert "record_stop" not in recorder.calls


def test_the_recording_of_someone_else_is_left_alone(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    recorder.active, recorder.path = True, str(tmp_path / "theirs.mp4")
    video = backend(tmp_path, recorder, lease)
    assert "someone else" in video.probe().reason
    with pytest.raises(Exception, match="already active"):
        video.start("runs/one")
    assert video.stop().status == "unavailable"
    assert recorder.active and "record_stop" not in recorder.calls


def test_a_recording_that_was_replaced_is_not_stopped(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    video.start("runs/one")
    recorder.path = str(tmp_path / "theirs.mp4")
    assert video.stop().status == "unavailable"
    assert recorder.active and "record_stop" not in recorder.calls
    assert lease.log == ["acquire", "release"]


def film_of(tmp_path: Path) -> Path:
    return tmp_path / "runs" / "one" / "video.mp4"


@pytest.mark.parametrize("verb", ["record_status", "record_stop"])
def test_one_lost_answer_does_not_leave_the_recorder_on(tmp_path: Path, verb: str) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    video.start("runs/one")
    recorder.lose[verb] = 1
    video.stop()
    assert not recorder.active and lease.log == ["acquire", "release"]


def test_a_start_whose_answer_was_lost_is_taken_back(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    recorder.lose["record_start"] = 1
    with pytest.raises(Exception, match="no answer"):
        backend(tmp_path, recorder, lease).start("runs/one")
    assert not recorder.active and lease.log == ["acquire", "release"]
    assert not film_of(tmp_path).exists()


def test_the_lease_is_kept_while_the_recorder_may_still_run(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    video.start("runs/one")
    recorder.lose["record_status"] = 99
    with pytest.raises(Exception, match="no answer"):
        video.stop()
    assert recorder.active and lease.log == ["acquire"], "it says so, and keeps the lease"
    recorder.lose.clear()
    assert video.probe().available, "the next look ends it"
    assert not recorder.active and lease.log == ["acquire", "release"]
    assert not film_of(tmp_path).exists()


def test_the_recorder_stops_as_soon_as_the_lease_ends(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    video.start("runs/one")
    lease.good = False
    until = time.monotonic() + 30
    while recorder.active and time.monotonic() < until:
        time.sleep(0.01)
    assert not recorder.active, "nobody called stop"
    lease.good = True
    assert "permission" in video.stop().reason
    assert not film_of(tmp_path).exists()


def test_a_film_whose_lease_ended_early_is_deleted(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    video.start("runs/one")
    lease.good = False
    outcome = video.stop()
    assert outcome.status == "unavailable" and "permission" in outcome.reason
    assert not recorder.active, "it is still stopped"
    assert not (tmp_path / "runs" / "one" / "video.mp4").exists()


@pytest.mark.parametrize(
    "data", [b"", GOOD.replace(b"avc1", b"hvc1"), GOOD.replace(b"moov", b"free")]
)
def test_a_file_that_is_no_finished_h264_video_is_not_offered(tmp_path: Path, data: bytes) -> None:
    video = backend(tmp_path, Recorder(data), Lease())
    video.start("runs/one")
    assert video.stop().status == "unavailable"
    assert not (tmp_path / "runs" / "one" / "video.mp4").exists()


@pytest.mark.parametrize("folder", ["../outside", "/etc"])
def test_a_film_never_leaves_the_storage_root(tmp_path: Path, folder: str) -> None:
    recorder, lease = Recorder(), Lease()
    with pytest.raises(ValueError, match="outside the storage root"):
        backend(tmp_path / "root", recorder, lease).start(folder)
    assert recorder.calls == [] and lease.log == []


def test_a_cancel_during_the_cleanup_still_ends_the_recording(tmp_path: Path) -> None:
    from taketurn import TakeTurn
    from taketurn.sequence.model import RecordingPolicy
    from taketurn.sequence.recording import VideoAvailability
    from taketurn.sequence.results import VideoOutcome

    letting_go = threading.Event()

    class Target:
        def target_key(self) -> str:
            return "slow"

        def required_capabilities(self) -> frozenset[str]:
            return frozenset()

        async def execute(self, op: str, _payload: object) -> dict[str, object]:
            if op == "key_up":
                letting_go.set()
                await asyncio.sleep(0.5)
            return {}

        async def release(self) -> None: ...

    class Camera:
        name, on = "camera", False

        def probe(self) -> VideoAvailability:
            return VideoAvailability(available=True, backend=self.name)

        def start(self, _folder: str) -> None:
            self.on = True

        def stop(self) -> VideoOutcome:
            self.on = False
            return VideoOutcome(status="unavailable", backend=self.name, reason="", path=None)

    camera = Camera()
    turn = TakeTurn(tmp_path, video_backend=camera)
    try:
        session = turn.open(Target())
        builder = turn.interact(session.session_id, recording=RecordingPolicy(video="if_available"))
        builder.window.key_down("a")
        builder.wait(1)
        interaction = builder.run()

        async def cancelled() -> None:
            task = asyncio.ensure_future(turn._sequence_executor.run_async(interaction))
            while not letting_go.is_set():
                await asyncio.sleep(0.005)
            assert camera.on
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        turn._runtime.run(cancelled())
        assert not camera.on
    finally:
        turn.shutdown()


def soon(ready: Any) -> bool:
    until = time.monotonic() + 30
    while not ready() and time.monotonic() < until:
        time.sleep(0.01)
    return bool(ready())


def test_a_second_sequence_does_not_touch_the_film_of_the_first(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    video.start("runs/one")
    assert "another sequence" in video.probe().reason
    with pytest.raises(RuntimeError, match="another sequence"):
        video.start("runs/two")
    assert recorder.active and lease.log == ["acquire"]
    outcome = video.stop()
    assert outcome.status == "recorded" and outcome.path == str(film_of(tmp_path).resolve())
    assert video.probe().available


def test_a_lease_that_cannot_answer_has_ended(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    video.start("runs/one")

    def broken() -> bool:
        raise ConnectionResetError("its socket is gone")

    lease.held = broken  # type: ignore[method-assign]
    assert soon(lambda: not recorder.active), "nobody called stop"
    assert "permission" in video.stop().reason
    assert lease.log == ["acquire", "release"]


@pytest.mark.parametrize("moment", ["start", "stop"])
def test_a_recorder_out_of_reach_is_stopped_once_it_answers_again(
    tmp_path: Path, moment: str
) -> None:
    recorder, lease = Recorder(), Lease()
    video = backend(tmp_path, recorder, lease)
    if moment == "stop":
        video.start("runs/one")
    recorder.lose.update(record_start=1, record_status=99)
    with pytest.raises(Exception, match="no answer"):
        video.start("runs/one") if moment == "start" else video.stop()
    assert recorder.active and lease.log == ["acquire"]
    recorder.lose.clear()
    assert soon(lambda: "release" in lease.log), "nobody asked for it"
    assert not recorder.active and not film_of(tmp_path).exists()
    assert soon(lambda: video.probe().available)
    video.start("runs/two")
    assert video.stop().status == "recorded"
    assert lease.log == ["acquire", "release"] * 2


def test_a_lease_that_ends_while_the_recorder_starts_leaves_nothing_on(tmp_path: Path) -> None:
    recorder, lease = Recorder(), Lease()

    def slow(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if url.endswith("record_start"):
            lease.good = False
            time.sleep(0.3)
        return recorder(url, payload, timeout)

    video = SelkiesVideoBackend(tmp_path, lease, CuClient(transport=slow))
    video.start("runs/one")
    assert soon(lambda: not recorder.active)
    assert video.stop().status == "unavailable"


def test_a_lost_answer_about_the_film_is_named_as_that(tmp_path: Path) -> None:
    recorder = Recorder()
    video = backend(tmp_path, recorder, Lease())
    video.start("runs/one")
    recorder.lose["record_stop"] = 1
    assert "answer" in video.stop().reason and not recorder.active
