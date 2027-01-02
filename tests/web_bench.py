"""Jarvis's browser with everything around it: the headless Edge for its window, and a Claude that follows a script."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from bench import real_bench
from edge_wire import EdgeWire, Site
from hands_bench import Play, Script, finish
from jarvis.brain.cost import Meter
from jarvis.browser.browser import Browser
from jarvis.browser.downloads import Downloads
from jarvis.browser.wire import Wire
from jarvis.browser.worker import WebWorker
from jarvis.cancel import CancelToken
from jarvis.lines import Line
from jarvis.settings import Settings
from jarvis.tools.registry import Outcome, ToolBox
from jarvis.viewer import OwnersBrowser


class HeadlessWindow:
    """The window that nobody sees. It counts how often it would have come to the front."""

    handle = 7

    def __init__(self, edge: Any, downloads: Downloads, site: Site, addresses: tuple[str, ...]) -> None:
        self._edge, self._downloads, self._site, self._addresses = edge, downloads, site, addresses
        self._wire: EdgeWire | None = None
        self.shown = self.woken = self.rested = self.stepped_back = 0

    @property
    def is_open(self) -> bool:
        return self._wire is not None

    @property
    def is_shown(self) -> bool:
        return self.shown > self.stepped_back

    @property
    def is_looked_at(self) -> bool:
        return self.shown > 0

    @property
    def address(self) -> str:
        return ""

    def wire(self) -> Wire:
        if self._wire is None:
            self._wire = EdgeWire(self._edge, self._downloads)
            self._wire.stand_in(self._site, *self._addresses)
        return self._wire

    def show(self) -> None:
        self.wire()
        self.shown += 1

    def show_beside(self, put: Callable[[int], bool]) -> bool:
        if not put(self.handle):
            return False
        self.shown += 1
        return True

    def step_back(self) -> None:
        self.stepped_back += 1

    def rest(self) -> None:
        self.rested += 1

    def wake(self) -> None:
        self.woken += 1

    def close(self) -> None:
        if self._wire:
            self._wire.close()
            self._wire = None


class WebBench:
    """Jarvis's tools for the web, with real pages, somebody who answers the cards, and the script.

    The site stands at these addresses. The page reaches nothing else.
    """

    def __init__(self, edge: Any, site: Site, base: Path, monkeypatch: pytest.MonkeyPatch, modules: tuple[Any, ...],
                 *addresses: str) -> None:
        # Making the other thirty tools takes longer than all the rest.
        monkeypatch.setattr("jarvis.tools.registry.MODULES", modules)
        self.bench = real_bench(base)
        self.downloads = Downloads(self.bench.paths.home / "Downloads")
        self.window = HeadlessWindow(edge, self.downloads, site, addresses)
        self.stage = HeadlessWindow(edge, self.downloads, site, addresses)
        self.browser = Browser(self.window, self.stage, self.downloads, OwnersBrowser(self.bench.pc.open_url))
        self.script = Script([[finish()]])
        self.told: list[Line] = []
        web = WebWorker(self.browser, client=lambda: self.script, plain=lambda: False, model=lambda: Settings().model, meter=Meter())
        self.bench.services = replace(self.bench.services, web=web, viewer=self.browser, tell=self.told.append)
        self.bench.toolbox = ToolBox(self.bench.services)

    @property
    def page(self) -> Any:
        return self.browser.page()

    @property
    def cards(self) -> list[Any]:
        return self.bench.cards

    def play(self, *plays: Play) -> Script:
        self.script = Script(list(plays))
        return self.script

    def browse(self, address: str, *plays: Play, task: str = "Do it.", token: CancelToken | None = None) -> Outcome:
        self.play(*plays)
        return self.bench.run("use_browser", token, task=task, address=address)

    def close(self) -> None:
        self.window.close()
        self.stage.close()
