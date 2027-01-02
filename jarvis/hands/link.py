"""The helper as Jarvis sees it: what it tells about a window, what it can do there, and the line to it."""

from __future__ import annotations

import ctypes
import json
import os
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from jarvis import log
from jarvis.pc.base import PcProblem, WindowInfo
from jarvis.pc.child import Companion
from jarvis.safety.approvals import HIDDEN

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from jarvis.paths import Paths

# The helper's first answer comes when it has started. On a busy PC that alone has taken 5 to 18 s, and once over 20.
FIRST_SECONDS = 45.0
LOOKING_SECONDS = 20.0
STEP_SECONDS = 10.0
# While it waits for the owner or types, it says all the time that it is still there.
SILENCE_SECONDS = 3.0
LAST_WORDS = 200
ANY_PROCESS = 0xFFFFFFFF

# What stands as the program of a window of Jarvis itself, and of a Store app that nobody can tell from the others.
OWN = "jarvis"
# The program of the window that Jarvis opens for its own work on the web.
OWN_BROWSER = "jarvis's browser"
STORE_FRAME = "applicationframehost"
# The states of the control that gets the keys, and of a field that may hold more text than it tells.
CURSOR = "cursor here"
A_PART = "there may be more"
# The state of a page inside the page that a browser says nothing about. It may still be loading, but what comes from
# another site is often told only once it has been in view, however long one waits.
EMPTY = "nothing in it yet: use scroll with its number"
# Many programs count something in the title, such as new messages.
COUNTS = re.compile(r"[\d()\[\]]+")
NUMBER = re.compile(r"\d+")
# In place of the text of a field that doesn't say what it holds. Nobody knows what would be lost there.
UNKNOWN = "(can't be read)"
# What many chats write behind the name of a person. It changes by itself.
PRESENCE = re.compile(
    r"\s(?:(?:is )?(?:online|typing|recording audio)|active (?:now|.* ago)|click here for .* info"
    r"|last seen (?:(?:today|yesterday|recently|within|on|at|\w+day)\b|\d).*"
    r"|ऑनलाइन|टाइप .*|(?:आ(?:ख\u093c?|\u0959)िरी|अंतिम) बार .*)[\s.…]*$",
    re.IGNORECASE,
)

# What the helper is doing during a step, if that isn't over at once. During the first two it waits for the owner.
Doing = Literal["", "in use", "waiting", "typing"]
# Name, value, and whether it is selected or ticked. Number 0 is the window: its title, its address, and True. None
# stands for what doesn't matter.
State = tuple[str | None, str | None, bool]
Expected = dict[int, State]


@dataclass(frozen=True)
class AppWindow(WindowInfo):
    """A window of another program. program: its file name in small letters, without the ending, such as "chrome"."""

    path: str
    elevated: bool
    # The name of a browser's BrowserRootView: the only place where Chrome says that a window is private.
    root_name: str = ""


@dataclass(frozen=True)
class Control:
    """A button, field, text or other part of a window. dialog and heading: the numbers of those it belongs to, or 0.

    A page inside the page is a part that holds everything of it. The value of a password field is never the real one.
    """

    number: int
    depth: int
    kind: str
    name: str
    value: str = ""
    states: tuple[str, ...] = ()
    dialog: int = 0
    heading: int = 0
    # The page it is on, and the title of the page inside the page that it is in.
    address: str = ""
    frame: str = ""
    can: tuple[str, ...] = ()
    is_visible: bool = True
    is_search: bool = False
    is_password: bool = False
    is_one_line: bool = False

    @property
    def is_on(self) -> bool:
        return "selected" in self.states or "ticked" in self.states

    @property
    def state(self) -> State:
        """What it has to be like when a step is taken that was decided on now. The slider of a song moves by itself."""
        return self.name, None if self.kind == "slider" else self.value, self.is_on


@dataclass(frozen=True)
class View:
    """A window as it was when it was read. controls: all of them, in the window's order, also those out of view.

    intruder: another program whose window has opened since the last reading. chooses_file: Windows asks for a file.
    """

    window: AppWindow
    title: str
    address: str
    controls: tuple[Control, ...]
    intruder: str = ""
    chooses_file: bool = False


@dataclass(frozen=True)
class Done:
    """What became of a step.

    is_sure: False when the program hasn't answered, so that nobody can tell whether the step has happened.
    typed: how many characters went in key by key, or None if the text was put in at once. hindrance: what ended the
    typing early.
    """

    is_sure: bool = True
    typed: int | None = None
    hindrance: str = ""


class HandProblem(Exception):
    """The task is over. kind is a key of PROBLEMS in cards.py.

    is_sure: False when the helper ended or fell silent, so that nobody can tell whether a step under way has happened.
    """

    def __init__(self, kind: str, is_sure: bool = True) -> None:
        super().__init__(kind)
        self.kind = kind
        self.is_sure = is_sure


class StepFailed(Exception):
    """The step wasn't taken, and the task goes on. kind is a key of FAILURES in cards.py.

    number: the control that is the reason. options: what could have been chosen instead.
    """

    def __init__(self, kind: str, number: int = 0, options: tuple[str, ...] = ()) -> None:
        super().__init__(kind)
        self.kind = kind
        self.number = number
        self.options = options


class Hand(Protocol):
    """Reads and operates the windows of other programs. Works in one window at a time."""

    on_doing: Callable[[Doing], None]

    def windows(self) -> list[AppWindow]:
        """Those the owner would call open. The one that was in front last comes first."""
        ...

    def take(self, window: AppWindow) -> AppWindow:
        """From now on this is the window to work in. Shows it, and finds out which program it really belongs to."""
        ...

    def read(self) -> View | None:
        """None: the window has closed, and there is no other one to go on in."""
        ...

    def press(self, number: int, expected: Expected, hurry: bool = False) -> Done:
        """hurry: doesn't wait long for the owner to leave the window alone."""
        ...

    def choose(self, number: int, option: str, expected: Expected) -> Done: ...

    def fill(self, number: int, text: str, add: bool, by_keys: bool, expected: Expected) -> Done: ...

    def key(self, number: int, key: str, expected: Expected) -> Done: ...

    def scroll(self, number: int, to: str) -> Done: ...

    def end(self) -> None:
        """At once, whatever it is doing. Can be called from any thread, and more than once."""
        ...


class Helper:
    """The hand for real windows: a process of its own, because only a process can always be ended."""

    def __init__(
        self, paths: Paths, environment: dict[str, str], is_test: bool, is_card_open: Callable[[], bool]
    ) -> None:
        self.on_doing: Callable[[Doing], None] = lambda doing: None
        self._is_card_open = is_card_open
        self._is_ended = False
        self._has_answered = False
        host = Path(__file__).with_name("host.py")
        args = [str(paths.python), "-I", "-X", "utf8", str(host), str(os.getpid()), str(paths.data / "uia")]
        try:
            self._process = Companion([*args, "test"] if is_test else args, paths.data, environment)
        except PcProblem as problem:
            raise HandProblem("ended") from problem

    def windows(self) -> list[AppWindow]:
        return [AppWindow(**window) for window in self._ask("windows", LOOKING_SECONDS)]

    def take(self, window: AppWindow) -> AppWindow:
        return AppWindow(**self._ask("take", LOOKING_SECONDS, window=asdict(window)))

    def read(self) -> View | None:
        view = self._ask("read", LOOKING_SECONDS)
        return view_from(view) if view else None

    def press(self, number: int, expected: Expected, hurry: bool = False) -> Done:
        return self._step("press", number=number, expected=expected, hurry=hurry)

    def choose(self, number: int, option: str, expected: Expected) -> Done:
        return self._step("choose", number=number, option=option, expected=expected)

    def fill(self, number: int, text: str, add: bool, by_keys: bool, expected: Expected) -> Done:
        return self._step("fill", number=number, text=text, add=add, by_keys=by_keys, expected=expected)

    def key(self, number: int, key: str, expected: Expected) -> Done:
        return self._step("key", number=number, key=key, expected=expected)

    def scroll(self, number: int, to: str) -> Done:
        return self._step("scroll", number=number, to=to)

    def end(self) -> None:
        self._is_ended = True
        self._process.end()

    def _step(self, do: str, **given: Any) -> Done:
        if self._is_card_open():
            # The owner hasn't answered yet. Nothing in a window may change under their eyes, least of all in Jarvis's.
            raise StepFailed("card open")
        # Only the program in front may bring another one there, and Jarvis's window often is.
        ctypes.WinDLL("user32").AllowSetForegroundWindow(ctypes.c_uint(ANY_PROCESS))
        return Done(**self._ask(do, STEP_SECONDS, **given))

    def _ask(self, do: str, seconds: float, **given: Any) -> Any:
        """Sends a request and returns the answer, or raises what the helper says."""
        try:
            self._process.say(json.dumps({"do": do, **given}))
            patience = seconds if self._has_answered else FIRST_SECONDS
            while line := self._process.hear(patience):
                self._has_answered = True
                kind, value = json.loads(line)
                if kind != "doing":
                    return _answer(kind, value)
                self.on_doing(value)
                patience = SILENCE_SECONDS if value else seconds
        except EOFError:
            if not self._is_ended:
                log.event("error", where="helper", text=self._process.last_words()[-LAST_WORDS:])
            raise HandProblem("ended", is_sure=False) from None
        self.end()
        if not self._has_answered:
            log.event("error", where="helper", text=f"didn't start within {FIRST_SECONDS:.0f} s")
            raise HandProblem("not started")
        raise HandProblem("silent", is_sure=False)


def lasting(name: str) -> str:
    """A name without what changes by itself: whether that person is there at the moment."""
    return PRESENCE.sub("", name)


def bare(text: str) -> str:
    """Without white space and hidden characters. Many fields break lines in their own way, or keep a sign of theirs."""
    return "".join(HIDDEN.sub("", text).split())


def view_as_json(view: View) -> dict[str, Any]:
    """Leaves out what is as usual. In a window with thousands of controls that is most of it."""
    controls = [
        {name: value for name, value in vars(control).items() if value != USUAL.get(name)} for control in view.controls
    ]
    return vars(view) | {"window": vars(view.window), "controls": controls}


def view_from(given: dict[str, Any]) -> View:
    controls = tuple(_control_from(control) for control in given["controls"])
    return View(**(given | {"window": AppWindow(**given["window"]), "controls": controls}))


USUAL = {field.name: field.default for field in fields(Control)}


def _control_from(given: dict[str, Any]) -> Control:
    # JSON knows no tuples.
    return Control(**{name: tuple(value) if isinstance(value, list) else value for name, value in given.items()})


def _answer(kind: str, value: Any) -> Any:
    match kind:
        case "answer":
            return value
        case "failed":
            raise StepFailed(value["kind"], value["number"], tuple(value["options"]))
        case "problem":
            raise HandProblem(value)
        case _:
            log.event("error", where="helper", **value)
            raise HandProblem("ended", is_sure=False)


def as_value(texts: Iterable[str]) -> str:
    """The value of a dialog is what it says, so that a text that comes later changes it. A running clock doesn't."""
    return "\n".join(NUMBER.sub("0", text) for text in texts)


def without_counts(title: str) -> str:
    """The title of a window, but not how many messages are new."""
    return " ".join(COUNTS.sub(" ", title).split())
