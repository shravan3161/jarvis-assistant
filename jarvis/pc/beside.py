"""The one way in which a window of another program comes to stand beside Jarvis, whoever has opened it.

Whoever opens something says how its window is told from the others, and present_beside_jarvis() does the rest.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from jarvis.matching import plain, windows_of_program, windows_with_title
from jarvis.pc.base import WindowInfo

if TYPE_CHECKING:
    from collections.abc import Callable, Collection
    from pathlib import Path

    from jarvis.cancel import CancelToken
    from jarvis.pc.base import Pc

# How the title of a browser's window ends, behind that of the page in front. A web app that is installed has no such end.
BROWSERS = {
    "chrome.exe": "google chrome",
    "msedge.exe": "microsoft edge",
    "firefox.exe": "mozilla firefox",
    "brave.exe": "brave",
    "opera.exe": "opera",
}
OPENING_SECONDS = 5.0
# So long an app that is open already has for another window, and a browser for another page.
AGAIN_SECONDS = 1.5
LOOK_EVERY = 0.2

if TYPE_CHECKING:
    # Puts the window with this handle beside Jarvis. False: it can't be moved. None: the owner doesn't want it there.
    Share = Callable[[int], bool | None]
    # The windows that are meant, the best one first. It is told whether the time is up, and may be less strict then.
    Find = Callable[[list[WindowInfo], bool], list[WindowInfo]]

TOLD = {
    "beside": "{joint}put it beside Jarvis, so both can be seen.",
    "front": "{joint}brought it to the front.",
    "behind": ", but Windows didn't let Jarvis bring it to the front.",
    "kept": ", but it isn't beside Jarvis, because the owner has just made Jarvis large.",
    "missing": ", but its window hasn't appeared yet.",
}


@dataclass(frozen=True)
class Presented:
    """What has come of it. "kept": Jarvis stays as large as the owner has made it."""

    how: Literal["beside", "front", "behind", "kept", "missing"]

    def told(self, joint: str = " and ") -> str:
        """The end of the sentence that says what was opened."""
        return TOLD[self.how].format(joint=joint)


def present_beside_jarvis(
    pc: Pc, share: Share | None, token: CancelToken, find: Find, seconds: float, takes_keyboard: bool = True
) -> Presented:
    """Waits for the window, puts it at the left and Jarvis at the right of it, and brings it to the front.

    share: from Desk.split_screen, asked for before the window was opened. None: windows don't stand beside Jarvis.
    seconds: how long the window may take. It is looked for at least once. takes_keyboard: what is typed goes there then.
    """
    until, has_seen_one = time.monotonic() + seconds, False
    while True:
        token.check()
        is_over = time.monotonic() >= until
        found = find(pc.windows(), is_over)
        for window in found if share else []:
            is_there = share(window.handle)
            if is_there is None:
                return Presented("kept")
            if is_there:
                # Where it stands it can be seen, also if Windows doesn't give it the keyboard.
                if takes_keyboard:
                    pc.bring_to_front(window.handle)
                return Presented("beside")
        if found and (is_over or not share):
            if not takes_keyboard:
                return Presented("behind")
            return Presented("front" if pc.bring_to_front(found[0].handle) else "behind")
        if is_over:
            return Presented("missing")
        if found and not has_seen_one:
            # It may only be the picture that an app shows while it starts.
            has_seen_one, until = True, time.monotonic() + seconds
        token.wait(LOOK_EVERY)


def open_beside_jarvis(
    pc: Pc, share: Share | None, token: CancelToken, open_it: Callable[[], None], is_it: Callable[[WindowInfo], bool]
) -> Presented | None:
    """The same for something whose window has no name of its own, such as a page or a file. None: it was only opened,
    because windows don't stand beside Jarvis."""
    if not share:
        open_it()
        return None
    before = pc.windows()
    open_it()
    seconds = AGAIN_SECONDS if any(is_it(window) for window in before) else OPENING_SECONDS
    return present_beside_jarvis(pc, share, token, opened_since(before, is_it), seconds)


# How a window is told from the others


def of_app(name: str, before: Collection[int] = ()) -> Find:
    """before: the windows that the app had already. They only count once the time is up."""
    return lambda windows, is_over: [
        window for window in windows_of_app(name, windows) if is_over or window.handle not in before
    ]


def with_handle(handle: int) -> Find:
    return lambda windows, is_over: [window for window in windows if window.handle == handle]


def of_jarvis(handle: int) -> Find:
    """A window of Jarvis's own, such as its browser. Those aren't among the windows that are looked through."""
    return lambda windows, is_over: [WindowInfo(handle, "", "", "")]


def opened_since(before: list[WindowInfo], is_it: Callable[[WindowInfo], bool]) -> Find:
    """A new window that fits, or one whose title is another one now, as that of a browser with a new page."""
    titles = {window.handle: window.title for window in before}

    def find(windows: list[WindowInfo], is_over: bool) -> list[WindowInfo]:
        new = [window for window in windows if window.handle not in titles]
        fitting = [window for window in windows if is_it(window)]
        changed = [window for window in fitting if titles.get(window.handle) != window.title]
        sure = [window for window in changed if window in new] or changed
        if sure or not is_over:
            return sure
        # It may show the same as before. With several programs nobody knows which one it is.
        return new or (fitting if len({window.program for window in fitting}) == 1 else [])

    return find


def shows_file(path: Path) -> Callable[[WindowInfo], bool]:
    """Most programs have the name of the file in their title. A folder is a window of the File Explorer."""
    name = f" {plain(path.stem)} "
    if path.is_dir():
        return is_explorer
    return lambda window: bool(name.strip()) and name in f" {plain(window.title)} "


def is_explorer(window: WindowInfo) -> bool:
    return window.program.lower() == "explorer.exe"


def is_of_windows(window: WindowInfo) -> bool:
    """The settings, or a folder such as the Recycle Bin."""
    return is_explorer(window) or plain(window.title) == "settings"


def has_tabs(window: WindowInfo) -> bool:
    end = BROWSERS.get(window.program.lower())
    return end is not None and plain(window.title).endswith(end)


def windows_of_app(name: str, windows: list[WindowInfo]) -> list[WindowInfo]:
    """The windows of an installed app, the one that was in front last first.

    Stricter than for close_app, where the owner may mean a page or a document: Notepad with "Word list.txt" isn't Word,
    and neither is WordPad.
    """
    wanted = set(plain(name).split())

    def shares_words(window: WindowInfo) -> bool:
        names = (window.program.rpartition(".")[0], window.description)
        return any(words and (wanted <= words or words <= wanted) for words in (set(plain(n).split()) for n in names))

    if found := windows_of_program(name, [window for window in windows if shares_words(window)]):
        return found
    # Windows runs Store apps and File Explorer under other names, but their titles are or end with their own.
    return [
        window
        for window in windows_with_title(name, windows)
        if not has_tabs(window) and f" {plain(window.title)}".endswith(f" {plain(name)}")
    ]
