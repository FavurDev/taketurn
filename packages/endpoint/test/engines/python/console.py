"""Hop without Pygame and without a window: the same endpoint file in a plain loop, with actions that are functions."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[3] / "python"))

import taketurn_endpoint as taketurn  # noqa: E402
from hop import ABOUT, Hop  # noqa: E402

hop = Hop(1)
walk = 0
jump_until = 0.0


def move(x=0):
    """Walk. Holds until changed. 0 stops"""
    global walk
    walk = max(-1, min(x, 1))


def jump(seconds=0.1):
    """Jump, from the ground"""
    global jump_until
    jump_until = time.monotonic() + seconds


def trip():
    """A mistake, for the test"""
    hop.tripped = True


def reset(seed: int = 1):
    """A new run. The same seed gives the same gaps"""
    global hop
    hop = Hop(seed)


taketurn.connect("Hop", lambda: {"player": {"x": hop.x, "z": hop.z}, **hop.see()}, about=ABOUT, tools={"reset": reset},
                 actions={"move": move, "jump": jump, "trip": trip})
while True:
    time.sleep(1 / 60)
    hop.step(1 / 60, walk, time.monotonic() < jump_until)
    taketurn.frame()
