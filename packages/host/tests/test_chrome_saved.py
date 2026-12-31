"""A won Colossus fight, saved as a test, in real Chrome. It passes, fails on a changed game, and passes again.

    uv run pytest -q -m chrome tests/test_chrome_saved.py -s
"""

import re
import shutil
from pathlib import Path

import pytest

from taketurn_host.cli import words
from tools.stage import Stage, page

pytestmark = pytest.mark.chrome
DASH = re.compile(rb"(\.vx/\w+\*\()(\w+/)")  # how far a dash goes, in the built game


def game(broken: dict):
    """Colossus as it is built. With broken["on"], its dash is a fifth shorter: the change a maker might make."""

    class Changed(page()):
        def do_GET(self):
            if not (broken["on"] and self.path.endswith(".js")):
                return super().do_GET()
            body, count = DASH.subn(rb"\1.8*\2", (Path(self.directory) / self.path.lstrip("/")).read_bytes())
            assert count == 1, "the dash moved in the built file"
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

    return Changed


def test_a_won_fight_is_saved_and_catches_a_changed_game(capsys, tmp_path):
    broken = {"on": False}
    with capsys.disabled(), Stage("colossus", handler=game(broken)) as stage:
        record = stage.fight(seed=1)
        assert record["result"] == "won", record
        print("\n" + words("test", {"data": stage.say("test", words=["save", "dodge"])}))

        def play() -> dict:
            stage.say("open")
            answer = stage.say("test")
            print(words("test", {"data": answer}))
            return answer

        assert play()["passed"]
        broken["on"] = True
        failed = play()
        one = failed["tests"][0]
        assert not failed["passed"] and one["step"] > 0 and one["state"]["differs"] and one["picture"]
        kept = Path(tmp_path) / "failed.png"
        shutil.copy(stage.folder / one["picture"], kept)
        print(f"The picture: {kept}")
        assert kept.stat().st_size > 50_000, "an empty picture"
        broken["on"] = False
        assert play()["passed"]
