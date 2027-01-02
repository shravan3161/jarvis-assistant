"""Typing. It goes to whatever has the cursor, so it stops as soon as that may be anything but the right field."""

from __future__ import annotations

import ctypes
import time
import unicodedata
from ctypes import wintypes
from typing import TYPE_CHECKING, Literal

from jarvis.hands.desk import front_window, last_input, seconds_since, window_around

if TYPE_CHECKING:
    from collections.abc import Callable

KEYS = {
    "Enter": 0x0D,
    "Escape": 0x1B,
    "Tab": 0x09,
    "Up": 0x26,
    "Down": 0x28,
    "Left": 0x25,
    "Right": 0x27,
    "Page Up": 0x21,
    "Page Down": 0x22,
    "Home": 0x24,
    "End": 0x23,
}
SHIFT, CONTROL, BACKSPACE, LETTER_A = 0x10, 0x11, 0x08, 0x41
# Among the navigation keys. Without this mark Windows takes them for those on the number pad.
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28}
JOINER = "\u200d"
VARIATIONS = {"\ufe0e", "\ufe0f"}

LETTER_PAUSE = 0.01
# How often it looks where the cursor is, in letters.
CURSOR_EVERY = 5
STILL_SECONDS = 1.0
# A mouse on a table trembles.
MOST_PIXELS = 5
# A letter from SendInput is this key. All others are the owner's.
OWN_KEY = 0xE7
IS_DOWN = 0x8000

INPUT_KEYBOARD = 1
KEY_EXTENDED, KEY_UP, KEY_UNICODE = 0x1, 0x2, 0x4

_user32 = ctypes.WinDLL("user32")
_user32.GetAsyncKeyState.restype = ctypes.c_ushort


class _Key(ctypes.Structure):
    _fields_ = [
        ("code", wintypes.WORD),
        ("letter", wintypes.WORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class _Input(ctypes.Structure):
    # Windows expects the size of the largest of three kinds of input, which is the one for the mouse.
    _fields_ = [("kind", wintypes.DWORD), ("key", _Key), ("rest", ctypes.c_ubyte * 8)]


class Keyboard:
    """Types into one field. hindrance says why it had to stop, and is empty as long as it hasn't."""

    def __init__(self, window: int, has_cursor: Callable[[], bool]) -> None:
        self._window = window
        self._has_cursor = has_cursor
        self._pointer = _pointer()
        self.hindrance = ""

    def write(self, text: str, old: Literal["", "goes", "stays"], still_there: Callable[[], None]) -> int:
        """Returns how many characters it has typed. still_there is called all the time, because that can take a while.

        old: what becomes of the text in the field, or empty if the field says that there is none. Some editors keep
        theirs somewhere else, and Ctrl+A would take all of it.
        """
        typed = 0
        if old and self._is_free(with_cursor=True):
            self._send_with(CONTROL, LETTER_A if old == "goes" else KEYS["End"])
            if old == "goes" and not text and not self.hindrance:
                self._send_key(BACKSPACE)
        for count, letter in enumerate(letters_of(text)):
            time.sleep(LETTER_PAUSE)
            if not self._is_free(with_cursor=count % CURSOR_EVERY == 0):
                break
            if letter == "\n":
                # Enter alone sends the message in most chats.
                self._send_with(SHIFT, KEYS["Enter"])
            else:
                self._send(_written(letter))
            if self.hindrance:
                break
            typed += len(letter)
            still_there()
        return typed

    def press(self, key: str) -> None:
        if self._is_free(with_cursor=True):
            self._send_key(KEYS[key])

    def _send_key(self, key: int) -> None:
        self._send([_pressed(key), _pressed(key, KEY_UP)])

    def _send_with(self, held: int, key: int) -> None:
        # All in one go, so that nothing can come between and no key stays down.
        self._send([_pressed(held), _pressed(key), _pressed(key, KEY_UP), _pressed(held, KEY_UP)])

    def _send(self, inputs: list[_Input]) -> None:
        """Windows doesn't always take them, for example while the screen is being locked."""
        taken = _user32.SendInput(len(inputs), (_Input * len(inputs))(*inputs), ctypes.sizeof(_Input))
        if taken != len(inputs):
            self.hindrance = "refused"

    def _is_free(self, with_cursor: bool) -> bool:
        if not self.hindrance:
            if window_around(front_window()) != self._window:
                self.hindrance = "window"
            elif _is_any_key_down() or _distance(_pointer(), self._pointer) > MOST_PIXELS:
                self.hindrance = "owner"
            elif with_cursor and not self._has_cursor():
                self.hindrance = "cursor"
        return not self.hindrance


def is_still() -> bool:
    """Whether nobody has used keyboard and mouse for a moment."""
    return seconds_since(last_input()) >= STILL_SECONDS


def pointer() -> tuple[int, int]:
    return _pointer()


def has_used_keys() -> bool:
    """Whether a key or a button of the mouse is down, or was since this was last asked."""
    # Windows forgets it for each key that it is asked about, so it is asked about all of them.
    return any([_user32.GetAsyncKeyState(key) for key in range(1, 255) if key != OWN_KEY])


def letters_of(text: str) -> list[str]:
    """Each letter together with its signs, so that it never ends in the middle of one.

    A line break stays alone, whatever is around it, because it needs a key of its own.
    """
    letters: list[str] = []
    for char in text:
        is_sign = unicodedata.category(char).startswith("M") or char == JOINER or char in VARIATIONS
        can_join = letters and "\n" not in (char, letters[-1])
        if can_join and (is_sign or letters[-1].endswith(JOINER)):
            letters[-1] += char
        else:
            letters.append(char)
    return letters


def _written(letter: str) -> list[_Input]:
    """A letter as Windows takes it from programs, whatever the keyboard has."""
    data = letter.encode("utf-16-le")
    codes = [int.from_bytes(data[place : place + 2], "little") for place in range(0, len(data), 2)]
    return [
        _Input(INPUT_KEYBOARD, _Key(letter=code, flags=KEY_UNICODE | flags)) for code in codes for flags in (0, KEY_UP)
    ]


def _pressed(key: int, flags: int = 0) -> _Input:
    return _Input(INPUT_KEYBOARD, _Key(code=key, flags=flags | (KEY_EXTENDED if key in EXTENDED else 0)))


def _is_any_key_down() -> bool:
    """Also a button of the mouse."""
    return any(_user32.GetAsyncKeyState(key) & IS_DOWN for key in range(1, 255) if key != OWN_KEY)


def _pointer() -> tuple[int, int]:
    place = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(place))
    return place.x, place.y


def _distance(one: tuple[int, int], other: tuple[int, int]) -> int:
    return max(abs(one[0] - other[0]), abs(one[1] - other[1]))
