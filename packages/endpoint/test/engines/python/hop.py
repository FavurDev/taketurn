"""Hop: spikes roll in from the right. Jump over eight of them. The rules, without a screen or keys."""

import random

GROUND = 420
TO_WIN = 8


class Hop:
    def __init__(self, seed):
        chance = random.Random(seed)
        self.gaps = [round(chance.uniform(0.9, 1.6), 3) for _ in range(TO_WIN)]
        self.x, self.z, self.up = 200.0, float(GROUND), 0.0
        self.spikes = []
        self.next, self.sent, self.passed, self.time = 1.0, 0, 0, 0.0
        self.over = self.won = self.tripped = False

    def step(self, delta, walk, jump):
        """walk: -1, 0 or 1. jump: is the key down?"""
        if self.over:
            return
        if self.tripped:
            self.tripped = False
            print(self.nobody)
        self.time += delta
        self.x = min(max(self.x + walk * 260 * delta, 40), 600)
        if self.z >= GROUND and jump:
            self.up = 640
        self.up -= 1700 * delta
        self.z = min(self.z - self.up * delta, GROUND)
        self.next -= delta
        if self.next <= 0:
            self.next = self.gaps[self.sent % TO_WIN]
            self.sent += 1
            self.spikes.append(1000.0)
        self.spikes = [x - 380 * delta for x in self.spikes]
        if self.spikes and self.spikes[0] < -20:
            self.spikes.pop(0)
            self.passed += 1
        if any(abs(x - self.x) < 30 and self.z > GROUND - 40 for x in self.spikes):
            self.over = True
        elif self.passed >= TO_WIN:
            self.over = self.won = True

    def see(self):
        ahead = [x for x in self.spikes if x > self.x - 40]
        return {"spike": ahead[0] - self.x if ahead else None, "passed": self.passed, "gaps": self.gaps, "time": self.time,
                "over": self.over, "won": self.won, "killedBy": "spike" if self.over and not self.won else None}


ABOUT = {"player": "z is the height on screen. 420 is the ground", "passed": "Spikes behind you. Eight win",
         "spike": "How far away the next spike is. null when there is none"}
