"""`record` in a real Chrome: a saved run becomes a video of the right size, with its keys beside it."""

import json
import subprocess

import pytest

from tools.stage import Stage

pytestmark = pytest.mark.chrome


def looks(file):
    shown = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,avg_frame_rate,duration", "-of",
                            "json", file], capture_output=True, check=True, text=True).stdout
    one = json.loads(shown)["streams"][0]
    return one["width"], one["height"], one["avg_frame_rate"], float(one["duration"])


def test_a_saved_run_becomes_a_video():
    with Stage("swarm") as stage:
        stage.fight(seed=1)
        stage.engine.wait_for_picture()
        shelf = stage.engine.shelf
        assert (shelf.attempts / f"{shelf.numbers()[-1]}.png").stat().st_size > 100_000, "the last frame"
        before = shelf.numbers()
        answer = stage.say("record", seconds=3, shape="tall", show="log")
        video, keys = answer["files"]
        assert looks(video) == (1080, 1920, "60/1", pytest.approx(3, abs=0.3))
        assert looks(keys)[:3] == (512, 160, "60/1")
        assert shelf.numbers() == before, "a recording is not another attempt"
        assert not [name for name in stage.host.host.windows if name.startswith("record")], "its windows are closed"
