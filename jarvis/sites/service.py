"""The owner's websites: Jarvis builds one beside the conversation, shows it while it grows, looks it over, changes it
when the owner says so, and tells them when something is ready."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from jarvis import log
from jarvis.cancel import Cancelled, CancelToken
from jarvis.ending import Ending
from jarvis.errors import ToolFailed
from jarvis.lines import Line
from jarvis.sites import prompts
from jarvis.sites.build import BLANK, Build, Order, Tools
from jarvis.sites.change import Change
from jarvis.sites.crew import Crew, Mode
from jarvis.sites.edge import Hidden
from jarvis.sites.look_up import is_address, looked_at
from jarvis.sites.polish import Finished, Polish
from jarvis.sites.preview import Preview
from jarvis.sites.shelf import Shelf, Site
from jarvis.sites.study import Original, name_of, study
from jarvis.sites.taken import LOGO, Taken, taken_from, told
from jarvis.sites.web import Web
from jarvis.store import SaveError

if TYPE_CHECKING:
    from jarvis.brain.cost import Meter
    from jarvis.brain.mind import Mind
    from jarvis.events import Event
    from jarvis.paths import Paths
    from jarvis.viewer import Viewer

NOT_BUILT = Line("I couldn't build the website. {why}", "वेबसाइट नहीं बन पाई। {why}")
NOT_CHANGED = Line("I couldn't change the website. {why}", "वेबसाइट में बदलाव नहीं हो पाया। {why}")
FAULT = Line("Something in me failed.", "मुझमें कोई गड़बड़ी हुई।")
READY = Line("{name} is ready. {what}", "{name} तैयार है। {what}")
ITS_OWN = Line(
    "It works like {like} but has its own name, so it's really yours.",
    "यह {like} की तरह काम करती है, पर इसका अपना नाम है, इसलिए यह सच में आपकी है।",
)
LOOKS_LIKE = Line(
    "It looks and works like {like}, with a name and pictures of its own, so it's really yours.",
    "यह दिखने और चलने में {like} जैसी है, पर नाम और तस्वीरें इसकी अपनी हैं, इसलिए यह सच में आपकी है।",
)
NOT_SEEN = Line(
    "{like} didn't let me look at it, so I built it from what is known about it.",
    "{like} ने मुझे अपनी साइट देखने नहीं दी, इसलिए मैंने इसे आम जानकारी से बनाया है।",
)
CHANGED = Line("That's changed.", "बदलाव हो गया।")
LANGUAGES = {"en": "English", "hi": "Hindi"}


@dataclass(frozen=True)
class Links:
    """How the sites get at the rest of Jarvis. connect: a connection to Claude of their own. language: "en" or "hi",
    what the owner speaks now. neon: the colour of Jarvis's window now. In a trial run nothing is fetched from the web, and
    no hidden browser starts."""

    connect: Callable[[], Mind]
    mode: Callable[[], Mode]
    meter: Meter
    announce: Callable[[Ending], None]
    emit: Callable[[Event], None]
    language: Callable[[], str]
    is_trial: bool = False
    neon: Callable[[], str] = lambda: "#4fd2ff"


@dataclass(frozen=True)
class _Task:
    """What is to be done with a site. root: its folder, or None for a new one."""

    wish: str
    viewer: Viewer
    like: str = ""
    is_theirs: bool = False
    root: Path | None = None
    stage: str = ""
    is_shown: bool = False


# A task with the token that was valid when it was given: a stop is meant for what was asked for before it.
_Given = tuple[_Task, CancelToken]


class Sites:
    def __init__(self, paths: Paths, links: Links) -> None:
        self.shelf = Shelf(paths)
        self._links = links
        self._preview = Preview(links.neon)
        self._profile = paths.data / "sites" / "browser"
        # Pages of others are looked at in a profile apart.
        self._visitor = paths.data / "sites" / "visitor"
        self._tasks: queue.SimpleQueue[_Given | None] = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._token = CancelToken()
        # The tasks that others have to wait for. A site that is only being looked over isn't one.
        self._waiting = 0
        self._is_counted = False
        self._polish: Polish | None = None
        self._left: set[Path] = set()
        self._count = 0
        self._now = ""
        # When the task under way began, and None once the owner has been told how it ended.
        self._began: float | None = None
        self.last_times: dict[str, float] = {}

    # ---- what the tools call ----

    def make(self, viewer: Viewer, wish: str, like: str = "", is_theirs: bool = False) -> bool:
        """Begins with a new site and shows it. False when something else has to be finished first."""
        with self._lock:
            self._count += 1
            stage = f"new-{self._count}"
            is_free = self._waiting == 0
        self._preview.stage(stage).files = {"index.html": BLANK}
        self._preview.stage(stage).tell("phase", phase="planning", text="Planning your website")
        if is_free:
            viewer.show(self._preview.address(stage), "New website")
        self._put(_Task(wish, viewer, like, is_theirs, stage=stage, is_shown=is_free))
        return is_free

    def change(self, viewer: Viewer, site: Site, wish: str) -> bool:
        """False when something else has to be finished first."""
        return self._put(_Task(wish, viewer, root=site.root))

    def take_back(self, viewer: Viewer, site: Site) -> bool:
        """Puts the site back as it was before the last change. False when there was none."""
        self._give_way()
        if not self.shelf.take_back(site.root):
            return False
        stage = self._preview.stage(site.name, site.root)
        stage.is_patient = False
        stage.look_now()
        if not stage.is_watched:
            self.show(viewer, site)
        return True

    def show(self, viewer: Viewer, site: Site) -> None:
        self._preview.stage(site.name, site.root)
        viewer.show(self._preview.address(site.name), site.title)

    def stop(self) -> bool:
        """Ends what is under way and what waits. What is on the disk stays there."""
        with self._lock:
            if not self.under_way:
                return False
            token, self._token, self._waiting = self._token, CancelToken(), 0
            self._now = ""
        token.cancel()
        return True

    @property
    def under_way(self) -> str:
        """What is being done at the moment, or ""."""
        return self._now or ("A website is about to be worked on." if self._waiting else "")

    def close(self) -> None:
        self.stop()
        self._tasks.put(None)
        self._preview.close()

    # ---- the work ----

    def _put(self, task: _Task) -> bool:
        with self._lock:
            is_first = self._waiting == 0
            self._waiting += 1
            self._tasks.put((task, self._token))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, name="site-build", daemon=True)
                self._thread.start()
        self._give_way()
        return is_first

    def _give_way(self) -> None:
        with self._lock:
            polish = self._polish
        if polish:
            polish.give_way()

    def _work(self) -> None:
        while given := self._tasks.get():
            task, token = given
            self._is_counted = True
            try:
                token.check()
                self._do(task, token)
            except Cancelled:
                log.event("site", end="stopped")
            finally:
                self._let_others_begin(token)
                self._now = ""

    def _let_others_begin(self, token: CancelToken) -> None:
        """What is still done for this task ends when the owner wants something else."""
        with self._lock:
            if self._is_counted and token is self._token:
                self._waiting -= 1
            self._is_counted = False

    def _do(self, task: _Task, token: CancelToken) -> None:
        self._began = time.monotonic()
        links = self._links
        failed = NOT_CHANGED if task.root else NOT_BUILT
        stage = self._preview.stage(task.root.name, task.root) if task.root else self._preview.stage(task.stage)
        mind = None
        web = Web(token, is_open=not links.is_trial)
        try:
            mind = links.connect()
            crew = Crew(mind, links.mode, links.meter, token)
            tools = Tools(self.shelf, self._preview, crew, web, token)
            polish = Polish(tools, self._profile, self._left, is_open=not links.is_trial)
            with self._lock:
                self._polish = polish
            with closing(polish):
                if task.root:
                    self._change(task, tools, polish)
                else:
                    self._build(task, tools, polish)
        except Cancelled:
            stage.tell("phase", phase="failed", text="Stopped")
            raise
        except (ToolFailed, SaveError, OSError) as problem:
            why = str(problem) if isinstance(problem, ToolFailed) else FAULT.en
            log.event("site", end="failed", kind=type(problem).__name__)
            stage.tell("phase", phase="failed", text=why)
            self._tell("failed", failed.filled(why=Line(why, "" if isinstance(problem, ToolFailed) else FAULT.hi)))
        except Exception:
            log.error("site")
            stage.tell("phase", phase="failed", text=FAULT.en)
            self._tell("failed", failed.filled(why=FAULT))
        finally:
            with self._lock:
                self._polish = None
            web.close()
            if mind:
                mind.close()

    def _tell(self, how: Literal["done", "failed"], line: Line, root: Path | None = None) -> None:
        """Once for each task: what goes wrong while a site is still being looked over doesn't undo that it is ready."""
        began, self._began = self._began, None
        if began is not None:
            made = (root,) if root else ()
            self._links.announce(Ending(how, time.monotonic() - began, "website", line, made=made))

    def _build(self, task: _Task, tools: Tools, polish: Polish) -> None:
        links = self._links
        self._now = "A website is being planned."
        if not task.is_shown:
            task.viewer.show(self._preview.address(task.stage), "New website")
        language = LANGUAGES.get(links.language(), "English")
        order = _order(task, language, tools, self._look_at_original(task, tools))
        build = Build(order, task.stage, tools, polish.warm_up)
        self.last_times = build.times
        draft = build.run()
        root = build.root
        assert root
        name = draft.plan.name
        stage = self._preview.stage(build.root.name)
        self._now = f"{name} is written and is being looked over."
        self._let_others_begin(tools.token)
        stage.tell("phase", phase="checking", text="Looking it over")

        def on_judged() -> None:
            build.note("ready")
            stage.tell("phase", phase="ready", text=f"{name} is ready")
            self._announce_ready(name, root, draft.plan.ready, task, was_seen=order.original is not None)

        site = Finished(draft, build.root, build.common, build.names_to_avoid, order.original, order.is_theirs)
        polish.look_over(site, on_judged)

    def _look_at_original(self, task: _Task, tools: Tools) -> Original | None:
        """What the site looks like that this one is to look like, if it lets itself be looked at."""
        if self._links.is_trial or not is_address(task.like):
            return None
        stage = self._preview.stage(task.stage)
        name = name_of(task.like)
        stage.tell("phase", phase="planning", text=f"Looking at {name}")
        with closing(Hidden(self._visitor, tools.token)) as hidden:
            browser = hidden.take()
            if not browser:
                return None
            return study(
                task.like, browser, task.is_theirs, lambda text: stage.tell("phase", phase="planning", text=text)
            )

    def _announce_ready(self, name: str, root: Path, what: dict[str, str], task: _Task, was_seen: bool) -> None:
        line = READY.filled(name=name, what=Line(what.get("en", ""), what.get("hi", "")))
        if task.like and not task.is_theirs:
            own = LOOKS_LIKE if was_seen else ITS_OWN
            for more in (own, NOT_SEEN) if is_address(task.like) and not was_seen else (own,):
                also = more.filled(like=name_of(task.like))
                line = Line(f"{line.en} {also.en}", f"{line.hi} {also.hi}")
        self._tell("done", line, root)

    def _change(self, task: _Task, tools: Tools, polish: Polish) -> None:
        assert task.root
        links = self._links
        stage = self._preview.stage(task.root.name, task.root)
        # The owner waits for it, so the page doesn't.
        stage.is_patient = False
        change = Change(task.wish, LANGUAGES.get(links.language(), "English"), task.root, stage, tools)
        self._now = f"{change.draft.plan.name} is being changed."
        if not stage.is_watched:
            task.viewer.show(self._preview.address(task.root.name), change.draft.plan.name)
        change.run()
        said = change.say
        stage.tell("phase", phase="ready", text=said or "Changed")
        self._tell("done", Line(said, said) if said else CHANGED, task.root)
        self._let_others_begin(tools.token)
        site = Finished(change.draft, change.root, change.common, tuple(change.notes.others))
        polish.look_after(site, change.is_large)


def _order(task: _Task, language: str, tools: Tools, original: Original | None) -> Order:
    """The task with what can be learned from the site that it names."""
    like = "" if task.is_theirs else name_of(task.like)
    if original:
        pictures = _their_pictures(task.like, original, tools) if task.is_theirs else ()
        has_logo = any(picture.key == LOGO for picture in pictures)
        seen = prompts.original_message(original.measures(), original.words(), task.is_theirs, has_logo)
        seen = f"{seen}\n\n{told(list(pictures), task.like)}".strip()
        return Order(task.wish, like, language, seen, pictures, original, task.is_theirs)
    if not task.is_theirs:
        return Order(task.wish, like, language, looked_at(task.like, False, tools))
    if not is_address(task.like):
        return Order(task.wish, "", language)
    with ThreadPoolExecutor(1, "site-taken") as pool:
        taking = pool.submit(taken_from, task.like, tools.web)
        seen = looked_at(task.like, True, tools)
        pictures = tuple(taking.result())
    return Order(task.wish, "", language, f"{seen}\n\n{told(list(pictures), task.like)}".strip(), pictures)


def _their_pictures(address: str, original: Original, tools: Tools) -> tuple[Taken, ...]:
    logo = (Taken(LOGO, "their logo", False, original.logo),) if original.logo else ()
    return (*logo, *taken_from(address, tools.web, original.pictures))
