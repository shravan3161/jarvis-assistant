"""Builds every part of Jarvis, connects them, and starts and stops them.

The window, the console and the voice engine give their commands here. What happens goes out on the bus.
"""

from __future__ import annotations

import contextlib
import functools
import itertools
import re
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import datetime
from textwrap import shorten
from typing import TYPE_CHECKING, Any

from jarvis import __version__, commands, log
from jarvis.archive import Archive
from jarvis.attachments import ONLY_FILES, Attachments
from jarvis.brain.cost import Meter
from jarvis.brain.loop import Brain, NewTalk, Planned
from jarvis.brain.mind import connect, model_for_steps
from jarvis.brain.problems import problem
from jarvis.brain.prompts import system_prompt
from jarvis.browser.browser import Browser
from jarvis.browser.downloads import Downloads
from jarvis.browser.worker import WebWorker
from jarvis.cancel import CancelToken, run_blocking
from jarvis.commands import AtOnce, lines_to_keep, the_only_one
from jarvis.desk.desk import Desk
from jarvis.desk.gauges import disks
from jarvis.desk.looks import neon_of
from jarvis.drawing.drawings import Drawings
from jarvis.errands import Errands
from jarvis.events import Bus, Changes
from jarvis.hands.link import Helper
from jarvis.hands.worker import Worker
from jarvis.herald import IS_THERE, Herald, Sources
from jarvis.key import ELEVENLABS, find_key
from jarvis.keypanel import KeyPanel
from jarvis.language import LastLanguage, language_now, language_of
from jarvis.lines import (
    PLAN_DONE,
    PLAN_FAILED,
    PLAN_MISSED,
    WHAT_IT_SAYS,
    Line,
    card_line,
    other_lines,
    reminder_line,
    say_line,
    spoken_reminder,
    when_due,
)
from jarvis.media.studio import Studio
from jarvis.errors import ToolFailed
from jarvis.memory import Memory
from jarvis.modelchoice import ModelChoice
from jarvis.modelpanel import ModelPanel
from jarvis.packkeeper import PackKeeper
from jarvis.pc.base import PcProblem
from jarvis.pc.beside import has_tabs
from jarvis.pc.child import child_environment
from jarvis.pc.dry_run import DryRunPc
from jarvis.pc.engaged import is_engaged, is_locked
from jarvis.pc.windows import WindowsPc
from jarvis.perf import perf_file
from jarvis.plans import Plans, about_the_job
from jarvis.power import PowerCountdown
from jarvis.presence import Presence
from jarvis.reminders import Reminders
from jarvis.safety.approvals import ANSWER_FIRST, Approvals
from jarvis.safety.levels import Level
from jarvis.safety.urls import judge_url
from jarvis.settings import damaged_notice, load_settings, locked_notice, save_switch, save_values
from jarvis.settingspanel import SettingsPanel, language_text, voice_state
from jarvis.sites.crew import Mode
from jarvis.sites.service import Links, Sites
from jarvis.skills.agents import Agents
from jarvis.skills.builder import Builder
from jarvis.skills.library import Library
from jarvis.skills.runner import Runner
from jarvis.status import StatusLine, battery
from jarvis.store import SaveError
from jarvis.talkspanel import TalksPanel, when_text
from jarvis.tools.apps import AppList
from jarvis.tools.registry import Services, ToolBox
from jarvis.tools.writing import OwnFiles
from jarvis.viewer import OwnersBrowser
from jarvis.voice.devices import make_loudspeaker, make_microphone
from jarvis.voice.echo import OwnVoice
from jarvis.voice.engine import Voice, level_event
from jarvis.voice.models import Models
from jarvis.voice.problems import OPEN_PANEL
from jarvis.voice.problems import PAGES as VOICE_PAGES
from jarvis.voice.service import VoiceService
from jarvis.voice.silent import Silent
from jarvis.voice.shelf import Shelf
from jarvis.voice.speech import Speaker
from jarvis.voice.text import SpeechFeed, is_stop, speakable, yes_or_no
from jarvis.voicepanel import VoicePanel
from jarvis.whatsapp.work import at_work

if TYPE_CHECKING:
    from jarvis.attachments import Attachment
    from jarvis.brain.mind import Mind
    from jarvis.brain.problems import Problem
    from jarvis.browser.browser import Window
    from jarvis.ending import Ending
    from jarvis.events import Event
    from jarvis.packed import Pack
    from jarvis.paths import Environment
    from jarvis.pc.base import Pc
    from jarvis.plans import PlannedJob
    from jarvis.reminders import Reminder
    from jarvis.safety.approvals import Answer, By, Card
    from jarvis.store import Loaded

LONGEST_TEXT = 20_000
# What a tool may take as the owner's own words: so many of their last requests, up to that length
REQUESTS_KEPT = 3
LONGEST_OWN_WORDS = 600
CLOSING_SECONDS = 3.0
# A click that says "I have finished" often comes a little late.
LATE_CLICK = 2.0
LONGEST_WAIT_FOR_VOICE = 20.0
# So much of a planned job is read out.
LONGEST_JOB_SAID = 90
# A remembered fact that says what to call the owner
ADDRESS = re.compile(
    r"\b(?:call|address|refer to) (?:me|them|him|her|the owner)\b|\bto be (?:called|addressed)\b|\bsir\b|\bma'?am\b",
    re.IGNORECASE,
)
SIR = re.compile(r"\bsir\b", re.IGNORECASE)
NOT_SIR = re.compile(r"\b(?:not|never|no|without|instead|rather|stop)\b|n't\b", re.IGNORECASE)
KEY_PAGE = "https://platform.claude.com/keys/api-keys"
PRICE_PAGE = "https://platform.claude.com/docs/en/about-claude/pricing"

TOO_LONG = "That's too long to send in one go. Save it as a file and ask me to read it."
NEXT_FILES = "What you have attached"
NO_SUCH_TALK = "That conversation isn't there any more."
BEGAN_BY_ITSELF = "(A job that the owner had planned earlier. It began by itself at its time.)"
NO_ANSWER = "No answer, so nothing was done."
ONLY_ENGLISH = (
    "Without ElevenLabs, Jarvis can only talk in English: it understands spoken English, and reads only English aloud. "
    "Typing works in any language, and the answer is on the screen. To talk in Hindi or another language, set up ElevenLabs."
)
# Unless ElevenLabs can do it
CANT_SPEAK = (
    r"Jarvis can't speak, because a file in the folder models\piper is missing or damaged. Answers appear on screen. "
    "Put the file back and start Jarvis again."
)
CANT_LISTEN = (
    "Jarvis can't listen, because a file in the folder models is missing or damaged. Typing works. Put the file back "
    "and start Jarvis again."
)


def _command(do: Callable[..., Any]) -> Callable[..., Any]:
    """A command never raises. Who gives it could do nothing about it."""

    @functools.wraps(do)
    def guarded(*args: Any, **named: Any) -> Any:
        try:
            return do(*args, **named)
        except Exception:
            log.error(do.__name__)
            return False

    return guarded


class App:
    def __init__(
        self,
        env: Environment,
        *,
        window: bool,
        pack: Pack | None = None,
        pc: Pc | None = None,
        connect: Callable[[str, str], Mind] = connect,
        toolbox: Callable[[Services], ToolBox] = ToolBox,
        now: Callable[[], datetime] = datetime.now,
        at_once: bool = True,
        takes_orders: bool = True,
    ) -> None:
        """pc, connect, toolbox and now are for the trial of another model, which puts its own in their place. at_once:
        small commands are carried out without the model. takes_orders: what the owner has asked for in their own words
        is done without a question."""
        self.bus = Bus()
        self.on_loaded: Callable[[], None] = lambda: None
        self._env = env
        self._takes_orders = takes_orders
        self._is_packed = pack is not None
        self._pack_keeper = PackKeeper(env, pack, window)
        self._paths = paths = env.paths
        self._window = window
        self._settings, self._setting_notices = load_settings(paths.settings_file)
        self._pc = pc or (DryRunPc(paths) if env.dry_run else WindowsPc(paths))
        self._memory = Memory(paths.memory_file)
        self._reminders = Reminders(paths.reminders_file, self._reminder_is_due, now)
        self._reminders.on_save_error = self._saving_failed
        self._plans = Plans(paths.plans_file, now, self._begin_plan, self._plan_is_missed)
        self._plans.on_save_error = self._saving_failed
        self._runs_a_plan = False
        self._power = PowerCountdown(self._pc, self.bus.emit)
        self._power.on_last_seconds = self._last_seconds_begin
        # What has been said about it
        self._power_line = ""
        self._approvals = Approvals(self.bus.emit, self._card_opened, self._card_closed)
        self._library = Library(paths.skills)
        self._meter = Meter()
        self._status = StatusLine(self.bus.emit, lambda: self._meter.total)
        self._errands = Errands()
        self._archive = Archive(paths.data / "conversations", self._errands.do, now, self._settings.keep_talks)
        self._archive.on_save_error = self._saving_failed
        self._talks_panel = TalksPanel(self._archive, self.bus.emit, self._errands.do, self._pc.recycle, now)
        self._now = now
        self._reading = Errands("attachments")
        self._attachments = Attachments(paths, self.bus.emit, self._reading.do)
        self._apps = AppList()
        self._desk: Desk | Silent = Silent()
        if window:
            self._desk = Desk(
                paths=paths,
                pc=self._pc,
                apps=self._apps,
                reminders=self._reminders,
                plans=self._plans,
                power=self._power,
                approvals=self._approvals,
                emit=self.bus.emit,
                is_trial=env.dry_run,
            )

        self._presence = Presence(self.bus.emit)
        self._working: Changes[bool] = Changes(lambda now: self._presence.set(busy=now), known=False)
        self._can_stop: Changes[bool] = Changes(lambda now: self.bus.emit({"type": "can_stop", "on": now}), known=False)
        self._listening = ""
        self._heard_at = float("-inf")
        self._mic_on = self._settings.mic_on
        self._language = LastLanguage(self._settings.language)
        self._has_met_hindi = False
        self._hindi_notice: Changes[str] = Changes(self._show_hindi_notice, known="")
        self._cant_speak: Changes[bool] = Changes(lambda now: self._show_lack("voice", CANT_SPEAK, now), known=False)
        self._cant_listen: Changes[bool] = Changes(lambda now: self._show_lack("listen", CANT_LISTEN, now), known=False)

        self._key: str | None = None
        self._choice = ModelChoice(self._settings, self._save_values)
        self._model_panel = ModelPanel(self._choice, lambda: self._client, self.bus.emit)
        self._choice.on_change = self._model_panel.show_choice
        self._key_panel = KeyPanel(
            env,
            lambda: self._choice.model,
            self.bus.emit,
            self._use_key,
            self._offer_voice,
            connect,
            may_close=lambda: bool(self._key),
        )
        self._settings_panel = SettingsPanel(
            paths.data / "connections.json", self._settings_now, self.bus.emit, self._errands.do, self._sign_in_whatsapp, now
        )
        self._services: Services | None = None
        self._wake_threshold = self._settings.wake_threshold
        self._client: Mind | None = None
        self._open_client = connect
        self._make_toolbox = toolbox
        self._sites: Sites | None = None
        self._connecting = threading.Lock()
        self._is_loaded = False
        # Between looking whether Jarvis is free and handing over a request, no other text may come in.
        self._deciding = threading.Lock()
        # What the owner has typed while a request is running. It becomes the next one.
        self._next = ""
        self._next_files: list[Attachment] = []
        # The running request in the owner's words, and those before it whose questions it answers.
        self._said: deque[str] = deque(maxlen=REQUESTS_KEPT)
        # Jarvis's own browser. Without a window there is none.
        self._browser: Browser | None = None
        self._endings = itertools.count(1)
        self._studio = Studio(self._tell_ending)

        self._speaker: Speaker | Silent
        self._voice: Voice | Silent
        self._speech: SpeechFeed | Silent
        self._service: VoiceService | Silent
        self._voice_panel: VoicePanel | Silent
        self._knows_voice_key = threading.Event()
        self._waits_for_voice_until = 0.0
        self._make_voice()
        self._brain = Brain(
            settings=self._settings,
            choice=self._choice,
            make_system=lambda: system_prompt(paths, self._memory.facts(), self._library.all()),
            meter=self._meter,
            speech=self._speech,
            emit=self.bus.emit,
            now=lambda: now().astimezone(),
            on_finished=self._request_finished,
            on_problem=self._claude_failed,
            on_stopped=self._speaker.hush,
            language=self._language,
            at_once=AtOnce(self._find_app, now, self._says_sir) if at_once else None,
            perf_file=perf_file(paths),
        )
        self._herald = Herald(
            paths.data / "herald.json",
            Sources(
                weather=lambda: self._desk.weather_for("", False)[0],
                battery=battery,
                disks=disks,
                reminders=self._reminders.active,
                idle=_idle_seconds,
                is_engaged=is_engaged,
            ),
            now,
            is_free=self._may_speak_up,
            tell=self._speak_up,
            over=lambda name: self.bus.emit({"type": "notice_clear", "id": name}),
            says_sir=self._says_sir,
            briefing=self._settings.morning_briefing,
            warnings=self._settings.warnings,
        )
        self.bus.subscribe(self._watch)
        self.bus.subscribe(self._archive.listen)
        if self._window:
            # After the archive, so that what it writes down is there by then.
            self.bus.subscribe(self._talks_panel.listen)
            self.bus.subscribe(self._settings_panel.listen)

    def _make_voice(self) -> None:
        if not self._window:
            self._speaker = self._voice = self._speech = self._service = self._voice_panel = Silent()
            return
        self._models = Models(self._paths.models)
        own_voice = OwnVoice()
        self._service = VoiceService(
            self._env,
            self._settings,
            save=self._save_values,
            emit=self.bus.emit,
            on_change=self._voices_changed,
            shelf=Shelf(self._paths.data / "lines", {*map(speakable, lines_to_keep()), *other_lines()}),
            language=self._language,
        )
        self._speaker = Speaker(
            make_loudspeaker(self._env, own_voice),
            self._models,
            self._settings.voice_speaker,
            on_change=lambda speaking: self._show_speaking(),
            on_level=lambda sound: self.bus.emit(level_event(sound)),
            service=self._service,
        )
        self._speaker.on_trouble = self._show_trouble
        self._speaker.on_left_out = self._meets_hindi
        self._speech = SpeechFeed(self._speaker.say, self._language)
        self._voice = Voice(
            microphone=make_microphone(self._env, own_voice),
            models=self._models,
            speaker=self._speaker,
            wake_threshold=self._settings.wake_threshold,
            send_text=lambda text, **facts: self.send_text(text, True, **facts),
            answer_card=lambda card_id, choice: self.answer_card(card_id, choice, "voice"),
            stop_everything=self.stop_everything,
            busy=lambda: self.busy,
            emit=self.bus.emit,
            on_state=self._voice_changed,
            service=self._service,
            language=self._language,
        )
        self._voice_panel = VoicePanel(self._env, self._service, self._speaker, self.bus.emit, self._language, self._save_values)
        if not (self._env.audio_in or self._env.audio_out):
            self._voice.own_voice = own_voice
        self._voice.on_only_english = lambda: self._meets_hindi() if self._language else None
        self._voice.may_announce = lambda: not (self._brain.busy or self._key_panel.is_open)
        self._voice.knows_voice = self._knows_voice
        self._voice.still_holds = lambda text: text != self._power_line or self._power.running
        self._voice.counts_down = lambda: self._power.running
        self._voice.on_owner_speaks = self._power.owner_speaks
        self._voice.on_called = self.expect
        if not self._env.is_trial:
            self._voice.is_locked = is_locked
        self._power.was_called = lambda: self._voice.was_called

    def use_browser[W: Window](self, make: Callable[[str, Downloads], W]) -> list[W]:
        """For the window of the program, which makes those of Jarvis's own browser too. Before anything loads."""
        downloads = Downloads(self._paths.downloads)
        windows = [make(name, downloads) for name in ("work", "stage")]
        self._browser = Browser(*windows, downloads, otherwise=OwnersBrowser(self._open))
        return windows

    # Starting and stopping

    def start(self, load: bool = True) -> None:
        log.event(
            "start",
            version=__version__,
            window=self._window,
            dry_run=self._env.dry_run,
            packed=self._is_packed,
        )
        self._empty_work_folder()
        self._key = find_key(self._paths, self._env.env_key)
        self._presence.set(has_key=bool(self._key), mic="loading" if self._window else "off")
        self._tell_about_files()
        self.bus.emit({"type": "voice", "on": self._settings.voice_on})
        self._model_panel.show_choice()
        self._speaker.set_on(self._settings.voice_on)
        self._listen_if_wanted()
        # Before the reminders start: while it is open, none of them is spoken.
        if not self._key:
            self._key_panel.open()
        # The missed ones also wait to learn whether ElevenLabs can speak. Without a key there is nothing to learn.
        if self._service.is_wanted and self._env.voice_url and find_key(self._paths, None, ELEVENLABS):
            self._waits_for_voice_until = time.monotonic() + LONGEST_WAIT_FOR_VOICE
        own = (self._errands, self._reading, self._brain, self._reminders, self._status, self._speaker, self._voice)
        for part in (*own, self._desk):
            part.start()
        if self._window:
            self._talks_panel.show_recent()
        # In a trial nobody is there to be greeted.
        if self._window and not self._env.is_trial:
            self._herald.start()
            self._plans.start()
        if load:
            self.load()

    def load(self) -> None:
        """Loads the brain and the voice, and then the list of apps. That takes seconds and keeps the whole PC busy."""
        threading.Thread(target=self._load, name="load", daemon=True).start()

    def begin_stop(self) -> None:
        self._herald.stop()
        self._plans.stop()
        self._pack_keeper.stop()
        self._key_panel.stop()
        self._settings_panel.stop()
        self._voice_panel.stop()
        self._model_panel.stop()
        self._knows_voice_key.set()
        self._brain.stop()
        if self._sites:
            self._sites.close()
        self._power.cancel()
        self._speaker.hush()
        self._reading.stop()
        others = (self._speaker, self._service, self._reminders, self._status, self._errands, self._desk)
        for part in (self._voice, *others):
            part.stop()

    def finish_stop(self) -> None:
        """The threads close the microphone and the loudspeaker themselves, because they may be using them just now."""
        deadline = time.monotonic() + CLOSING_SECONDS
        for part in (self._brain, self._voice, self._speaker, self._reminders, self._status, self._errands, self._desk):
            for thread in getattr(part, "threads", ()):
                if thread.is_alive():
                    thread.join(max(0.0, deadline - time.monotonic()))
        log.event("stop")

    def _empty_work_folder(self) -> None:
        for left in self._paths.work.iterdir():
            if left.is_dir() and not left.is_junction():
                shutil.rmtree(left, ignore_errors=True)
            else:
                with contextlib.suppress(OSError):
                    left.unlink()

    def _tell_about_files(self) -> None:
        for notice_id, text in self._setting_notices:
            self._notice(notice_id, text)
        files: tuple[tuple[str, str, Loaded[Any]], ...] = (
            ("file-memory", "remembered facts", self._memory.trouble),
            ("file-reminders", "reminders", self._reminders.trouble),
            ("file-plans", "planned jobs", self._plans.trouble),
        )
        for notice_id, what, loaded in files:
            if loaded.trouble == "damaged":
                self._notice(notice_id, damaged_notice(what, loaded.set_aside, "none"))
            elif loaded.trouble == "locked":
                self._notice(notice_id, locked_notice(what))

    def _load(self) -> None:
        """Imports all large libraries on this one thread, because two that do so at once can break or block each other.

        Those of the voice come first. They are the smaller part, and then its models load beside the brain.
        """
        voice = threading.Thread(target=self._load_voice, name="load-voice", daemon=True)
        if self._window:
            self._models.import_libraries()
            voice.start()
        self._load_brain()
        if self._window:
            # The brain has brought in the library that this needs, too.
            self._service.start(find_key(self._paths, None, ELEVENLABS))
            self._knows_voice_key.set()
            self._voices_changed()
            voice.join()
        self._load_apps()
        self._desk.loaded()
        self.on_loaded()

    def _load_brain(self) -> None:
        try:
            self._services = self._make_services()
            self._brain.set_tools(self._make_toolbox(self._services))
            self._is_loaded = True
            self._connect()
            self._presence.set(loaded=True)
        except Exception:
            log.error("load-brain")
            self.bus.emit({"type": "problem", "text": problem("internal").text, "link_label": "", "link": "", "action": ""})
            self._presence.problem()

    def _make_services(self) -> Services:
        runner = Runner(self._paths, child_environment(self._paths, self._env.dry_run))
        agents = Agents(
            lambda: self._client, lambda: self._brain.plain, lambda: self._brain.main_model, self._meter, self._paths
        )
        builder = Builder(
            agents=agents, library=self._library, runner=runner, approvals=self._approvals, emit=self.bus.emit
        )
        return Services(
            paths=self._paths,
            pc=self._pc,
            approvals=self._approvals,
            memory=self._memory,
            reminders=self._reminders,
            power=self._power,
            library=self._library,
            runner=runner,
            builder=builder,
            emit=self.bus.emit,
            token=CancelToken(),
            desk=self._desk if isinstance(self._desk, Desk) else None,
            apps=self._apps,
            own_files=OwnFiles(self._paths.data / "pages.json"),
            worker=self._make_worker(),
            archive=self._archive,
            herald=self._herald if self._window else None,
            plans=self._plans if self._window else None,
            runs_a_plan=lambda: self._runs_a_plan,
            save_values=self._save_values,
            web=WebWorker(self._browser, **self._mind()) if self._browser else None,
            tell=self._speech.say_line,
            studio=self._studio,
            sites=self._make_sites(),
            drawings=Drawings(self._paths, is_trial=self._env.is_trial, **self._mind()),
            said=lambda: list(self._said) if self._takes_orders else [],
            is_alone=lambda: self._takes_orders and self._brain.is_alone,
        )

    def _mind(self) -> dict[str, Any]:
        """What a worker needs to ask Claude: whatever is chosen at that moment."""
        return {
            "client": lambda: self._client,
            "plain": lambda: self._brain.plain,
            "model": lambda: self._brain.main_model,
            "meter": self._meter,
        }

    def _make_sites(self) -> Sites:
        """They have a connection of their own, so that a stop in the conversation doesn't break off their work."""
        links = Links(
            connect=lambda: self._open_client(self._key or "", self._env.base_url),
            mode=lambda: Mode(self._brain.main_model, self._brain.plain),
            meter=self._meter,
            announce=self._tell_ending,
            emit=self.bus.emit,
            language=lambda: language_now(self._language),
            is_trial=self._env.is_trial,
            neon=lambda: neon_of(self.desk.look),
        )
        self._sites = Sites(self._paths, links)
        return self._sites

    def _make_worker(self) -> Worker:
        environment = child_environment(self._paths, self._env.dry_run)
        return Worker(
            start_hand=lambda: Helper(
                self._paths, environment, self._env.is_trial, lambda: self._approvals.open_card is not None
            ),
            quicker=model_for_steps,
            **self._mind(),
        )

    def _find_app(self, name: str) -> str | None:
        return the_only_one(name, self._apps.named(name))

    def _says_sir(self) -> bool:
        """Unless the owner has said how else they want to be addressed."""
        wishes = [fact.text for fact in self._memory.facts() if ADDRESS.search(fact.text)]
        return all(SIR.search(text) and not NOT_SIR.search(text) for text in wishes)

    def _load_voice(self) -> None:
        self._models.load(self._voices_changed)
        self._pack_keeper.note("voice loaded")

    def _load_apps(self) -> None:
        """Windows takes seconds for the list, which the first "open Spotify" then doesn't have to wait for."""
        try:
            commands.prepare()
            self._apps.prepare(self._pc)
        except Exception:
            log.error("apps")

    def _knows_voice(self) -> bool:
        """Whether ElevenLabs can speak decides which text of a reminder is said. After a start that takes seconds."""
        if time.monotonic() >= self._waits_for_voice_until:
            return True
        return self._knows_voice_key.is_set() and not self._service.is_searching

    def _voices_changed(self) -> None:
        """A model has been loaded or has failed, or what ElevenLabs can do is something else now."""
        if self._knows_voice_key.is_set():
            self._cant_speak.update(self._find_cant_speak)
            self._cant_listen.update(self._find_cant_listen)
            self._hindi_notice.update(self._find_hindi_notice)
        self._show_speaking()
        self._settings_panel.refresh()

    def _find_cant_speak(self) -> bool:
        has_no_voice = "voice" in self._models.failed and not self._speaker.can_be_heard
        return has_no_voice and not self._service.is_searching

    def _find_cant_listen(self) -> bool:
        failed = self._models.failed
        return "vad" in failed or "wake" in failed or ("whisper" in failed and not self._service.can_hear)

    def _show_lack(self, notice_id: str, text: str, is_there: bool) -> None:
        if is_there:
            self._notice(notice_id, text)
        else:
            self.bus.emit({"type": "notice_clear", "id": notice_id})

    # Commands. They come from any thread, and return at once.

    @property
    def ready(self) -> bool:
        """The brain is loaded, and no request is running or waiting."""
        return self._is_loaded and not self._brain.busy and not self._next

    @property
    def busy(self) -> bool:
        """A request or a power countdown is running."""
        return self._brain.busy or self._power.running

    @property
    def will_be_heard(self) -> bool:
        """What Jarvis says now reaches the owner's ears: the voice is on, and there is a loudspeaker."""
        return self._speaker.will_be_heard

    @_command
    def expect(self) -> None:
        """The owner has called Jarvis or begins to type."""
        self._brain.expect()

    @_command
    def send_text(self, text: str, spoken: bool, english_only: bool = False, goes_on: bool = False) -> None:
        """english_only: the words come from a recogniser that knows no other language. goes_on: they were said right
        after the last request, as if that hadn't been all of it."""
        # Half a surrogate pair, which copied text may hold, can't be sent, and the conversation would be stuck with it.
        text = text.encode("utf-8", "replace").decode()
        if not text.strip() and not self._attachments:
            return
        if self._language and not spoken:
            self._language.follow(text)
        if len(text) > LONGEST_TEXT:
            self._hint(TOO_LONG)
        elif not self._key:
            self._key_panel.open()
        elif is_stop(text, language_now(self._language)):
            if not (self._brain.busy or self._speaker.speaking):
                self._studio.stop(tells=True)
            # In this order, because what was waiting comes back into the box that is emptied here.
            self._accept(spoken)
            self.stop_everything()
        else:
            with self._deciding:
                self._use_text(text, spoken, english_only, goes_on)

    def _use_text(self, text: str, spoken: bool, english_only: bool, goes_on: bool) -> None:
        card = self._approvals.open_card
        if card and not spoken:
            choice = yes_or_no(text, language_now(self._language))
            if choice != "unclear" and self._approvals.answer(card.id, choice, "typed"):
                self._accept(spoken)
            else:
                self._hint(ANSWER_FIRST)
            return
        if not spoken and (self._brain.busy or self._next):
            self._next_files += self._attachments.take()
            words = [part for part in (self._next, text) if part.strip() and part != NEXT_FILES]
            self._show_next("\n".join(words) or NEXT_FILES)
            self._accept(spoken)
            return
        # What has been finished meanwhile needs no second part.
        goes_on = goes_on and self._brain.give_way()
        self._brain.cancel()
        self._speaker.hush()
        self._accept(spoken)
        self._ask(text, spoken, english_only, self._attachments.take(), goes_on)
        self._work_changed()

    def _ask(
        self, text: str, spoken: bool, english_only: bool, files: list[Attachment], goes_on: bool = False
    ) -> None:
        if not (goes_on or self._brain.has_asked):
            self._said.clear()
        self._speaker.get_ready()
        # What is that long has more likely been pasted than said, and may come from somebody else.
        self._said.append(text if len(text) <= LONGEST_OWN_WORDS else "")
        names = {"files": [file.name for file in files]} if files else {}
        self.bus.emit({"type": "user", "text": text, "spoken": spoken, "time": f"{datetime.now():%H:%M}"} | names)
        self._brain.submit(text if text.strip() else ONLY_FILES, spoken, english_only, files, goes_on=goes_on)

    def _show_next(self, text: str) -> None:
        self._next = text
        self.bus.emit({"type": "next", "text": text})

    def _give_back(self) -> None:
        """What was waiting won't become a request, so the owner gets it back into the box."""
        with self._deciding:
            text = self._next
            if text:
                self._show_next("")
                files, self._next_files = self._next_files, []
                if files:
                    self._attachments.give_back(files)
                if text != NEXT_FILES:
                    self.bus.emit({"type": "give_back", "text": text})

    def _accept(self, spoken: bool) -> None:
        """The page empties its box only now, so that no text is lost that Jarvis didn't take."""
        if not spoken:
            self.bus.emit({"type": "accepted"})

    @_command
    def attach(self, file_id: str, name: str, number: int, of: int, data: str) -> None:
        """A piece of a file that goes with the owner's next message."""
        self._attachments.add(file_id, name, number, of, data)

    @_command
    def detach(self, file_id: str) -> None:
        self._attachments.remove(file_id)

    @_command
    def stop_everything(self) -> None:
        """What is only planned isn't going on yet, so it stays."""
        self._give_back()
        self._brain.cancel()
        self._speaker.hush()
        if self._power.running:
            self._power.cancel()
        self._voice.stop_listening()
        self._desk.cancel()

    @_command
    def use_desk(self, given: tuple[Any, ...]) -> None:
        """A click on what stands around the conversation, such as a gauge, a headline or an app."""
        self._desk.call(given)

    @property
    def desk(self) -> Desk | Silent:
        return self._desk

    @_command
    def talk(self) -> None:
        """The owner wants to say something now. Whatever Jarvis is saying or doing is over then, so that they can
        correct it at any time."""
        card = self._approvals.open_card
        if not self._key:
            self._key_panel.open()
            return
        if self._has_just_heard():
            return
        # While the owner is speaking, the engine takes it as the end of that.
        if not card and self._listening in ("", "hearing"):
            self.stop_everything()
        self._voice.talk()

    def _has_just_heard(self) -> bool:
        """The owner has finished speaking a moment ago. Jarvis has noticed the pause itself and is at work on it, so a
        click that was meant to say so mustn't throw their words away."""
        is_at_it = self._listening == "hearing" or (self._brain.busy and not self._speaker.speaking)
        return is_at_it and not self._power.running and time.monotonic() - self._heard_at < LATE_CLICK

    @_command
    def stop_power(self) -> None:
        self._power.cancel()

    @_command
    def answer_card(self, card_id: str, choice: str, by: By) -> bool:
        return self._approvals.answer(card_id, choice, by)

    @_command
    def set_mic(self, on: bool) -> None:
        self._mic_on = on
        self._listen_if_wanted()
        self._save(lambda: save_switch(self._paths.settings_file, "mic_on", on))

    @_command
    def set_voice(self, on: bool) -> None:
        self._speaker.set_on(on)
        self.bus.emit({"type": "voice", "on": on})
        self._save(lambda: save_switch(self._paths.settings_file, "voice_on", on))

    @_command
    def new_conversation(self) -> None:
        self._give_back()
        self._said.clear()
        self._brain.new_conversation()
        self._speaker.hush()

    @_command
    def open_talks(self) -> None:
        self._open_panel(self._talks_panel)

    @_command
    def close_talks(self) -> None:
        self._talks_panel.close()

    @_command
    def find_talks(self, words: str) -> None:
        self._talks_panel.find(words)

    @_command
    def delete_talk(self, talk_id: str) -> None:
        self._talks_panel.delete(talk_id)

    @_command
    def keep_talks(self, on: bool) -> None:
        self._talks_panel.keep(on)
        self._save_values({"keep_talks": on})

    @_command
    def open_talk(self, talk_id: str) -> None:
        """Goes on with an earlier conversation. The one that is running ends, and stays among the earlier ones."""
        self._talks_panel.close()
        self._settings_panel.close()
        if talk_id != self._archive.current:
            self._errands.do(lambda: self._go_on_with(talk_id))

    def _go_on_with(self, talk_id: str) -> None:
        talk = self._archive.read(talk_id)
        if not talk:
            self._hint(NO_SUCH_TALK)
            return
        when = when_text(talk.changed, self._now())
        event = {"type": "recalled", "id": talk.id, "when": when, "turns": [asdict(turn) for turn in talk.turns]}
        texts = [f"{BEGAN_BY_ITSELF}\n{turn.text}" if turn.planned else turn.text for turn in talk.turns]
        past = tuple((turn.who == "owner", text) for turn, text in zip(talk.turns, texts, strict=True))
        self._give_back()
        self._said.clear()
        self._brain.new_conversation(NewTalk(past, when, event))
        self._speaker.hush()

    @_command
    def open_link(self, url: str) -> None:
        ruling, address = judge_url(url)
        if ruling.level != Level.BLOCK:
            self._errands.do(lambda: self._open(address))

    @_command
    def copy(self, copy_id: str, text: str, html: str) -> None:
        """What a button "Copy" stands for. The page hears how it went."""

        def copy() -> None:
            problem = ""
            try:
                self._pc.copy_text(text, html)
            except PcProblem as failed:
                problem = str(failed)
            self.bus.emit({"type": "copied", "id": copy_id, "problem": problem})

        self._errands.do(copy)

    @_command
    def open_key_page(self) -> None:
        self._errands.do(lambda: self._open(KEY_PAGE))

    @_command
    def save_key(self, key: str) -> None:
        self._key_panel.save(key)

    @_command
    def open_voice_panel(self) -> None:
        self._open_panel(self._voice_panel)

    @_command
    def close_voice_panel(self) -> None:
        self._voice_panel.close()

    @_command
    def open_voice_page(self, which: str) -> None:
        self._errands.do(lambda: self._open(VOICE_PAGES[which]))

    @_command
    def save_voice_key(self, key: str) -> None:
        self._voice_panel.save(key)

    @_command
    def choose_voice(self, voice_id: str) -> None:
        self._voice_panel.choose(voice_id)

    @_command
    def choose_language(self, choice: str) -> None:
        self._voice_panel.choose_language(choice)

    @_command
    def hear_voice(self, voice_id: str) -> None:
        self._voice_panel.listen(voice_id)

    @_command
    def use_built_in_voice(self) -> None:
        self._voice_panel.use_built_in()

    @_command
    def open_model_panel(self) -> None:
        self._open_panel(self._model_panel)

    @_command
    def close_model_panel(self) -> None:
        self._model_panel.close()

    @_command
    def choose_model(self, model: str) -> None:
        self._model_panel.choose(model)

    @_command
    def use_model_before(self) -> None:
        self._model_panel.go_back()

    @_command
    def open_price_page(self) -> None:
        self._errands.do(lambda: self._open(PRICE_PAGE))

    @_command
    def open_settings(self) -> None:
        self._open_panel(self._settings_panel)

    @_command
    def close_settings(self) -> None:
        self._settings_panel.close()

    @_command
    def open_key_panel(self) -> None:
        """The owner wants to use another key."""
        if not self._would_be_covered():
            self._key_panel.open()

    @_command
    def close_key_panel(self) -> None:
        self._key_panel.close()

    @_command
    def connect_whatsapp(self) -> None:
        self._settings_panel.connect_whatsapp()

    @_command
    def set_effort(self, effort: str) -> None:
        """Counts from the next conversation on."""
        self._brain.effort = effort
        self._save_values({"effort": effort})

    @_command
    def set_wake_threshold(self, threshold: float) -> None:
        self._wake_threshold = threshold
        self._voice.set_wake_threshold(threshold)
        self._save_values({"wake_threshold": threshold})

    @_command
    def set_briefing(self, on: bool) -> None:
        self._herald.briefing = on
        self._save_values({"morning_briefing": on})

    @_command
    def set_warnings(self, on: bool) -> None:
        self._herald.warnings = on
        self._save_values({"warnings": on})

    @_command
    def set_startup(self, on: bool) -> None:
        """No card asks once more: the owner has clicked on it themselves, and beside it stands what it does."""
        self._settings_panel.change(lambda: self._pc.start_with_windows(on))

    @_command
    def forget_fact(self, fact_id: str) -> None:
        self._settings_panel.change(lambda: self._memory.remove(fact_id))

    # What the commands need

    def _settings_now(self) -> dict[str, Any]:
        """What the panel with the settings shows. Of the keys only whether they are there."""
        return {
            "claude": "on" if self._key else "off",
            "elevenlabs": voice_state(self._service, self._knows_voice_key.is_set()),
            "can_open_voice": self._env.voice_url is not None,
            "language": language_text(self._language.choice),
            "wake_threshold": self._wake_threshold,
            "can_choose_model": self._client is not None,
            "effort": self._brain.effort,
            "briefing": self._herald.briefing,
            "warnings": self._herald.warnings,
            "starts_with_windows": run_blocking(self._pc.starts_with_windows, CancelToken(), "startup"),
            "keep_talks": self._archive.is_on,
            "facts": [{"id": fact.id, "text": fact.text} for fact in self._memory.facts()],
        }

    def _sign_in_whatsapp(self, token: CancelToken) -> None:
        if not self._services:
            raise ToolFailed("Jarvis is still getting ready.")
        with at_work(replace(self._services, token=token)):
            pass

    def _open_panel(self, panel: VoicePanel | ModelPanel | TalksPanel | SettingsPanel) -> None:
        if self._would_be_covered():
            return
        panel.open()
        # It may have come up just now, when there was no panel yet that had to give way.
        if self._would_be_covered():
            panel.close()

    def _close_panels(self) -> None:
        """Something needs the owner now, and nothing may cover it."""
        self._close_upper_panels()
        self._key_panel.close()
        self._settings_panel.close()

    def _close_upper_panels(self) -> None:
        """Those that can lie over the settings."""
        self._voice_panel.close()
        self._model_panel.close()
        self._talks_panel.close()

    def _open(self, address: str) -> None:
        def open_it() -> None:
            run_blocking(lambda: self._pc.open_url(address), CancelToken(), "open-link")

        try:
            if isinstance(self._desk, Desk):
                self._desk.open_beside(open_it, has_tabs)
            else:
                open_it()
        except PcProblem as failed:
            self._hint(str(failed))

    def _save_values(self, values: dict[str, Any]) -> None:
        self._save(lambda: save_values(self._paths.settings_file, values))
        self._settings_panel.refresh()

    def _save(self, save: Callable[[], None]) -> None:
        """Saves a choice of the owner, which counts already."""

        def save_or_tell() -> None:
            try:
                save()
            except SaveError as failed:
                self._saving_failed(str(failed))

        self._errands.do(save_or_tell)

    def _would_be_covered(self) -> bool:
        """There is something to answer or to stop, which a panel would hide."""
        return bool(self._approvals.open_card) or self._power.running or self._key_panel.is_open

    def _offer_voice(self) -> None:
        """Claude's key is there. Now the owner can decide about ElevenLabs, unless they have done so already."""
        self._knows_voice_key.wait()
        # Whoever has come from the settings sees there that ElevenLabs isn't connected.
        if self._service.is_wanted and not self._service.has_key and not self._settings_panel.is_open:
            self.open_voice_panel()

    def _use_key(self, key: str) -> None:
        self._key = key
        self._connect()
        self._presence.set(has_key=True)
        self._listen_if_wanted()

    def _connect(self) -> None:
        """Gives the brain a client with the present key, as soon as there are both a key and tools."""
        with self._connecting:
            if self._is_loaded:
                key = self._key
                self._client = self._open_client(key, self._env.base_url) if key else None
                self._brain.set_client(self._client)
        self._settings_panel.refresh()

    def _listen_if_wanted(self) -> None:
        """Without a key nothing that is said could be answered, so the microphone stays closed."""
        self._voice.set_mic(self._mic_on and bool(self._key))

    # What the parts report

    def _request_finished(self, spoken: bool, ended: str) -> None:
        if ended == "normal":
            self._pack_keeper.note("answered")
        if ended == "problem":
            self._give_back()
        goes_on = self._ask_next()
        self._work_changed()
        is_open_for_more = spoken and ended in ("normal", "step_limit") and not goes_on
        self._voice.request_finished(is_open_for_more, self._brain.has_asked or ended == "step_limit")

    def _ask_next(self) -> bool:
        """Turns what was waiting into a request, unless spoken words have gone first. After a stop it was typed since then."""
        with self._deciding:
            text = self._next
            if not text or self._brain.busy:
                return False
            self._show_next("")
            files, self._next_files = self._next_files, []
            self._ask("" if text == NEXT_FILES else text, spoken=False, english_only=False, files=files)
        return True

    def _claude_failed(self, found: Problem) -> None:
        if found.code in ("refused", "refused_again"):
            self._archive.forget_last()
        if found.code != "bad_key":
            self._presence.problem()
            return
        self._key = None
        self._connect()
        self._presence.set(has_key=False)
        self._listen_if_wanted()
        self._key_panel.refuse()

    def _card_opened(self, card: Card) -> None:
        self._close_panels()
        self._presence.set(card=True)
        self._brain.show_waiting(True)
        # The engine listens for the answer once this has been heard, so it has to be on its way by then.
        self._speech.say_line(card_line(card.spoken, card.spoken_hindi))
        # Nobody is there who could answer, so a "yes" would come from the television.
        if not (self._runs_a_plan and self._speech.is_silent):
            self._voice.card_opened(card)
        self._stop_changed()

    def _card_closed(self, card: Card, answer: Answer) -> None:
        self._presence.set(card=False)
        self._brain.show_waiting(False)
        self._voice.card_closed()
        # What is left of the question needn't be heard any more.
        self._speaker.hush()
        if answer == "timeout":
            self._hint(NO_ANSWER)
        self._stop_changed()

    def _reminder_is_due(self, reminder: Reminder, late: bool) -> None:
        when = when_due(reminder.due, self._reminders.now()) if late else None
        self.bus.emit({"type": "reminder", "id": reminder.id, "text": reminder_line(reminder.text, when).en})
        own = language_of(reminder.text) if self._language else None
        say_line(spoken_reminder(reminder.text, when), own or language_now(self._language), self._voice.announce)

    def _begin_plan(self, plan: PlannedJob, is_late: bool) -> bool:
        """The time of a planned job has come. False: Jarvis can't begin with it now."""
        if not self._may_speak_up():
            return False
        is_there = _idle_seconds() <= IS_THERE and not is_engaged()
        if plan.needs_owner and not is_there:
            return False

        def on_end(ended: str, got_nowhere: bool) -> None:
            self._runs_a_plan = False
            if self._plans.ended(plan, ended, got_nowhere) and not is_there and ended != "stopped":
                self._tell_of_plan(PLAN_DONE if ended == "normal" else PLAN_FAILED, plan)

        note = about_the_job(plan, self._now(), is_late, is_there)
        with self._deciding:
            # The owner may have asked for something meanwhile.
            if not self._may_speak_up():
                return False
            if self._language:
                self._language.follow(plan.text)
            # What they said when they planned it is their order now. What they have said since is about something else.
            self._said.clear()
            self._said.extend(plan.words)
            self._runs_a_plan = True
            time = f"{datetime.now():%H:%M}"
            self.bus.emit({"type": "user", "text": plan.text, "spoken": False, "time": time, "planned": True})
            self._brain.submit(plan.text, False, planned=Planned(note, is_there, plan.is_own, on_end))
        self._work_changed()
        return True

    def _plan_is_missed(self, plan: PlannedJob) -> None:
        self._tell_of_plan(PLAN_MISSED, plan)

    def _tell_of_plan(self, line: Line, plan: PlannedJob) -> None:
        """As soon as the owner is there."""
        text = WHAT_IT_SAYS.format(shorten(plan.text, LONGEST_JOB_SAID, placeholder=" …"))
        # The voice for English can't read a Hindi text.
        about = Line(text if language_of(plan.text) in ("en", None) else "", text)
        when = when_due(plan.due, self._now())
        self._herald.later(f"plan-{plan.id}", line.filled(when=when, about=about))

    def _may_speak_up(self) -> bool:
        """Jarvis has loaded, nobody is talking with it, and nothing covers the window."""
        is_quiet = not (self._brain.busy or self._listening or self._speaker.speaking or self._would_be_covered())
        return self.ready and bool(self._key) and is_quiet and self._knows_voice()

    def _speak_up(self, name: str, line: Line, aloud: bool) -> None:
        language = language_now(self._language)
        self._notice(name, line.said_in(language))
        self._brain.tell(line.said_in(language))
        if aloud:
            say_line(line, language, self._voice.announce)

    def _tell_ending(self, ending: Ending) -> None:
        """Something that went on beside the conversation is over. It is shown as well, for when the voice is off."""
        language = language_now(self._language)
        self._notice(f"ending-{next(self._endings)}", ending.shown.said_in(language))
        # Without the names and reasons in it, because those may come from a web page or a file.
        self._brain.tell(f"The {ending.task}: {ending.head.en}")
        if ending.line:
            say_line(ending.line, language, self._voice.announce)

    def _last_seconds_begin(self, line: Line) -> None:
        """Of something that was planned. The reply that said so was long ago."""

        def announce(text: str, *english: str) -> None:
            self._power_line = text
            self._voice.announce(text, *english)

        say_line(line, language_now(self._language), announce)

    def _show_speaking(self) -> None:
        """While the voice is loading, sentences wait for it, but nothing can be heard yet."""
        self._presence.set(speaking=self._speaker.speaking and self._speaker.can_be_heard)
        self._stop_changed()

    def _voice_changed(self, what: str, value: str) -> None:
        """The engine is listening for something else, or the state of the microphone is a new one."""
        if what == "mic":
            self.bus.emit({"type": "mic", "state": value})
        else:
            self._listening = value
            if value == "hearing":
                self._heard_at = time.monotonic()
        self._presence.set(**{what: value})
        self._stop_changed()

    def _work_changed(self) -> None:
        self._working.update(lambda: self._brain.busy)
        self._stop_changed()

    def _stop_changed(self) -> None:
        self._can_stop.update(self._has_something_to_stop)

    def _has_something_to_stop(self) -> bool:
        return self.busy or self._speaker.speaking or bool(self._listening)

    def _watch(self, event: Event) -> None:
        kind = event["type"]
        if kind == "reply_drop":
            # A safety check has taken back a reply, so what wasn't said of it yet mustn't be heard.
            self._speaker.hush()
        elif kind in ("countdown", "countdown_close"):
            self._presence.set(counting=self._power.running)
            self._stop_changed()
            if self._power.running:
                self._close_panels()
        elif kind == "key_panel" and event["open"]:
            self._close_upper_panels()
        elif kind == "state":
            log.event("state", state=event["state"])

    def _meets_hindi(self) -> None:
        """Somebody has typed or spoken Hindi, and the parts that are built in can't say or understand it."""
        self._has_met_hindi = True
        if self._knows_voice_key.is_set():
            self._hindi_notice.update(self._find_hindi_notice)

    def _find_hindi_notice(self) -> str:
        """"" until it is needed, then "there", and "over" for good as soon as ElevenLabs can speak."""
        now = self._hindi_notice.last
        if now == "there" and self._service.can_speak:
            return "over"
        if not now and self._has_met_hindi and not (self._service.has_key and self._service.is_wanted):
            return "there"
        return now

    def _show_hindi_notice(self, now: str) -> None:
        if now == "there":
            self._notice("hindi", ONLY_ENGLISH, *((OPEN_PANEL, "Open the voice panel") if self._env.voice_url else ()))
        else:
            self.bus.emit({"type": "notice_clear", "id": "hindi"})

    def _saving_failed(self, text: str) -> None:
        self._notice("save", text)

    def _show_trouble(self, text: str) -> None:
        """text says what is wrong with the loudspeaker. It is empty when a sentence has been heard again."""
        if text:
            self._notice("speaker", text)
        else:
            self.bus.emit({"type": "notice_clear", "id": "speaker"})

    def _notice(self, notice_id: str, text: str, action: str = "", label: str = "") -> None:
        self.bus.emit(
            {"type": "notice", "id": notice_id, "text": text, "action": action, "action_label": label, "link": ""}
        )

    def _hint(self, text: str) -> None:
        self.bus.emit({"type": "hint", "text": text})


def _idle_seconds() -> float:
    """How long nobody has touched mouse or keyboard."""
    from jarvis.hands.desk import last_input, seconds_since

    return seconds_since(last_input())
