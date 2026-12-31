"""`record`: where each window goes, and that films laid together are whole and start together."""

import shutil
import subprocess

import pytest

from taketurn_host import record, system
from taketurn_host.cli import words
from taketurn_host.record import INPUT, PROCESSOR, SHAPES, SHOWS, Box, compose, layout
from tests.test_engine import play  # noqa: F401


@pytest.mark.parametrize("show", (None, *SHOWS))
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("corner", ("left", "right"))
def test_nothing_leaves_the_picture_or_covers_the_view(shape, show, corner):
    where, (wide, high) = layout(shape, show, corner), SHAPES[shape]
    game, view, keys = where["game"], where["box"], where["input"]
    assert (view is None) == (show is None)
    for box in filter(None, (game, view, keys)):
        assert box.x >= 0 and box.y >= 0 and box.x + box.w <= wide and box.y + box.h <= high, box
        assert box.w % 2 == box.h % 2 == 0, "video needs even sizes"
    if view:
        for other in (game, keys):
            assert view.x + view.w <= other.x or other.x + other.w <= view.x or view.y + view.h <= other.y \
                or other.y + other.h <= view.y, "the view is covered"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_films_are_laid_together_on_one_clock(tmp_path):
    """Two films that began at different times: white from second 1 on, by the PC's clock."""
    films = []
    for i, late in enumerate((0.2, 0.5)):
        films.append(tmp_path / f"{i}.mkv")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"color=black:s=520x190:r=60:d=2,setpts=PTS+{late}/TB,drawbox=c=white:t=fill:enable='gte(t,1)'",
                        "-copyts", "-fps_mode", "passthrough", *PROCESSOR, "-qp", "0", str(films[-1])], check=True)
    out = tmp_path / "out.mp4"
    boxes = Box(0, 0, 400, 100), Box(400, 60, *INPUT)
    compose([(film, box, (512, 160), 0) for film, box in zip(films, boxes, strict=True)], (912, 220), 0.75, 1, out, PROCESSOR)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    size = 912 * 220
    assert len(raw) == 60 * size, "60 frames in a second"
    first = [next(n for n in range(60) if raw[n * size + at] > 200) for at in (50 * 912 + 200, 140 * 912 + 600)]
    assert abs(first[0] - 15) <= 1 and abs(first[0] - first[1]) <= 1, first
    assert raw[59 * size + 60 * 912 + 400] < 60, "the corner of the plate is round"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_the_bar_under_the_game_is_in_no_film(tmp_path):
    """A window with a black title of 30 rows, a gray page of 200 and our bar, white, of 46."""
    film, out = tmp_path / "0.mkv", tmp_path / "out.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x276:r=60:d=1,drawbox=y=30:h=200:c=0x808080:t=fill,"
                    "drawbox=y=230:h=46:c=white:t=fill", *PROCESSOR, "-qp", "0", str(film)], check=True)
    compose([(film, Box(0, 0, 320, 200), (320, 200), 46)], (320, 200), 0, 0.5, out, PROCESSOR)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    assert len(raw) == 30 * 320 * 200 and 100 < min(raw) and max(raw) < 160, "the page fills it, with neither title nor bar"


def test_what_record_says(play, monkeypatch):  # noqa: F811
    play.open()
    ask = play.host.run
    with monkeypatch.context() as bare:
        bare.setattr(record.shutil, "which", lambda name: None)
        no = ask("record")
        assert no["try"] == ("winget install ffmpeg" if system.WINDOWS else "taketurn-host replay, and film it with OBS")
    if not system.WINDOWS:
        assert no["error"] == "record works on Windows only for now."
        return
    monkeypatch.setattr(record, "ffmpeg", lambda: "ffmpeg")
    assert ask("record", show="side")["error"] == 'There is no view called "side".'
    assert "600 seconds" in ask("record", seconds=9999)["error"]
    assert ask("record")["error"] == "There is no recording yet."
    assert not play.host.host.recording.locked(), "a failure frees it"
    said = words("record", {"data": {"files": ["a.mp4"], "sameEnding": False}})
    assert said.startswith("Saved:\n  a.mp4\n") and "changed since" in said
