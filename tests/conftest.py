"""What all tests share. No test may reach the real Claude, use a real key, or leave a process behind."""
from __future__ import annotations

import limits

limits.hold()       # before anything else, because it holds what is started from here on

import os
import socket
import sys
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import Any

import psutil
import pytest

from fake_claude import FakeClaude
from fake_elevenlabs import DEFAULT_KEY, FakeElevenLabs

for name in list(os.environ):
    if name.startswith(("ANTHROPIC", "ELEVENLABS", "JARVIS_")):
        del os.environ[name]


watched = pytest.StashKey[limits.Watch]()


def pytest_configure(config: pytest.Config) -> None:
    config.stash[watched] = limits.Watch(os.dup(sys.stderr.fileno()))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, Any, Any]:
    """No test may go on for ever. What pytest does before and after it has the same time once more."""
    mark, watch = item.get_closest_marker("minutes"), item.config.stash[watched]
    watch.begin(item.nodeid, mark.args[0] if mark else limits.MINUTES, item.get_closest_marker("voice") is not None)
    try:
        return (yield)
    finally:
        watch.end()


pytest_runtest_setup = pytest_runtest_teardown = pytest_runtest_call


def pytest_terminal_summary(terminalreporter: Any) -> None:
    one, together = limits.peaks()
    terminalreporter.write_line(f"memory: at most {one:,} MB in one process, {together:,} MB together")


@pytest.fixture(autouse=True, scope="session")
def only_this_pc() -> Iterator[None]:
    """A connection to anywhere else fails at once, and with it the test."""
    real = socket.socket.connect

    def connect(self: socket.socket, address: Any) -> None:
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1"):
            raise AssertionError(f"a test tried to reach {address[0]}")
        real(self, address)

    socket.socket.connect = connect  # type: ignore[method-assign]
    yield
    socket.socket.connect = real  # type: ignore[method-assign]


@pytest.fixture(autouse=True, scope="session")
def no_process_is_left() -> Iterator[None]:
    """Check G8, for the processes that this run of pytest started."""
    me = psutil.Process()
    before = {p.pid for p in me.children(recursive=True)}
    yield
    left = [p for p in me.children(recursive=True) if p.pid not in before]
    _, alive = psutil.wait_procs(left, timeout=10)
    for p in alive:
        p.kill()
    assert not alive, f"left running: {alive}"


@pytest.fixture(autouse=True)
def no_page_is_left() -> Iterator[None]:
    """A test that fails doesn't come to the line that closes its page. Those of a whole module were there before, and stay."""
    from devtools import HeadlessEdge
    before = {id(tab) for browser in HeadlessEdge.running for tab in browser.tabs}
    yield
    for browser in list(HeadlessEdge.running):
        for tab in browser.tabs:
            if id(tab) not in before:
                tab.close()
        browser.tabs = [tab for tab in browser.tabs if not tab.is_closed]


@pytest.fixture(autouse=True, scope="session")
def nothing_starts_with_the_owners_windows() -> Iterator[None]:
    """Only the tool of check C23 may do that, and only when the owner has said yes to it."""
    from helpers import opens_at_sign_in
    ours = lambda: {name: state for name, state in opens_at_sign_in().items() if "jarvis" in name.lower()}
    before = ours()
    yield
    assert ours() == before


@pytest.fixture
def fake() -> Iterator[FakeClaude]:
    """The stand-in for Claude. After every check that talks to it, no rule may have been broken."""
    with FakeClaude() as server:
        yield server
        broken = list(server.violations)
    assert broken == []


@pytest.fixture
def eleven() -> Iterator[FakeElevenLabs]:
    """The stand-in for ElevenLabs. Nothing may have been sent to it that the feature doesn't name."""
    with FakeElevenLabs() as server:
        yield server
        broken = list(server.violations)
    assert broken == []


@pytest.fixture
def talker(tmp_path: Path, fake: FakeClaude, eleven: FakeElevenLabs, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Any]]:
    """Makes apps that speak and listen with ElevenLabs. Its key may be in nothing that they write, show or send to Claude (H3)."""
    from helpers import faults, leaks
    from talking import Talker
    made: list[Any] = []

    def make(folder: str = "one", **options: Any) -> Any:
        base = tmp_path / folder
        base.mkdir(exist_ok=True)
        made.append(Talker(base, fake, eleven, monkeypatch, **options))
        return made[-1]

    yield make
    for each in reversed(made):
        each.close()
    for each in made:
        assert leaks(each.log, fake) == [] and faults(each.log, each.may_fail) == []
        written = {"log": each.log, "events": str(each.events.all), "Claude": str(fake.requests)}
        assert [(place, key[:6]) for place, text in written.items() for key in {eleven.key, DEFAULT_KEY} if key in text] == []


@pytest.fixture
def jarvis(tmp_path: Path, fake: FakeClaude, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Any]]:
    """Makes apps. A second one with the same folder is a restart. Afterwards their logs may hold nothing private (A16), and no fault."""
    from helpers import faults, leaks
    from running import Jarvis
    made: list[Any] = []

    def make(folder: str = "one", **options: Any) -> Any:
        base = tmp_path / folder
        base.mkdir(exist_ok=True)
        made.append(Jarvis(base, fake, monkeypatch, **options))
        return made[-1]

    yield make
    for each in reversed(made):         # the last one first, because each puts back the log that it found
        each.close()
    for each in made:
        assert " start " in each.log and leaks(each.log, fake) == []
        assert faults(each.log, each.may_fail) == []


@pytest.fixture
def program(tmp_path: Path, fake: FakeClaude) -> Iterator[Callable[..., Any]]:
    """Starts the real program with its window hidden. A second one with the same folder is a second start. Their logs are checked as those above."""
    from helpers import faults, leaks
    from program import Program
    made: list[Any] = []

    def make(folder: str = "one", *, fake: FakeClaude | None = fake, may_fail: str = "", **options: Any) -> Any:
        base = tmp_path / folder
        base.mkdir(exist_ok=True)
        made.append((Program(base, fake, **options), may_fail.split()))
        return made[-1][0]

    yield make
    for each, _ in made:
        each.end()
    for each, expected in made:
        assert leaks(each.logs(), fake) == []
        assert faults(each.logs(), expected) == []


@pytest.fixture
def brain(fake: FakeClaude) -> Iterator[Callable[..., Any]]:
    """Makes a brain with the tools that a test gives it."""
    from running import LoneBrain
    made: list[Any] = []

    def make(tools: Any, **options: Any) -> Any:
        made.append(LoneBrain(fake, tools, **options))
        return made[-1]

    yield make
    for each in made:
        each.close()


@pytest.fixture(scope="session")
def edge(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """A headless Edge with its own empty profile. Every test opens a page of its own in it. What the page draws in 3D would slow all of them down."""
    from devtools import HeadlessEdge
    browser = HeadlessEdge(tmp_path_factory.mktemp("edge"), "--disable-3d-apis")
    yield browser
    browser.close()
