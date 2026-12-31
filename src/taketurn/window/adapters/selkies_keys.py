"""Key names and characters of the Selkies backend, looked up in the desktop's own key map.

Nothing here guesses. A key is found in the map that the X server uses at that moment, so the code
that is sent and the code that is expected back are the same one. A character that the map does not
hold is refused before anything is sent.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from taketurn.errors import InputRejectedError

SHIFT_KEYSYM = 0xFFE1

# X11 keysym numbers of the key names that the other backends accept too, in lower case.
_NAMED_KEYSYMS: tuple[tuple[str, int], ...] = (
    ("enter", 0xFF0D),
    ("return", 0xFF0D),
    ("tab", 0xFF09),
    ("escape", 0xFF1B),
    ("esc", 0xFF1B),
    ("space", 0x20),
    ("backspace", 0xFF08),
    ("delete", 0xFFFF),
    ("insert", 0xFF63),
    ("home", 0xFF50),
    ("end", 0xFF57),
    ("left", 0xFF51),
    ("up", 0xFF52),
    ("right", 0xFF53),
    ("down", 0xFF54),
    ("pageup", 0xFF55),
    ("page_up", 0xFF55),
    ("prior", 0xFF55),
    ("pagedown", 0xFF56),
    ("page_down", 0xFF56),
    ("next", 0xFF56),
    ("shift", 0xFFE1),
    ("shift_l", 0xFFE1),
    ("shift_r", 0xFFE2),
    ("ctrl", 0xFFE3),
    ("control", 0xFFE3),
    ("control_l", 0xFFE3),
    ("control_r", 0xFFE4),
    ("alt", 0xFFE9),
    ("alt_l", 0xFFE9),
    ("alt_r", 0xFFEA),
    ("super", 0xFFEB),
    ("super_l", 0xFFEB),
    ("super_r", 0xFFEC),
    ("win", 0xFFEB),
    ("meta", 0xFFEB),
)
_FIRST_FUNCTION_KEYSYM = 0xFFBE
_FUNCTION_KEYS = 12

# Bit that each held modifier key sets, as X11 and xkb number them.
_MODIFIER_BITS: tuple[tuple[int, int], ...] = (
    (0xFFE1, 1),
    (0xFFE2, 1),
    (0xFFE3, 4),
    (0xFFE4, 4),
    (0xFFE9, 8),
    (0xFFEA, 8),
    (0xFFEB, 64),
    (0xFFEC, 64),
)

# Characters that name a key rather than a letter.
_CONTROL_CHARACTERS: tuple[tuple[str, int], ...] = (
    ("\n", 0xFF0D),
    ("\r", 0xFF0D),
    ("\t", 0xFF09),
)


@dataclass(frozen=True)
class KeyStroke:
    """One key of the map.

    Args:
        keycode: Code of the key in X11 numbers.
        shifted: Whether Shift has to be held for this character.
        modifier: Modifier bit that the key sets while it is down, or 0.
    """

    keycode: int
    shifted: bool
    modifier: int

    @property
    def evdev(self) -> int:
        """Return the Linux input code, which is what the Wayland side takes."""
        return self.keycode - 8


def _keysym(key: str) -> tuple[int, ...]:
    """Return the keysym numbers that stand for a name or a character."""
    for char, number in _CONTROL_CHARACTERS:
        if key == char:
            return (number,)
    if len(key) == 1:
        code = ord(key)
        if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF:
            return (code,)
        return (0x1000000 + code,)
    name = key.lower()
    for known, number in _NAMED_KEYSYMS:
        if name == known:
            return (number,)
    if name[0] == "f" and name[1:].isdigit() and 1 <= int(name[1:]) <= _FUNCTION_KEYS:
        return (_FIRST_FUNCTION_KEYSYM + int(name[1:]) - 1,)
    return ()


class KeyMap:
    """The key map of the X server at one moment.

    Args:
        first_keycode: Code of the first row.
        rows: Keysyms of each keycode, as ``GetKeyboardMapping`` gives them.
    """

    def __init__(self, first_keycode: int, rows: Sequence[Sequence[int]]) -> None:
        self._found: dict[int, tuple[int, bool]] = {}
        for level in (0, 1):  # a key that needs no Shift comes first
            for index, row in enumerate(rows):
                if len(row) > level and row[level]:
                    self._found.setdefault(row[level], (first_keycode + index, level == 1))

    def find(self, key: str) -> KeyStroke:
        """Return the key for a name such as ``"enter"`` or a character such as ``"!"``.

        Raises:
            InputRejectedError: If the key map has no such key. Nothing has been sent then.
        """
        if not key:
            raise InputRejectedError(key_repr=key, reason="a key name must not be empty")
        for keysym in _keysym(key):
            found = self._found.get(keysym)
            if found is not None:
                modifier = 0
                for held, bit in _MODIFIER_BITS:
                    if held == keysym:
                        modifier = bit
                return KeyStroke(keycode=found[0], shifted=found[1], modifier=modifier)
        safe = key.encode("unicode_escape").decode("ascii")
        if "+" in key and len(key) > 1:
            raise InputRejectedError(
                key_repr=safe, reason="one key at a time; use hotkey for a combination"
            )
        raise InputRejectedError(key_repr=safe, reason="the desktop's key map has no such key")
