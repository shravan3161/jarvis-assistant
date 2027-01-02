"""Playing a song in the Spotify app: its own link opens the search, and one press on the right button does the rest."""

from __future__ import annotations

import time
import uuid
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from jarvis import log
from jarvis.brain.tool import tool
from jarvis.cancel import Cancelled
from jarvis.errors import ToolFailed
from jarvis.matching import plain
from jarvis.pc.base import PcProblem
from jarvis.pc.beside import OPENING_SECONDS, of_app, present_beside_jarvis
from jarvis.safety.untrusted import untrusted
from jarvis.tools.apps import share_of

if TYPE_CHECKING:
    from collections.abc import Iterable

    from jarvis.hands.link import Control
    from jarvis.hands.steps import Steps
    from jarvis.tools.registry import Services

APP = "Spotify"
LONGEST_NAME = 200
# How long the results may take. Spotify can lose the link while it starts, so it gets it once more after the first time.
FIRST_SECONDS, RESULT_SECONDS = 3.0, 6.0
STARTS_SECONDS = 4.0
LOOK_EVERY = 0.2

NOT_THERE = "Spotify isn't installed on this PC. Its web page is https://open.spotify.com/search."
NO_WINDOW = "Started Spotify with the search for it, but its window hasn't appeared yet."
NO_HANDS = "The search for it is open in Spotify, but Jarvis can't press anything there right now."
NOT_FOUND = (
    "The search for it is open in Spotify, but no play button there has just these names. Nothing was played. Go on from "
    "there with use_app, without opening Spotify again."
)
NOT_PRESSED = "The search for it is open in Spotify, but pressing play didn't work: {why}"
PLAYS = "Spotify is playing it now."
PLAYED_ALREADY = "Spotify was playing it already."
UNSURE = "Pressed play for it in Spotify, but Windows doesn't say that it is playing. It may have started all the same."
PLAYS_OTHER = "Pressed play for it in Spotify, but Windows says that this is playing, which can be an advertisement:"


def tools(s: Services) -> list[Any]:
    @tool
    def play_on_spotify(song: str, artist: str = "") -> str:
        """Play a certain song in the Spotify app. It opens Spotify by itself, searches, presses play and checks what is playing, all within seconds, so don't call open_app or use_app before it. To pause, go on or skip use media_key.

        Args:
            song: The title of the song only, with the spelling put right if you know it.
            artist: Who it is by. Leave it out only if nobody knows.
        """
        if not plain(song):
            raise ToolFailed("Which song? The title is missing.")
        if max(len(song), len(artist)) > LONGEST_NAME:
            raise ToolFailed("That is too long for the title of a song.")
        if not any(plain(app.name).startswith(plain(APP)) for app in s.apps.find(APP, s.pc)):
            raise ToolFailed(NOT_THERE)
        link = f"spotify:search:{quote(f'{song} {artist}'.strip(), safe='')}"
        s.token.check()
        if s.worker is None:
            _open(s, link)
            raise ToolFailed(NO_HANDS)

        def work(steps: Steps) -> str:
            # The helper is starting already, so the two don't have to wait for each other.
            began = time.monotonic()
            _open(s, link)
            steps.start()
            log.event("spotify", part="ready", seconds=time.monotonic() - began)
            return _press_play(s, steps, link, song, artist)

        return s.worker.do(APP, f'Play "{song}"' + (f" by {artist}" if artist else ""), s, work)

    return [play_on_spotify]


def _open(s: Services, link: str) -> None:
    share = share_of(s)
    try:
        s.pc.open_in_windows(link)
    except PcProblem as problem:
        raise ToolFailed(str(problem)) from problem
    s.apps.opened_at = time.monotonic()
    if present_beside_jarvis(s.pc, share, s.token, of_app(APP), OPENING_SECONDS).how == "missing":
        raise ToolFailed(NO_WINDOW)


def _press_play(s: Services, steps: Steps, link: str, song: str, artist: str) -> str:
    def wanted(controls: Iterable[Control]) -> Control | None:
        return button_for(controls, song, artist)

    began = time.monotonic()
    button = steps.find(wanted, FIRST_SECONDS, LOOK_EVERY)
    if button is None:
        s.pc.open_in_windows(link)
        button = steps.find(wanted, RESULT_SECONDS, LOOK_EVERY)
    log.event("spotify", part="found", kind=button.kind if button else "none", seconds=time.monotonic() - began)
    if button is None:
        raise ToolFailed(NOT_FOUND)
    if plain(button.name).startswith("pause"):
        return PLAYED_ALREADY
    call = {"id": f"play-{uuid.uuid4().hex}", "name": "press"}
    # Windows says what is playing, so the window needn't be read again.
    steps.is_last = True
    said, works = steps.run(call | {"input": {"number": button.number, "does": "open", "shows": []}})
    if not works:
        raise ToolFailed(NOT_PRESSED.format(why=said))
    return _what_plays(s, song)


def button_for(controls: Iterable[Control], song: str, artist: str) -> Control | None:
    """The one called "Play {song} by {artist}", or "Pause ..." if it is playing. Of several, the one that says least
    besides, because the others are remixes and live versions.

    The row of a song can have the same name as the button in it, but pressing the row only selects it. So the button in
    the row is taken, whatever it is called besides "Play"."""
    controls = list(controls)
    names = {*plain(song).split(), *plain(artist).split()}
    found = []
    for control in controls:
        does, *words = plain(control.name).split() or [""]
        if does in ("play", "pause") and names <= set(words) and "press" in control.can:
            found.append((len(words), control))
    if not found:
        return None
    best = min(found, key=lambda each: (each[0], each[1].kind != "button"))[1]
    return best if best.kind == "button" else _button_in(best, controls) or best


def _button_in(row: Control, controls: list[Control]) -> Control | None:
    """The controls come in the order of the window, so what is in a row stands right behind it, and deeper."""
    for control in controls[controls.index(row) + 1 :]:
        if control.depth <= row.depth:
            return None
        if control.kind == "button" and "press" in control.can and plain(control.name).split()[:1] in (["play"], ["pause"]):
            return control
    return None


def _what_plays(s: Services, song: str) -> str:
    """Asks Windows, until it names the song or the time is up."""
    if s.desk is None:
        return UNSURE
    until = time.monotonic() + STARTS_SECONDS
    names = set(plain(song).split())
    while True:
        s.token.check()
        try:
            now = s.desk.playing()
        except Cancelled:
            raise
        except Exception:
            # The song may be playing all the same.
            log.error("playing")
            return UNSURE
        if now["on"] and names <= set(plain(now["title"]).split()):
            return f"{PLAYS}\n{_told(now)}"
        if time.monotonic() >= until:
            return f"{PLAYS_OTHER}\n{_told(now)}" if now["on"] and now["title"] else UNSURE
        s.token.wait(LOOK_EVERY)


def _told(now: dict[str, Any]) -> str:
    by = f"\nBy: {now['artist']}" if now["artist"] else ""
    return untrusted("the app that plays it", f"Title: {now['title']}{by}")
