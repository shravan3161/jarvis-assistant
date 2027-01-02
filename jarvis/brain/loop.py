"""The conversation loop. It takes the owner's requests one by one, and calls Claude for each until it is answered.

Whatever happens, a request ends with a message of Jarvis's as the last one in the history. Claude joins neighbouring
messages of the same role, so the owner's next words would otherwise become part of a tool result.
"""

from __future__ import annotations

import itertools
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING, Any, Literal

from jarvis import log
from jarvis.brain.history import Action, Conversation, replayable, tool_calls, visible_text
from jarvis.brain.mind import BlockEnd, BlockStart, CallFailed, TextDelta, model_for_steps, quick_model
from jarvis.brain.problems import problem, problem_from
from jarvis.brain.ready import Ready
from jarvis.brain.route import LARGEST_FOR_STEPS, LARGEST_TALK, is_heavy, kind_of
from jarvis.brain.sources import collect_sources
from jarvis.brain.turn import Steps, Turn
from jarvis.cancel import Cancelled, CancelToken
from jarvis.ending import STILL_GOING, Ending
from jarvis.language import chosen_language, language_now, language_of
from jarvis.lines import DONE, STEP_LIMIT, Line
from jarvis.perf import NO_MODEL, ToolTimes, write_turn
from jarvis.safety.urls import host_of
from jarvis.settings import model_name

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

    from jarvis.attachments import Attachment
    from jarvis.brain.cost import Meter
    from jarvis.brain.mind import Item, Mind, Reply, Request
    from jarvis.brain.problems import Problem
    from jarvis.commands import AtOnce, Command
    from jarvis.ending import How
    from jarvis.events import Event
    from jarvis.language import LastLanguage
    from jarvis.modelchoice import ModelChoice
    from jarvis.settings import Settings
    from jarvis.tools.registry import Outcome, ToolBox
    from jarvis.voice.text import SpeechFeed

Ended = Literal["normal", "step_limit", "stopped", "problem"]

MOST_CALLS = 40
# How hard the quicker models think that "Auto" gives the small requests to
QUICK_EFFORT, STEPS_EFFORT = "low", "medium"
MOST_PAUSES = 5
# What took this long gets a line below the reply with its time. What is quicker the reply itself confirms.
LONG_WORK = 10.0
# So many new drawings of one reply are made side by side. Each takes minutes, and nearly all of that is waiting.
MOST_DRAWINGS = 4
MOST_REFUSALS = 3
# Without the extras Claude doesn't shorten a long conversation by itself.
LONGEST_PLAIN = 150_000

# How a request that didn't end by itself is closed in the history: after a part of a reply, and without one.
STOPPED = ("(The owner stopped me here.)", "The owner stopped me before I went any further.")
GAVE_WAY = ("(The owner went on speaking, so I stopped here to hear the rest.)", "The owner went on speaking.")
FAILED = ("(A technical problem cut this reply off.)", "A technical problem stopped me before I could answer.")
CUT_OFF = ("(This reply was cut off before the end.)", "My reply was cut off before I could say anything.")
TOO_MANY_PAUSES = (
    "(The web search went on too long, so I stopped it here.)",
    "The web search went on too long, so I stopped it.",
)

# Why a tool call wasn't run.
OWNER_DECLINED = (
    "Not run, because the owner turned down an earlier step in the same reply. Call it again only if it still makes "
    "sense without that step."
)
OWNER_STOPPED = "Not run: the owner pressed stop first."
LIMIT_REACHED = "Not run: this request reached its limit of {most} steps."
FAULT = "Not run, because of a fault in Jarvis."

# What the app tells Claude about its own work, above the owner's next words
CHOSEN_LANGUAGE = "Language: {name}, which the owner has chosen for talking. They may use others too."
SAID_ALREADY = "Said aloud already: {line}"
DONE_ALONE = 'Done by the app itself since your last reply: the owner said "{text}", and it did {what}.'
TRIED_ALONE = 'The app has already tried this request by itself with {what}. What came of it: "{result}"'
TOLD_ALONE = 'The app has told the owner by itself since your last reply: "{line}"'
ANSWERED_ALONE = 'Answered by the app itself since your last reply: the owner said "{text}", and it said "{line}"'
GOES_ON = (
    "The owner said this right after their last message, which they hadn't finished. Take both as one request and do all "
    "of it, without doing again what is done already. If these words clearly have nothing to do with it, they weren't "
    "meant for you: then answer only the last message."
)
MOST_NOTES = 8
# Not the one in the middle of a web address
QUESTION = re.compile(r"[?？](?=[\s\"'’”»)\]*_]|$)")

INTERRUPTED_NOTE = "This part of the response was interrupted before it finished."
SEARCH_TOOLS = ("web_search", "web_fetch")
STEP_STATUS = {"timeout": "declined", "blocked": "failed"}

STOPPED_HINT = "Stopped."
NEW_CONVERSATION_HINT = "New conversation. I still remember what you asked me to remember."
VERY_LONG_HINT = "That conversation had become very long, so I've started a new one."
WITHOUT_EXTRAS: dict[str, Any] = {
    "type": "notice",
    "id": "extras",
    "text": (
        "Claude turned down one of the extras Jarvis uses, so it works without web search and without a backup model "
        "until the next start. Check on the Capabilities page of the Anthropic Console that web search and web fetch are "
        "switched on, then start Jarvis again."
    ),
    "action": "link",
    "action_label": "Open that page",
    "link": "https://platform.claude.com/settings/capabilities",
}
# What says that a new model can't be used the way Jarvis uses it, or not with this account.
TURNED_DOWN = {
    "no_model": "your account doesn't have it",
    "forbidden": "your key isn't allowed to use it",
    "bad_request": "it doesn't work with the way Jarvis asks",
}
WENT_BACK = "{new} didn't take the first request ({reason}), so Jarvis went back to {old}. Nothing was lost."


@dataclass
class _Talk:
    """The running conversation, and what the loop has to know about it."""

    history: Conversation
    had_reply: bool = False
    refusals: int = 0
    size: int = 0
    # What the app has done without Claude since its last reply
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class NewTalk:
    """Ends the running conversation. past: what an earlier one said, True for the owner, and when, if the next one is to
    go on with it. event: what the window then shows of it."""

    past: tuple[tuple[bool, str], ...] = ()
    when: str = ""
    event: Event | None = None


@dataclass(frozen=True)
class Planned:
    """For a job that the owner has planned earlier, so that it isn't they who ask at this moment. note: what Claude has
    to know about it. is_heard: somebody is there to hear the reply. is_own: nothing by others was in the conversation
    when it was planned. on_end: gets to know how it ended, and whether Claude hadn't answered at all."""

    note: str
    is_heard: bool
    is_own: bool
    on_end: Callable[[str, bool], None]


@dataclass(eq=False)
class _Request:
    """One request of the owner, from submit() to its end."""

    text: str
    spoken: bool
    english_only: bool
    attached: Sequence[Attachment] = ()
    planned: Planned | None = None
    # The second part of a request, and whether this one has to make room for such a part
    goes_on: bool = False
    gives_way: bool = False
    token: CancelToken = field(default_factory=CancelToken)
    calls: int = 0
    pauses: int = 0
    replies: list[Reply] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    # How the calls ended that were there to do something, and not only to look
    work: list[Outcome] = field(default_factory=list)
    began: float = field(default_factory=time.monotonic)
    times: ToolTimes = field(default_factory=ToolTimes)
    # The part of a reply that has arrived so far, as blocks.
    received: list[dict[str, Any]] = field(default_factory=list)


class Brain:
    """Owns the conversation. Its thread `brain` answers one request at a time; the others wait in a queue."""

    def __init__(
        self,
        *,
        settings: Settings,
        choice: ModelChoice,
        make_system: Callable[[], str],
        meter: Meter,
        speech: SpeechFeed,
        emit: Callable[[Event], None],
        now: Callable[[], datetime],
        on_finished: Callable[[bool, str], None],
        max_calls: int = MOST_CALLS,
        on_problem: Callable[[Problem], None] = lambda found: None,
        on_stopped: Callable[[], None] = lambda: None,
        language: LastLanguage | None = None,
        at_once: AtOnce | None = None,
        perf_file: Path | None = None,
    ) -> None:
        """language: None if the owner has chosen English for good. at_once: None if Claude is to do everything.
        perf_file: where the time and the cost of each request go. None: nowhere."""
        self.plain = False
        self._perf_file = perf_file
        self._at_once = at_once
        # The one of the running request. A new choice counts from the next one on.
        self.model = choice.model
        # The one that the owner has chosen. What works beside the conversation, such as on a website, takes this one.
        self.main_model = choice.model
        # With "Auto" quicker models may do what is small, until one has once turned a request down.
        self._may_be_quick = True
        self._answers_a_question = False
        # Whether the last reply asks the owner something. What they say next may be the answer.
        self.has_asked = False
        self._choice = choice
        # How hard Claude thinks. A conversation keeps what it has begun with.
        self.effort = settings.effort
        self._make_system = make_system
        self._meter = meter
        self._speech = speech
        self._emit = emit
        self._now = now
        self._on_finished = on_finished
        self._on_problem = on_problem
        self._on_stopped = on_stopped
        self._language = language
        self._max_calls = max_calls
        self._changed = threading.Condition()
        self._numbers = itertools.count(1)
        self._toolbox: ToolBox | None = None
        self._client: Mind | None = None
        self._unfinished: list[_Request] = []
        # The first parts of a request that Claude hasn't got, because the next one came so soon
        self._first_parts: list[_Request] = []
        self._tasks: deque[_Request | NewTalk] = deque()
        # What the running conversation began with, or the next one will.
        self._begins_with = NewTalk()
        # What the app has said without being asked, for Claude to know when the owner comes back to it.
        self._told_alone: deque[str] = deque(maxlen=MOST_NOTES)
        self._quitting = False
        self._talk: _Talk | None = None
        self._turn = Turn(emit, speech, now)
        self._steps = Steps(emit, speech)
        self._ready = Ready(self._beginning, meter)
        self.threads = (threading.Thread(target=self._run, name="brain", daemon=True), *self._ready.threads)

    @property
    def busy(self) -> bool:
        return bool(self._unfinished)

    @property
    def is_alone(self) -> bool:
        """Whether Claude has read nothing yet but what the owner and Jarvis itself have said."""
        talk = self._talk
        return talk.history.is_alone if talk else not self._begins_with.past

    def start(self) -> None:
        for thread in self.threads:
            thread.start()

    def expect(self) -> None:
        """The owner is about to ask for something, so Claude gets ready."""
        self._ready.expect()

    def set_tools(self, toolbox: ToolBox) -> None:
        with self._changed:
            self._toolbox = toolbox
            self._changed.notify_all()

    def set_client(self, client: Mind | None) -> None:
        with self._changed:
            self._client = client
            self._changed.notify_all()
        self._ready.set_client(client)

    def submit(
        self,
        text: str,
        spoken: bool,
        english_only: bool = False,
        attached: Sequence[Attachment] = (),
        planned: Planned | None = None,
        goes_on: bool = False,
    ) -> None:
        """english_only: the words come from a recogniser that knows no other language. goes_on: they are the rest of
        the request that has just given way."""
        request = _Request(text, spoken, english_only, attached, planned, goes_on)
        with self._changed:
            self._unfinished.append(request)
            self._tasks.append(request)
            self._changed.notify_all()

    def tell(self, line: str) -> None:
        """What the app has said by itself. Claude hears of it with the owner's next words."""
        self._told_alone.append(TOLD_ALONE.format(line=line))

    def cancel(self) -> None:
        """Stops the running request and those that wait."""
        for request in list(self._unfinished):
            request.token.cancel()
        with self._changed:
            self._changed.notify_all()

    def give_way(self) -> bool:
        """The owner has gone on speaking, so the running request stops without a word. False: none is running that they
        have asked for."""
        waiting = [request for request in list(self._unfinished) if not request.token.is_set]
        running = [request for request in waiting if not request.planned]
        for request in running:
            request.gives_way = True
        self.cancel()
        return bool(running)

    def new_conversation(self, begins_with: NewTalk = NewTalk()) -> None:
        with self._changed:
            self._tasks.append(begins_with)
        self.cancel()

    def stop(self) -> None:
        with self._changed:
            self._quitting = True
        self._ready.stop()
        self.cancel()

    def show_waiting(self, waits: bool) -> None:
        """A card has opened or closed for the tool that is running."""
        self._steps.show_waiting(waits)

    # Everything below runs on the thread `brain`.

    def _run(self) -> None:
        while self._wait_for_task():
            task = self._tasks.popleft()
            try:
                if isinstance(task, NewTalk):
                    self._start_over(task)
                else:
                    self._handle(task)
            except Exception:
                log.error("brain")

    def _wait_for_task(self) -> bool:
        """Returns once the first task can be done, or False when Jarvis closes."""
        with self._changed:
            while not self._quitting:
                if self._tasks:
                    first = self._tasks[0]
                    if isinstance(first, NewTalk) or first.token.is_set or (self._toolbox and self._client):
                        return True
                self._changed.wait()
        return False

    def _start_over(self, begins_with: NewTalk) -> None:
        self._forget_talk(begins_with)
        self._emit({"type": "cleared"})
        self._emit(begins_with.event or {"type": "hint", "text": NEW_CONVERSATION_HINT})
        # It may begin differently, because it knows what has been remembered since the last one began.
        self.expect()

    def _forget_talk(self, begins_with: NewTalk = NewTalk()) -> None:
        self._talk, self._begins_with = None, begins_with

    def _handle(self, request: _Request) -> None:
        started, cost_before = time.monotonic(), self._meter.total
        ended: Ended = "problem"
        self._answers_a_question, self.has_asked = self.has_asked, False
        try:
            self._speech.is_silent = bool(request.planned and not request.planned.is_heard)
            self._turn.start_request()
            request.began = started
            ended = self._answer(request)
        finally:
            self._speech.is_silent = False
            while self._tasks and isinstance(self._tasks[0], NewTalk):
                # Whatever is asked from now on already belongs to the new conversation.
                self._start_over(self._tasks.popleft())
            self._unfinished.remove(request)
            seconds = time.monotonic() - started
            log.event("request", spoken=request.spoken, ended=ended, calls=request.calls, seconds=seconds)
            if request.planned:
                request.planned.on_end(ended, not request.replies)
            dollars = self._meter.total - cost_before
            self._on_finished(request.spoken, ended)
            self._write_times(request, ended, seconds, dollars)

    def _write_times(self, request: _Request, ended: Ended, seconds: float, dollars: float) -> None:
        # One that was stopped while it still waited has taken no time and cost nothing.
        if not self._perf_file or (ended == "stopped" and not request.calls and not request.times.all()):
            return
        write_turn(
            self._perf_file,
            at=self._now(),
            model=self.model if request.calls else NO_MODEL,
            seconds=seconds,
            times=request.times,
            known=[tool["name"] for tool in self._toolbox.schemas()] if self._toolbox else [],
            dollars=dollars,
            ended=ended,
        )

    def _answer(self, request: _Request) -> Ended:
        if request.token.is_set:
            # It was still waiting, so the history knows nothing of it.
            if request.gives_way:
                self._first_parts.append(request)
            else:
                self._emit({"type": "hint", "text": STOPPED_HINT})
            return "stopped"
        try:
            talk = self._prepare_talk(request)
            text, attached = self._whole(talk, request)
            ended = self._do_at_once(talk, request)
            if ended:
                return ended
            files = [block for file in attached for block in file.blocks(request.token)]
            notes, talk.notes = [*self._told_alone, *talk.notes][-MOST_NOTES:], []
            self._told_alone.clear()
            if request.planned:
                notes.append(request.planned.note)
                if not request.planned.is_own:
                    talk.history.is_mixed = True
            if chosen := chosen_language(self._language):
                notes = [CHOSEN_LANGUAGE.format(name=chosen), *notes]
            talk.history.start_request(text, request.spoken, self._now(), request.english_only, notes, files)
            while True:
                reply = self._call(talk, request)
                ended = self._handle_reply(talk, request, reply)
                if ended:
                    return ended
        except Cancelled:
            return self._close_stopped(talk, request)
        except CallFailed as failed:
            return self._close(request, FAILED, self._problem_from(talk, failed), failed.error)
        except Exception:
            log.error("brain")
            return self._close(request, FAILED, problem("internal"))

    def _whole(self, talk: _Talk, request: _Request) -> tuple[str, list[Attachment]]:
        """The text and the files. If it is the second part of a request, Claude gets to know that, or gets both in
        one."""
        first, self._first_parts = self._first_parts, []
        if not request.goes_on:
            return request.text, [*request.attached]
        if not first:
            talk.notes.append(GOES_ON)
        parts = [*first, request]
        return " ".join(part.text for part in parts), [file for part in parts for file in part.attached]

    def _do_at_once(self, talk: _Talk, request: _Request) -> Ended | None:
        """Says a few words before Claude has begun, and carries out small commands. None: the rest is for Claude."""
        if not self._at_once or request.attached:
            return None
        # Of a request in two parts, this would do only the second.
        command = None if request.goes_on else self._at_once.command(request.text)
        # A recogniser that knows only English makes English words of Hindi ones, and those may ask for anything.
        is_clear = command or not request.english_only
        words = self._at_once.words(request.text, command) if request.spoken and is_clear else None
        language = language_now(self._language)
        if language not in ("en", "hi"):
            # These commands and words are only known in English and Hindi, so the owner has just used one of the two.
            language = "hi" if language_of(request.text) == "hi" else "en"
        if words:
            self._speech.say_line(words, language)
        if not command or (command.tool and not self._carry_out(talk, request, command)):
            if words:
                talk.notes.append(SAID_ALREADY.format(line=words.said_in(language)))
            return None
        if request.token.is_set:
            self._turn.close()
            if not request.gives_way:
                self._emit({"type": "hint", "text": STOPPED_HINT})
            self._on_stopped()
            return "stopped"
        if not command.tool:
            line = command.line.said_in(language)
            talk.notes.append(ANSWERED_ALONE.format(text=request.text, line=line))
        self._turn.add_own(command.line, language, is_said=not words)
        self._turn.close()
        return "normal"

    def _carry_out(self, talk: _Talk, request: _Request, command: Command) -> bool:
        """False: it hasn't worked as it should, and Claude has to look after it."""
        call = {"id": f"own-{next(self._numbers)}", "name": command.tool, "input": command.given}
        self._steps.start(call["id"], *self._toolbox.label(call["name"], call["input"]))
        request.times.start(call["id"], call["name"])
        outcome = self._toolbox.run(call, request.token)
        request.times.end(call["id"], outcome.status == "done", outcome.status, outcome.asked_seconds)
        self._steps.end(call["id"], STEP_STATUS.get(outcome.status, outcome.status))
        result = visible_text(outcome.content)
        if outcome.status == "stopped" or (outcome.status == "done" and result.startswith(command.only_if)):
            what = f"{outcome.summary}, stopped by the owner" if outcome.status == "stopped" else outcome.summary
            talk.notes.append(DONE_ALONE.format(text=request.text, what=what))
            return True
        talk.notes.append(TRIED_ALONE.format(what=outcome.summary, result=result))
        return False

    def _problem_from(self, talk: _Talk, failed: CallFailed) -> Problem:
        return problem_from(failed, first_call=not talk.had_reply, model=self.model)

    def _prepare_talk(self, request: _Request) -> _Talk:
        """The running conversation, or a new one. System prompt, tools and effort stay as they are then."""
        self.main_model = self._choice.model
        if self._talk and self.plain and self._talk.size > LONGEST_PLAIN:
            self._forget_talk()
            self._emit({"type": "hint", "text": VERY_LONG_HINT})
        if not self._talk:
            self._talk = _Talk(self._new_history(self._toolbox))
        self.model = self._model_for(self._talk, request)
        self._talk.history.use(self.model, self._most_effort(self.model))
        return self._talk

    def _model_for(self, talk: _Talk, request: _Request) -> str:
        """The one that the owner has chosen. With "Auto", a quicker one for what is small and stands on its own."""
        if not self._is_auto or request.attached or request.planned or request.goes_on:
            return self.main_model
        quick, steps = quick_model(), model_for_steps(self.main_model)
        if self._answers_a_question:
            # Such as the words of a message. Whoever asked for them for something small can also do it. If the chosen
            # model has asked, it may be about a bigger task.
            kind = "steps" if self.model in {quick, steps} - {self.main_model} and not is_heavy(request.text) else ""
        else:
            kind = kind_of(request.text)
        if kind == "quick" and talk.size <= LARGEST_TALK:
            model = quick
        elif kind == "steps" and talk.size <= LARGEST_FOR_STEPS:
            model = steps
        else:
            return self.main_model
        log.event("route", model=model)
        return model

    def _most_effort(self, model: str) -> str:
        """The owner's choice of the effort is for the model that they have chosen. The quicker ones need no more."""
        if model == self.main_model:
            return ""
        return QUICK_EFFORT if model == quick_model() else STEPS_EFFORT

    @property
    def _is_auto(self) -> bool:
        return self._choice.is_auto and self._may_be_quick

    def _new_history(self, toolbox: ToolBox) -> Conversation:
        history = Conversation(
            model=self._choice.model,
            effort=self.effort,
            system=self._make_system(),
            tools=toolbox.schemas(),
            plain=self.plain,
        )
        history.recall(self._begins_with.past, self._begins_with.when)
        return history

    def _beginning(self) -> Request | None:
        """What the next request will begin with. Comes from the thread `ready`. None: there are no tools yet."""
        talk, toolbox = self._talk, self._toolbox
        if not toolbox:
            return None
        history = talk.history if talk else self._new_history(toolbox)
        # Reading ahead is most of what a short talk costs, so with "Auto" the strong model reads only when it has work.
        if self._is_auto and quick_model() != self._choice.model:
            return history.ahead_for(quick_model(), QUICK_EFFORT)
        return history.ahead_for(self._choice.model)

    def _call(self, talk: _Talk, request: _Request) -> Reply:
        try:
            reply = self._send(talk, request)
        except CallFailed as failed:
            if self.model != self.main_model and not request.replies and failed.code in TURNED_DOWN:
                # The quicker model can't be used with this account, so the chosen one does everything until the next start.
                self._may_be_quick, self.model = False, self.main_model
                talk.history.use(self.model)
                return self._call(talk, request)
            reply = self._send_to_model_before(talk, request, failed.code)
            if not reply:
                if self.plain or self._problem_from(talk, failed).code != "first_bad_request":
                    raise
                reply = self._send_without_extras(talk, request)
        self._meter.add(reply)
        request.replies.append(reply)
        talk.had_reply = True
        if reply.stop_reason != "refusal":
            self._choice.has_answered(self.model)
        names = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        talk.size = sum(reply.usage.get(name) or 0 for name in names)
        return reply

    def _send(self, talk: _Talk, request: _Request) -> Reply:
        request.token.check()
        request.calls += 1
        request.received = []
        self._turn.start_stretch()
        asked = talk.history.to_request()
        self._ready.is_asked(asked)
        try:
            return self._client.call(asked, request.token, lambda item: self._take(request, item))
        except Cancelled:
            self._ready.was_cut_off()
            raise
        except CallFailed:
            self._ready.failed()
            raise

    def _send_to_model_before(self, talk: _Talk, request: _Request, code: str) -> Reply | None:
        """A model that has only just been chosen and turns down its first request gives way to the one before it.

        None: it isn't that, or the one before can't do it either. Then the new model isn't to blame.
        """
        choice, new = self._choice, self.model
        if not choice.is_new or choice.model != new or code not in TURNED_DOWN:
            return None
        old = choice.before
        talk.history.use(old)
        try:
            reply = self._send(talk, request)
        except CallFailed:
            talk.history.use(new)
            return None
        self.model = self.main_model = old
        choice.turned_down(new)
        text = WENT_BACK.format(new=model_name(new), reason=TURNED_DOWN[code], old=model_name(old))
        self._emit({"type": "notice", "id": "model", "text": text, "action": "", "action_label": "", "link": ""})
        return reply

    def _send_without_extras(self, talk: _Talk, request: _Request) -> Reply:
        """An account can lack one of the extras Jarvis asks for, and Claude then turns down every request."""
        with_extras = talk.history
        talk.history = with_extras.without_extras()
        try:
            reply = self._send(talk, request)
        except BaseException:
            talk.history = with_extras
            raise
        self.plain = True
        self._emit(WITHOUT_EXTRAS)
        return reply

    def _take(self, request: _Request, item: Item) -> None:
        """Shows a part of a reply that has just come in."""
        if isinstance(item, TextDelta):
            if request.received[-1:] and request.received[-1]["type"] == "text":
                request.received[-1]["text"] += item.text
            else:
                request.received.append({"type": "text", "text": item.text})
            self._turn.add(item.text)
            return
        kind = item.block["type"]
        if isinstance(item, BlockStart) and kind != "text":
            request.received.append({"type": kind})
            self._turn.start_stretch()
            if kind == "fallback":
                # Another model carries on, and what the first one had begun is lost.
                self._steps.end_all("stopped")
                request.times.all()
        elif isinstance(item, BlockEnd):
            if kind == "thinking":
                note = (item.block.get("thinking") or "").strip()
                if note and note != INTERRUPTED_NOTE:
                    self._turn.add_note(note)
            elif kind == "server_tool_use":
                self._steps.start(item.block["id"], *self._label_server_tool(item.block))
                request.times.start(item.block["id"], item.block["name"])
            elif kind.endswith("_tool_result"):
                self._steps.end(item.block["tool_use_id"], "failed" if _holds_error(item.block) else "done")
                request.times.end(item.block["tool_use_id"], not _holds_error(item.block))

    def _label_server_tool(self, block: dict[str, Any]) -> tuple[str, str]:
        if block["name"] in SEARCH_TOOLS:
            return self._toolbox.label(block["name"], block["input"])
        return "Working with the results", ""

    def _handle_reply(self, talk: _Talk, request: _Request, reply: Reply) -> Ended | None:
        """Does what the end of a reply asks for. Returns None when Claude has to be called again."""
        reason = reply.stop_reason
        calls = tool_calls(replayable(reply.content))
        at_limit = request.calls >= self._max_calls
        if reason == "refusal":
            return self._close_refused(talk, request)
        if reason in ("end_turn", "stop_sequence") and not calls:
            return self._finish(talk, request, reply)
        if reason == "tool_use" and calls:
            talk.history.add_reply(reply)
            request.received = []
            self._run_tools(talk, request, calls, LIMIT_REACHED.format(most=self._max_calls) if at_limit else "")
            return self._close_at_limit(talk, request) if at_limit else None
        if reason in ("pause_turn", "compaction") and not calls:
            request.pauses += 1
            if request.pauses > MOST_PAUSES:
                return self._close(request, TOO_MANY_PAUSES, problem("pause_limit"))
            talk.history.add_reply(reply)
            request.received = []
            return self._close_at_limit(talk, request) if at_limit else None
        code = {
            "max_tokens": "too_long",
            "server_timeout": "timeout",
            "model_context_window_exceeded": "context_full",
        }.get(reason or "", "ended_early")
        return self._close(request, CUT_OFF, problem(code))

    def _finish(self, talk: _Talk, request: _Request, reply: Reply) -> Ended:
        """The normal end, unless the reply is empty."""
        if text := visible_text(reply.content):
            self.has_asked = bool(QUESTION.search(text))
            talk.history.add_reply(reply)
            self._turn.start_stretch()
        elif any(action.outcome == "done" for action in request.actions):
            self._add_own(talk, request, DONE)
        else:
            return self._close(request, CUT_OFF, problem("ended_early"))
        talk.refusals = 0
        self._steps.end_all("stopped")
        # Whoever asks something isn't done yet.
        self._turn.close("" if self.has_asked else _how_it_ended(request))
        sources = [
            {"title": source.title, "url": source.url, "host": host_of(source.url)}
            for source in collect_sources(request.replies)
        ]
        if sources:
            self._emit({"type": "sources", "items": sources})
        return "normal"

    def _run_tools(self, talk: _Talk, request: _Request, calls: list[dict[str, Any]], why_not: str) -> None:
        """Runs the calls of a reply one after the other, but drawings that don't need each other side by side. why_not:
        why none of them may run, or ""."""
        results = {call["id"]: _result(call, _not_run(FAULT)) for call in calls}
        try:
            for group in _side_by_side(calls):
                if request.token.is_set:
                    why_not = why_not or OWNER_STOPPED
                for call in group:
                    label, detail = self._toolbox.label(call["name"], call["input"])
                    if why_not:
                        self._steps.skip(call["id"], label, detail)
                        results[call["id"]] = _result(call, _not_run(why_not))
                        continue
                    self._steps.start(call["id"], label, detail)
                    request.times.start(call["id"], call["name"])
                if why_not:
                    continue
                for call, outcome in self._outcomes(group, request.token):
                    request.times.end(call["id"], outcome.status == "done", outcome.status, outcome.asked_seconds)
                    self._steps.end(call["id"], STEP_STATUS.get(outcome.status, outcome.status))
                    results[call["id"]] = _result(call, _content_of(outcome))
                    if outcome.is_task:
                        request.work.append(outcome)
                    if outcome.status == "done":
                        request.actions.append(Action(call["id"], outcome.summary, "done"))
                    elif outcome.has_acted or (outcome.status == "stopped" and not outcome.nothing_done):
                        request.actions.append(Action(call["id"], outcome.summary, "stopped, may not have finished"))
                    if outcome.status in ("declined", "timeout"):
                        why_not = OWNER_DECLINED
        finally:
            # Claude refuses a history in which a call has no result.
            talk.history.add_results(list(results.values()))

    def _outcomes(
        self, group: list[dict[str, Any]], token: CancelToken
    ) -> Iterator[tuple[dict[str, Any], Outcome]]:
        """Runs these calls at the same time, and gives each as soon as it has ended."""
        if len(group) == 1:
            yield group[0], self._toolbox.run(group[0], token)
            return
        with ThreadPoolExecutor(len(group), "drawing") as pool:
            running = {pool.submit(self._toolbox.run, call, token): call for call in group}
            for ended in as_completed(running):
                yield running[ended], ended.result()

    def _close_at_limit(self, talk: _Talk, request: _Request) -> Ended:
        self._steps.end_all("stopped")
        self._add_own(talk, request, STEP_LIMIT.filled(n=self._max_calls))
        self._turn.close()
        return "step_limit"

    def _add_own(self, talk: _Talk, request: _Request, line: Line) -> None:
        """A reply that comes from Jarvis itself. Claude sees it as its own, so it has to be in the same language."""
        language = language_now(self._language)
        talk.history.close_request(line.said_in(language), request.actions)
        self._turn.add_own(line, language)

    def _close_stopped(self, talk: _Talk, request: _Request) -> Ended:
        why = GAVE_WAY if request.gives_way else STOPPED
        talk.history.close_request(_closing_text(why, request), request.actions)
        self._steps.end_all("stopped")
        if request.gives_way:
            self._turn.close()
        elif self._turn.is_open:
            self._turn.close("Stopped")
        else:
            self._turn.close()
            self._emit({"type": "hint", "text": STOPPED_HINT})
        # One more sentence may have slipped in since the stop. Once the request no longer counts as unfinished, it
        # could be a reminder that is being said.
        self._on_stopped()
        return "stopped"

    def _close_refused(self, talk: _Talk, request: _Request) -> Ended:
        """A safety check stopped the reply. Nothing of it may stay, neither on screen nor in the history."""
        talk.refusals += 1
        self._turn.take_back()
        self._steps.end_all("stopped")
        talk.history.remove_request(request.actions)
        return self._report(problem("refused_again" if talk.refusals >= MOST_REFUSALS else "refused"))

    def _close(
        self, request: _Request, texts: tuple[str, str], found: Problem, error: BaseException | None = None
    ) -> Ended:
        """Ends a request with a problem. What was shown of the reply stays."""
        if self._talk:
            self._talk.history.close_request(_closing_text(texts, request), request.actions)
        self._steps.end_all("failed")
        self._turn.close()
        return self._report(found, error)

    def _report(self, found: Problem, error: BaseException | None = None) -> Ended:
        log.event(
            "problem",
            code=found.code,
            status=getattr(error, "status_code", None),
            request_id=getattr(error, "request_id", None),
        )
        if found.new_conversation:
            self._forget_talk()
        self._emit(
            {
                "type": "problem",
                "text": found.text,
                "link_label": found.link_label,
                "link": found.link,
                "action": found.action,
            }
        )
        self._speech.say_line(found.spoken)
        self._on_problem(found)
        return "problem"


def _side_by_side(calls: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """The calls in their order, and in groups that may run at the same time. Only new drawings that follow each other
    share a group, and only if none makes a file that another one makes or needs."""
    groups: list[list[dict[str, Any]]] = []
    made: set[str] = set()
    needed: set[str] = set()
    for call in calls:
        own, needs = _files_of_drawing(call)
        fits = own and made and len(groups[-1]) < MOST_DRAWINGS and own not in made | needed and not needs & made
        if fits:
            groups[-1].append(call)
        else:
            groups.append([call])
            made, needed = set(), set()
        if own:
            made.add(own)
            needed |= needs
    return groups


def _files_of_drawing(call: dict[str, Any]) -> tuple[str, set[str]]:
    """The names of the file that a new drawing makes and of those it needs, or nothing for any other call. Names without
    their folders, because the same folder can be written in several ways."""
    args = call["input"]
    if call["name"] != "draw_picture" or not isinstance(args, dict):
        return "", set()
    pictures = args.get("pictures")
    paths = [args.get("path"), args.get("like"), *(pictures if isinstance(pictures, list) else ())]
    own, *needs = [PureWindowsPath(str(path or "")).name.rstrip(" .").casefold() for path in paths]
    return own, set(needs) - {""}


def _how_it_ended(request: _Request) -> str:
    """The line below a reply, or "" when the reply says enough: nothing was to be done, or it was done in a moment."""
    # What the owner has turned down themselves isn't a failure.
    failed = any(outcome.status in ("failed", "blocked") for outcome in request.work)
    done = any(outcome.status == "done" for outcome in request.work)
    if any(outcome.goes_on and outcome.status == "done" for outcome in request.work):
        return STILL_GOING
    made = [path for outcome in request.work for path in outcome.made]
    seconds = time.monotonic() - request.began
    if not (made or (failed and not done) or (done and seconds >= LONG_WORK)):
        return ""
    how: How = "done" if not failed else "partly" if done else "failed"
    return Ending(how, seconds, made=made).shown.en


def _closing_text(texts: tuple[str, str], request: _Request) -> str:
    after_a_part, without = texts
    part = visible_text(request.received)
    return f"{part}\n\n{after_a_part}" if part else without


def _content_of(outcome: Outcome) -> dict[str, Any]:
    return {"content": outcome.content} | ({} if outcome.status == "done" else {"is_error": True})


def _not_run(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "is_error": True}


def _result(call: dict[str, Any], content: dict[str, Any]) -> dict[str, Any]:
    return {"type": "tool_result", "tool_use_id": call["id"], **content}


def _holds_error(block: dict[str, Any]) -> bool:
    content = block.get("content")
    return isinstance(content, dict) and str(content.get("type", "")).endswith("_error")
