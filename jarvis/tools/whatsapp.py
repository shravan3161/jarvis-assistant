"""WhatsApp in Jarvis's own browser: sending, reading, fetching what somebody has sent. How is in jarvis\\whatsapp."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from jarvis import log
from jarvis.brain.tool import tool
from jarvis.browser.downloads import RUNS, DownloadFailed, clean_name, free_path
from jarvis.browser.page import PageProblem
from jarvis.browser.steps import Agreed
from jarvis.browser.wire import WireProblem
from jarvis.errors import ToolFailed
from jarvis.hands.rules import is_private_text
from jarvis.lines import Line
from jarvis.media import EDITED
from jarvis.safety.approvals import Block, make_card
from jarvis.safety.files import judge_open, judge_read, resolve
from jarvis.safety.levels import ALLOWED, Level, Ruling, strictest
from jarvis.safety.orders import is_dictated
from jarvis.safety.untrusted import untrusted
from jarvis.tools.apps import open_path
from jarvis.tools.paths import check_again, must_be_file, must_exist, not_blocked, shown, size_text
from jarvis.whatsapp.names import BEHIND_THE_NAME, as_number, is_run, number_as_said, tokens
from jarvis.whatsapp.page import NoSuchNumber, NotFound
from jarvis.whatsapp.work import at_work, find, open_found, open_number_again

if TYPE_CHECKING:
    from collections.abc import Sequence

    from jarvis.safety.approvals import Card
    from jarvis.safety.files import Target
    from jarvis.tools.registry import Services
    from jarvis.whatsapp.page import Chat, Message, Sent, WhatsAppPage

Kind = Literal["any", "video", "photo", "document", "voice message"]
Which = Literal["last", "one before", "today"]

FOLDER = "WhatsApp"
LONGEST_SPOKEN = 160
LONGEST_MESSAGE = 4000
MOST_READ, LEAST_READ = 60, 1
MOST_FILES = 20
PAGES_OF_CHATS = 4
ALL = 10_000
FILES = ("video", "photo", "document", "voice message")
TIME = re.compile(r"(\d{1,2})[:.](\d{2})\s*(?:([ap])\.?\s*m\.?)?", re.IGNORECASE)

NOT_ORDERED = Ruling(Level.ASK, "You haven't said this yourself, word for word and with this name.")
AGAIN = Ruling(Level.ASK, "The same has already gone to this chat, or may have.")
SEND_TEXT = Line("To {name}: {text} Shall I send it?", "{name} को: {text} भेज दूँ?")
SEND_LONG = Line(
    "To {name}: a message of {n} words, which is on the screen. Shall I send it?",
    "{name} को {n} शब्दों का मैसेज है, स्क्रीन पर देख लीजिए। भेज दूँ?",
)
SEND_FILE = Line("To {name}: the file {file}. Shall I send it?", "{name} को {file} फ़ाइल भेज दूँ?")
SEND_AGAIN = Line(
    "The same has already gone to {name}, or may have. Shall I send it once more?",
    "यह {name} को शायद पहले ही जा चुका है। एक बार फिर भेज दूँ?",
)
ENDS = (".", "!", "?", "…", "।", "॥")

NOTHING_TO_SEND = "There is nothing to send. Give a text or a file."
TOO_LONG = f"That is too long for one message. {LONGEST_MESSAGE} characters are the most."
PRIVATE = (
    "Passwords, codes, and card, account and ID numbers aren't sent by Jarvis. The owner can write them into the chat "
    "themselves."
)
NO_NUMBER = "Nobody has WhatsApp with the number +{digits}, so nothing was sent."
DONT_REPEAT = "Don't send it again by yourself; tell the owner exactly this."
OUTCOMES: dict[Sent, str] = {
    "sent": "Sent to {name}. The message stands in the chat with its tick.",
    "delivered": "Sent to {name}, and delivered.",
    "waiting": (
        "The message to {name} stands in the chat, but still waits for a connection. WhatsApp sends it by itself as soon "
        "as there is one. Don't send it again."
    ),
    "unticked": "The message to {name} stands in the chat, but no tick can be seen beside it.",
}
FAILURES: dict[Sent, str] = {
    "refused": f"WhatsApp shows the message to {{name}} as not sent. {DONT_REPEAT}",
    "unseen": f"It can't be seen whether the message to {{name}} went out. {DONT_REPEAT}",
    "kept": "The message to {name} did not go out: WhatsApp didn't take it. The field is as it was before.",
}
NOTHING_NEW = "Nobody has written anything new on WhatsApp."
NEW_IN = "Chats with something new. Nothing was opened, so nothing is marked as read:"
EMPTY = "There are no messages in this chat."
NO_FILE = "There is no {kind} from {name} in the messages that could be looked through."
NOT_SAVED = "The {kind} from {name} couldn't be saved: {why}."
WHY_NOT = {
    "none": "WhatsApp didn't give the file",
    "late": "it hasn't come within four minutes, and goes on by itself into Downloads\\WhatsApp",
    "failed": "it broke off on the way",
}
IS_PROGRAM = "That document is a program. Jarvis doesn't fetch programs from a chat."

# For the general way, when WhatsApp has changed its page. It knows nothing but this.
SEND_TASK = (
    'The page is WhatsApp Web. Open the chat with exactly the name or number "{name}" (search for it at the top left '
    "if needed), and send exactly this text, once, without changing it:\n{text}\nThen look whether it stands in the "
    "chat with a tick. Report whether it does. If the chat isn't there, or two have that name, send nothing and say so."
)
SEND_FILE_TASK = (
    'The page is WhatsApp Web. Open the chat with exactly the name or number "{name}" (search for it at the top left '
    "if needed), and send this file there, once: {file}\nThis text goes under it: {text}\nThen look whether it stands "
    "in the chat with a tick, and report whether it does. If the chat isn't there, or two have that name, send nothing "
    "and say so."
)
READ_TASK = (
    'The page is WhatsApp Web. Open the chat with exactly the name "{name}" and report its last {count} messages, '
    "oldest first, each with who wrote it and the time. Write and send nothing."
)
NEWS_TASK = (
    "The page is WhatsApp Web. Look through the list of chats, without opening any, and report which have unread "
    "messages: the name, how many, the time and the last text."
)
SAVE_TASK = (
    'The page is WhatsApp Web. Open the chat with exactly the name "{name}", find the last {kind} that {who} sent there, '
    "and download it: open the menu of that message and press Download, or open it large and press the button for it. "
    "Send nothing."
)


def tools(s: Services) -> list[Any]:
    @tool
    def send_whatsapp(to: str, text: str = "", file: str = "") -> str:
        """Send a WhatsApp message, a file, or both to one person, group or phone number, all by yourself. Use it for every WhatsApp message, also when the owner speaks of the WhatsApp app, and open nothing before it. If the owner has said the words, give exactly those, in their language, without adding, correcting or translating anything: for "tell Rahul that I'm late" the text is "I'm late". Then it goes out at once. In every other case they are asked first. One call for each recipient. If the result isn't clear, never send the same again.

        Args:
            to: The name as the owner said it, such as "Rahul" or "mom", or a phone number with its country code.
            text: The message.
            file: The full path of a file to send. The text then goes under it.
        """
        return _send(s, to, text, file)

    @tool
    def read_whatsapp(chat: str = "", count: int = 15, show: bool = False) -> str:
        """Read the last messages of one WhatsApp chat, which marks them as read. Without a chat: who has written something new, without opening anything.

        Args:
            chat: The name as the owner said it, or a phone number.
            count: How many messages.
            show: Bring WhatsApp to the front. Only when the owner asks to see or open WhatsApp itself; otherwise it stays hidden.
        """
        return _read(s, chat, count, show)

    @tool
    def get_whatsapp_file(chat: str, kind: Kind, which: Which = "last", sender: str = "", show: bool = True) -> str:
        """Download a video, photo, document or voice message that somebody sent on WhatsApp, into Downloads\\WhatsApp. Returns its path, for example for edit_video.

        Args:
            chat: The person or group, as the owner said it.
            kind: What it is.
            which: The last one, the one before it, or all of today.
            sender: In a group: who sent it.
            show: Open it for the owner. False if you go on to change it.
        """
        return _get_file(s, chat, kind, which, sender, show)

    return [send_whatsapp, read_whatsapp, get_whatsapp_file]


# Sending


def _send(s: Services, to: str, text: str, file: str) -> str:
    text = text.replace("\r\n", "\n").strip()
    if not text and not file:
        raise ToolFailed(NOTHING_TO_SEND)
    if len(text) > LONGEST_MESSAGE:
        raise ToolFailed(TOO_LONG)
    if is_private_text(text):
        raise ToolFailed(PRIVATE)
    target, of_file = _file_to_send(s, file) if file else (None, ALLOWED)
    said, digits = s.said(), as_number(to)
    with at_work(s, digits) as there:
        chat: Chat | None = None
        try:
            if digits:
                name, said_as = there.name_of_number(digits), number_as_said(digits, said)
            else:
                found = find(there, to, said)
                chat, name, said_as = found.chat, found.chat.name, found.said_as
        except NoSuchNumber as nobody:
            raise ToolFailed(NO_NUMBER.format(digits=digits)) from nobody
        except NotFound as missing:
            return _the_general_way(s, missing, to, text, target, is_agreed=False)
        what = f"{target.path if target else ''}\n{text}"
        own = _judge(s, name, what, said_as, text, target)
        # Whoever orders by its name that a file is sent also orders that it is read.
        ruling = own if own == ALLOWED and of_file.order else strictest(own, of_file)
        s.require(ruling, lambda level: _card(s, level, ruling, name, text, target))
        if target:
            check_again(s, {file: target})
        s.has_acted.set()
        try:
            if chat:
                open_found(there, chat)
            else:
                open_number_again(there, s, digits, name)
            outcome = there.send_file(target.path, text) if target else there.send(text)
        except NotFound as missing:
            if not there.has_sent:
                s.outbox.note(name, what, said, s.token)
                return _the_general_way(s, missing, name, text, target, is_agreed=True)
            outcome = "unseen"
        except (PageProblem, WireProblem):
            if not there.has_sent:
                raise
            outcome = "unseen"
        finally:
            # Also when the owner says stop in the middle: nobody knows then how far it has come.
            if there.has_sent:
                s.outbox.note(name, what, said, s.token)
        if outcome == "kept":
            s.outbox.forget(name, what)
        log.event("whatsapp", outcome=outcome, asked=ruling.level != Level.ALLOW, file=bool(target))
        if outcome in FAILURES:
            raise ToolFailed(FAILURES[outcome].format(name=name))
        s.web.browser.goes_on = outcome == "waiting"
        with suppress(PageProblem, WireProblem):
            there.leave_search()
    return OUTCOMES[outcome].format(name=name)


def _judge(s: Services, name: str, what: str, said_as: Sequence[str], text: str, target: Target | None) -> Ruling:
    """What the owner has said themselves goes to somebody that they name themselves, once for each time that they say
    so. All else needs their yes. said_as: how they have called who gets it."""
    # Jarvis has written "(edited)" there.
    names = [*said_as, *([EDITED.sub("", target.path.stem)] if target else [])]
    texts = [text] if text else []
    if not said_as or not is_dictated(texts, names, s.said()):
        return NOT_ORDERED
    return ALLOWED if is_dictated(texts, names, s.outbox.since(name, what, s.said(), s.token)) else AGAIN


def _file_to_send(s: Services, file: str) -> tuple[Target, Ruling]:
    target = resolve(file, s.paths)
    ruling = not_blocked(judge_read(target, s.paths))
    must_exist(target)
    must_be_file(target)
    return target, ruling


def _card(s: Services, level: Level, ruling: Ruling, name: str, text: str, target: Target | None) -> Card:
    if ruling == AGAIN:
        question = SEND_AGAIN.filled(name=name)
    elif target:
        question = SEND_FILE.filled(name=name, file=target.path.name)
    elif len(text) > LONGEST_SPOKEN:
        question = SEND_LONG.filled(name=name, n=len(text.split()))
    else:
        one = " ".join(text.split())
        question = SEND_TEXT.filled(name=name, text=one if one.endswith(ENDS) else f"{one}.")
    size = f"{shown(target.path, s.paths)}  ({size_text(target.path.stat().st_size)})" if target else ""
    return make_card(
        tool="send_whatsapp",
        level=level,
        title="Send this on WhatsApp?",
        rows=[("To", name), *([("File", size)] if target else []), ("Why you're asked", ruling.reason)],
        blocks=[Block("Message", "text", text)] if text else [],
        yes="Yes, send it",
        spoken=question.en,
        spoken_hindi=question.hi,
    )


def _the_general_way(
    s: Services, missing: NotFound, name: str, text: str, target: Target | None, *, is_agreed: bool
) -> str:
    """WhatsApp has changed its page. Claude finds the way there, with the same rules as on any other page."""
    log.event("whatsapp", missing=str(missing))
    if target:
        return s.web.browse("", SEND_FILE_TASK.format(name=name, file=target.path, text=text or "(no text)"), s, False)
    task = SEND_TASK.format(name=name, text=text)
    return s.web.browse("", task, s, False, agreed=Agreed(name, text, BEHIND_THE_NAME) if is_agreed else None)


# Reading


def _read(s: Services, chat: str, count: int, show: bool) -> str:
    count = min(max(count, LEAST_READ), MOST_READ)
    digits = as_number(chat)
    with at_work(s, digits) as there:
        try:
            if not chat.strip():
                return _news(there)
            name = _open(there, chat, digits)
            found = there.last_messages(count)
            there.leave_search()
        except NoSuchNumber as nobody:
            raise ToolFailed(NO_NUMBER.format(digits=digits)) from nobody
        except NotFound as missing:
            log.event("whatsapp", missing=str(missing))
            return s.web.browse("", READ_TASK.format(name=chat, count=count) if chat.strip() else NEWS_TASK, s, show)
        finally:
            if show:
                s.web.browser.window.show()
    return untrusted(f"WhatsApp chat with {name}", _written_down(found) if found else EMPTY)


def _open(there: WhatsAppPage, chat: str, digits: str) -> str:
    if digits:
        return there.name_of_number(digits)
    found = find(there, chat)
    open_found(there, found.chat)
    return found.chat.name


def _news(there: WhatsAppPage) -> str:
    there.leave_search()
    new = [chat for chat in there.all_chats(PAGES_OF_CHATS) if chat.unread]
    if not new:
        return NOTHING_NEW
    lines = [f'{chat.name}: {chat.unread} new, {chat.when}: "{chat.said}"' for chat in new]
    more = there.unread() - len(new)
    if more > 0:
        lines.append(f"and {more} more further down")
    return f"{NEW_IN}\n{untrusted('WhatsApp', chr(10).join(lines))}"


def _written_down(messages: list[Message]) -> str:
    lines, day = [], ""
    for message in messages:
        if message.day and message.day != day:
            day = message.day
            lines.append(f"{day}:" if day != date.today().isoformat() else "Today:")
        who = "The owner" if message.mine else message.author or "They"
        what = f"[{message.kind}{f': {message.file}' if message.file else ''}] " if message.kind else ""
        answers = f' (answers "{message.answers}")' if message.answers else ""
        tick = f" [{message.tick}]" if message.tick in ("waiting", "not sent") else ""
        lines.append(f"{message.time} {who}{answers}: {what}{message.text}".rstrip() + tick)
    return "\n".join(lines)


# Files


def _get_file(s: Services, chat: str, kind: str, which: str, sender: str, show: bool) -> str:
    folder = s.paths.downloads / FOLDER
    digits = as_number(chat)
    with at_work(s, digits) as there:
        try:
            name = _open(there, chat, digits)
            wanted = _messages_with(there, kind, which, sender)
            if not wanted:
                what = "file" if kind == "any" else kind
                raise ToolFailed(NO_FILE.format(kind=what, name=sender or name))
            files = [_save(s, there, message, folder, name) for message in wanted]
            there.leave_search()
        except NoSuchNumber as nobody:
            raise ToolFailed(NO_NUMBER.format(digits=digits)) from nobody
        except NotFound as missing:
            log.event("whatsapp", missing=str(missing))
            who = sender or "the other person"
            what = "video, photo, document or voice message" if kind == "any" else kind
            return s.web.browse("", SAVE_TASK.format(name=chat, kind=what, who=who), s, False)
    if show:
        _show(s, files, folder)
    lines = "\n".join(f"{file}  ({size_text(file.stat().st_size)})" for file in files)
    return f"Saved{' and opened' if show else ''}:\n{untrusted(f'WhatsApp chat with {name}', lines)}"


def _messages_with(there: WhatsAppPage, kind: str, which: str, sender: str) -> list[Message]:
    """The newest that fit, the newest last."""
    kinds = FILES if kind == "any" else (kind,)
    names = tokens(sender)
    today = date.today().isoformat()

    def fit(messages: list[Message]) -> list[Message]:
        others = [one for one in messages if one.kind in kinds and not one.mine]
        return [one for one in others if is_run(names, tokens(one.author))] if names else others

    is_enough: dict[str, Callable[[list[Message]], bool]] = {
        "last": lambda messages: bool(fit(messages)),
        "one before": lambda messages: len(fit(messages)) > 1,
        "today": lambda messages: any(one.day and one.day < today for one in messages),
    }
    found = fit(there.last_messages(ALL, is_enough[which]))
    if which == "today":
        return [one for one in found if one.day == today][-MOST_FILES:]
    return found[-1:] if which == "last" else found[-2:-1]


def _save(s: Services, there: WhatsAppPage, message: Message, folder: Path, name: str) -> Path:
    if any(word.lower().rpartition(".")[2] in RUNS for word in message.file.split() if "." in word):
        raise ToolFailed(IS_PROGRAM)
    s.has_acted.set()
    try:
        saved = there.save(message, s.web.browser.downloads, folder)
    except DownloadFailed as failed:
        raise ToolFailed(NOT_SAVED.format(kind=message.kind, name=name, why=WHY_NOT[failed.kind])) from failed
    if message.kind == "document":
        return saved
    # WhatsApp's own names say when something was fetched, and not from whom it is.
    when = " ".join(part for part in (message.day or date.today().isoformat(), _clock(message.time)) if part)
    better = free_path(folder, clean_name(f"{message.author or name} {when}{saved.suffix.lower()}"))
    try:
        return saved.rename(better)
    except OSError:
        return saved


def _clock(time: str) -> str:
    """10.32, as it can stand in a file name, from "10:32" or "10:32 pm"."""
    found = TIME.search(time)
    if not found:
        return ""
    hour, half = int(found[1]), (found[3] or "").lower()
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    return f"{hour:02}.{found[2]}"


def _show(s: Services, files: list[Path], folder: Path) -> None:
    """Opens one file with its usual program, and for several their folder."""
    for path in files[:1] if len(files) == 1 else [folder]:
        if judge_open(resolve(str(path), s.paths), s.paths).level == Level.ALLOW:
            open_path(s, path)
