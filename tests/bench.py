"""All tools on a bench: the real tools, approvals and stores, with a stand-in for the PC and somebody who answers the cards."""
from __future__ import annotations

import importlib
import pkgutil
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from anthropic import beta_tool

from helpers import make_paths, replace_everywhere
from jarvis.archive import Archive
from jarvis.cancel import CancelToken
from jarvis.memory import Memory
from jarvis.paths import Paths, make_folders, read_environment
from jarvis.pc.base import AppEntry, ChildResult, WindowInfo
from jarvis.pc.dry_run import DryRunPc
from jarvis.power import PowerCountdown
from jarvis.reminders import Reminders
from jarvis.safety.approvals import Approvals, Card
from jarvis.skills.library import Library
from jarvis.skills.runner import SkillRun
from jarvis.tools.registry import Outcome, Services, ToolBox
from jarvis.tools.writing import OwnFiles


class FakePc:
    """A PC whose files are real, in a temporary folder, and where everything else is only written down."""

    def __init__(self, recycled: Path) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.apps = [AppEntry("Word", "word")]
        self.open_windows = [WindowInfo(1, "Spotify Free", "spotify.exe", "Spotify")]
        self.light: int | None = 50
        self.clipboard: str | None = "copied"
        self.result = ChildResult(0, "fine", "", False, 0.5)
        self.at_sign_in = False
        # Whether an app that is opened gets a window at once, and whether Windows lets one come to the front.
        self.shows_windows = self.lets_to_front = True
        self._recycled = recycled

    def installed_apps(self) -> list[AppEntry]:
        return self.apps

    def open_app(self, app: AppEntry) -> None:
        self.calls.append(("open_app", app.name))
        if self.shows_windows:
            self.open_windows.append(WindowInfo(100 + len(self.calls), app.name, f"{app.app_id}.exe", app.name))

    def windows(self) -> list[WindowInfo]:
        return list(self.open_windows)

    def close_window(self, handle: int) -> None:
        self.calls.append(("close_window", handle))
        self.open_windows = [w for w in self.open_windows if w.handle != handle]

    def bring_to_front(self, handle: int) -> bool:
        self.calls.append(("bring_to_front", handle))
        return self.lets_to_front

    def open_url(self, url: str) -> None:
        self.calls.append(("open_url", url))

    def open_in_windows(self, address: str) -> None:
        self.calls.append(("open_in_windows", address))

    def open_path(self, path: Path) -> None:
        self.calls.append(("open_path", str(path)))

    def volume(self) -> tuple[int, bool]:
        return 50, False

    def set_volume(self, percent: int) -> None:
        self.calls.append(("set_volume", percent))

    def set_muted(self, muted: bool) -> None:
        self.calls.append(("set_muted", muted))

    def brightness(self) -> int | None:
        return self.light

    def set_brightness(self, percent: int) -> None:
        self.calls.append(("set_brightness", percent))

    def media_key(self, action: str) -> None:
        self.calls.append(("media_key", action))

    def lock(self) -> None:
        self.calls.append(("lock",))

    def power(self, action: str) -> None:
        self.calls.append(("power", action))

    def starts_with_windows(self) -> bool:
        return self.at_sign_in

    def start_with_windows(self, on: bool) -> None:
        self.calls.append(("start_with_windows", on))
        self.at_sign_in = on

    def screenshot(self) -> bytes:
        raise AssertionError("no picture of the real screen in a test")

    def camera_picture(self, token: CancelToken) -> bytes:
        raise AssertionError("no test switches the camera on")

    def clipboard_text(self) -> str | None:
        return self.clipboard

    def copy_text(self, text: str, html: str = "") -> None:
        self.calls.append(("copy_text", text))
        self.clipboard = text

    def recycle(self, path: Path) -> None:
        self.calls.append(("recycle", str(path)))
        self._recycled.mkdir(exist_ok=True)
        path.rename(self._recycled / path.name)

    def powershell(self, script: str, seconds: int, token: CancelToken) -> ChildResult:
        self.calls.append(("powershell", script, seconds))
        return self.result

    def python(self, code: str, seconds: int, token: CancelToken) -> ChildResult:
        self.calls.append(("python", code, seconds))
        return self.result


class FakeRunner:
    def __init__(self) -> None:
        self.runs: list[tuple[bytes, dict[str, Any]]] = []
        self.result = SkillRun(True, "3 words", "")

    def run_skill(self, code: bytes, inputs: dict[str, Any], token: CancelToken) -> SkillRun:
        self.runs.append((code, inputs))
        return self.result


class FakeBuilder:
    def __init__(self) -> None:
        self.requests: list[str] = []

    def build(self, request: str, token: CancelToken, ask: Any = None) -> str:
        self.requests.append(request)
        return "built"


class Bench:
    """`answer` is what every card gets, or a function that chooses. `while_open` runs before the answer."""

    def __init__(self, paths: Paths, pc: Any) -> None:
        self.paths, self.pc = paths, pc
        make_folders(paths)
        self.events: list[dict[str, Any]] = []
        self.cards: list[Card] = []
        self.answer: str | Callable[[Card], str] = "yes"
        self.while_open: Callable[[Card], None] = lambda card: None
        self.runner, self.builder = FakeRunner(), FakeBuilder()
        self.owner_said: list[str] = []
        self.is_alone = False           # whether nothing by others is in the conversation yet
        self.start_again()

    def start_again(self) -> None:
        """What a new start of Jarvis builds anew."""
        paths = self.paths
        self.approvals = Approvals(self.events.append, self._opened, lambda card, answer: None, settle=0)
        self.memory = Memory(paths.memory_file)
        self.reminders = Reminders(paths.reminders_file, lambda reminder, late: None, datetime.now)
        self.power = PowerCountdown(self.pc, self.events.append, seconds=30)
        self.library = Library(paths.skills)
        self.archive = Archive(paths.data / "conversations")
        self.services = Services(paths=paths, pc=self.pc, approvals=self.approvals, memory=self.memory, reminders=self.reminders, power=self.power,
                                 library=self.library, runner=self.runner, builder=self.builder, emit=self.events.append, token=CancelToken(),
                                 own_files=OwnFiles(paths.data / "pages.json"), said=lambda: list(self.owner_said),
                                 is_alone=lambda: self.is_alone, archive=self.archive)
        self.toolbox = ToolBox(self.services)

    def _opened(self, card: Card) -> None:
        self.cards.append(card)
        threading.Thread(target=self._reply, args=(card,), daemon=True).start()

    def _reply(self, card: Card) -> None:
        self.while_open(card)
        choice = self.answer if isinstance(self.answer, str) else self.answer(card)
        self.approvals.answer(card.id, choice, "click")

    def run(self, name: str, token: CancelToken | None = None, /, **args: Any) -> Outcome:
        return self.toolbox.run({"type": "tool_use", "id": "toolu_1", "name": name, "input": args}, token or CancelToken())

    def text(self, name: str, /, **args: Any) -> str:
        """The result of a call that has to work."""
        outcome = self.run(name, **args)
        assert outcome.status == "done", (outcome.status, said(outcome))
        return said(outcome)

    def failure(self, name: str, /, **args: Any) -> str:
        outcome = self.run(name, **args)
        assert outcome.status == "failed", (outcome.status, said(outcome))
        return said(outcome)

    def events_of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind]

    def card(self, name: str, /, **args: Any) -> Card | None:
        """The card a call opens, or None. It is declined, so nothing happens."""
        before, self.answer = len(self.cards), "no"
        try:
            outcome = self.run(name, **args)
        finally:
            self.answer = "yes"
        new = self.cards[before:]
        assert len(new) <= 1 and (outcome.status == "declined") is bool(new), (outcome.status, said(outcome))
        return new[0] if new else None


def said(outcome: Outcome) -> str:
    return "\n".join(b["text"] for b in outcome.content if b["type"] == "text")


def dry_bench(base: Path) -> Bench:
    env = read_environment({"JARVIS_DATA_DIR": str(base / "root"), "JARVIS_DRY_RUN": "1"})
    return Bench(env.paths, DryRunPc(env.paths))


def real_bench(base: Path) -> Bench:
    """Jarvis in base\\jarviss and the owner's home in base\\Users\\Ann, so that there is an "elsewhere"."""
    return Bench(make_paths(base), FakePc(base / "recycled"))


def change_number(monkeypatch: pytest.MonkeyPatch, module: str, value: float, new: float, hint: str = "") -> None:
    """Changes the one constant of a module that has this value. The spec promises such constants, but not their names."""
    names = [n for n, v in vars(importlib.import_module(module)).items() if n.isupper() and type(v) in (int, float) and v == value and hint in n]
    assert len(names) == 1, f"{module} has {names} with the value {value}"
    monkeypatch.setattr(f"{module}.{names[0]}", new)


def replace_tool(monkeypatch: pytest.MonkeyPatch, name: str, does: Callable[[], str]) -> None:
    """Lets one tool do something else, as if its file had been written that way."""
    import jarvis.tools

    def instead(old: Any) -> Any:
        if old.name != name:
            return old

        def new() -> str:
            """A tool for a test."""
            return does()
        return beta_tool(new, name=name)

    for info in pkgutil.iter_modules(jarvis.tools.__path__):
        original = getattr(importlib.import_module(f"jarvis.tools.{info.name}"), "tools", None)
        if original:
            replace_everywhere(monkeypatch, original, lambda services, make=original: [instead(tool) for tool in make(services)])
