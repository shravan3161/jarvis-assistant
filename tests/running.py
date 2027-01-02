"""Jarvis running inside a test: the whole app without its window, or the brain alone with stand-ins around it."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import anthropic._models                # The first import of the SDK can take 8 s, which no wait for the app should have to include.
import pytest

from fake_claude import FakeClaude
from helpers import replace_everywhere
from jarvis.cancel import CancelToken
from jarvis.log import start_logging
from jarvis.paths import Paths, make_folders, read_environment

Event = dict[str, Any]
BUSY = {"thinking", "approval", "speaking", "listening"}
FREE = {"idle", "error"}


# ---------------------------------------------------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------------------------------------------------

class Events:
    """Everything that was sent to the page, in order, and ways to wait for more."""

    def __init__(self) -> None:
        self.all: list[Event] = []
        self.times: list[float] = []
        self.status: list[Event] = []
        self.levels: list[tuple[float, tuple[int, Any]]] = []
        self._new = threading.Condition()

    def add(self, event: Event) -> None:
        with self._new:
            if event["type"] == "status":
                self.status.append(event)
            elif event["type"] == "level":
                self.levels.append((time.monotonic(), (event["value"], event["bands"])))
            else:
                self.all.append(json.loads(json.dumps(event)))
                self.times.append(time.monotonic())
            self._new.notify_all()

    def __len__(self) -> int:
        return len(self.all)

    def wait(self, true: Callable[[], Any], seconds: float = 10.0, what: str = "") -> Any:
        """Waits until something is true, looking again after every event."""
        until = time.monotonic() + seconds
        with self._new:
            while True:
                value = true()
                if value or value == 0 and value is not False:
                    return value
                left = until - time.monotonic()
                assert left > 0, f"not within {seconds} s: {what}\n{self.tail()}"
                self._new.wait(min(left, 0.05))

    def find(self, kind: str, /, after: int = 0, **fields: Any) -> int | None:
        for i in range(after, len(self.all)):
            event = self.all[i]
            if event["type"] == kind and all(event.get(k) == v for k, v in fields.items()):
                return i
        return None

    def until(self, kind: str, /, after: int = 0, seconds: float = 10.0, **fields: Any) -> int:
        """The place of the first such event at or after a place."""
        return self.wait(lambda: self.find(kind, after, **fields), seconds, f"{kind} {fields}")

    def quiet(self, seconds: float = 0.1) -> None:
        """Waits until nothing more comes, for events that may follow the one a test waited for."""
        while self.times and time.monotonic() - self.times[-1] < seconds:
            time.sleep(0.02)

    def tail(self) -> str:
        return "\n".join(json.dumps(e, ensure_ascii=False)[:200] for e in self.all[-12:])


@dataclass
class Turn:
    """What one request showed."""
    events: list[Event]
    shown: list[str] = field(default_factory=list)      # the stretches of text that are still on screen at the end
    notes: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)     # the notes of every reply_close
    dropped: int = 0

    def __post_init__(self) -> None:
        fresh = True
        for e in self.events:
            kind = e["type"]
            if kind == "reply_open":
                fresh = True
            elif kind == "reply_text":
                if fresh:
                    self.shown.append("")
                self.shown[-1] += e["text"]
                fresh = False
            elif kind == "reply_break":
                fresh = True
            elif kind == "reply_note":
                self.notes.append(e["text"])
                fresh = True
            elif kind == "reply_drop":
                self.shown, self.notes, self.dropped, fresh = [], [], self.dropped + 1, True
            elif kind == "reply_close":
                self.closed.append(e["note"])
        self.shown = [s.strip() for s in self.shown if s.strip()]

    def of(self, kind: str) -> list[Event]:
        return [e for e in self.events if e["type"] == kind]

    @property
    def problems(self) -> list[str]:
        return [e["text"] for e in self.of("problem")]

    @property
    def hints(self) -> list[str]:
        return [e["text"] for e in self.of("hint")]

    @property
    def steps(self) -> list[tuple[str, str]]:
        """Label and last status of every step, in the order they were opened."""
        last: dict[str, tuple[str, str]] = {}
        for e in self.of("step"):
            last[e["id"]] = (e["label"], e["status"])
        return list(last.values())


# ---------------------------------------------------------------------------------------------------------------------
# Stand-ins for the voice, so that a test sees what would have been said
# ---------------------------------------------------------------------------------------------------------------------

class RecordingSpeaker:
    def __init__(self, loudspeaker: Any, models: Any, voice_speaker: int, on_change: Callable[[bool], None], on_level: Callable[[int], None],
                 on_left_out: Callable[[], None] = lambda: None, service: Any = None) -> None:
        self.speaking, self.current, self.on, self.can_be_heard = False, "", True, True
        self.on_left_out = on_left_out
        self.voice_speaker = voice_speaker
        self.log: list[tuple[float, str, str]] = []

    @property
    def said(self) -> list[str]:
        return [text for _, what, text in self.log if what == "say"]

    def start(self) -> None:
        pass

    def say(self, text: str, english: str | None = None) -> None:
        """Like the built-in voice, which says `english` instead when there is one, and leaves the sentence out when that is empty."""
        aloud = text if english is None else english
        if self.on and aloud:
            self.log.append((time.monotonic(), "say", aloud))
        elif self.on:
            self.on_left_out()

    def play(self, text: str, sound: Any) -> None:
        if self.on:
            self.log.append((time.monotonic(), "play", text))

    def pause(self, on: bool) -> None:
        pass

    def set_on(self, on: bool) -> None:
        self.on = on

    def get_ready(self) -> None:
        pass

    def hush(self) -> None:
        self.log.append((time.monotonic(), "hush", ""))

    def chime(self) -> None:
        self.log.append((time.monotonic(), "chime", ""))

    def stop(self) -> None:
        pass


class SilentVoice:
    """An engine that never hears anything and writes down what it is told."""

    real: type | None = None

    def __init__(self, **parts: Any) -> None:
        self.parts = parts
        self.log: list[tuple[str, Any]] = []

    def start(self) -> None:
        self.parts["on_state"]("mic", "off")

    def stop(self) -> None:
        pass

    def set_mic(self, on: bool) -> None:
        self.log.append(("set_mic", on))

    def request_finished(self, follow_up: bool, has_asked: bool = False) -> None:
        self.log.append(("request_finished", follow_up))

    def card_opened(self, card: Any) -> None:
        self.log.append(("card_opened", card.id))

    def card_closed(self) -> None:
        self.log.append(("card_closed", None))

    def announce(self, text: str, english: str | None = None) -> None:
        self.log.append(("announce", text if english is None else english))

    def stop_listening(self) -> None:
        self.log.append(("stop_listening", None))

    def __getattr__(self, name: str) -> Callable[..., None]:
        """What else the app tells the real one, such as that a countdown runs. The spec leaves the names to the app."""
        if name.startswith("_") or not callable(getattr(self.real, name, None)):
            raise AttributeError(name)
        return lambda *given, **named: self.log.append((name, given or named))


class NoModels:
    voice = whisper = vad = wake = None
    loading = False

    def __init__(self, folder: Path) -> None:
        self.failed: list[str] = []

    def import_libraries(self) -> None:
        pass

    def load(self, on_change: Callable[[], None]) -> None:
        on_change()


# ---------------------------------------------------------------------------------------------------------------------
# The app
# ---------------------------------------------------------------------------------------------------------------------

class Jarvis:
    """An App in a data folder of its own, with the fake Claude, a dry run and files for sound.

    voice: "recorded" puts the stand-ins above in place of the speech parts, "real" keeps them, "none" is the app of --text.
    at_once: small commands are carried out without Claude, as in the real app. Most tests are about what Claude does with them.
    takes_orders: what the owner has ordered themselves is done without a question, as in the real app. Most tests are about the questions."""

    def __init__(self, base: Path, fake: FakeClaude, patch: pytest.MonkeyPatch, *, voice: str = "recorded", auto: bool = False, key: str | None = "", settings: Any = None,
                 start: bool = True, more: dict[str, str] | None = None, at_once: bool = False, takes_orders: bool = False) -> None:
        self.fake = fake
        self.root = base / "root"
        self.audio_in, self.audio_out = base / "in.wav", base / "out.wav"
        switches = {"JARVIS_DATA_DIR": str(self.root), "JARVIS_BASE_URL": fake.url, "JARVIS_DRY_RUN": "1", "JARVIS_HIDDEN": "1",
                    "JARVIS_AUDIO_IN": str(self.audio_in), "JARVIS_AUDIO_OUT": str(self.audio_out)} | (more or {})
        self.env = read_environment(switches)
        self.paths: Paths = self.env.paths
        make_folders(self.paths)
        if key is not None:
            self.paths.env_file.write_text(f"ANTHROPIC_API_KEY={key or fake.key}\n")
        if settings is not None:
            self.paths.settings_file.write_text(settings if isinstance(settings, str) else json.dumps(settings))
        self.answer: str | Callable[[Event], str | None] | None = None
        self.while_open: Callable[[Event], None] = lambda card: None
        self.events = Events()
        self.may_fail: set[str] = set()         # the places (`where=` in the log) that a test makes fail on purpose
        self.speakers: list[RecordingSpeaker] = []
        self.voices: list[SilentVoice] = []
        self._write_a_log()
        if voice == "recorded":
            self._stand_ins(patch)
        from jarvis.app import App
        self.app = App(self.env, window=voice != "none", at_once=at_once, takes_orders=takes_orders)
        if not auto:
            # The words of most tests, such as "play note", would go to a quicker model. They are about the chosen one.
            self.app._choice.is_auto = False
        self.app.bus.subscribe(self._got)
        self.stopped = False
        if start:
            self.app.start()

    def _write_a_log(self) -> None:
        """As the program does at its start. pytest's own handlers rest meanwhile."""
        loggers = [logging.getLogger("jarvis"), logging.getLogger()]
        before = [(logger, logger.handlers, logger.level) for logger in loggers]
        start_logging(self.paths, False)
        files = loggers[0].handlers

        def end() -> None:
            for logger, handlers, level in before:
                logger.handlers = handlers
                logger.setLevel(level)
            for file in files:
                file.close()

        self._end_log = end

    @property
    def log(self) -> str:
        return "\n".join(f.read_text(encoding="utf-8") for f in sorted(self.paths.logs.glob("*.log*")))

    def _stand_ins(self, patch: pytest.MonkeyPatch) -> None:
        import jarvis.app
        import jarvis.voice.engine
        import jarvis.voice.models
        import jarvis.voice.speech
        if isinstance(jarvis.voice.engine.Voice, type):          # not at a second start in the same test
            SilentVoice.real = jarvis.voice.engine.Voice

        def speaker(*args: Any, **named: Any) -> RecordingSpeaker:
            self.speakers.append(RecordingSpeaker(*args, **named))
            return self.speakers[-1]

        def voice(**parts: Any) -> SilentVoice:
            self.voices.append(SilentVoice(**parts))
            return self.voices[-1]

        for module, name, new in ((jarvis.voice.speech, "Speaker", speaker), (jarvis.voice.engine, "Voice", voice),
                                  (jarvis.voice.models, "Models", NoModels)):
            replace_everywhere(patch, getattr(module, name), new)

    def _got(self, event: Event) -> None:
        self.events.add(event)
        if event["type"] == "card" and self.answer is not None:
            threading.Thread(target=self._reply, args=(event,), daemon=True).start()

    def _reply(self, card: Event) -> None:
        self.while_open(card)
        choice = self.answer(card) if callable(self.answer) else self.answer
        while choice and self.events.find("card_close", id=card["id"]) is None and not self.app.answer_card(card["id"], choice, "click"):
            time.sleep(0.05)

    @property
    def speaker(self) -> RecordingSpeaker:
        return self.speakers[-1]

    @property
    def calls(self) -> list[dict[str, Any]]:
        """What the fake got, without the checks of the key."""
        return [r for r in self.fake.requests if r["path"].startswith("/v1/messages")]

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [r["body"] for r in self.calls]

    def send(self, text: str, spoken: bool = False) -> int:
        """Sends the owner's words. Gives back where their events begin."""
        self.events.quiet(0.02)
        mark = len(self.events)
        self.app.send_text(text, spoken)
        return mark

    def end_of(self, mark: int) -> int | None:
        """The place of the event that says the request is over: Jarvis has worked since the mark, and its last state is a free one.

        Words that replace a running request may bring no new state, because Jarvis goes on thinking."""
        states = [(i, e["state"]) for i, e in enumerate(self.events.all) if e["type"] == "state"]
        was_busy = next((state in BUSY for i, state in reversed(states) if i < mark), False)
        has_worked = any(i >= mark and state in BUSY for i, state in states) or was_busy and any(e["type"] == "user" for e in self.events.all[mark:])
        last, state = states[-1] if states else (-1, "")
        return last if has_worked and last >= mark and state in FREE else None

    def finish(self, mark: int, seconds: float = 30) -> Turn:
        until = time.monotonic() + seconds
        while True:
            self.events.wait(lambda: self.end_of(mark), until - time.monotonic(), "the end of the request")
            self.events.quiet()
            if self.end_of(mark) is not None:       # not only the end of the request that this one has replaced
                return Turn(self.events.all[mark:])

    def ask(self, text: str, *, spoken: bool = False, seconds: float = 30) -> Turn:
        return self.finish(self.send(text, spoken), seconds)

    def stop(self, mark: int) -> tuple[Turn, float]:
        """Presses Stop. Gives back the turn and how long it took until Jarvis was free again."""
        pressed = time.monotonic()
        self.app.stop_everything()
        end = self.events.wait(lambda: self.end_of(mark), 10, "the end after a stop")
        self.events.quiet()
        return Turn(self.events.all[mark:]), self.events.times[end] - pressed

    def close(self) -> None:
        if not self.stopped:
            self.stopped = True
            self.app.begin_stop()
            self.app.finish_stop()
            self._end_log()
            # The SDK remembers the tools it has seen, and with them every app that has ended and its models, 50 MB each.
            anthropic._models.TypeAdapter.cache_clear()


# ---------------------------------------------------------------------------------------------------------------------
# The brain alone
# ---------------------------------------------------------------------------------------------------------------------

class StubTools:
    """Stands in for ToolBox, with tools that do what a test needs."""

    def __init__(self, **tools: Callable[[dict[str, Any], CancelToken], Any]) -> None:
        self.tools = tools
        self.ran: list[str] = []

    def schemas(self) -> list[dict[str, Any]]:
        return [{"name": name, "description": "A tool for a test.", "input_schema": {"type": "object", "properties": {}}} for name in self.tools]

    def label(self, name: str, args: Any) -> tuple[str, str]:
        return "Trying something", name

    def run(self, tool_use: dict[str, Any], token: CancelToken) -> Any:
        from jarvis.tools.registry import Outcome
        self.ran.append(tool_use["name"])
        value = self.tools[tool_use["name"]](tool_use["input"], token)
        if isinstance(value, Outcome):
            return value
        return Outcome(status="done", content=[{"type": "text", "text": value}], summary=tool_use["name"])


class LoneBrain:
    """A Brain with a real client, a real SpeechFeed and the fake Claude, and nothing else of the app."""

    def __init__(self, fake: FakeClaude, tools: Any, *, max_calls: int = 40, now: Callable[[], datetime] | None = None, auto: bool = False) -> None:
        from jarvis.brain.claude.client import ClaudeClient
        from jarvis.brain.cost import Meter
        from jarvis.brain.loop import Brain
        from jarvis.modelchoice import ModelChoice
        from jarvis.settings import Settings
        from jarvis.voice.text import SpeechFeed
        self.fake, self.tools = fake, tools
        self.events, self.said, self.ended = Events(), [], []
        self.said_at: list[float] = []
        self.meter = Meter()
        settings = Settings("claude-opus-5-6", "high" if auto else "medium", 0.5, 95, True, True, model_auto=auto)
        self.brain = Brain(settings=settings, choice=ModelChoice(settings, lambda changes: None), make_system=lambda: "You are Jarvis.", meter=self.meter,
                           speech=SpeechFeed(self._say), emit=self.events.add, now=now or (lambda: datetime.now().astimezone()),
                           on_finished=self._finished, max_calls=max_calls)
        self.brain.set_tools(tools)
        self.brain.set_client(ClaudeClient(fake.key, fake.url))
        self.brain.start()

    def _say(self, text: str, english: str | None = None) -> None:
        self.said.append(text if english is None else english)
        self.said_at.append(time.monotonic())

    def _finished(self, spoken: bool, how: str) -> None:
        self.ended.append((spoken, how))
        self.events.add({"type": "test_ended", "how": how})

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [r["body"] for r in self.fake.requests if r["path"].startswith("/v1/messages")]

    def ask(self, text: str, spoken: bool = False, seconds: float = 30) -> Turn:
        mark = len(self.events)
        self.brain.submit(text, spoken)
        self.events.until("test_ended", mark, seconds)
        self.events.quiet()
        return Turn(self.events.all[mark:])

    def close(self) -> None:
        self.brain.cancel()
        self.brain.stop()


# ---------------------------------------------------------------------------------------------------------------------
# What was sent to Claude
# ---------------------------------------------------------------------------------------------------------------------

def results_in(body: dict[str, Any]) -> list[tuple[str, bool]]:
    """Text and error mark of every tool result in the last user message that has some."""
    for message in reversed(body["messages"]):
        found = [b for b in message["content"] if b["type"] == "tool_result"]
        if found:
            return [("\n".join(p["text"] for p in b["content"] if p["type"] == "text"), b.get("is_error", False)) for b in found]
    return []


def last_words(body: dict[str, Any]) -> str:
    """The text of the last assistant message."""
    message = next(m for m in reversed(body["messages"]) if m["role"] == "assistant")
    return "\n".join(b["text"] for b in message["content"] if b["type"] == "text")
