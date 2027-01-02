"""One piece of work on WhatsApp: opening it, letting the owner sign in once by phone, and finding whom they mean."""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from jarvis import log
from jarvis.browser.page import PageProblem
from jarvis.browser.window import NoWindow
from jarvis.browser.wire import WireProblem
from jarvis.errors import ToolFailed
from jarvis.language import has_devanagari
from jarvis.lines import Line
from jarvis.pc.beside import of_jarvis, present_beside_jarvis
from jarvis.safety.untrusted import untrusted
from jarvis.whatsapp.names import (
    Pick,
    as_said,
    in_latin,
    is_family,
    is_relative,
    names_of_family,
    part_that_was_said,
    pick,
)
from jarvis.whatsapp.page import Chat, NotFound, OtherChat, WhatsAppPage, is_title

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from jarvis.cancel import CancelToken
    from jarvis.pc.beside import Share
    from jarvis.tools.registry import Services

# WhatsApp itself needs that long on a PC that is short of memory.
LOADING_SECONDS = 75.0
SIGN_IN_SECONDS, AFTER_SCAN_SECONDS = 180.0, 120.0
LOOK_EVERY = 0.3
MOST_DIALOGS = 5
FIRST_LETTERS = 3
SHORTEST_NAME = 3

SIGN_IN = Line(
    "WhatsApp needs your phone once. Open WhatsApp there, tap Linked devices, then Link a device, and point it at the "
    "code on the screen.",
    "WhatsApp को एक बार आपका फ़ोन चाहिए। फ़ोन पर WhatsApp खोलिए, Linked devices में Link a device दबाइए, और उसे "
    "स्क्रीन के कोड पर रखिए।",
)
SIGN_IN_HINT = "On your phone: WhatsApp › Linked devices › Link a device. Point it at the code in Jarvis's browser."

NO_BROWSER = "Jarvis's own browser isn't there right now, so WhatsApp can't be used."
NOT_SIGNED_IN = (
    "WhatsApp isn't signed in yet: nobody has scanned the code in Jarvis's browser window within 3 minutes. Nothing "
    "was done. When the owner is ready with their phone, call this again. It is needed only once. Don't try the WhatsApp "
    "app of this PC instead."
)
NOT_READY = "WhatsApp hasn't finished loading in Jarvis's browser. The PC may be slow, or the internet connection."
REFUSES = "WhatsApp doesn't accept this browser: it asks for a newer one. An update of Microsoft Edge WebView2 helps."
CLOSED = "Jarvis's browser window was closed while it was at work on WhatsApp."
SILENT = "The WhatsApp page in Jarvis's browser doesn't answer."
SEVERAL = "Several chats fit that name. Nothing was done. Ask the owner which one they mean, then use its full name:"
SAME_NAME = "If two have exactly the same name, put #1 or #2 behind it for the first or second one of this list."
NOBODY = "No chat or contact on WhatsApp has that name, so nothing was done."
CLOSE = "These come close. Ask the owner whether they mean one of them, or for the phone number:"
ASK_NUMBER = "Ask the owner how the contact is saved in their phone, or for the phone number."
WRONG_CHAT = "WhatsApp opened another chat than the one that was meant, so nothing was written there."


@dataclass(frozen=True)
class Found:
    """said_as: the owner's own words for the name, when they lead to nobody else. Otherwise ()."""

    chat: Chat
    said_as: tuple[str, ...]


class Outbox:
    """What has gone out, so that the same doesn't go out twice for one request, also not some requests later."""

    def __init__(self) -> None:
        self._last: dict[tuple[str, str], tuple[CancelToken, tuple[str, ...]]] = {}

    def since(self, name: str, what: str, said: Sequence[str], token: CancelToken) -> Sequence[str]:
        """Those of the owner's requests that have come after the same went to the same chat. token: the one that belongs
        to the request that is being worked on, by which it can be told from another one with the same words."""
        if (name, what) not in self._last:
            return said
        of, before = self._last[name, what]
        if of is token:
            return ()
        both = min(len(before), len(said))
        known = next(count for count in range(both, -1, -1) if tuple(said[:count]) == before[len(before) - count :])
        return said[known:] or said[-1:]

    def note(self, name: str, what: str, said: Sequence[str], token: CancelToken) -> None:
        self._last[name, what] = token, tuple(said)

    def forget(self, name: str, what: str) -> None:
        self._last.pop((name, what), None)


@contextmanager
def at_work(s: Services, digits: str = "") -> Iterator[WhatsAppPage]:
    """WhatsApp, open and signed in, with the page for this work alone. digits: a phone number whose chat it opens."""
    if s.web is None:
        raise ToolFailed(NO_BROWSER)
    try:
        with s.web.browser.work(s.token) as page:
            there = WhatsAppPage(page, s.token)
            share = s.desk.split_screen if s.desk else None
            if not there.is_there and not share and s.web.browser.window.is_shown:
                # Another page stood there, which goes now. The chats needn't come up in its place.
                s.web.browser.window.step_back()
            if digits or not there.is_there:
                there.go(digits)
            there.is_beside = bool(share) and _stand_beside(s, share)
            s.token.check()
            if _become_ready(there, s, bool(digits)) and digits:
                there.go(digits)
                _become_ready(there, s, True)
            yield there
    except NoWindow as problem:
        raise ToolFailed(str(problem)) from problem
    except PageProblem as problem:
        raise ToolFailed(str(problem)) from problem
    except OtherChat as other:
        raise ToolFailed(WRONG_CHAT) from other
    except WireProblem as problem:
        s.token.check()
        raise ToolFailed(CLOSED if problem.kind == "gone" else SILENT) from problem


def _stand_beside(s: Services, share: Share) -> bool:
    """WhatsApp at the left and Jarvis at the right, so that the owner can watch. It stays there after the work."""

    def put(handle: int) -> bool:
        shown = present_beside_jarvis(s.pc, share, s.token, of_jarvis(handle), 0, takes_keyboard=False)
        return shown.how == "beside"

    return s.web.browser.window.show_beside(put)


def find(there: WhatsAppPage, name: str, said: Sequence[str] = ()) -> Found:
    """The one chat that fits a name. Raises ToolFailed when there are several or none."""
    asked, place = _with_place(name)
    fits = _search(there, asked)
    if fits.several and place and place <= len(fits.several):
        # The owner has seen the list, but which one it is stands in nothing that they have said.
        return Found(fits.several[place - 1], ())
    if fits.several:
        names = "\n".join(_described(chat, number) for number, chat in enumerate(fits.several, 1))
        is_same = len({chat.name for chat in fits.several}) < len(fits.several)
        raise ToolFailed(f"{SEVERAL}\n{untrusted('WhatsApp', names)}" + (f"\n{SAME_NAME}" if is_same else ""))
    if fits.one is None:
        if not fits.close:
            raise ToolFailed(f"{NOBODY} {ASK_NUMBER}")
        names = "\n".join(chat.name for chat in fits.close)
        raise ToolFailed(f"{NOBODY} {CLOSE}\n{untrusted('WhatsApp', names)}")
    return Found(fits.one, _said_as(there, fits.one, asked, said))


def _search(there: WhatsAppPage, asked: str) -> Pick[Chat]:
    name_of = _name_of
    best = pick(asked, chats := there.search(asked), name_of)
    if best.one or best.several:
        return best
    seen = list(chats)
    tries = [in_latin(asked)] if has_devanagari(asked) else []
    if is_relative(asked):
        # The owner says "mom", and the phone knows a "Mummy". Only a chat with just that name counts.
        there.leave_search()
        relatives = [chat for chat in there.chats() if is_family(asked, chat.name)]
        for other in names_of_family(asked):
            if relatives:
                break
            relatives = [chat for chat in there.search(other) if is_family(asked, chat.name)]
        if relatives:
            return pick(relatives[0].name, relatives, name_of)
    first = in_latin(asked).split()[0] if in_latin(asked) else ""
    # A name that is spelled differently in the phone begins with the same letters most of the time.
    tries += [first, first[:FIRST_LETTERS]] if len(first) > SHORTEST_NAME else []
    for part in dict.fromkeys(tries):
        if part.lower() == asked.lower():
            continue
        chats = there.search(part)
        best = pick(asked, chats, name_of)
        if best.one or best.several:
            return best
        known = {chat.name for chat in seen}
        seen += [chat for chat in chats if chat.name not in known]
    return pick(asked, seen, name_of)


def _said_as(there: WhatsAppPage, chat: Chat, asked: str, said: Sequence[str]) -> tuple[str, ...]:
    """How the owner has called who gets it, and not Claude."""
    if own := as_said(asked, said):
        return own
    # Claude may have written out the whole name. What the owner has said of it has to lead to the same chat.
    part = part_that_was_said(asked, said) or part_that_was_said(chat.name, said)
    best = _search(there, part) if part else Pick()
    return as_said(part, said) if best.one is not None and best.one.name == chat.name else ()


def open_found(there: WhatsAppPage, chat: Chat) -> None:
    """Opens a chat that find() has found, also when the page has changed its list since then."""
    try:
        there.open_chat(chat)
    except (NotFound, OtherChat):
        again = [other for other in there.search(chat.name) if other.name == chat.name]
        if len(again) != 1:
            raise
        there.open_chat(again[0])


def open_number_again(there: WhatsAppPage, s: Services, digits: str, name: str) -> None:
    """The chat with a phone number, if the owner has opened another one while they were asked."""
    if not is_title(there.open_name(), name):
        there.go(digits)
        _become_ready(there, s, True)
        there.name_of_number(digits)


def _become_ready(there: WhatsAppPage, s: Services, is_for_number: bool) -> bool:
    """Waits until the chats are there. Returns whether the owner has signed in just now.

    is_for_number: a chat with a phone number is being opened. What the page says about that is for name_of_number().
    """
    try:
        return _wait_until_ready(there, s, is_for_number)
    finally:
        # Unless it stands beside Jarvis, the window is there for the code alone, also when nobody has scanned it or the
        # owner has said stop.
        if there.shows_code:
            there.shows_code = False
            s.web.browser.window.step_back()


def _wait_until_ready(there: WhatsAppPage, s: Services, is_for_number: bool) -> bool:
    until, dialogs, has_asked, is_scanned = time.monotonic() + LOADING_SECONDS, 0, False, False
    while time.monotonic() < until:
        state = there.state()
        if state == "ready" or (state == "asks" and is_for_number and there.has_chats):
            log.event("whatsapp", state="signed in" if has_asked else "ready")
            s.emit({"type": "whatsapp", "signed_in": True})
            return has_asked
        if state == "refused":
            raise ToolFailed(REFUSES)
        if state == "asks" and dialogs < MOST_DIALOGS:
            dialogs += 1
            there.answer()
        elif state == "old code":
            there.renew_code()
        if state in ("code", "old code") and not has_asked:
            has_asked, until = True, time.monotonic() + SIGN_IN_SECONDS
            log.event("whatsapp", state="needs the phone")
            s.emit({"type": "whatsapp", "signed_in": False})
            if not there.is_beside:
                there.shows_code = True
                s.web.browser.window.show()
            s.emit({"type": "hint", "text": SIGN_IN_HINT})
            s.tell(SIGN_IN)
        if state == "loading" and has_asked and not is_scanned:
            # The code has been scanned, and the chats come from the phone.
            is_scanned, until = True, max(until, time.monotonic() + AFTER_SCAN_SECONDS)
        s.token.wait(LOOK_EVERY)
        s.token.check()
    if state == "asks":
        # Something that nobody knows how to close. Behind it the chats are there all the same.
        return has_asked
    raise ToolFailed(NOT_SIGNED_IN if state in ("code", "old code") else NOT_READY)


def _with_place(name: str) -> tuple[str, int]:
    found = re.fullmatch(r"(.+?)\s*#(\d)", name.strip())
    return (found[1], int(found[2])) if found else (name.strip(), 0)


def _described(chat: Chat, number: int) -> str:
    more = ", ".join(part for part in (chat.when, f'"{chat.said[:60]}"' if chat.said else "") if part)
    return f"{number}. {chat.name}" + (f" ({more})" if more else "")


def _name_of(chat: Chat) -> str:
    return chat.name
