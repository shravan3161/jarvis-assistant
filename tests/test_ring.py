"""The glass orb as a button, in the page: what a click, its key and a card do, and how its light moves (SPEC 7.3 and 8.7). Needs a browser.

It stands where the ring of the old window was, and does the same. The ring itself is gone, and so is everything that was drawn around it."""
from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from devtools import HeadlessEdge
from page_tools import card, hold, new_page, send, settle, show, state, taken

# Longer than the time in which a second click counts for nothing
LATER = 0.8


@pytest.fixture(scope="module")
def edge(tmp_path_factory: pytest.TempPathFactory) -> Iterator[HeadlessEdge]:
    browser = HeadlessEdge(tmp_path_factory.mktemp("edge"), "--disable-3d-apis")
    yield browser
    browser.close()


@pytest.fixture
def page(edge: HeadlessEdge, tmp_path: Path) -> Iterator[Any]:
    one = new_page(edge)
    show(one, tmp_path)
    send(one, {"type": "mic", "state": "on"}, state("idle"))
    yield one
    one.close()


# In both, at is the time that the browser is told. On a busy PC it hears of a click much later.

def click(page: Any, *at: float) -> None:
    x, y = page.run('(() => { const r = document.getElementById("orb").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()')
    for number, moment in enumerate(at or (time.time(),), start=1):
        for kind in ("mousePressed", "mouseReleased"):
            page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=number, timestamp=moment)
    settle(page)


def press(page: Any, key: str, code: str, number: int, *, ctrl: bool = False, repeat: bool = False, text: str = "", at: float = 0) -> None:
    pressed = {"key": key, "code": code, "windowsVirtualKeyCode": number, "modifiers": 2 if ctrl else 0, "timestamp": at or time.time()}
    page.call("Input.dispatchKeyEvent", type="keyDown", autoRepeat=repeat, **pressed, **({"text": text} if text else {}))
    if not repeat:
        page.call("Input.dispatchKeyEvent", type="keyUp", **pressed)
    settle(page)


def test_a_click_and_a_double_click(page: Any) -> None:
    click(page)
    assert taken(page, "talk") == [[]]
    settle(page, LATER)
    now = time.time()
    click(page, now, now + 0.2)
    assert len(taken(page, "talk")) == 2


def test_a_second_click_that_comes_too_soon(page: Any) -> None:
    """It would end the sentence that the first one has begun. Windows doesn't take every quick pair for a double click."""
    now = time.time()
    for after in (0, 0.2, 0.4):
        click(page, now + after)
        press(page, " ", "Space", 32, ctrl=True, at=now + after + 0.1)
    assert taken(page, "talk") == [[]]
    settle(page, LATER)
    click(page)
    assert len(taken(page, "talk")) == 2


def test_the_keys(page: Any) -> None:
    page.run('document.getElementById("input").focus()')
    press(page, " ", "Space", 32, ctrl=True)
    assert len(taken(page, "talk")) == 1 and page.run('document.getElementById("input").value') == ""
    press(page, " ", "Space", 32, ctrl=True, repeat=True)
    assert len(taken(page, "talk")) == 1
    press(page, " ", "Space", 32, text=" ")
    assert len(taken(page, "talk")) == 1 and page.run('document.getElementById("input").value') == " "
    settle(page, LATER)
    page.run('document.getElementById("orb").focus()')
    press(page, "Enter", "Enter", 13, text="\r")
    assert len(taken(page, "talk")) == 2


def test_no_card_locks_it(page: Any) -> None:
    """Every card can be answered aloud."""
    send(page, state("approval"), card("c1"))
    assert page.run('document.getElementById("orb").disabled') is False
    settle(page, LATER)
    click(page)
    assert len(taken(page, "talk")) == 1
    settle(page, LATER)
    press(page, " ", "Space", 32, ctrl=True)
    assert len(taken(page, "talk")) == 2


def test_the_click_that_brings_the_window_to_the_front(page: Any) -> None:
    send(page, state("thinking"))
    now = time.time()
    page.run('window.dispatchEvent(new Event("focus"))')
    click(page, now + 0.1)
    assert taken(page, "talk") == []
    settle(page, 0.6)
    click(page)
    assert len(taken(page, "talk")) == 1
    send(page, state("speaking"))
    page.run('window.dispatchEvent(new Event("focus"))')
    settle(page, LATER)
    click(page)
    assert len(taken(page, "talk")) == 2


def test_its_name_and_its_place(page: Any) -> None:
    names = page.run('(() => { const r = document.getElementById("orb"); return [r.getAttribute("aria-label"), r.title, r.type, r.textContent]; })()')
    assert names == ["Talk to Jarvis", "Click and talk (Ctrl+Space)", "button", ""], "the bars say nothing of their own"
    place = page.run("""(() => { const box = e => document.getElementById(e).getBoundingClientRect(), [wave, bar, mic] = ["orb", "bar", "mic"].map(box);
      return [wave.left >= bar.left && wave.right <= mic.left && wave.top >= bar.top && wave.bottom <= bar.bottom, Math.min(wave.width, wave.height) >= 32]; })()""")
    assert place == [True, True], "first in the bar, whole, and large enough to hit"
    assert page.run('["ring", "stage", "space"].filter(id => document.getElementById(id))') == [], "nothing is left of the ring"


# How far the light of the orb reaches up and down from its middle, on the whole: 0 is a line, 1 the edge of the glass.
# Measured while the bands drift: at most .15 at rest, .18 to .22 with a soft voice, and .28 to .35 with a loud one.
REACH = """(() => {
  const canvas = document.querySelector("#orb canvas"), {width, height} = canvas;
  const points = canvas.getContext("2d").getImageData(0, 0, width, height).data;
  let [all, far] = [0, 0];
  for (let n = 0; n < width * height; n++) {
    const light = points[n * 4 + 3];
    all += light;
    far += light * Math.abs(Math.floor(n / width) + .5 - height / 2);
  }
  return all && far / all / (height / 2);
})()"""
PICTURE = 'document.querySelector("#orb canvas").toDataURL()'
STANDS_STILL = f"new Promise(done => {{ const before = {PICTURE}; setTimeout(() => done({PICTURE} === before), 300); }})"


def test_its_bars_move_with_the_voice(page: Any) -> None:
    """The bands of light in the glass stand still until somebody speaks, show how loud it is, and come to rest again."""
    page.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}])
    page.wait(STANDS_STILL, seconds=12)
    at_rest = page.run(PICTURE)
    assert 0 < page.run(REACH) < 0.16, "its light is there at rest too"
    hold(page, 16, [80] * 22)
    settle(page, 0.3)
    assert page.run(PICTURE) == at_rest, "nobody is listening yet"
    hold(page, 0)
    send(page, state("listening"))
    hold(page, 16, [80] * 22)
    page.wait(f"{REACH} > .26", seconds=5)
    assert page.run(STANDS_STILL) is False, "the bands drift"
    hold(page, 16, [20] * 22)
    page.wait(f"{REACH} < .24", seconds=5)
    assert page.run(REACH) > 0.16, "a soft voice can be seen too"
    hold(page, 0)
    send(page, state("idle"))
    page.wait(f"{REACH} < .16", seconds=12)
    page.wait(STANDS_STILL, seconds=12)