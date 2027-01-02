"""Working in another app without any app: windows that are lists of controls, and a Claude that follows a script.

The script knows the lines of a window by their names, as "=Send". All requests go through the rules of the fake Claude.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from bench import Bench, real_bench
from fake_claude import DEFAULT_KEY, Sent, check_request, comparable, number_of, signatures, to_send_back
from jarvis.brain.claude.wire import to_wire
from jarvis.brain.cost import Meter
from jarvis.brain.mind import Reply, Request
from jarvis.cancel import CancelToken
from jarvis.hands.link import AppWindow, Control, Done, Expected, HandProblem, StepFailed, View, as_value, without_counts
from jarvis.hands.worker import Worker
from jarvis.settings import Settings
from jarvis.tools import use_app
from jarvis.tools.registry import Outcome, ToolBox

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
CAN = {
    "button": ("press",), "link": ("press",), "tab": ("press",), "menu item": ("press",), "entry": ("press",), "option": ("press",),
    "tick box": ("press",), "switch": ("press",), "field": ("fill", "type"), "box": ("choose", "type"), "slider": ("choose",), "list": ("type", "scroll"),
}
USAGE = {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 10_000, "cache_creation_input_tokens": 3000,
         "cache_creation": {"ephemeral_5m_input_tokens": 3000, "ephemeral_1h_input_tokens": 0}}
COST = 1000 * 4e-6 + 200 * 20e-6 + 10_000 * 0.2e-6 + 3000 * 5e-6

Call = dict[str, Any]


def app_window(handle: int, title: str, program: str = "chat", description: str = "", **more: Any) -> AppWindow:
    path = more.pop("path", EDGE if program == "msedge" else rf"C:\Apps\{program}.exe")
    return AppWindow(handle=handle, title=title, program=program, description=description or program.capitalize(), path=path, elevated=False, **more)


def control(kind: str, name: str, value: str = "", *states: str, **more: Any) -> Control:
    """Its number and depth come from the window it is put into."""
    return Control(0, more.pop("depth", 1), kind, name, value, states, can=more.pop("can", CAN.get(kind, ())), **more)


@dataclass
class FakeWindow:
    window: AppWindow
    controls: dict[int, Control]
    address: str = ""
    is_open: bool = True

    def number(self, name: str) -> int:
        return next(number for number, one in self.controls.items() if one.name == name)

    def change(self, name: str, /, **new: Any) -> None:
        number = self.number(name)
        self.controls[number] = replace(self.controls[number], **new)

    def add(self, *controls: Control) -> None:
        for one in controls:
            number = max(self.controls, default=0) + 1
            self.controls[number] = replace(one, number=number)

    def as_read(self) -> dict[int, Control]:
        """As the helper reads it: the value of a dialog is all that it says."""
        texts = [one for one in self.controls.values() if one.kind in ("text", "heading")]
        return {
            number: replace(one, value=as_value(text.name for text in texts if text.dialog == number)) if one.kind == "dialog" else one
            for number, one in self.controls.items()
        }

    def rename(self, title: str) -> None:
        self.window = replace(self.window, title=title)


def fake_window(window: AppWindow, *controls: Control, address: str = "") -> FakeWindow:
    made = FakeWindow(window, {}, address)
    made.add(*controls)
    return made


def chat(handle: int = 1, title: str = "WhatsApp", program: str = "msedge", address: str = "https://web.whatsapp.com/") -> FakeWindow:
    return fake_window(
        app_window(handle, title, program, "Microsoft Edge" if program == "msedge" else ""),
        control("field", "Search or start a new chat", is_search=True, is_one_line=True),
        control("list", "Chat list"),
        control("entry", "Asha 10:32 See you at five", "", "selected", depth=2),
        control("entry", "Ravi 10:20 ok bhai", depth=2),
        control("heading", "Asha"),
        control("button", "Video call"),
        control("field", "Type a message"),
        control("button", "Send"),
        control("button", "Play"),
        address=address,
    )


Effect = Callable[["FakeHand"], Done | None]


@dataclass
class FakeHand:
    """Checks what a step expects, as the real helper does, and writes down every step that it takes.

    effects: what a step does, by the name of its control. real: the program behind a window that shows only when it is taken.
    """

    open_windows: list[FakeWindow]
    effects: dict[str, Effect] = field(default_factory=dict)
    real: dict[int, AppWindow] = field(default_factory=dict)
    steps: list[tuple[Any, ...]] = field(default_factory=list)
    readings: int = 0
    intruder: str = ""
    chooses_file: bool = False
    is_ended: bool = False
    on_doing: Callable[[str], None] = lambda doing: None
    here: FakeWindow | None = None

    def windows(self) -> list[AppWindow]:
        return [each.window for each in self.open_windows if each.is_open]

    def take(self, window: AppWindow) -> AppWindow:
        self.here = next(each for each in self.open_windows if each.window.handle == window.handle)
        self.here.window = self.real.get(window.handle, window)
        return self.here.window

    def read(self) -> View | None:
        if self.is_ended:
            raise HandProblem("ended", is_sure=False)
        self.readings += 1
        if not self.here.is_open:
            return None
        window, intruder, self.intruder = self.here.window, self.intruder, ""
        return View(window, window.title, self.here.address, tuple(self.here.as_read().values()), intruder, self.chooses_file)

    def press(self, number: int, expected: Expected, hurry: bool = False) -> Done:
        return self._take("press", number, expected)

    def choose(self, number: int, option: str, expected: Expected) -> Done:
        return self._take("choose", number, expected, option)

    def fill(self, number: int, text: str, add: bool, by_keys: bool, expected: Expected) -> Done:
        old = self.here.controls[number].value
        return self._take("fill", number, expected, text, lambda: self._set(number, old + text if add else text))

    def key(self, number: int, key: str, expected: Expected) -> Done:
        return self._take("key", number, expected, key)

    def scroll(self, number: int, to: str) -> Done:
        return self._take("scroll", number, {}, to)

    def end(self) -> None:
        self.is_ended = True

    def _set(self, number: int, value: str) -> None:
        self.here.controls[number] = replace(self.here.controls[number], value=value)

    def _take(self, do: str, number: int, expected: Expected, more: str = "", usual: Callable[[], None] = lambda: None) -> Done:
        for other, state in expected.items():
            if not self._is_as_expected(other, state):
                raise StepFailed("changed", other)
        name = self.here.controls[number].name if number else "the page"
        self.steps.append((do, name, more) if more else (do, name))
        effect = self.effects.get(name)
        if effect is None:
            usual()
            return Done()
        return effect(self) or Done()

    def _is_as_expected(self, number: int, state: tuple[str | None, str | None, bool]) -> bool:
        if number not in self.here.controls and number:
            return False
        if not number:
            is_same_title = state[0] is None or without_counts(state[0]) == without_counts(self.here.window.title)
            return is_same_title and state[1] in (None, self.here.address)
        return all(wanted in (None, there) for wanted, there in zip(state, self.here.as_read()[number].state, strict=True))


# Claude

def call(name: str, /, **given: Any) -> Call:
    return {"name": name, "input": given}


def press(name: str | int, does: str = "open", *shows: str | int) -> Call:
    return call("press", number=name, does=does, shows=list(shows))


def fill(name: str | int, text: str, **more: bool) -> Call:
    return call("fill", number=name, text=text, **more)


def finish(report: str = "It is done.", done: bool = True) -> Call:
    return call("finish", done=done, report=report)


Play = list[Call] | Reply | Exception | Callable[[], list[Call]]


@dataclass
class Script:
    """Claude as a list of replies, one for each request. Its last reply is given again and again."""

    plays: list[Play]
    requests: list[dict[str, Any]] = field(default_factory=list)
    sent: list[Sent] = field(default_factory=list)
    before_reply: Callable[[], None] = lambda: None

    def call(self, request: Request, token: CancelToken, on_item: Any = None) -> Reply:
        token.check()
        body = json.loads(json.dumps(to_wire(request)))
        self.requests.append(body)
        self._check(body)
        self.before_reply()
        token.check()
        play = self.plays[min(len(self.requests), len(self.plays)) - 1]
        play = play() if callable(play) else play
        if isinstance(play, Exception):
            raise play
        return self._reply(play if isinstance(play, Reply) else reply(*play), body)

    @property
    def told(self) -> list[str]:
        """What Claude got: the first message, then the results, each request's own."""
        return ["\n".join(_texts(request["messages"][-1])) for request in self.requests]

    @property
    def results(self) -> list[dict[str, Any]]:
        """All results of calls, from the longest request, which has them all."""
        return [part for message in self.requests[-1]["messages"] for part in message["content"] if part["type"] == "tool_result"]

    def _check(self, body: dict[str, Any]) -> None:
        given = {key: value for key, value in body.items() if key != "betas"}
        headers = {"x-api-key": DEFAULT_KEY, "anthropic-version": "2023-06-01", "anthropic-beta": ",".join(body.get("betas", []))}
        check_request(headers, {**given, "stream": True}, DEFAULT_KEY, self.sent)
        if len(self.requests) > 1:
            before = self.requests[-2]
            assert json.dumps(body["messages"][: len(before["messages"])]) == json.dumps(before["messages"])
            assert {**body, "messages": 0} == {**before, "messages": 0}

    def _reply(self, given: Reply, body: dict[str, Any]) -> Reply:
        told = "\n".join(text for message in body["messages"] for text in _texts(message))
        content = [_with_numbers(block, told) for block in given.content]
        for block in content:
            if block["type"] == "thinking":
                block["signature"] = signatures(body)[-1]
        kept = [block for block in content if block["type"] != "text" or block["text"].strip()]
        self.sent.append(Sent(comparable(kept), comparable(to_send_back(kept)), given.stop_reason, ""))
        return replace(given, content=content)


def reply(*calls: Call, stop: str = "tool_use", text: str = "", think: bool = True) -> Reply:
    blocks: list[dict[str, Any]] = [{"type": "thinking", "thinking": "", "signature": ""}] if think else []
    blocks += [{"type": "text", "text": text}] if text else []
    blocks += [{"type": "tool_use", "id": _next_id(), **each} for each in calls]
    return Reply(blocks, stop, "claude-opus-5-6", USAGE, None, COST)


_ids = iter(range(10**6))


def _next_id() -> str:
    return f"toolu_{next(_ids)}"


def _texts(message: dict[str, Any]) -> list[str]:
    blocks = [inner for block in message["content"] for inner in (block["content"] if block["type"] == "tool_result" else [block])]
    return [block["text"] for block in blocks if block["type"] == "text"]


def _with_numbers(block: dict[str, Any], told: str) -> dict[str, Any]:
    if block["type"] != "tool_use":
        return dict(block)
    given = dict(block["input"])
    if "number" in given:
        given["number"] = number_of(given["number"], told)
    if "shows" in given:
        given["shows"] = [number_of(each, told) for each in given["shows"]]
    return {**block, "input": given}


class HandsBench:
    """Jarvis's tools with use_app in them, a hand without windows, and the script."""

    def __init__(self, base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        # Making the other thirty tools takes longer than all the rest.
        monkeypatch.setattr("jarvis.tools.registry.MODULES", (use_app,))
        self.bench: Bench = real_bench(base)
        self.meter = Meter()
        self.hand = FakeHand([chat()])
        self.script = Script([[finish()]])
        self.is_plain = False
        self.before_reply: Callable[[], None] = lambda: None
        self.start_hand: Callable[[], FakeHand] = lambda: self.hand
        monkeypatch.setattr("jarvis.hands.steps.SETTLE_SECONDS", (0.0, 0.0))
        self.start_again()

    def start_again(self) -> None:
        """What a new start of Jarvis forgets."""
        self.bench.start_again()
        worker = Worker(client=lambda: self.script, plain=lambda: self.is_plain, model=lambda: Settings().model, meter=self.meter,
                        start_hand=lambda: self.start_hand())
        self.bench.services = replace(self.bench.services, worker=worker)
        self.bench.toolbox = ToolBox(self.bench.services)

    @property
    def cards(self) -> list[Any]:
        return self.bench.cards

    def do(self, *plays: Play, app: str = "WhatsApp", task: str = "Do it.", token: CancelToken | None = None) -> Outcome:
        self.script = Script(list(plays), before_reply=self.before_reply)
        self.hand.is_ended = False
        return self.bench.run("use_app", token, app=app, task=task)


def said(outcome: Outcome) -> str:
    return "\n".join(block["text"] for block in outcome.content if block["type"] == "text")
