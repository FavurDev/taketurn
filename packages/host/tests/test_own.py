"""The library's words for our own window, where the library itself knows no window. With a made-up window: the real one is in test_webview.py."""

import base64

import pytest
from taketurn.errors import InputRejectedError, ObservationError, WindowNotFoundError
from taketurn.window.adapters.base import KeyAction, WindowPlatformAdapter
from taketurn.window.models import Bounds, CoordinateSpace, WindowSelector

from taketurn_host import system
from taketurn_host.browsers import Surface
from taketurn_host.own import Own, key_of
from taketurn_host.pipe import Refused


class Fake(Surface):
    """Our window, three pixels wide and two high."""

    front, page = True, 1

    def __init__(self):
        self.helper, self.told, self.refuses = self, [], False

    def ask(self, do, seconds=1, **more):
        self.told.append((do, more))
        if do == "raise":
            self.front = True
        if do == "picture":
            if self.refuses:
                raise Refused("held")
            return {"wide": 3, "high": 2, "pixels": base64.b64encode(bytes(range(24))).decode()}
        return {"surface": {"inside": [3, 2]}}.get(do, {"said": "ok"})

    def sight(self):
        return self.page

    def poll(self):
        return None

    def listed(self):
        return ["this one"]


@pytest.fixture
def its():
    fake = Fake()
    return fake, Own(lambda handle: fake if handle == "7" else None)


def test_the_library_takes_it_for_a_window(its):
    _, own = its
    assert isinstance(own, WindowPlatformAdapter) and own.capability_profile().platform == "macos"
    assert own.enumerate_windows(WindowSelector(handle="7")) == ["this one"] and own.enumerate_windows() == []
    assert own.get_bounds("7").client == Bounds(0, 0, 3, 2, CoordinateSpace.CLIENT)
    assert own.is_alive("7") and not own.is_alive("8")
    with pytest.raises(WindowNotFoundError):
        own.get_bounds("8")


def test_a_picture_is_of_the_page_and_a_part_of_it_can_be_had(its):
    fake, own = its
    whole = own.capture_client_area("7")
    assert (whole.width, whole.height, whole.pixels) == (3, 2, bytes(range(24)))
    part = own.capture_client_area("7", Bounds(1, 1, 2, 1, CoordinateSpace.CLIENT))
    assert part.pixels == bytes(range(16, 24))
    fake.refuses = True
    with pytest.raises(ObservationError, match="held"):
        own.capture_client_area("7")


def test_a_key_goes_down_only_in_front_and_always_comes_up(its):
    fake, own = its
    own.send_key("7", "w", KeyAction.DOWN)
    fake.front = False
    with pytest.raises(InputRejectedError):
        own.send_key("7", "a", KeyAction.DOWN)
    own.send_key("7", "w", KeyAction.UP)
    own.send_key("8", "w", KeyAction.UP)  # the window is gone, and so is its key
    assert [(more["code"], more["up"]) for do, more in fake.told if do == "gamekey"] == [("KeyW", False), ("KeyW", True)]
    assert own.bring("7") and fake.front
    own.send_key("7", "space", KeyAction.PRESS)
    assert [(more["code"], more["up"]) for do, more in fake.told if do == "gamekey"][2:] == [("Space", False), ("Space", True)]


def test_the_names_of_keys():
    assert key_of("LEFT") == ("ArrowLeft", "ArrowLeft", 37, "") and key_of("7") == ("7", "Digit7", 55, "7")
    assert key_of("W")[:3] == ("W", "KeyW", 87) and key_of(" ") == key_of("space") and key_of("/")[1] == "Slash"
    with pytest.raises(InputRejectedError):
        key_of("nothing")


def test_it_clicks_nowhere(its):
    with pytest.raises(InputRejectedError):
        its[1].send_pointer("7", None, None)


def test_the_host_uses_it_where_the_library_knows_no_window(monkeypatch):
    monkeypatch.setattr(system, "OWN", True)
    assert isinstance(system.polite_adapter(), Own)
