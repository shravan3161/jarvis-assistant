"""The hands themselves: they read a window of another program and operate it. This runs in the helper, see host.py."""

from __future__ import annotations

import contextlib
import re
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from jarvis.hands import desk
from jarvis.hands.automation import Automation, ControlProblem, act
from jarvis.hands.keyboard import Keyboard, has_used_keys, is_still, pointer
from jarvis.hands.link import OWN, STORE_FRAME, Done, HandProblem, StepFailed, View, bare, without_counts
from jarvis.hands.reading import (
    DIALOG_CLASS,
    PAGE_FRAMEWORKS,
    Place,
    Reader,
    has_two_names,
    message_box_of,
    outermost_pages,
)
from jarvis.hands.rules import BROWSERS, site_of

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from jarvis.hands.automation import Node
    from jarvis.hands.link import AppWindow, Doing, Expected, State

PAUSE = 0.25
# So long the real program of a Store app may take to wake up.
STORE_SECONDS = 3.0
# A browser shows its own controls first and the page a moment later, but not while its window is covered.
PAGE_SECONDS, FRONT_SECONDS = 2.0, 5.0
NO_PAGE_YET = ("", "about:blank")
ROOT_CLASS = "BrowserRootView"
NAMES_SECONDS = 5.0
# One try can take automation.ANSWER_MS. This has to be longer, or a program that is still starting gets only one.
READ_SECONDS = 25.0
# A window that is just changing fails at once. One that Windows can't read in one go fails only after 12 seconds.
SLOW_SECONDS = 5.0

# The owner is using the window: how long after the last key, and how long Jarvis waits for them.
IN_USE_SECONDS, LONGEST_USE_SECONDS = 2.0, 30.0
# The same for a press that the owner has just asked for and that leaves their cursor and their text alone.
SHORTEST_USE_SECONDS = 1.5
STILL_SECONDS = 20.0
CURSOR_SECONDS = 2.0
# Windows doesn't always let the window come to the front at once.
PUSHES = 3
OPEN_SECONDS = 1.5
SIGN_SECONDS = 0.5

# What Scroll takes for across and down: 0 is one screen back, 3 one forward, 2 not at all.
DIRECTIONS = {"up": (2, 0), "down": (2, 3), "left": (0, 2), "right": (3, 2)}
OPEN = 1
# The address of what is just being written, such as /document/create, ?compose=new or /post-new.php. When that is saved
# for the first time, it gets an address of its own.
UNSAVED = re.compile(r"https?://[^/?#]+[/?#].*\b(?:new|create)(?:\.\w+)?(?:[/?#&]|$)", re.IGNORECASE)


class Hands:
    """The Hand of link.py, for the windows on this desktop."""

    def __init__(self, jarvis: int, folder: Path, is_test: bool) -> None:
        self.on_doing: Callable[[Doing], None] = lambda doing: None
        self._automation = Automation(folder)
        self._desk = desk.Desk(jarvis, is_test)
        self._reader = Reader()
        self._app: AppWindow | None = None
        # The windows of this app that the task has been in. The last one is the one to work in.
        self._way: list[int] = []
        self._known: set[int] = set()
        self._is_first_look = True
        # Windows that have to be read in parts, and apps whose page has been waited for and has no address.
        self._in_parts: set[int] = set()
        self._without_address: set[int] = set()
        # The page of the last reading, and what it was called and where. Behind a message box, that is all there is.
        self._page: Node | None = None
        self._title, self._address = "", ""
        self._own_input = 0

    def windows(self) -> list[AppWindow]:
        return [self._desk.describe(handle) for handle in self._desk.windows()]

    def take(self, window: AppWindow) -> AppWindow:
        desk.keep_screen_on()
        desk.show(window.handle)
        self._way, self._known, self._page = [window.handle], set(self._desk.windows()), None
        self._is_first_look = True
        until = time.monotonic() + STORE_SECONDS
        found = self._desk.describe(window.handle)
        while found.program == STORE_FRAME and time.monotonic() < until:
            time.sleep(PAUSE)
            found = self._desk.describe(window.handle)
        try:
            self._app = replace(found, root_name=_root_name(self._read(window.handle, with_all=False)))
        except _Closed as closed:
            raise HandProblem("closed") from closed
        return self._app

    def read(self) -> View | None:
        self._check_that_owner_can_see()
        intruder = self._go_on()
        while self._way:
            try:
                return replace(self._view_of(self._way[-1]), intruder=intruder)
            except _Closed:
                self._go_on()
        return None

    def press(self, number: int, expected: Expected, hurry: bool = False) -> Done:
        node = self._ready(number, "press", expected, hurry)
        return self._act(number, lambda: _press(node, self._reader.windows.get(number, 0)))

    def choose(self, number: int, option: str, expected: Expected) -> Done:
        node = self._ready(number, "choose", expected)
        if self._reader.controls[number].kind == "slider":
            try:
                value = float(option.strip().rstrip("%"))
            except ValueError:
                raise StepFailed("no number", number) from None
            return self._act(number, lambda: _set_slider(node, value))
        if desk.is_drop_down_list(node.get("NativeWindowHandle")):
            return self._choose_in_window(number, node.get("NativeWindowHandle"), option)
        return self._choose_entry(number, node, option)

    def fill(self, number: int, text: str, add: bool, by_keys: bool, expected: Expected) -> Done:
        node = self._ready(number, "fill", expected)
        lines, is_on_page = self._reader.lines_of(node), node.get("FrameworkId") in PAGE_FRAMEWORKS
        if "\n" in text and lines == "one":
            raise StepFailed("one line", number)
        # With add the old text is put in once more, so all of it has to be known. The keyboard leaves it as it is.
        old = node.get("ValueValue") if add else ""
        is_known = not add or old == self._reader.state_of(number, node)[1]
        can_be_set = is_known and node.get("IsValuePatternAvailable") and not node.get("ValueIsReadOnly")
        # The message boxes of most chats don't notice it when their text is put in, and nothing tells them from others.
        if can_be_set and not by_keys and not (is_on_page and lines == "several"):
            try:
                return Done(is_sure=act(lambda: _put_in(node, old + text, is_on_page)))
            except ControlProblem as problem:
                if problem.kind != "unable":
                    return _unsure(problem, number)
        # Where a line break isn't welcome, the key for it sends the form.
        if "\n" in text and lines != "several":
            raise StepFailed("one line", number)
        return self._type(number, node, text, expected, is_new=not add)

    def key(self, number: int, key: str, expected: Expected) -> Done:
        node = self._ready(number, "type", expected)
        keyboard = self._keyboard_for(number, node, expected)
        if keyboard is None:
            return Done(typed=0, hindrance="owner")
        keyboard.press(key)
        self._remember_own_input(keyboard)
        return Done(typed=0, hindrance=keyboard.hindrance) if keyboard.hindrance else Done()

    def scroll(self, number: int, to: str) -> Done:
        self._check_that_owner_can_see()
        self._wait_for_the_owner()
        if empty := self._reader.empty.get(number):
            return self._act(number, lambda: empty.pattern("ScrollItem").ScrollIntoView())
        scrollers = self._reader.scrollers
        node = scrollers.get(number) if number else self._page or next(iter(scrollers.values()), None)
        if node is None:
            raise StepFailed("unable", number)
        across, down = DIRECTIONS[to]
        return self._act(number, lambda: node.pattern("Scroll").Scroll(across, down))

    def _go_on(self) -> str:
        """Moves on to a window that the app has opened, and back when one has closed.

        Returns the name of another program that has opened a window, if there is one.
        """
        now = self._desk.windows()
        new = [self._desk.describe(handle) for handle in reversed(now) if handle not in self._known]
        self._known = set(now)
        self._way += [window.handle for window in new if window.path == self._app.path]
        while self._way and not desk.is_open(self._way[-1]):
            self._way.pop()
        others = [window for window in new if window.path != self._app.path and window.program != OWN]
        return others[-1].description if others else ""

    def _view_of(self, handle: int) -> View:
        window = self._desk.describe(handle)
        desk.show(handle)
        in_browser = window.program in BROWSERS
        root = self._look(handle, needs_page=in_browser or self._page is not None, in_browser=in_browser)
        box = message_box_of(root) if in_browser else None
        self._page = None if box else _page_of(root, window.title)
        if not box:
            self._title, self._address = _title_and_address(window.title, self._page, in_browser)
        parts = [box or self._page] if in_browser else root.children()
        self._is_first_look = False
        self._reader.start_over()
        controls = self._reader.list_all(parts, Place(address=self._address)) if desk.takes_input(handle) else []
        for popup in desk.popups_of(handle):
            # Of a browser's own windows, such as its menus, only the one for choosing a file matters.
            if in_browser and desk.class_of(popup) != DIALOG_CLASS:
                continue
            with contextlib.suppress(_Closed):
                controls += self._reader.list_all([self._read(popup)], Place())
        window = replace(window, root_name=_root_name(root))
        return View(window, self._title, self._address, tuple(controls), chooses_file=self._reader.chooses_file)

    def _look(self, handle: int, needs_page: bool, in_browser: bool) -> Node:
        if not needs_page:
            return self._look_for_names(handle) if self._is_first_look else self._read(handle)
        is_in_front = False
        until = time.monotonic() + PAGE_SECONDS
        while True:
            root = self._read(handle)
            page = _page_of(root, desk.title_of(handle))
            if (page and page.get("ValueValue") not in NO_PAGE_YET) or (self._address and message_box_of(root)):
                return root
            if page and page.children() and not in_browser and self._address in NO_PAGE_YET:
                # Some apps, such as Spotify, are a page that never has an address. There is nothing to wait for.
                return root
            if page and not in_browser and handle in self._without_address:
                return root
            if time.monotonic() > until:
                if is_in_front:
                    break
                # A reading without the page says nothing about it. It can be hidden because the window is covered.
                self._bring_to_front(handle)
                is_in_front, until = True, time.monotonic() + FRONT_SECONDS
            time.sleep(PAUSE)
        if page:
            if not in_browser:
                # Once is enough. Otherwise every step would take so long.
                self._without_address.add(handle)
            return root
        raise HandProblem("dark" if desk.is_screen_off() else "no page")

    def _look_for_names(self, handle: int) -> Node:
        """A window that has just opened may still be empty. Some programs never say what is in theirs."""
        until = time.monotonic() + NAMES_SECONDS
        while not has_two_names(root := self._read(handle)) and desk.takes_input(handle):
            if time.monotonic() > until:
                raise HandProblem("empty")
            # Jarvis ends a helper that says nothing for too long.
            self.on_doing("")
            time.sleep(PAUSE)
        return root

    def _read(self, handle: int, with_all: bool = True) -> Node:
        """A window that is just changing sometimes can't be read for a moment, and a busy program lets one wait."""
        until = time.monotonic() + READ_SECONDS
        if with_all and desk.is_frame_around_a_page(handle):
            self._in_parts.add(handle)
        while True:
            began = time.monotonic()
            try:
                if with_all and handle in self._in_parts:
                    return self._automation.read_in_parts(handle)
                return self._automation.read_window(handle, with_all)
            except ControlProblem as problem:
                if problem.kind == "unclear" and time.monotonic() - began > SLOW_SECONDS:
                    # The same question would get the same answer.
                    self._in_parts.add(handle)
                if not desk.is_open(handle):
                    raise _Closed from problem
                if time.monotonic() > until:
                    raise HandProblem("silent") from problem
                self.on_doing("")
                time.sleep(PAUSE)

    def _ready(self, number: int, way: str, expected: Expected, hurry: bool = False) -> Node:
        """The control as it is at this moment, if it can be used in this way."""
        self._check_that_owner_can_see()
        self._wait_for_the_owner(hurry)
        self._check(expected)
        node = self._again(number)
        if self._desk.is_own(node.process):
            raise StepFailed("own", number)
        if not node.get("IsEnabled"):
            raise StepFailed("greyed out", number)
        if number and way not in self._reader.controls[number].can:
            raise StepFailed("unable", number)
        return node

    def _check(self, expected: Expected) -> None:
        """Nothing happens when something isn't as it was when the step was decided on."""
        for number, state in expected.items():
            if not self._is_as_expected(number, state):
                raise StepFailed("changed", number)

    def _is_as_expected(self, number: int, state: State) -> bool:
        name, value, is_on = state
        if number:
            node = self._again(number)
            _, value_now, is_on_now = self._reader.state_of(number, node)
            is_same_name = name is None or self._reader.is_called(name, number, node)
            return is_same_name and (value is None or bare(value) == bare(value_now)) and is_on == is_on_now
        title, address = self._title, self._address
        if self._page or not address:
            in_browser = self._app.program in BROWSERS
            page = self._again(0) if self._page else None
            title, address = _title_and_address(desk.title_of(self._way[-1]), page, in_browser)
        is_same_page = value is None or _is_same_page(value, address)
        return is_same_page and (name is None or without_counts(title) == without_counts(name))

    def _again(self, number: int) -> Node:
        """Number 0 is the page."""
        node = self._reader.nodes.get(number) if number else self._page
        if node is None:
            raise StepFailed("gone" if number else "unable", number)
        is_dialog = number and self._reader.controls[number].kind == "dialog"
        try:
            return self._automation.read_again(node, with_all=is_dialog)
        except ControlProblem as problem:
            if problem.kind == "silent":
                raise HandProblem("silent") from problem
            raise StepFailed("gone", number) from problem

    def _act(self, number: int, do: Callable[[], object]) -> Done:
        self.on_doing("")
        try:
            return Done(is_sure=act(do))
        except ControlProblem as problem:
            return _unsure(problem, number)

    def _choose_in_window(self, number: int, box: int, option: str) -> Done:
        entries: list[str] = []
        asked = self._act(number, lambda: entries.extend(desk.entries_of(box)))
        place = _place_of(option, entries)
        if asked.is_sure and place is None:
            raise StepFailed("no option", number, tuple(entries))
        return self._act(number, lambda: desk.choose_entry(box, place)) if asked.is_sure else asked

    def _choose_entry(self, number: int, node: Node, option: str) -> Done:
        opened = self._act(number, lambda: node.pattern("ExpandCollapse").Expand())
        if not opened.is_sure:
            return opened
        try:
            entries = self._entries_of(node, option)
            names = [entry.get("Name") for entry in entries]
            place = _place_of(option, names)
            if place is None:
                raise StepFailed("no option", number, tuple(dict.fromkeys(names)))
            return self._act(number, lambda: entries[place].pattern("SelectionItem").Select())
        finally:
            # Many lists close by themselves after a choice. That they can't be closed again says nothing about it.
            with contextlib.suppress(StepFailed):
                self._act(number, lambda: node.pattern("ExpandCollapse").Collapse())

    def _entries_of(self, node: Node, option: str) -> list[Node]:
        """Those of an open list. It can lie in the box itself or in a window of its own, and takes a moment."""
        until = time.monotonic() + OPEN_SECONDS
        entries: list[Node] = []
        while time.monotonic() < until and _place_of(option, [entry.get("Name") for entry in entries]) is None:
            time.sleep(PAUSE)
            try:
                places = [self._automation.read_again(node, with_all=True)]
                places += [self._automation.read_window(popup) for popup in desk.popups_of(self._way[-1])]
            except ControlProblem:
                continue
            entries = [entry for place in places for entry in _all_of_type(place, "ListItem")]
        return entries

    def _type(self, number: int, node: Node, text: str, expected: Expected, is_new: bool) -> Done:
        keyboard = self._keyboard_for(number, node, expected)
        if keyboard is None:
            return Done(typed=0, hindrance="owner")
        holds_text = bool(bare(self._reader.state_of(number, node)[1]))
        old = ("goes" if is_new else "stays") if holds_text else ""
        self.on_doing("typing")
        told = time.monotonic()

        def still_there() -> None:
            nonlocal told
            if time.monotonic() - told > SIGN_SECONDS:
                self.on_doing("typing")
                told = time.monotonic()

        typed = keyboard.write(text, old, still_there)
        self._remember_own_input(keyboard)
        return Done(typed=typed, hindrance=keyboard.hindrance)

    def _keyboard_for(self, number: int, node: Node, expected: Expected) -> Keyboard | None:
        """Puts the cursor into the field, which also brings its window to the front.

        This can take most of a minute, and the owner may have gone to another chat meanwhile. So it checks once more.
        None: the owner doesn't stop typing.
        """

        def has_cursor() -> bool:
            try:
                focused = self._automation.focused()
            except ControlProblem:
                return False
            return focused is not None and focused.id == node.id

        def is_ready() -> bool:
            return has_cursor() and desk.front_window() in self._own_windows()

        if not self._wait_until_still():
            return None
        self._act(number, node.element.SetFocus)
        for push in range(PUSHES + 1):
            if _comes_true(is_ready, CURSOR_SECONDS):
                break
            if push == PUSHES:
                raise StepFailed("no cursor", number)
            if not self._wait_until_still():
                return None
            desk.push_to_front(self._way[-1])
            self._act(number, node.element.SetFocus)
        # The owner may have begun to type meanwhile.
        if not self._wait_until_still():
            return None
        self.on_doing("")
        self._check(expected)
        return Keyboard(desk.front_window(), has_cursor)

    def _bring_to_front(self, handle: int) -> None:
        """Not as long as the owner is typing somewhere else. The rest of it would land in this window."""
        if self._wait_until_still():
            desk.bring_to_front(handle)
        self.on_doing("")

    def _wait_until_still(self) -> bool:
        """What the owner is typing elsewhere mustn't land in the field."""
        until = time.monotonic() + STILL_SECONDS
        while not is_still():
            if time.monotonic() > until:
                return False
            self.on_doing("waiting")
            time.sleep(PAUSE)
        return True

    def _wait_for_the_owner(self, hurry: bool = False) -> None:
        """As long as they are using the same window. hurry: only for a moment, and then the step is taken all the same.

        Somebody who watches Jarvis often moves the mouse. That alone changes nothing in the window, so it goes on.
        """
        until = time.monotonic() + (SHORTEST_USE_SECONDS if hurry else LONGEST_USE_SECONDS)
        used, place, last_used = desk.last_input(), pointer(), time.monotonic()
        has_used_keys()
        while self._is_in_use():
            if time.monotonic() > until:
                if hurry:
                    return
                raise HandProblem("in use")
            self.on_doing("in use")
            time.sleep(PAUSE)
            used_before, place_before = used, place
            used, place = desk.last_input(), pointer()
            # The wheel changes the time of the last input too, but moves no pointer and is no key.
            has_only_moved = used == used_before or place != place_before
            if has_used_keys() or not has_only_moved:
                last_used = time.monotonic()
            elif time.monotonic() - last_used >= IN_USE_SECONDS:
                return

    def _is_in_use(self) -> bool:
        used = desk.last_input()
        is_recent = used != self._own_input and desk.seconds_since(used) < IN_USE_SECONDS
        return is_recent and desk.front_window() in self._own_windows()

    def _remember_own_input(self, keyboard: Keyboard) -> None:
        if keyboard.hindrance == "owner":
            # The last input was theirs.
            return
        # Windows notes it a moment after it was sent.
        time.sleep(PAUSE / 5)
        self._own_input = desk.last_input()

    def _own_windows(self) -> list[int]:
        return [self._way[-1], *desk.popups_of(self._way[-1])]

    def _check_that_owner_can_see(self) -> None:
        if self._desk.is_closed_to_the_owner():
            raise HandProblem("locked")


class _Closed(Exception):
    """The window has closed while it was being read."""


def _comes_true(check: Callable[[], bool], seconds: float) -> bool:
    until = time.monotonic() + seconds
    while not check():
        if time.monotonic() > until:
            return False
        time.sleep(PAUSE)
    return True


def _unsure(problem: ControlProblem, number: int) -> Done:
    """Only a clear refusal means that nothing has happened."""
    if problem.kind in ("greyed out", "unable"):
        raise StepFailed(problem.kind, number) from problem
    return Done(is_sure=False)


def _press(node: Node, window: int) -> None:
    """The way that the control offers, never the mouse or the keyboard. window: the nearest one around it."""
    handle = node.get("NativeWindowHandle")
    is_on_page = node.get("FrameworkId") in PAGE_FRAMEWORKS
    can_be_selected = node.get("IsSelectionItemPatternAvailable") and not node.get("SelectionItemIsSelected")
    if handle and desk.is_button(handle):
        desk.click(handle)
    elif can_be_selected and not is_on_page:
        # In the lists of Windows, Invoke is a double click. For an entry that is selected already, that comes next.
        node.pattern("SelectionItem").Select()
        desk.tell_of_choice(window)
    elif node.get("IsInvokePatternAvailable"):
        node.pattern("Invoke").Invoke()
    elif node.get("IsTogglePatternAvailable"):
        node.pattern("Toggle").Toggle()
    elif can_be_selected:
        node.pattern("SelectionItem").Select()
    elif node.get("IsExpandCollapsePatternAvailable"):
        pattern = node.pattern("ExpandCollapse")
        pattern.Collapse() if node.get("ExpandCollapseExpandCollapseState") == OPEN else pattern.Expand()
    else:
        node.pattern("LegacyIAccessible").DoDefaultAction()


def _put_in(field: Node, text: str, is_on_page: bool) -> None:
    handle = field.get("NativeWindowHandle")
    # The fields of Windows know only this line break.
    text = text if is_on_page else re.sub("\r?\n", "\r\n", text)
    if desk.is_field(handle):
        desk.write_into(handle, text)
    else:
        field.pattern("Value").SetValue(text)


def _set_slider(node: Node, value: float) -> None:
    if node.get("IsRangeValuePatternAvailable") and not node.get("RangeValueIsReadOnly"):
        node.pattern("RangeValue").SetValue(value)
    else:
        node.pattern("Value").SetValue(f"{value:g}")


def _all_of_type(node: Node, kind: str) -> list[Node]:
    found = []
    waiting = node.children()[::-1]
    while waiting:
        inner = waiting.pop()
        if inner.type == kind:
            found.append(inner)
        waiting += reversed(inner.children())
    return found


def _page_of(window: Node, title: str) -> Node | None:
    """The page that the window is about. Others can lie beside it, such as a side panel."""
    pages = outermost_pages(window)
    named = [page for page in pages if page.get("Name") and title.startswith(page.get("Name"))]
    return next(iter(named or pages), None)


def _root_name(window: Node) -> str:
    return next((child.get("Name") for child in window.children() if child.get("ClassName") == ROOT_CLASS), "")


def _title_and_address(title: str, page: Node | None, in_browser: bool) -> tuple[str, str]:
    """A browser adds its own name to the title of its window."""
    if page is None:
        return title, ""
    return (page.get("Name") if in_browser else "") or title, page.get("ValueValue")


def _is_same_page(before: str, now: str) -> bool:
    return now == before or (UNSAVED.match(before) is not None and site_of(now) == site_of(before))


def _place_of(option: str, names: list[str]) -> int | None:
    return next((place for place, name in enumerate(names) if _plain(name) == _plain(option)), None)


def _plain(name: str) -> str:
    return " ".join(name.split()).lower()
