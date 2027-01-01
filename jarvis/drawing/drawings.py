"""Makes the drawings, several at a time: Claude writes the page, and a hidden browser turns it into a file."""

from __future__ import annotations

import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jarvis import log
from jarvis.drawing.artist import Artist
from jarvis.drawing.canvas import Canvas
from jarvis.drawing.notes import Portfolio
from jarvis.drawing.page import about, framed
from jarvis.drawing.typefaces import faces_for
from jarvis.errors import ToolFailed
from jarvis.sites.edge import BrowserGone, Hidden, PageError, find_browser
from jarvis.sites.web import Web

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from jarvis.cancel import CancelToken
    from jarvis.drawing.sizes import Size
    from jarvis.insets import Inset
    from jarvis.paths import Paths
    from jarvis.sites.edge import Browser

# So many hidden browsers at most. The first one always may start, and another one only with so much memory free, and not
# before the last one has taken what it needs. Claude writes meanwhile, which takes far longer than the browser's part.
MOST_BROWSERS = 4
MEMORY_FOR_ANOTHER = 500 * 2**20
SECONDS_TO_SETTLE = 4.0

TRIAL = "Nothing can be drawn in a trial run."
NO_BROWSER = "Microsoft Edge isn't on this PC, and Jarvis needs it to turn a drawing into a picture."
NO_MEMORY = (
    "The drawing is written, but the PC has too little free memory at the moment to turn it into a picture. After some "
    "apps or browser tabs are closed, the same call finishes it at once."
)
BROKE_DOWN = "The drawing is written, but turning it into a picture broke down. The same call tries only that again."


@dataclass(frozen=True)
class Order:
    """What is to be drawn. before: the page it begins with. is_change: only what the wish says becomes different;
    otherwise it is a new drawing, or another version of an old one. Without a wish, the page stays as it is."""

    wish: str
    size: Size
    ending: str
    insets: tuple[Inset, ...] = ()
    before: str = ""
    is_change: bool = False


@dataclass(frozen=True)
class Drawn:
    """data: the finished file. page: what Claude has written. about: what can be seen, in one sentence."""

    data: bytes
    page: str
    about: str


class Drawings:
    def __init__(self, paths: Paths, *, is_trial: bool = False, **mind: Any) -> None:
        """mind: what the artist needs to ask Claude. In a trial run no browser starts and nothing is fetched."""
        own = paths.data / "drawings"
        self.portfolio = Portfolio(own / "pages")
        self._browsers = Browsers(own)
        # The websites use the same ones.
        self._typefaces = paths.data / "sites" / "fonts"
        self._mind = mind
        self._is_trial = is_trial
        # Pages that have been written, and paid for, and couldn't be turned into a file yet.
        self._waiting: dict[Order, tuple[str, list[str]]] = {}

    def make(self, order: Order, token: CancelToken, tell: Callable[[str], None]) -> Drawn:
        """tell: gets a few words about what is going on. Raises ToolFailed or Cancelled."""
        if self._is_trial:
            raise ToolFailed(TRIAL)
        if not find_browser():
            raise ToolFailed(NO_BROWSER)
        artist = Artist(**self._mind, token=token, tell=tell)
        with self._browsers.one(token) as take, closing(Web(token)) as web:
            page, failed = self._waiting.pop(order, None) or _written(artist, order)
            browser = take()
            if not browser:
                self._waiting[order] = page, failed
                raise ToolFailed(NO_MEMORY)

            def show(page: str) -> tuple[list[str], list[str]]:
                faces, missing = faces_for(page, self._typefaces, web.get)
                return canvas.show(framed(page, order.size, faces, order.insets)), missing

            try:
                canvas = Canvas(browser, order.size)
                if order.wish:
                    page = artist.look_over(page, failed, show, canvas.look)
                else:
                    show(page)
                tell("saving it")
                data = canvas.save(order.ending)
            except (BrowserGone, PageError) as broken:
                token.check()
                log.event("drawing", broken=type(broken).__name__)
                self._waiting[order] = page, failed
                raise ToolFailed(BROKE_DOWN) from broken
        return Drawn(data, page, about(page))


class Browsers:
    """The hidden browsers of the drawings under way. Each has a profile of its own, because two can't share one."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._lock = threading.Lock()
        self._taken: set[int] = set()
        self._last_start = 0.0

    @contextmanager
    def one(self, token: CancelToken) -> Iterator[Callable[[], Browser | None]]:
        """Gives what hands out a browser for one drawing, and closes that one at the end. If no other is open, it starts
        right away: that takes a while, and Claude takes longer."""
        number = self._claim(is_first=True)
        hidden = self._begun(number, token)

        def take() -> Browser | None:
            nonlocal number, hidden
            while number is None:
                token.check()
                number = self._claim(is_first=False)
                if number is None:
                    token.wait(0.2)
            hidden = hidden or self._begun(number, token)
            return hidden.take() if hidden else None

        try:
            yield take
        finally:
            try:
                if hidden:
                    hidden.close()
            finally:
                with self._lock:
                    self._taken.discard(-1 if number is None else number)

    def _begun(self, number: int | None, token: CancelToken) -> Hidden | None:
        if number is None:
            return None
        hidden = Hidden(self._folder / (f"browser-{number + 1}" if number else "browser"), token)
        hidden.begin()
        return hidden

    def _claim(self, is_first: bool) -> int | None:
        """The number of a browser that may start now, or None. is_first: only if there is no other."""
        with self._lock:
            if self._taken and (is_first or len(self._taken) >= MOST_BROWSERS or not self._has_room()):
                return None
            number = next(number for number in range(MOST_BROWSERS) if number not in self._taken)
            self._taken.add(number)
            self._last_start = time.monotonic()
            return number

    def _has_room(self) -> bool:
        import psutil

        is_settled = time.monotonic() - self._last_start >= SECONDS_TO_SETTLE
        return is_settled and psutil.virtual_memory().available >= MEMORY_FOR_ANOTHER


def _written(artist: Artist, order: Order) -> tuple[str, list[str]]:
    if not order.wish:
        return order.before, []
    if order.is_change:
        return artist.change(order.wish, order.size, order.insets, order.before)
    return artist.draw(order.wish, order.size, order.ending, order.insets, order.before), []
