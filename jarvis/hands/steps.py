"""The steps of a task in another app: what Claude asks for, what the rules and the owner say, and what came of it."""

from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime
from typing import TYPE_CHECKING, Any

from jarvis import log
from jarvis.cancel import Cancelled
from jarvis.errors import Declined
from jarvis.hands.account import UNSURE, Account
from jarvis.hands.cards import (
    CHANGED_AFTER_YES,
    HINDRANCES,
    answers_in,
    step_card,
    step_in_words,
    text_card,
    why_not,
)
from jarvis.hands.link import A_PART, CURSOR, EMPTY, UNKNOWN, Control, HandProblem, StepFailed, bare
from jarvis.hands.owner import LOOKING, Owner
from jarvis.hands.prompts import hands_tools
from jarvis.hands.rules import RESULTS, is_search_field, judge_enter, judge_step, rests_on
from jarvis.hands.scene import News, Scene
from jarvis.hands.view import HOLDS_VALUE, is_private_there, write_down
from jarvis.reminders import spelled_out
from jarvis.safety.files import PathRefused, judge_read, resolve
from jarvis.safety.levels import ALLOWED, Level
from jarvis.safety.orders import is_dictated, is_in_their_words, is_ordered
from jarvis.voice.text import yes_or_no

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from jarvis.hands.account import Taken
    from jarvis.hands.cards import Going, Words
    from jarvis.hands.link import Done, Expected, Hand
    from jarvis.safety.approvals import Card
    from jarvis.safety.levels import Ruling
    from jarvis.tools.registry import Services

# How long after a step the window is read, and how long after that once more if nothing has changed.
SETTLE_SECONDS = (0.5, 1.0)
SHORTEST_WAIT, LONGEST_WAIT = 1, 10
# A text that is longer than this or has several lines isn't replaced without a question, unless Jarvis has written it.
MOST_REPLACED = 100

LABELS = {
    "look": "Looking",
    "press": "Pressing",
    "choose": "Choosing",
    "fill": "Filling in",
    "key": "Pressing a key",
    "scroll": "Scrolling",
    "wait": "Waiting",
    "finish": "Finishing",
}
SWITCHES = {"tick box", "switch"}
SETTERS = {"option", "switch", "box", "slider"}
# On those, all other keys would change something without a look at the rules.
FREE_KEYS = {"Escape", "Tab"}
# The page as something that a key is pressed in. It has no name, because nobody knows what has the cursor there.
PAGE = Control(0, 0, "page", "", can=("type",))
PATH = re.compile(r"[A-Za-z]:[\\/]|\\\\|%\w+%|~[\\/]")

REFUSED = "Refused: {reason}"
NO_PROOF = "Show in shows whom or what this is about, with lines that prove it, such as the name of the open chat."
USE_PRESS = "Use press or choose for this."
PRIVATE_TEXT = (
    "Passwords, codes, and card, account and ID numbers are for the owner to type. Finish, and say which field is "
    "waiting."
)
CONTROL_CHARACTER = "This text has a character in it that no field takes."
NOT_ANSWERED = "{said} But {app} hasn't answered yet. It may or may not have been done."
HOLDS_OTHER = "{said} But the field doesn't hold exactly this text now."
DOES_NOT_SAY = "{said} But this field doesn't say what it holds, so the text may be there. Don't fill it in again."
ALL_TYPED = "Typed all {n} characters into line {line}."
PARTLY_TYPED = "Typed only {n} of {most} characters into line {line}, because {reason}."
NOT_PRESSED = "The key wasn't pressed, because {reason}."
SEE_FIRST = "Not finished yet: look at what has changed first, then finish."


class NotDone(Exception):
    """The step wasn't taken, or not as it was meant. The text says so to Claude. The rest of its reply isn't run."""


class Steps:
    """The tools of the loop, one method for each. They return what Claude is told, or raise NotDone or StepFailed."""

    scene = Scene
    labels = LABELS

    def __init__(self, hand: Hand, services: Services, asked: str, task: str) -> None:
        self._hand = hand
        self._s = services
        self._asked = asked
        self._task = task
        self._owner = Owner(services)
        self._scene = self.scene(hand, services, self._owner)
        self._tools = {tool.name: tool for tool in self._own_tools()}
        # What the fields hold that Jarvis has filled in.
        self._own_texts: dict[int, str] = {}
        # What it has filled in, chosen and ticked since something was last sent, as it stands on a card.
        self._answers: dict[int, str] = {}
        self._facts: dict[str, Any] = {}
        # Whether this reply of Claude's has done something whose result Claude hasn't seen yet.
        self._is_unseen = False
        self.account = Account()
        self.count = 0
        # For a press that ends the work, when the caller finds out in another way what came of it. Then the window isn't
        # read again, which takes seconds in a large one. The rules and the owner's say are the same.
        self.is_last = False
        # What finish was called with.
        self.ending: tuple[bool, str] | None = None
        hand.on_doing = self._owner.hear

    @property
    def app(self) -> str:
        return self._scene.app

    @property
    def seconds(self) -> float:
        """How long the work has taken, without the time spent waiting for the owner."""
        return self._owner.watch.seconds

    @property
    def schemas(self) -> list[dict[str, Any]]:
        return [tool.to_dict() for tool in self._tools.values()]

    def start(self) -> str:
        """Finds the window, and returns the first message."""
        shown = self._scene.open(self._asked, self._task)
        return f"Now: {spelled_out(datetime.now())}\n\n<task>\n{self._task}\n</task>\n\n{shown}"

    def find(
        self, wanted: Callable[[Collection[Control]], Control | None], seconds: float, every: float
    ) -> Control | None:
        """Reads the window until this finds something in it, without asking Claude. None: the time is up."""
        until = time.monotonic() + seconds
        while (found := wanted(self._scene.controls.values())) is None and time.monotonic() < until:
            self._scene.pause(every)
            self._scene.read()
            if self._scene.why_over:
                return None
        return found

    def run(self, call: dict[str, Any]) -> tuple[str, bool]:
        """Runs a call of Claude's. Returns what Claude is told, and whether the rest of its reply may follow."""
        name = call["name"]
        self._facts = {"tool": name if name in self.labels else "unknown"}
        started, status = time.monotonic(), "failed"
        if name != "finish":
            self.count += 1
            self._owner.begin_step(call["id"], self.labels.get(name, "Unknown step"), self._about(call["input"]))
        try:
            text = self._answer(name, call["input"])
            status = "done"
        except NotDone as problem:
            text = str(problem)
        except Declined:
            status = "declined"
            raise
        except Cancelled:
            status = "stopped"
            raise
        finally:
            self._owner.end_step(status)
            self._facts["controls"] = len(self._scene.view.controls)
            log.event("hands", **self._facts, status=status, seconds=time.monotonic() - started)
        return text, status == "done"

    def skip(self, call: dict[str, Any]) -> None:
        self._owner.skip_step(call["id"], self.labels.get(call["name"], "Unknown step"))

    def end_turn(self) -> None:
        """All calls of a reply have run, and Claude looks at what came of them."""
        self._is_unseen = False
        self._owner.see(LOOKING)

    def leave(self) -> None:
        self._owner.leave()

    # The tools

    def look(self, find: str, number: int) -> str:
        said = self._scene.read()
        if self._scene.why_over:
            raise NotDone(said)
        return self._scene.told(said, News(), write_down(self._scene.view, find, number))

    def press(self, number: int, does: str, shows: list[int]) -> str:
        control = self._control(number, "press")
        kind = "press"
        if control.kind in SWITCHES:
            kind = "switch off" if control.is_on else "switch on"
        words, taken = self._begin(kind, number)
        judged = judge_step(control, self._scene.view, does)
        expected = self._agreed(words, taken, control, judged, shows, does)
        done, news = self._take(words, taken, lambda: self._press(number, expected))
        self._note_answer(control, words, taken)
        return self._told(f"Pressed line {number}.", done, news, control)

    def choose(self, number: int, option: str, does: str, shows: list[int]) -> str:
        control = self._control(number, "choose")
        words, taken = self._begin("choose", number, option)
        judged = judge_step(control, self._scene.view, does, option)
        expected = self._agreed(words, taken, control, judged, shows, does, option)
        done, news = self._take(words, taken, lambda: self._hand.choose(number, option, expected))
        self._note_answer(control, words, taken)
        return self._told(f'Chose "{option}" in line {number}.', done, news, control)

    def fill(self, number: int, text: str, add: bool, keys: bool, saves: bool) -> str:
        """saves: the site keeps the text at once. Then there is no button that the owner could be asked about."""
        control = self._control(number, "fill")
        text = text.replace("\r\n", "\n")
        self._check_text(control, text, add)
        words, taken = self._begin("add" if add else "fill" if control.value else "write", number)
        expected = self._as_it_is(control)
        holds_owners = self._holds_owners_text(control)
        result = "delete" if holds_owners and not add else "save" if saves else ""
        if result:
            self._facts |= {"result": result, "level": RESULTS[result].level.name}
            card, expected = text_card(self._scene.view, words, RESULTS[result], number, text, self._asked)
            self._ask(taken, card, RESULTS[result])
        done, news = self._take(words, taken, lambda: self._hand.fill(number, text, add, keys, expected))
        self._note_answer(control, words, taken)
        after = self._scene.controls.get(number, PAGE)
        before = control.value if add and control.value != UNKNOWN else ""
        if not (holds_owners and add):
            # A text of the owner's stays theirs, also with something of Jarvis's behind it.
            self._own_texts[number] = after.value
        self._facts |= {"way": "direct" if done.typed is None else "keys", "characters": len(text)}
        said = _what_was_filled_in(done, len(text), number)
        if done.hindrance:
            taken.note = f", but only {done.typed} of {len(text)} characters" if done.typed else ""
        elif bare(after.value) != bare(before + text):
            # Editors that keep their text elsewhere say that they are empty.
            is_silent = after.value == UNKNOWN or A_PART in after.states or (done.typed and not bare(after.value))
            taken.note = f", but the field {"doesn't say what it holds" if is_silent else "holds something else"}"
            said = (DOES_NOT_SAY if is_silent else HOLDS_OTHER).format(said=said)
        told = self._told(said, done, news, control)
        if taken.note or done.hindrance:
            raise NotDone(told)
        return told

    def key(self, number: int, key: str, shows: list[int]) -> str:
        control = self._control(number, "type") if number else PAGE
        # Without a number it goes to whatever has the cursor. In a closed box, an arrow key alone changes the choice.
        gets_it = [control] if number else [other for other in self._scene.view.controls if CURSOR in other.states]
        if key not in FREE_KEYS and any(other.kind in SETTERS for other in gets_it):
            raise NotDone(REFUSED.format(reason=USE_PRESS))
        words, taken = self._begin("key", number, key)
        judged = judge_enter(control, self._scene.view) if key == "Enter" else ("open", ALLOWED)
        expected = self._agreed(words, taken, control, judged, shows)
        self._facts["way"] = "keys"
        done, news = self._take(words, taken, lambda: self._hand.key(number, key, expected))
        self._note_answer(control, words, taken)
        if done.hindrance:
            raise NotDone(self._scene.told(NOT_PRESSED.format(reason=HINDRANCES[done.hindrance]), news))
        return self._told(f"Pressed {key}.", done, news, control)

    def scroll(self, number: int, to: str) -> str:
        is_empty = number and EMPTY in self._control(number, "").states
        where = "to another part" if is_empty else to
        self._owner.see(f"scrolling {where}")
        done = self._hand.scroll(number, to)
        return self._told(f"Scrolled {where}.", done, self._scene.news(*self._pauses))

    def wait(self, seconds: int) -> str:
        seconds = min(max(seconds, SHORTEST_WAIT), LONGEST_WAIT)
        self._owner.see("waiting")
        started = time.monotonic()
        news = self._scene.wait(float(seconds))
        return self._scene.told(f"Waited {time.monotonic() - started:.0f} s.", news)

    def finish(self, done: bool, report: str) -> str:
        if done and self._is_unseen:
            raise NotDone(SEE_FIRST)
        self.ending = (done, report)
        return ""

    def _own_tools(self) -> list[Any]:
        return hands_tools(self)

    @property
    def _pauses(self) -> tuple[float, ...]:
        return SETTLE_SECONDS

    # What the rules and the owner say

    def _answer(self, name: str, args: Any) -> str:
        if name not in self._tools:
            raise NotDone(f"There is no tool called {name}.")
        if not isinstance(args, dict):
            raise NotDone(f"Invalid arguments for function {name}: they have to be an object.")
        if self._scene.why_over and name != "finish":
            raise NotDone(self._scene.why_over)
        try:
            return self._tools[name].call(args)
        except StepFailed as failed:
            options = "\n".join(failed.options)
            raise NotDone(self._scene.told(why_not(failed), self._scene.news(), options)) from failed
        except ValueError as error:
            if error.__cause__ is None:
                raise
            # The SDK has checked the arguments, and says what is wrong with them.
            raise NotDone(str(error)) from error

    def _control(self, number: int, way: str) -> Control:
        control = self._scene.control(number, way)
        self._facts["kind"] = control.kind
        return control

    def _check_text(self, control: Control, text: str, add: bool) -> None:
        if is_private_there(self._scene.view, control.number, control.value + text if add else text):
            raise NotDone(REFUSED.format(reason=PRIVATE_TEXT))
        if any(unicodedata.category(char) == "Cc" and char != "\n" for char in text):
            raise NotDone(REFUSED.format(reason=CONTROL_CHARACTER))
        if control.is_one_line and "\n" in text:
            raise StepFailed("one line", control.number)
        if A_PART in control.states and not add:
            # Ctrl+A takes also what no card can show.
            raise StepFailed("a part", control.number)
        if "\n" not in text and PATH.match(text.strip()):
            try:
                ruling = judge_read(resolve(text.strip(), self._s.paths), self._s.paths)
            except PathRefused:
                return
            if ruling.level == Level.BLOCK:
                raise NotDone(REFUSED.format(reason=ruling.reason))

    def _holds_owners_text(self, control: Control) -> bool:
        """Whether a text is there that is more than a word or two and doesn't come from Jarvis alone."""
        old = control.value.strip()
        is_long = len(old) > MOST_REPLACED or "\n" in old
        return old == UNKNOWN or (is_long and old != self._own_texts.get(control.number, "").strip())

    def _agreed(
        self,
        words: Words,
        taken: Taken,
        control: Control,
        judged: tuple[str, Ruling],
        shows: list[int],
        does: str = "",
        option: str = "",
    ) -> Expected:
        """Asks the owner if the rules say so. Returns what has to be as it is now when the step is taken."""
        result, ruling = judged
        self._facts |= {"does": does, "result": result, "level": ruling.level.name}
        others = rests_on(control, self._scene.view, option)
        if ruling.level == Level.ALLOW:
            return self._as_it_is(control, others)
        if ruling.level == Level.BLOCK:
            raise NotDone(REFUSED.format(reason=ruling.reason))
        shows = list(dict.fromkeys(shows))
        if not self._prove_something(shows, control, is_needed=result != "unknown"):
            raise NotDone(REFUSED.format(reason=NO_PROOF))
        earlier = [line for number, line in self._answers.items() if line and number not in self._scene.rows]
        card, expected, going = step_card(self._scene.view, words, ruling, control.number, shows, self._asked, earlier)
        self._ask(taken, card, ALLOWED if self._is_said(result, control, going) else ruling)
        return self._as_it_is(control, others) | expected

    def _is_said(self, result: str, control: Control, going: Going) -> bool:
        """Whether the owner has said it themselves: each word of a message and whom it goes to, or that just this button
        is to be pressed. That one tells nothing else about what it does."""
        said = self._s.said()
        if result == "unknown":
            is_a_name = yes_or_no(control.name) == "unclear"
            return is_a_name and is_in_their_words(control.name, said) and is_ordered("press", said)
        if result != "send" or going.has_more or not (going.whom and going.texts):
            return False
        return is_dictated(going.texts, going.whom, said)

    def _as_it_is(self, control: Control, others: Collection[int] = ()) -> Expected:
        """The step needs the same page, the same control and, of the rest of the window, only these others."""
        view = self._scene.view
        expected: Expected = {0: (view.title if 0 in others else None, view.address, True)}
        expected |= {other.number: other.state for other in view.controls if other.number in others}
        if control.number:
            expected[control.number] = control.state
        return expected

    def _prove_something(self, shows: list[int], control: Control, is_needed: bool) -> bool:
        """An entry or tab that isn't open says nothing about whom a step is for, nor does what is pressed itself."""
        lines = [self._scene.controls.get(number) for number in shows if number]
        is_vague = any(line is None or (line.kind in ("entry", "tab") and not line.is_on) for line in lines)
        return not is_vague and (not is_needed or bool(set(shows) - {control.number}))

    def _ask(self, taken: Taken, card: Card, ruling: Ruling) -> None:
        try:
            self._facts["answer"] = self._owner.ask(card, ruling)
        except Declined as declined:
            self._facts["answer"] = declined.answer
            taken.outcome = "the owner didn't agree"
            raise
        taken.is_agreed = True

    # Taking a step

    def _press(self, number: int, expected: Expected) -> Done:
        return self._hand.press(number, expected, hurry=True) if self.is_last else self._hand.press(number, expected)

    def _begin(self, kind: str, number: int, more: str = "") -> tuple[Words, Taken]:
        words = step_in_words(kind, self.app, self._scene.rows.get(number), more)
        return words, self.account.begin(words.short)

    def _note_answer(self, control: Control, words: Words, taken: Taken) -> None:
        """A form can have several pages. On the card of the last one the owner sees what stood on the others too."""
        if taken.outcome == "not done":
            return
        agreed_to = self._facts["result"] if taken.is_agreed else ""
        is_answer = control.kind in {"field", *SETTERS, *SWITCHES} and not is_search_field(control)
        if agreed_to == "send" or (agreed_to == "save" and not is_answer):
            self._answers.clear()
        elif is_answer and agreed_to != "save":
            # An answer that the site keeps at once doesn't wait for anything. The others still do.
            # Some pages turn by themselves as soon as something is chosen.
            self._answers |= answers_in(self._scene.rows, [control.number]) or {control.number: words.short}

    def _take(self, words: Words, taken: Taken, do: Callable[[], Done]) -> tuple[Done, News]:
        """Takes a step and reads the window. As long as that hasn't happened, nobody knows what came of the step."""
        self._answers |= answers_in(self._scene.rows, self._answers)
        self._owner.see(words.doing)
        self._s.has_acted.set()
        self._is_unseen = True
        taken.outcome = UNSURE
        try:
            done = do()
        except StepFailed as failed:
            taken.outcome = "not done"
            if failed.kind == "changed" and taken.is_agreed:
                said = f"{why_not(failed)} {CHANGED_AFTER_YES}"
                raise NotDone(self._scene.told(said, self._scene.news())) from failed
            raise
        except HandProblem as problem:
            if problem.is_sure:
                taken.outcome = "not done"
            raise
        finally:
            self._owner.hear("")
        try:
            news = News() if self.is_last else self._scene.news(*self._pauses)
        except Declined:
            # The step has led to a site that Jarvis may not use. So it was taken.
            taken.outcome = "done"
            raise
        if done.is_sure:
            taken.outcome = "not done" if done.hindrance and not done.typed else "done"
        return done, news

    def _told(self, said: str, done: Done, news: News, control: Control | None = None) -> str:
        """The line of what holds something is always there. Programs report success even if nothing has come of it."""
        row = self._scene.rows.get(control.number) if control and not self._scene.why_over else None
        holds_something = row and row.control.kind in HOLDS_VALUE | SETTERS | SWITCHES
        more = row.cut if row and holds_something and row.cut not in news.shown else ""
        if not done.is_sure:
            raise NotDone(self._scene.told(NOT_ANSWERED.format(said=said, app=self.app), news, more))
        return self._scene.told(said, news, more)

    def _about(self, args: Any) -> str:
        """The name in the line that a call is about."""
        number = args.get("number") if isinstance(args, dict) else None
        row = self._scene.rows.get(number) if isinstance(number, int) else None
        return row.name if row else ""


def _what_was_filled_in(done: Done, most: int, line: int) -> str:
    if done.typed is None:
        return f"Filled line {line}."
    if done.hindrance:
        return PARTLY_TYPED.format(n=done.typed, most=most, line=line, reason=HINDRANCES[done.hindrance])
    return ALL_TYPED.format(n=most, line=line)
