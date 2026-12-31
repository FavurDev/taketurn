"""Did the PC keep time while a test measured something?

Some tests say how exact the host is: a key is held for 30 ms, 120 reads fit in a second. That is true only on a PC that gives a program
its turn. The Macs that GitHub lends do not: there a sleep of 14 ms takes 14 to 65 ms, in every program. So a program of its own looks
on, one that does nothing but sleep for 4 ms. When such a test fails and that one lost much time too, it was the PC, and the test is
skipped with the numbers. When that one slept well, it was the host, and the test fails.
"""

import json
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from taketurn_host.engine import SLOW

SLEEP, LATE, LOST = 4, 10, 0.05  # ms, ms, and the part of the time that may be lost in sleeps that came so late
LOOKS_ON = f"""
import json, sys, threading, time
threading.Thread(target=lambda: (sys.stdin.read(), over.append(1)), daemon=True).start()
over, late = [], []
print("ready", flush=True)
while not over:
    began = time.perf_counter()
    time.sleep({SLEEP} / 1000)
    late.append((time.perf_counter() - began) * 1000 - {SLEEP})
print(json.dumps(late))
"""


def about_the_game(notes: list[str]) -> list[str]:
    """The notes of an attempt without the one that says that reads were slow. On a busy PC that one is true, and most tests are not about it."""
    return [one for one in notes if not one.startswith(SLOW)]


class Watch:
    def __enter__(self) -> "Watch":
        self.program = subprocess.Popen([sys.executable, "-S", "-c", LOOKS_ON], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.program.stdout.readline()
        self.late: list[float] = []
        return self

    def __exit__(self, *_) -> None:
        self.end()

    def end(self) -> None:
        if self.program.poll() is None:
            self.late = sorted(json.loads(self.program.communicate(timeout=20)[0]))

    def stopped(self) -> str:
        """In words, how much time the program that looks on lost. Empty when it kept time."""
        self.end()
        lost = sum(one for one in self.late if one > LATE)
        share = lost / max(1, sum(self.late) + SLEEP * len(self.late))
        if share <= LOST:
            return ""
        return f"this PC keeps no time: {share:.0%} of it went to sleeps of {SLEEP} ms that came too late, the worst one by {self.late[-1]:.0f} ms"


@contextmanager
def exact() -> Iterator[None]:
    """Around the part of a test that measures time. The mark `exact` puts it around a whole test."""
    with Watch() as pc:
        try:
            yield
        except AssertionError:
            if why := pc.stopped():
                pytest.skip(why)
            raise
