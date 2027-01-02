"""WhatsApp Web as a page: its chats, the one that is open, and what stands in it.

whatsapp.js knows where things are. What it doesn't find any more raises NotFound, and then the general way takes over.
"""

from __future__ import annotations

import json
import re
import time
from contextlib import suppress
from dataclasses import dataclass, fields
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from jarvis.browser.downloads import DownloadFailed
from jarvis.browser.page import Covered, NotThere
from jarvis.whatsapp.names import as_number, is_same_number

if TYPE_CHECKING:
    from collections.abc import Callable

    from jarvis.browser.downloads import Downloads
    from jarvis.browser.page import Page
    from jarvis.cancel import CancelToken

ADDRESS = "https://web.whatsapp.com/"
SCRIPT = Path(__file__).with_name("whatsapp.js")
LOOK_EVERY = 0.12
# The names that a search has found stay the same for so long. Nothing at all counts only after the longer time.
SETTLED_SECONDS, FIRST_SECONDS, NOTHING_SECONDS = 0.35, 0.5, 2.5
OPEN_SECONDS = 10.0
NUMBER_SECONDS = 40.0
# "Starting chat" stands there for a moment. A dialog that stays longer says no.
DIALOG_SECONDS = 6.0
BOX_SECONDS = 1.5
TICK_SECONDS = 12.0
PREVIEW_SECONDS = 40.0
MOST_UPLOAD_SECONDS = 240.0
SLOWEST_UPLOAD = 100_000
MOST_ROUNDS = 25
# So often something is looked for again that the page has made anew between finding and using it.
TRIES, MOST_SEARCHES = 4, 2
COMPARED = 300
MENU_SECONDS = 2.0
# Older messages than those in the browser come from the phone, which has to be on for that. Often it has none.
PHONE_SECONDS = 4.0
TO_BEGIN_SECONDS, TO_END_SECONDS = 90.0, 240.0
IS_INVALID = re.compile(r"invalid|isn't on|not on whatsapp|अमान्य|मान्य नहीं|ग़लत|गलत", re.IGNORECASE)
PICTURES_AND_VIDEOS = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".3gp", ".m4v"}
# Larger videos are taken only as documents.
LARGEST_VIDEO = 60_000_000

State = Literal["ready", "code", "old code", "asks", "refused", "loading"]
# How a message stands after it was sent. unticked: it is in the chat, without a tick that Jarvis knows. unseen: it
# isn't in the chat, and it isn't in the field any more either. kept: nothing has gone out.
Sent = Literal["sent", "delivered", "waiting", "refused", "unticked", "unseen", "kept"]


class NotFound(Exception):
    """The page doesn't show something that Jarvis looks for there. The text says what."""


class NoSuchNumber(Exception):
    """Nobody has WhatsApp with this number."""


class OtherChat(Exception):
    """Another chat has opened than the one that was meant. The text is its name."""


@dataclass(frozen=True)
class Chat:
    """An entry of the list of chats. number: of its row on the page. said: the last thing written there."""

    number: int
    name: str
    said: str = ""
    when: str = ""
    unread: int = 0


@dataclass(frozen=True)
class Message:
    """number: of its row on the page. kind: "" for a text, else what was sent. day: 2026-12-26, or "" if not known."""

    number: int
    id: str
    mine: bool
    author: str
    text: str
    kind: str
    count: int
    time: str
    day: str
    tick: str
    file: str
    answers: str

    @property
    def key(self) -> tuple[Any, ...]:
        """The same for a message that the page has thrown away and made anew."""
        return (self.id,) if self.id else (self.mine, self.author, self.text, self.kind, self.time, self.day, self.file)


class WhatsAppPage:
    def __init__(self, page: Page, token: CancelToken) -> None:
        self._page = page
        self._token = token
        self._script = SCRIPT.read_text(encoding="utf-8")
        # Whether something may have gone out. From then on nothing is tried another way.
        self.has_sent = False
        # Whether the window was brought up for the code that the phone has to scan.
        self.shows_code = False
        # Whether the window stands beside Jarvis, where the owner sees all that is done in it.
        self.is_beside = False

    # Being there

    @property
    def is_there(self) -> bool:
        return self._page.address.startswith(ADDRESS)

    def go(self, digits: str = "") -> None:
        """Opens WhatsApp, or with the digits of a phone number the chat with it."""
        self._page.go(f"{ADDRESS}send?phone={digits}" if digits else ADDRESS, self._token)

    def state(self) -> State:
        return self._ask("state()")

    @property
    def has_chats(self) -> bool:
        """Whether the list of chats is there, also behind a dialog."""
        return self._ask("chats()") is not None

    def trouble(self) -> str:
        """What the page says about a connection that it doesn't have."""
        return self._ask("trouble()")

    def unread(self) -> int:
        """How many chats have something new, as the title says it."""
        return self._ask("unread()")

    def answer(self) -> str:
        """Closes a dialog that nobody has asked for, such as news. Returns what it said."""
        asked = self._ask("answer()")
        if not asked:
            return ""
        if asked["press"]:
            self._press(asked["press"])
        else:
            self._page.key("Escape")
        return asked["text"]

    def renew_code(self) -> None:
        """A code to sign in with is good for a minute. After a few of them the page waits for a press."""
        if number := self._ask("newCode()"):
            self._press(number)

    # Finding a chat

    def chats(self) -> list[Chat]:
        """The part of the list that is in the page now, from the top."""
        found = self._ask("chats()")
        if found is None:
            raise NotFound("the list of chats")
        return [_made(Chat, one) for one in found if one["is"] == "chat"]

    def all_chats(self, pages: int) -> list[Chat]:
        """The chats of the first pages of the list."""
        self._ask("scrollList('top')")
        found: dict[str, Chat] = {}
        for _ in range(pages):
            self._pause(LOOK_EVERY)
            before = len(found)
            for chat in self.chats():
                found.setdefault(f"{chat.name}\n{chat.when}", chat)
            if not self._ask("scrollList('down')") and len(found) == before:
                break
        self._ask("scrollList('top')")
        return list(found.values())

    def search(self, name: str) -> list[Chat]:
        """The chats and contacts that WhatsApp finds under this name. The messages that it finds too are left out."""
        for _ in range(MOST_SEARCHES):
            self._fill(lambda: self._part("search()", "number"), "the search field", name)
            found = self._settled_chats()
            if flat(self._part("search()", "text") or "") == flat(name):
                break
            # The page has drawn everything anew in between, for example because the owner has just signed in.
        return found

    def _settled_chats(self) -> list[Chat]:
        """What the list shows as soon as it doesn't change any more."""
        began = changed = time.monotonic()
        found, last = [], None
        while True:
            self._pause(LOOK_EVERY)
            found = self.chats()
            now, names = time.monotonic(), [chat.name for chat in found]
            if names != last:
                last, changed = names, now
            least = FIRST_SECONDS if found else NOTHING_SECONDS
            if now - began > least and now - changed > SETTLED_SECONDS:
                return found

    def leave_search(self) -> None:
        """Tidies up. Whatever was done stays right without it."""
        if self._part("search()", "text"):
            with suppress(NotFound):
                self._fill(lambda: self._part("search()", "number"), "the search field", "")

    def open_chat(self, chat: Chat) -> None:
        """Raises OtherChat when the page doesn't open the one that is meant."""
        is_same_name = is_title(self.open_name(), chat.name)
        # New messages move the chats, and then the row may be another one's by now.
        if self._ask(f"nameAt({chat.number})") != chat.name:
            raise NotFound("the chat in the list")
        self._press(chat.number)
        if is_same_name:
            # It may be another one with the same name, and then the title doesn't tell when it is there.
            self._pause(BOX_SECONDS)
        self._wait(lambda: is_title(self.open_name(), chat.name), OPEN_SECONDS)
        name = self.open_name()
        if not name:
            raise NotFound("the chat")
        if not is_title(name, chat.name):
            raise OtherChat(name)

    def name_of_number(self, digits: str) -> str:
        """Waits for the chat that go() is opening for a phone number. Returns the name or number over it."""
        until = time.monotonic() + NUMBER_SECONDS
        said, since = "", time.monotonic()
        while time.monotonic() < until:
            asked = self._ask("answer()")
            if asked:
                if asked["text"] != said:
                    said, since = asked["text"], time.monotonic()
                is_invalid = IS_INVALID.search(said)
                if is_invalid or time.monotonic() - since > DIALOG_SECONDS:
                    self.answer()
                    if is_invalid:
                        raise NoSuchNumber
                    # It may have said the same in a language that nobody here knows. Then no chat opens now.
                    until = min(until, time.monotonic() + DIALOG_SECONDS)
            elif (name := self.open_name()) and self._ask("draft()"):
                if (shown := as_number(name)) and not is_same_number(shown, digits):
                    raise OtherChat(name)
                return name
            self._pause(LOOK_EVERY)
        if said:
            raise NoSuchNumber
        raise NotFound("the chat with this number")

    def open_name(self) -> str:
        """What stands over the chat that is open."""
        there = self._ask("open()")
        return there["name"] if there else ""

    # Writing

    def send(self, text: str) -> Sent:
        """Writes a text into the open chat, sends it, and looks what came of it. Never sends anything twice."""
        owners, before = self._box()["text"], len(self._own_messages(text))
        self._write(text)
        if not self._press_send(lambda: self._ask("sender()")):
            self.has_sent = True
            self._press_enter()

        def is_full() -> bool:
            return flat(self._box()["text"]) == flat(text)

        def has_gone() -> Message | None:
            own = self._own_messages(text)
            return own[-1] if len(own) > before else None

        if self._wait(lambda: is_full() and not has_gone(), BOX_SECONDS, is_kept=True):
            # The button has done nothing at all: the text stands in the field, and no message has come.
            self._press_enter()
        outcome = self._outcome(has_gone, TICK_SECONDS, is_full)
        if outcome == "kept" or owners.strip():
            # What the owner has begun to write there themselves comes back.
            with suppress(NotFound):
                self._fill_box(owners.rstrip("\n"))
        return outcome

    def send_file(self, file: Path, text: str) -> Sent:
        """The same with a file, and with a text under it if there is one."""
        self._box()
        before = [message.key for message in self.messages() if message.mine]
        self._attach(file)
        shown = self._wait(lambda: self._ask("preview()"), PREVIEW_SECONDS)
        if not shown:
            raise NotFound("the preview of the file")
        if text:
            if not shown["caption"]:
                raise NotFound("the field for the text under the file")
            self._fill(lambda: self._part("preview()", "caption"), "the field for the text under the file", text)
            if not self._wait(lambda: flat(self._part("preview()", "text") or "") == flat(text), BOX_SECONDS):
                raise NotFound("the text under the file")
        seconds = min(TICK_SECONDS + file.stat().st_size / SLOWEST_UPLOAD, MOST_UPLOAD_SECONDS)
        if not self._press_send(lambda: self._part("preview()", "send")):
            raise NotFound("the button that sends the file")

        def has_gone() -> Message | None:
            own = [message for message in self.messages() if message.mine]
            return own[-1] if own and own[-1].key not in before else None

        outcome = self._outcome(has_gone, seconds, lambda: bool(self._ask("preview()")))
        if outcome == "kept":
            self.leave_preview()
        return outcome

    def leave_preview(self) -> None:
        if self._ask("preview()"):
            self._page.key("Escape")

    def _box(self) -> dict[str, Any]:
        box = self._wait(lambda: self._ask("draft()"), OPEN_SECONDS)
        if not box:
            raise NotFound("the field for a message")
        return box

    def _write(self, text: str) -> None:
        for by_keys in (False, True):
            self._fill_box(text, by_keys)
            if self._wait(lambda: flat(self._box()["text"]) == flat(text), BOX_SECONDS):
                return
        self._fill_box("")
        raise NotFound("the text in the field for a message")

    def _fill_box(self, text: str, by_keys: bool = False) -> None:
        self._fill(lambda: self._box()["number"], "the field for a message", text, by_keys)

    def _press_enter(self) -> None:
        self._use(lambda: self._box()["number"], self._page.focus, "the field for a message")
        self._page.key("Enter")

    def _press_send(self, find: Callable[[], int]) -> bool:
        """Presses the button that sends, exactly once. Returns False when there is none, and then nothing has gone."""
        for _ in range(TRIES):
            number = self._wait(find, BOX_SECONDS)
            if not number:
                break
            self.has_sent = True
            try:
                self._press(number)
            except NotFound:
                # The page has made its button anew just now, and nothing was pressed.
                self.has_sent = False
            else:
                return True
        return False

    def _outcome(self, has_gone: Callable[[], Message | None], seconds: float, is_kept: Callable[[], bool]) -> Sent:
        """Waits for the message and its tick."""
        ticks: dict[str, Sent] = {"sent": "sent", "delivered": "delivered", "not sent": "refused"}
        self._wait(lambda: (message := has_gone()) and message.tick in ticks, seconds)
        message = has_gone()
        if message is None:
            return "kept" if is_kept() else "unseen"
        return ticks.get(message.tick) or ("waiting" if message.tick == "waiting" else "unticked")

    def _own_messages(self, text: str) -> list[Message]:
        wanted = flat(text)[:COMPARED]
        return [one for one in self.messages() if one.mine and flat(one.text)[: len(wanted)] == wanted]

    # Reading

    def messages(self) -> list[Message]:
        """Those of the open chat that are in the page now, oldest first."""
        return [_made(Message, one) for one in self._ask("messages()")]

    def last_messages(self, count: int, is_enough: Callable[[list[Message]], bool] | None = None) -> list[Message]:
        """The last messages of the open chat. It scrolls up until it has so many, or until is_enough says so."""
        self._go_to_end()
        found = self.messages()
        for _ in range(MOST_ROUNDS):
            if is_enough(found) if is_enough else len(found) >= count:
                break
            has_moved = self._ask("scrollChat('up')")
            if not has_moved and (older := self._ask("older()")):
                self._press(older)
                self._wait(partial(self._others, found), PHONE_SECONDS)
            self._pause(3 * LOOK_EVERY)
            new = self._others(found)
            found = [*new, *found]
            if not has_moved and not new:
                break
        return found[-count:]

    def _others(self, found: list[Message]) -> list[Message]:
        known = {message.key for message in found}
        return [message for message in self.messages() if message.key not in known]

    def _go_to_end(self) -> None:
        """A chat with something new opens at the first new message."""
        self._wait(lambda: self.messages(), 3.0)
        for _ in range(MOST_ROUNDS):
            if not self._ask("scrollChat('end')"):
                break
            self._pause(2 * LOOK_EVERY)

    # Files

    def _attach(self, file: Path) -> None:
        is_media = file.suffix.lower() in PICTURES_AND_VIDEOS and file.stat().st_size <= LARGEST_VIDEO
        button = self._ask("attacher()")
        if not button:
            raise NotFound("the button for a file")
        self._press(button)
        kind = "photos" if is_media else "document"
        entry = self._wait(lambda: self._ask(f"entry('{kind}')"), MENU_SECONDS)
        if entry:
            try:
                self._page.attach(self._page.known(entry), [file])
            except (NotThere, Covered):
                pass
            else:
                return
        find = partial(self._ask, f"fileField({json.dumps(is_media)})")
        try:
            self._use(find, lambda field: self._page.attach(field, [file]), "the entry for a file")
        except NotFound:
            self._page.key("Escape")
            raise

    def save(self, message: Message, downloads: Downloads, folder: Path) -> Path:
        """Saves what a message holds, in each of the ways that the page has for it until one works."""
        for way in (self._by_arrow, self._by_menu, self._by_viewer, self._by_page):
            about = self._ask(f"file({self._row_of(message)})")
            if not about:
                raise NotFound("the message with the file")
            with downloads.expect(folder) as catch:
                try:
                    if way(about):
                        return catch.wait(self._token, TO_BEGIN_SECONDS, TO_END_SECONDS)
                except DownloadFailed as failed:
                    if failed.kind == "late":
                        raise
                except NotFound:
                    continue
                finally:
                    if self._ask("viewer()"):
                        self._page.key("Escape")
        raise NotFound("the way to save the file")

    def _row_of(self, message: Message) -> int:
        """Messages that are far from what is in view leave the page. This one is brought back."""
        for step in range(MOST_ROUNDS):
            if found := next((one for one in self.messages() if one.key == message.key), None):
                return found.number
            if not step:
                self._ask("scrollChat('end')")
            elif not self._ask("scrollChat('up')"):
                break
            self._pause(3 * LOOK_EVERY)
        return 0

    def _by_arrow(self, about: dict[str, Any]) -> bool:
        """Documents have an arrow of their own. On a video or a photo it only gets it from WhatsApp's computers."""
        if about["kind"] != "document":
            return False
        self._press(about["arrow"] or about["thumb"] or about["body"])
        return True

    def _by_menu(self, about: dict[str, Any]) -> bool:
        if about["count"] > 1:
            return False
        for opens_menu in (False, True):
            self._use(lambda: about["body"], partial(self._page.hover, opens_menu=opens_menu), "the message")
            if not opens_menu:
                self._pause(2 * LOOK_EVERY)
                now = self._ask(f"file({about['row']})") or about
                if not now["menu"]:
                    continue
                self._press(now["menu"])
            entry = self._wait(lambda: self._ask("entry('download')"), MENU_SECONDS)
            if entry:
                self._press(entry)
                return True
            self._page.key("Escape")
        return False

    def _by_viewer(self, about: dict[str, Any]) -> bool:
        """Opened large, a photo or a video has a button for it."""
        if not about["thumb"]:
            return False
        self._press(about["thumb"])
        shown = self._wait(lambda: self._ask("viewer()"), OPEN_SECONDS)
        if not shown:
            return False
        arrow = self._wait(lambda: (self._ask("viewer()") or {}).get("arrow"), OPEN_SECONDS)
        if arrow:
            self._press(arrow)
        elif shown["holds"]:
            self._page.run(f"jarvis.giveFile({json.dumps(shown['holds'])}, '')")
        return bool(arrow or shown["holds"])

    def _by_page(self, about: dict[str, Any]) -> bool:
        return bool(about["holds"]) and self._page.run(f"jarvis.giveFile({json.dumps(about['holds'])}, '')")

    # The page

    def _ask(self, call: str) -> Any:
        """What a function of whatsapp.js says. A new page doesn't have the script yet."""
        for _ in range(3):
            said = self._page.run(f"globalThis.whatsapp ? {{value: whatsapp.{call}}} : null")
            if said is not None:
                return said.get("value")
            self._page.run(self._script)
        raise NotFound("a page to work in")

    def _part(self, call: str, part: str) -> Any:
        """One part of what a function of whatsapp.js says, or None when it finds nothing."""
        return (self._ask(call) or {}).get(part)

    def _press(self, local: int) -> None:
        number = self._page.known(local)
        try:
            try:
                self._page.press(number)
            except Covered:
                self._page.press_by_script(number)
        except NotThere as gone:
            raise NotFound("something that was there a moment ago") from gone

    def _fill(self, find: Callable[[], int], what: str, text: str, by_keys: bool = False) -> None:
        self._use(find, lambda number: self._page.fill(number, text, by_keys=by_keys), what)

    def _use(self, find: Callable[[], int], use: Callable[[int], None], what: str) -> None:
        """Finds something and does something with it that can be done twice. what: its name, should it not be there."""
        for _ in range(TRIES):
            number = self._wait(find, BOX_SECONDS)
            if not number:
                break
            try:
                use(self._page.known(number))
            except (NotThere, Covered):
                self._pause(LOOK_EVERY)
            else:
                return
        raise NotFound(what)

    def _pause(self, seconds: float) -> None:
        self._token.wait(seconds)
        self._token.check()

    def _wait(self, look: Callable[[], Any], seconds: float, is_kept: bool = False) -> Any:
        """Looks until there is something, or for so long. is_kept: whether it stays there for the whole time."""
        until = time.monotonic() + seconds
        while True:
            found = look()
            if bool(found) is not is_kept or time.monotonic() > until:
                return found
            self._pause(LOOK_EVERY)


def flat(text: str) -> str:
    """For comparing what was written with what the page shows, which draws *bold* and emojis in its own way."""
    return re.sub(r"[\s*_~`\ufe0e\ufe0f\u200d]+", "", text)


def is_title(title: str, name: str) -> bool:
    """Over the chat with oneself stands "Asha (You)"."""
    return bool(title) and (flat(title) == flat(name) or flat(title).startswith(f"{flat(name)}("))


def _made(kind: type[Any], given: dict[str, Any]) -> Any:
    return kind(**{one.name: given[one.name] for one in fields(kind)})
