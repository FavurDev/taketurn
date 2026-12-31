"""Does the player get anywhere? A run can go on for ever with a hero who jumps at a wall, while its rules act all the time."""

SPOT = 0.05  # of the ground he covered. Who stays inside a spot this small gets nowhere


def place_of(thing) -> dict:
    """Where a thing is: x, and y and z if it has them. Nothing when the game does not say."""
    place = {name: at for name in "xyz" if isinstance(thing, dict) and isinstance(at := thing.get(name), int | float)}
    return place if "x" in place else {}


class Stay:
    """How long he has been on one spot. To walk to and fro on it, or to jump up and down, gets him nowhere. To climb does."""

    def __init__(self, within: float | None = None):
        self.within = within  # how wide the spot is, in the game's units. Without it: a part of the ground
        self.ground: dict = {}  # for x and z: the lowest and the highest of the attempt
        self.spot: dict = {}  # for x, y and z: the same since he came to this spot
        self.since = 0.0, 0.0  # when that was: in seconds of play, and in the game's time
        self.now = 0.0  # seconds on this spot
        self.longest = 0.0, 0.0, ""  # the longest stay: how long, since when in the game's time, and where

    def see(self, thing, played: float, t: float) -> None:
        place = place_of(thing)
        if not place:
            return
        wide = max((high - low for low, high in self.ground.values()), default=0) * SPOT if self.within is None else self.within
        for name, at in place.items():
            low, high = self.spot.get(name, (at, at))
            if name == "y":  # up may be the way on. A hair higher than the last jump is no way
                if name in self.spot and max(low - at, at - high) <= (high - low) * SPOT:
                    continue
                self.since = played, t
            else:
                left, right = self.ground.get(name, (at, at))
                self.ground[name] = min(left, at), max(right, at)
                if max(high, at) - min(low, at) > wide:  # he left the spot
                    self.spot, self.since = {one: (here, here) for one, here in place.items()}, (played, t)
                    break
            self.spot[name] = min(low, at), max(high, at)
        self.now = played - self.since[0]
        if self.now > self.longest[0]:
            self.longest = self.now, self.since[1], ", ".join(f"{name} {at:.4g}" for name, at in place.items())
