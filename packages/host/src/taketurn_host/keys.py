"""Actions as real key presses: https://taketurn.favur.dev/docs/acts.md."""

import math
import threading
import time
from collections.abc import Callable

HOLD = 0.03  # a button stays down this long when nobody says how long, and is let alone this long after
PUSH = 0.3  # an axis key goes down when the value is past this


class Keys:
    """The keys that are down now. The loop never sleeps for a key: it calls due() each tick.

    The watchdog may let go of everything at any moment, so each change holds the lock.
    """

    def __init__(self, how: dict, press: Callable[[str, bool], None], pressed: Callable[..., None]):
        self.how = how  # `keys` in taketurn.json
        self.press = press
        self.pressed = pressed  # told of each real press: action, key, down
        self.down: dict[str, str] = {}  # key: its action
        self.up_at: dict[str, float] = {}  # when a button comes up
        self.rest: dict[str, float] = {}  # a button is let alone until then
        self.lock = threading.RLock()
        self.shut = False

    def move(self, args: dict, state: dict) -> bool:
        """Hold the keys for this direction. Answers whether one went down."""
        how = self.how["move"]
        wanted, went = {name: args.get(name, 0) for name in how["axes"]}, False
        if turn := how.get("relativeTo"):
            wanted |= screen(wanted["x"], wanted["z"], _value(state, turn))
        for name, (less, more) in how["axes"].items():
            for key, on in ((less, wanted[name] < -PUSH), (more, wanted[name] > PUSH)):
                if on != (key in self.down):
                    self._set("move", key, on)
                    went = went or on
        return went

    def tap(self, action: str, lasts: float | None = None) -> bool:
        """Press a button. Its release is due later. A repeat while it is down, or just after, does nothing.

        lasts: the seconds the action asked for. They count when the button has `hold`, which may also be a length.
        """
        key, now = self.how[action]["button"], time.perf_counter()
        if key in self.down or now < self.rest.get(key, 0):
            return False
        hold = self.how[action].get("hold")
        self._set(action, key, True)
        self.up_at[key] = now + (hold and lasts or (hold if hold and hold is not True else HOLD))
        return True

    def due(self) -> None:
        now = time.perf_counter()
        for key in [key for key, at in self.up_at.items() if now >= at]:
            self._up(key)

    def let_go(self, for_good: bool = False) -> None:
        with self.lock:
            self.shut = self.shut or for_good
            for key in list(self.down):
                self._up(key)

    def _up(self, key: str) -> None:
        with self.lock:
            if key in self.down:
                self._set(self.down[key], key, False)
                if self.up_at.pop(key, None):
                    self.rest[key] = time.perf_counter() + HOLD

    def _set(self, action: str, key: str, down: bool) -> None:
        with self.lock:
            if down:
                if self.shut:
                    return
                self.press(key, True)
                self.down[key] = action
            else:
                self.down.pop(key, None)
                self.press(key, False)
            self.pressed(action, key, down)


def screen(x: float, z: float, yaw: float) -> dict:
    """A way in the world, as the keys on the screen that go there. The game turns keys by yaw. This turns back."""
    cos, sin = math.cos(yaw), math.sin(yaw)
    return {"x": x * cos - z * sin, "z": x * sin + z * cos}


def _value(state: dict, path: str) -> float:
    for name in path.split("."):
        state = state.get(name, 0) if isinstance(state, dict) else 0
    return state if isinstance(state, int | float) else 0
