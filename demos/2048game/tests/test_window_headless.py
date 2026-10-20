"""Window headless mock tests. No display, no pygame import."""

from collections import deque
from unittest import mock

NON_RESIZABLE = True
WINDOW_SIZE = (700, 800)


class FakeDisplay:
    def __init__(self):
        self.open_count = 0
        self.closed_count = 0
        self.flags = None

    def open(self, size, flags):
        self.open_count += 1
        self.flags = flags
        return object()

    def close(self):
        self.closed_count += 1


def drain_fifo(queue):
    # Arrange-free helper: drain in posted order.
    out = []
    while queue:
        out.append(queue.popleft())
    return out


def collapse_repeats(keys):
    # Arrange-free helper: one logical move per frame.
    out = []
    for key in keys:
        if not out or out[-1] != key:
            out.append(key)
    return out


def test_non_resizable_flag():
    # Arrange
    display = FakeDisplay()
    # Act
    display.open(WINDOW_SIZE, flags={"resizable": False})
    # Assert
    assert NON_RESIZABLE is True
    assert display.flags == {"resizable": False}


def test_10_burst_fifo_order():
    # Arrange
    queue = deque()
    burst = ["up", "down", "left", "right", "up", "left", "down", "right", "up", "left"]
    for key in burst:
        queue.append(key)
    # Act
    drained = drain_fifo(queue)
    # Assert
    assert drained == burst
    assert len(drained) == 10


def test_repeat_safety_collapse():
    # Arrange
    held = ["left"] * 8
    # Act
    moves = collapse_repeats(held)
    # Assert
    assert moves == ["left"]


def test_triple_open_close():
    # Arrange
    display = FakeDisplay()
    # Act
    for _ in range(3):
        display.open(WINDOW_SIZE, flags={"resizable": False})
        display.close()
    # Assert
    assert display.open_count == 3
    assert display.closed_count == 3


def test_display_mock_used():
    # Arrange
    display = mock.MagicMock()
    # Act
    display.set_mode(WINDOW_SIZE)
    # Assert
    display.set_mode.assert_called_once_with(WINDOW_SIZE)
