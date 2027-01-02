"""What goes between the page and Python: the page itself, the events for it, and the calls that come from it."""

from __future__ import annotations

import base64
import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jarvis import log
from jarvis.safety.levels import Level
from jarvis.safety.urls import judge_url
from jarvis.settings import EFFORTS, HIGHEST_THRESHOLD, LANGUAGES, LOWEST_THRESHOLD
from jarvis.ui.told import Told, add_joined

if TYPE_CHECKING:
    from jarvis.app import App
    from jarvis.events import Event

BATCH_SECONDS = 0.04
# Of these, only the last one in a batch still matters.
ONLY_LAST = ("level", "room", "status", "state", "gauges", "playing", "sound", "programs", "behind")

PARTS = (
    "page.css",
    "desk.css",
    "calm.css",
    "stage.css",
    "page.js",
    "looks.js",
    "orb.js",
    "desk.js",
    "stage.js",
    "settings.js",
)
FONTS = ("rajdhani-medium.woff2", "rajdhani-bold.woff2", "orbitron.ttf")

LONGEST_TEXT = 20_001
LONGEST_KEY = 500
LONGEST_ID = 64
LONGEST_COPY = 2_000_000


def build_page(look: str, look_stays: bool = False, has_title_bar: bool = False) -> str:
    """The page with its styles, scripts and fonts placed inline, in the colours of that look.

    look_stays: the owner has chosen the colours, so the window has them instead of its own blue.
    has_title_bar: Windows draws the window's buttons, so the page leaves out its own.
    The policy lets only the script with the nonce run.
    """
    folder = Path(__file__).parent
    parts = {name: (folder / name).read_text(encoding="utf-8") for name in PARTS}
    parts |= {name: base64.b64encode((folder / "fonts" / name).read_bytes()).decode() for name in FONTS}
    parts |= {"nonce": secrets.token_urlsafe(16), "look": look}
    parts["own"] = " data-own" if look_stays else ""
    parts["framed"] = " data-framed" if has_title_bar else ""
    page = (folder / "page.html").read_text(encoding="utf-8")
    return re.sub(r"\{\{(.+?)\}\}", lambda place: parts[place[1]], page)


class PageApi:
    """Everything the page can call.

    It holds nothing but one function, because code in the page could also get at private attributes. The methods take
    any arguments: if Python itself found their number wrong, pywebview would send the page a trace.
    """

    __slots__ = ("_post",)

    def __init__(self, post: Callable[[str, tuple[Any, ...]], None]) -> None:
        self._post = post

    def ready(self, *given: object) -> None:
        self._post("ready", given)

    def expect(self, *given: object) -> None:
        self._post("expect", given)

    def send_text(self, *given: object) -> None:
        self._post("send_text", given)

    def stop(self, *given: object) -> None:
        self._post("stop", given)

    def talk(self, *given: object) -> None:
        self._post("talk", given)

    def stop_power(self, *given: object) -> None:
        self._post("stop_power", given)

    def answer_card(self, *given: object) -> None:
        self._post("answer_card", given)

    def set_mic(self, *given: object) -> None:
        self._post("set_mic", given)

    def set_voice(self, *given: object) -> None:
        self._post("set_voice", given)

    def new_conversation(self, *given: object) -> None:
        self._post("new_conversation", given)

    def open_link(self, *given: object) -> None:
        self._post("open_link", given)

    def copy(self, *given: object) -> None:
        self._post("copy", given)

    def open_key_page(self, *given: object) -> None:
        self._post("open_key_page", given)

    def save_key(self, *given: object) -> None:
        self._post("save_key", given)

    def open_voice_panel(self, *given: object) -> None:
        self._post("open_voice_panel", given)

    def close_voice_panel(self, *given: object) -> None:
        self._post("close_voice_panel", given)

    def use_built_in_voice(self, *given: object) -> None:
        self._post("use_built_in_voice", given)

    def open_voice_page(self, *given: object) -> None:
        self._post("open_voice_page", given)

    def save_voice_key(self, *given: object) -> None:
        self._post("save_voice_key", given)

    def choose_voice(self, *given: object) -> None:
        self._post("choose_voice", given)

    def choose_language(self, *given: object) -> None:
        self._post("choose_language", given)

    def hear_voice(self, *given: object) -> None:
        self._post("hear_voice", given)

    def desk(self, *given: object) -> None:
        self._post("desk", given)

    def open_model_panel(self, *given: object) -> None:
        self._post("open_model_panel", given)

    def close_model_panel(self, *given: object) -> None:
        self._post("close_model_panel", given)

    def choose_model(self, *given: object) -> None:
        self._post("choose_model", given)

    def use_model_before(self, *given: object) -> None:
        self._post("use_model_before", given)

    def open_price_page(self, *given: object) -> None:
        self._post("open_price_page", given)

    def attach(self, *given: object) -> None:
        self._post("attach", given)

    def detach(self, *given: object) -> None:
        self._post("detach", given)

    def open_talks(self, *given: object) -> None:
        self._post("open_talks", given)

    def close_talks(self, *given: object) -> None:
        self._post("close_talks", given)

    def find_talks(self, *given: object) -> None:
        self._post("find_talks", given)

    def delete_talk(self, *given: object) -> None:
        self._post("delete_talk", given)

    def keep_talks(self, *given: object) -> None:
        self._post("keep_talks", given)

    def open_talk(self, *given: object) -> None:
        self._post("open_talk", given)

    def open_settings(self, *given: object) -> None:
        self._post("open_settings", given)

    def close_settings(self, *given: object) -> None:
        self._post("close_settings", given)

    def open_key_panel(self, *given: object) -> None:
        self._post("open_key_panel", given)

    def close_key_panel(self, *given: object) -> None:
        self._post("close_key_panel", given)

    def connect_whatsapp(self, *given: object) -> None:
        self._post("connect_whatsapp", given)

    def set_effort(self, *given: object) -> None:
        self._post("set_effort", given)

    def set_wake_threshold(self, *given: object) -> None:
        self._post("set_wake_threshold", given)

    def set_briefing(self, *given: object) -> None:
        self._post("set_briefing", given)

    def set_warnings(self, *given: object) -> None:
        self._post("set_warnings", given)

    def set_startup(self, *given: object) -> None:
        self._post("set_startup", given)

    def forget_fact(self, *given: object) -> None:
        self._post("forget_fact", given)


def make_post(app: App, sender: PageSender) -> Callable[..., None]:
    """The only way from the page into the app. Whatever comes, nothing is raised and nothing is answered."""

    def post(*given: object) -> None:
        try:
            _pass_on(app, sender, *given)
        except Exception:
            log.error("page-call")

    return post


def _pass_on(app: App, sender: PageSender, *given: object) -> None:
    """Does what the page asks for if the name and the arguments are exactly right, and nothing otherwise."""
    match given:
        case ("ready", ()):
            sender.page_ready()
        case ("expect", ()):
            app.expect()
        case ("send_text", (str(text),)):
            app.send_text(text[:LONGEST_TEXT], False)
        case ("stop", ()):
            app.stop_everything()
        case ("talk", ()):
            app.talk()
        case ("stop_power", ()):
            app.stop_power()
        case ("answer_card", (str(card_id), "yes" | "session" | "always" | "no" as choice)):
            app.answer_card(card_id, choice, "click")
        case ("set_mic", (bool(on),)):
            app.set_mic(on)
        case ("set_voice", (bool(on),)):
            app.set_voice(on)
        case ("new_conversation", ()):
            app.new_conversation()
        case ("open_link", (str(url),)) if judge_url(url)[0].level != Level.BLOCK:
            app.open_link(url)
        case ("copy", (str(copy_id), str(text), str(html))) if (
            len(copy_id) <= LONGEST_ID and max(len(text), len(html)) <= LONGEST_COPY
        ):
            app.copy(copy_id, text, html)
        case ("open_key_page", ()):
            app.open_key_page()
        case ("save_key", (str(key),)) if len(key) <= LONGEST_KEY:
            app.save_key(key)
        case ("open_voice_panel", ()):
            app.open_voice_panel()
        case ("close_voice_panel", ()):
            app.close_voice_panel()
        case ("use_built_in_voice", ()):
            app.use_built_in_voice()
        case ("open_voice_page", ("key" | "library" as which,)):
            app.open_voice_page(which)
        case ("save_voice_key", (str(key),)) if len(key) <= LONGEST_KEY:
            app.save_voice_key(key)
        case ("choose_voice", (str(voice_id),)) if len(voice_id) <= LONGEST_ID:
            app.choose_voice(voice_id)
        case ("choose_language", (str(choice),)) if choice in LANGUAGES:
            app.choose_language(choice)
        case ("hear_voice", (str(voice_id),)) if len(voice_id) <= LONGEST_ID:
            app.hear_voice(voice_id)
        case ("desk", tuple(what)):
            app.use_desk(what)
        case ("open_model_panel", ()):
            app.open_model_panel()
        case ("close_model_panel", ()):
            app.close_model_panel()
        case ("choose_model", (str(model),)) if len(model) <= LONGEST_ID:
            app.choose_model(model)
        case ("use_model_before", ()):
            app.use_model_before()
        case ("open_price_page", ()):
            app.open_price_page()
        case ("attach", (str(file_id), str(name), int(number), int(of), str(data))) if len(file_id) <= LONGEST_ID:
            app.attach(file_id, name[:LONGEST_KEY], number, of, data)
        case ("detach", (str(file_id),)) if len(file_id) <= LONGEST_ID:
            app.detach(file_id)
        case ("open_talks", ()):
            app.open_talks()
        case ("close_talks", ()):
            app.close_talks()
        case ("find_talks", (str(words),)):
            app.find_talks(words[:LONGEST_KEY])
        case ("open_talk", (str(talk_id),)) if len(talk_id) <= LONGEST_ID:
            app.open_talk(talk_id)
        case ("delete_talk", (str(talk_id),)) if len(talk_id) <= LONGEST_ID:
            app.delete_talk(talk_id)
        case ("keep_talks", (bool(on),)):
            app.keep_talks(on)
        case ("open_settings", ()):
            app.open_settings()
        case ("close_settings", ()):
            app.close_settings()
        case ("open_key_panel", ()):
            app.open_key_panel()
        case ("close_key_panel", ()):
            app.close_key_panel()
        case ("connect_whatsapp", ()):
            app.connect_whatsapp()
        case ("set_effort", (str(effort),)) if effort in EFFORTS:
            app.set_effort(effort)
        case ("set_wake_threshold", (float(threshold),)) if LOWEST_THRESHOLD <= threshold <= HIGHEST_THRESHOLD:
            app.set_wake_threshold(threshold)
        case ("set_briefing", (bool(on),)):
            app.set_briefing(on)
        case ("set_warnings", (bool(on),)):
            app.set_warnings(on)
        case ("set_startup", (bool(on),)):
            app.set_startup(on)
        case ("forget_fact", (str(fact_id),)) if len(fact_id) <= LONGEST_ID:
            app.forget_fact(fact_id)


class PageSender:
    """Brings events to the page, in order, on the thread `page`. Until the page is ready they wait here."""

    def __init__(self, run_js: Callable[[str], Any]) -> None:
        self._run_js = run_js
        self._waiting: list[Event] = []
        self._told = Told()
        self._changed = threading.Condition()
        self._is_ready = False
        self._is_stopping = False
        self._start_thread()

    @property
    def is_ready(self) -> bool:
        return self._is_ready

    def push(self, event: Event) -> None:
        with self._changed:
            if not self._is_stopping:
                self._waiting.append(event)
                self._changed.notify()

    def page_ready(self) -> None:
        with self._changed:
            # A page that has been loaded again knows nothing of what the one before it was told.
            self._waiting = self._told.again() + self._waiting
            self._told = Told()
            self._is_ready = True
            self._changed.notify_all()

    def page_gone(self) -> None:
        """Its process has ended. What happens from now on waits for the next page."""
        with self._changed:
            self._is_ready = False
            # The script that was running then may never come back.
            self._start_thread()

    def wait_for_page(self, seconds: float | None = None) -> bool:
        """Returns when the page is ready. False: the window closes before that, or the time is up."""
        with self._changed:
            self._changed.wait_for(lambda: self._is_ready or self._is_stopping, seconds)
            return self._is_ready and not self._is_stopping

    def stop(self) -> None:
        with self._changed:
            self._is_stopping = True
            self._waiting.clear()
            self._changed.notify_all()

    def _start_thread(self) -> None:
        self._thread = threading.Thread(target=self._run, name="page", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while batch := self._next_batch():
            started = time.monotonic()
            try:
                self._run_js(f"jarvis.receive({json.dumps(batch, ensure_ascii=True)})")
            except Exception:
                log.error("page")
            time.sleep(max(0.0, started + BATCH_SECONDS - time.monotonic()))

    def _next_batch(self) -> list[Event]:
        """Waits for events. An empty list means that it is over, for everybody or only for this thread."""
        me = threading.current_thread()
        with self._changed:
            self._changed.wait_for(
                lambda: self._is_stopping or me is not self._thread or (self._is_ready and self._waiting)
            )
            if self._is_stopping or me is not self._thread:
                return []
            batch, self._waiting = _shorten(self._waiting), []
            for event in batch:
                self._told.add(event)
            return batch


def _shorten(events: list[Event]) -> list[Event]:
    """Leaves out what a later event of the batch puts out of date, and joins neighbouring pieces of a reply."""
    last = {event["type"]: number for number, event in enumerate(events)}
    kept: list[Event] = []
    for number, event in enumerate(events):
        kind = event["type"]
        if kind not in ONLY_LAST or number == last[kind]:
            add_joined(kept, event)
    return kept
