"""Jarvis's own browser: a window to work in, for one piece of work at a time, and one to show the owner something."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Protocol

from jarvis import log
from jarvis.browser.page import Page
from jarvis.browser.window import NoWindow
from jarvis.browser.wire import WireProblem

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from jarvis.browser.downloads import Downloads
    from jarvis.browser.wire import Wire
    from jarvis.cancel import CancelToken
    from jarvis.viewer import Viewer

LOOK_EVERY = 0.1
# What is asked next is often about the same page. But WhatsApp alone keeps 400 MB, on a PC that may have little.
REST_AFTER, LEAVE_AFTER = 60.0, 600.0
CLOSE_SECONDS = 5.0


class Window(Protocol):
    """What the browser needs of its window. The tests have one that nobody sees."""

    address: str
    handle: int

    @property
    def is_open(self) -> bool: ...

    @property
    def is_shown(self) -> bool:
        """Whether it stands on the screen, in front or behind others."""
        ...

    @property
    def is_looked_at(self) -> bool:
        """Whether the owner has had it in front of them since it opened, and hasn't put it away."""
        ...

    def wire(self) -> Wire:
        """The line to its page. Opens the window if it isn't there, and gives another line than before then."""
        ...

    def show(self) -> None:
        """In front of everything, without taking the keyboard from what the owner is typing in."""
        ...

    def show_beside(self, put: Callable[[int], bool]) -> bool:
        """Lets the owner watch, beside Jarvis, and returns when it stands still. put: does that with this handle. False:
        it doesn't stand there, and nothing covers Jarvis."""
        ...

    def step_back(self) -> None:
        """The owner has done their part in it, so it goes out of sight again, and works on there."""
        ...

    def wake(self) -> None:
        """Makes sure that the page can be worked in, wherever the window is."""
        ...

    def rest(self) -> None:
        """Nothing is being done in it for now, so the PC may have its memory back. The page stays as it is."""
        ...

    def close(self) -> None: ...


class _Place:
    """A window with its page. After the window was closed and has opened again, it is another page."""

    def __init__(self, window: Window) -> None:
        self.window = window
        self.now: Page | None = None
        self._wire: Wire | None = None
        self._opening = threading.Lock()

    def page(self) -> Page:
        """Opens the window if it isn't there. Raises NoWindow or WireProblem."""
        with self._opening:
            wire = self.window.wire()
            if self.now is None or wire is not self._wire:
                self.now, self._wire = Page(wire), wire
            return self.now


class Browser:
    """Is a Viewer too: other parts of Jarvis show pages in it."""

    def __init__(self, window: Window, stage: Window, downloads: Downloads, otherwise: Viewer) -> None:
        """stage: the window that the owner is shown something in. What they see there stays, while Jarvis works in the
        other one. otherwise: shows a page when that window can't be opened.
        """
        self.window = window
        self.downloads = downloads
        # Something still goes on in the page after the work, such as a message that waits for a connection.
        self.goes_on = False
        self._otherwise = otherwise
        self._workplace, self._stage = _Place(window), _Place(stage)
        # One piece of work may hold another, as when the general way finishes what a known way couldn't.
        self._work = threading.RLock()
        self._resting: threading.Timer | None = None
        self._showing = threading.Lock()
        self._to_show = ("", "")

    def page(self) -> Page:
        """The page to work in. Raises NoWindow or WireProblem."""
        return self._workplace.page()

    @contextmanager
    def work(self, token: CancelToken) -> Iterator[Page]:
        """The page for one piece of work. Another one that wants it waits until this one is over."""
        while not self._work.acquire(timeout=LOOK_EVERY):
            token.check()
        unregister = token.on_cancel(self.interrupt)
        try:
            self._stay()
            self.goes_on = False
            self.window.wake()
            yield self.page()
        finally:
            self._later(REST_AFTER, self._rest)
            unregister()
            self._work.release()

    # What follows happens only between two pieces of work.

    def _stay(self) -> None:
        if self._resting:
            self._resting.cancel()

    def _later(self, seconds: float, do: Callable[[], None]) -> None:
        """Unless other work comes before."""
        self._stay()

        def begin() -> None:
            if self._work.acquire(blocking=False):
                try:
                    if self.window.is_open:
                        do()
                finally:
                    self._work.release()

        self._resting = threading.Timer(seconds, begin)
        self._resting.name, self._resting.daemon = "browser-rest", True
        self._resting.start()

    def _rest(self) -> None:
        self.window.rest()
        self._later(LEAVE_AFTER, self._leave)

    def _leave(self) -> None:
        """A window that nobody has looked at goes. Who is signed in stays noted."""
        if self.goes_on or self.downloads.is_busy or self.window.is_looked_at:
            self._later(LEAVE_AFTER, self._leave)
            return
        self.window.close()
        until = time.monotonic() + CLOSE_SECONDS
        while self.window.is_open and time.monotonic() < until:
            time.sleep(LOOK_EVERY)

    def show(self, address: str, title: str = "") -> None:
        """Shows the owner a page. Returns at once, because the window can need some seconds the first time."""
        self._to_show = (address, title)
        threading.Thread(target=self._show, name="browser-show", daemon=True).start()

    def _show(self) -> None:
        with self._showing:
            (address, title), self._to_show = self._to_show, ("", "")
            if not address:
                # Another one was faster, and has shown the last of them.
                return
            try:
                self._stage.page().begin_to_go(address)
                self._stage.window.show()
            except (NoWindow, WireProblem) as problem:
                log.event("problem", where="browser", text=f"nothing can be shown: {problem}")
                self._otherwise.show(address, title)

    def interrupt(self) -> None:
        """Whoever waits for an answer of the page gets none any more."""
        if self._workplace.now:
            self._workplace.now.interrupt()
