"""The colours of the window: twelve looks that only change when the owner says so, and in every one of them everything can be read."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import desk_data
from desk_data import usual
from devtools import HeadlessEdge, Page
from helpers import contents, wait_until
from jarvis.desk.looks import LOOKS
from jarvis.ui import bridge
from page_tools import card, conversation, hold, long_card, new_page, prepare, send, settle, show, state
from test_desk_page import choices, click, desk, desktop, pop                                                             # noqa: F401
from test_desk_page import calls as all_calls
from test_page import CONTRAST
from test_page_use import live, page                                                                                      # noqa: F401

pytestmark = pytest.mark.window

UI = Path(bridge.__file__).parent
WORDS = {"blue": "Arc blue", "cyan": "Reactor cyan", "orange": "Neon orange", "green": "Matrix green", "violet": "Plasma violet", "pink": "Laser pink", "gold": "Solar gold",
         "red": "Mark red", "ice": "Ice white", "lime": "Volt lime", "indigo": "Deep indigo", "aurora": "Aurora"}
LOOK = "document.documentElement.dataset.look"
# The quiet blue that the window has until the owner chooses a colour. The name of the look from Python is there all the same.
OWN_BLUE = [76, 141, 255]
KEEPS = "document.querySelector('#pop-body .check input').checked"


OF_LOOK = """name => { const probe = document.createElement("i"); probe.style.color = `var(${name})`; document.body.append(probe);
  const colour = getComputedStyle(probe).color; probe.remove(); return colour.match(/\\d+/g).map(Number); }"""


def calls(page: Page) -> list[list[Any]]:                                                                                 # noqa: F811
    """What the page has asked for since the last time, without the pictures of the apps."""
    return [call for call in all_calls(page) if call[:2] != ["desk", "icons"]]


def test_the_three_files_name_the_same_looks() -> None:
    """Python chooses the first one of a start, the page the next ones, and the style sheet has their colours."""
    script = (UI / "looks.js").read_text(encoding="utf-8")
    names = re.findall(r'(\w+): "([^"]+)"', script[script.index("const LOOKS = {"):script.index("};")])
    # Two colours, written out in full, because looks.js reads them for what it draws itself
    colours = re.findall(r'^\[data-look="(\w+)"\] \{ --neon: #[0-9A-F]{6}; --spark: #[0-9A-F]{6};', (UI / "page.css").read_text(encoding="utf-8"), re.MULTILINE)
    assert [name for name, _ in names] == colours == list(LOOKS) and dict(names) == WORDS


@pytest.mark.parametrize("look", LOOKS)
def test_a_start_with_these_colours(look: str) -> None:
    """The page comes with them, so that nobody sees others for a moment."""
    assert f'<html lang="en" data-look="{look}">' in bridge.build_page(look)
    assert f'<html lang="en" data-look="{look}" data-own>' in bridge.build_page(look, look_stays=True)


# A second of the page's clock is over after a hundredth of one. Whatever moves keeps its time. What the page tells Python about its colours is written down with
# the second in which it was, and every change that is seen, too.
QUICK = """
window.second = 0; window.told = []; window.seen = [];
const later = window.setTimeout;
window.setTimeout = (job, time, ...more) => {
  if (job.name !== "tick") return later(job, time, ...more);
  window.second++;
  return later(job, time / 100, ...more);
};
window.toPython = text => { const [, [what, name]] = JSON.parse(text); if (what === "look") window.told.push([window.second, name]); };
new MutationObserver(() => window.seen.push(document.documentElement.dataset.look)).observe(document, {subtree: true, attributes: true, attributeFilter: ["data-look"]});
"""


@pytest.fixture
def quick(edge: HeadlessEdge, tmp_path: Path) -> Any:
    """A page in which time runs, and nothing moves, because a hundred seconds of movement in one would be too much for the PC."""
    made = new_page(edge)
    made.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
    made.call("Page.addScriptToEvaluateOnNewDocument", source=QUICK)
    show(made, tmp_path, look="gold")
    send(made, state("idle"))
    yield made
    errors = made.errors()
    made.close()
    assert errors == []


def pass_time(page: Page, seconds: int) -> int:                                                                           # noqa: F811
    """Until the page's clock has gone on by so many seconds. Gives back how often the colours have changed meanwhile."""
    before = page.run("window.told.length")
    page.wait(f"window.second >= {page.run('window.second') + seconds}", seconds=100)
    return page.run("window.told.length") - before


@pytest.mark.parametrize("during", ["nothing", "card", "countdown", "hidden"])
def test_the_colours_never_change_by_themselves(quick: Page, during: str) -> None:
    """The window keeps its quiet blue, whatever Python has chosen for the start, and nobody is told of a change that wasn't there."""
    if during == "card":
        send(quick, state("approval"), card())
    if during == "countdown":
        send(quick, {"type": "countdown", "text": "Shutting down", "seconds": 30, "at": ""})
    if during == "hidden":
        quick.run('Object.defineProperty(document, "hidden", {get: () => true, configurable: true})')
        assert pass_time(quick, 130) == 0
        quick.run("delete document.hidden")
    assert pass_time(quick, 300) == 0
    assert quick.run("window.told") == [] and set(quick.run("window.seen")) <= {"gold"} and quick.run(LOOK) == "gold"
    assert quick.run(OF_LOOK, "--neon") == OWN_BLUE


def test_keep_this_colour(quick: Page) -> None:
    assert calls(quick) == [["ready"]]
    click(quick, "#colours")
    assert pop(quick) == "Colours" and quick.run(KEEPS) is False
    assert quick.run("""document.querySelector('#pop-body [aria-pressed="true"]').dataset.look""") == "blue", "what is seen, and not what Python has chosen"
    click(quick, "#pop-body .check input")
    assert calls(quick) == desk("look", "blue") + desk("look_stays", True), "what is seen is what stays"
    assert pass_time(quick, 300) == 0 and quick.run(LOOK) == "blue" and quick.run(OF_LOOK, "--neon") == OWN_BLUE
    # A box to tick takes no letters, so they are meant for the conversation.
    quick.key("h")
    assert quick.run("document.activeElement.id") == "input"
    # The words beside it do the same as the box.
    click(quick, "#pop-body .check span")
    assert calls(quick) == desk("look_stays", False)
    assert pass_time(quick, 300) == 0 and quick.run(LOOK) == "blue", "it stays until the next start all the same"


def test_a_click_chooses_at_once(desktop: Page) -> None:                                                                  # noqa: F811
    """All twelve stand there in their own colours. The list stays open, so that the owner can try one after another."""
    click(desktop, "#colours")
    # Each has a square of its colour above its name. The square is painted, so it is read from there.
    rows = desktop.run("""[...document.querySelectorAll('#pop-body .looks button')].map(b => { const s = getComputedStyle(b);
      return [b.dataset.look, b.textContent, s.backgroundImage.match(/\\d+/g).slice(0, 3).map(Number), parseFloat(s.backgroundSize)]; })""")
    assert {name: words for name, words, *_ in rows} == WORDS and len({tuple(colour) for *_, colour, _ in rows}) == 12 and all(wide >= 12 for *_, wide in rows), rows
    squares = {name: colour for name, _, colour, _ in rows}
    chosen = """[...document.querySelectorAll('#pop-body .looks [aria-pressed="true"]')].map(b => b.dataset.look)"""
    assert desktop.run(chosen) == ["blue"] and desktop.run(KEEPS) is True
    for name in [*LOOKS[1:], "blue"]:
        # For one picture, about 15 ms, the browser takes no clicks, because it is making a copy of the old colours.
        desktop.wait("document.elementFromPoint(innerWidth / 2, innerHeight / 2) !== document.documentElement", seconds=2)
        click(desktop, f"#pop-body [data-look={name}]")
        desktop.wait(f"{LOOK} === '{name}'", seconds=1)
        assert desktop.run(chosen) == [name] and calls(desktop) == desk("look", name) and pop(desktop) == "Colours"
        assert desktop.run(OF_LOOK, "--neon") == squares[name], "the window takes the very colour of the square"
    # The keyboard does the same, and the one that is there already changes nothing.
    desktop.run("document.querySelector('#pop-body [data-look=red]').focus()")
    desktop.key("Enter")
    desktop.wait(f"{LOOK} === 'red'", seconds=1)
    assert desktop.run("document.activeElement.dataset.look") == "red" and calls(desktop) == desk("look", "red")


def test_a_look_from_outside(desktop: Page) -> None:                                                                      # noqa: F811
    """By voice, for example. The page doesn't tell Python what it has just heard from there."""
    send(desktop, choices(look="orange", look_stays=False))
    desktop.wait(f"{LOOK} === 'orange'", seconds=1)
    click(desktop, "#colours")
    assert desktop.run(KEEPS) is False
    send(desktop, choices(look="lime", look_stays=True))
    desktop.wait(f"{LOOK} === 'lime'", seconds=1)
    assert desktop.run(KEEPS) is True and desktop.run("""document.querySelector('#pop-body [aria-pressed="true"]').dataset.look""") == "lime"
    send(desktop, choices(look="nobody knows this one"))
    send(desktop, {name: value for name, value in choices().items() if name != "look"})
    settle(desktop, 0.3)
    assert desktop.run(LOOK) == "lime" and calls(desktop) == []


def test_what_is_painted_changes_too(desktop: Page) -> None:                                                              # noqa: F811
    """The bars of the voice, the lines under processor and battery, and the pictures of the apps, whose filter has to be told."""
    send(desktop, state("listening"))
    tint = "[...document.querySelectorAll('#tint [tableValues]')].map(e => e.getAttribute('tableValues'))"
    first = "([place, part]) => getComputedStyle(document.querySelector(place), part).backgroundImage.match(/rgb\\([^)]*/)[0].match(/\\d+/g).map(Number)"
    seen = set()
    for name in ("red", "lime", "blue"):
        send(desktop, choices(look=name))
        desktop.wait(f"{LOOK} === '{name}'", seconds=1)
        send(desktop, *usual()[:1])
        hold(desktop, 20)
        settle(desktop, 0.3)
        neon = desktop.run(OF_LOOK, "--neon")
        bars = desktop.run("[...document.querySelectorAll('#wave i')].map(e => getComputedStyle(e).backgroundColor.match(/\\d+/g).map(Number))")
        assert bars == [neon] * 5, name
        for place, part in (("#cpu i", ""), ("#energy", "::after")):
            assert desktop.run(first, [place, part]) == neon, (name, place)
        seen.add((tuple(neon), *desktop.run(tint)))
    assert len({neon for neon, *_ in seen}) == len({tuple(tables) for _, *tables in seen}) == 3
    # A canvas has to be told its colours, and CONTRAST can't read one. None of them is shown any more.
    assert desktop.run("[...document.querySelectorAll('canvas')].filter(e => e.checkVisibility()).length") == 0


# CONTRAST of test_page.py, for a window in which the edge of a button is only an ornament. The words of a button still need 4.5 : 1, and its picture, which nobody
# has looked at before, needs 3 : 1. A button with neither needs its edge. The edges of what one fills in or chooses still need 3 : 1, now with the lists to
# choose from. They come back by themselves, as "fields".
FIELDS_AND_BUTTONS = """    if (e.matches("button, input, textarea, select") && !e.disabled && !e.closest(".waits")) {
      const s = getComputedStyle(e), hasEdge = parseFloat(s.borderTopWidth) && s.borderTopStyle !== "none" && parse(s.borderTopColor)[3] > 0;
      const edge = () => judge(e, s.borderTopColor, behind(e.parentElement), 3, `the border of ${e.id || e.textContent || e.placeholder || e.type}`);
      const pictures = e.matches("button") ? [...e.querySelectorAll("svg")].filter(shown) : [], before = bad.length;
      for (const picture of pictures) judge(picture, getComputedStyle(picture).color, behind(e), 3, `the picture of ${e.id || e.title || e.ariaLabel || e.textContent}`);
      if (hasEdge && !e.matches("button")) { edge(); fields.push(...bad.splice(before)); }
      else if (hasEdge && !pictures.length && !e.innerText.trim()) edge();
    }
  }
  return {bad: [...new Set(bad)], fields: [...new Set(fields)], looked};
})()"""
assert CONTRAST.count("const bad = [];") == CONTRAST.count('    if (e.matches("button, input, textarea")') == 1
CALM_CONTRAST = CONTRAST[:CONTRAST.index('    if (e.matches("button, input, textarea")')].replace("const bad = [];", "const bad = [], fields = [];") + FIELDS_AND_BUTTONS

SETTINGS = {"type": "settings", "open": True, "claude": "on", "elevenlabs": "trouble", "whatsapp": "unknown", "whatsapp_note": "Jarvis looks when it needs it.", "can_open_voice": True,
            "language": "English", "wake_threshold": 0.3, "can_choose_model": True, "effort": "medium", "briefing": True, "warnings": False, "starts_with_windows": False, "keep_talks": True,
            "facts": [{"id": "m1", "text": "Likes tea."}], "message": "Something to read."}
ALL_APPS = "[...document.querySelectorAll('#favourites button')].find(e => e.textContent.includes('All apps')).click()"
# Each scene with the words that are only there when it is really open. The old buttons of some of them are hidden now, so a scene could look at nothing.
CALM_SCENES = {"full": "", "bare": "", "large": "", "talk": "Try again", "card": "Run the new version?", "launcher": "Visual Studio Code", "folders": "", "windows": "", "day": "", "reminder": "",
               "city": "Weather for", "programs": "What is using this PC", "week": "New Delhi, partly cloudy", "topics": "", "looks": "Plasma violet", "connections": "Not working",
               "voice": "Language you talk in", "model": "What each model costs", "general": "Likes tea."}


def open_scene(page: Page, scene: str) -> None:                                                                           # noqa: F811
    """One of CALM_SCENES, opened with a button that the calm window has."""
    if scene in ("talk", "card"):
        send(page, *usual(), *[e for e in conversation() if e["type"] not in ("agents", "countdown")], state("idle" if scene == "talk" else "approval"))
        if scene == "card":
            send(page, long_card())
    else:
        prepare(page, scene if scene in ("bare", "large", "city", "programs", "week", "looks") else "full")
    tab = {"launcher": "programs", "folders": "folders", "windows": "settings"}.get(scene)
    if tab:
        page.run(ALL_APPS)
        send(page, desk_data.apps())
        page.run("tab => document.querySelector(`#launcher-tabs [data-tab=${tab}]`).click()", tab)
        assert page.run("document.getElementById('launcher').checkVisibility()")
    if scene in ("day", "reminder"):
        click(page, "#date" if scene == "day" else "#remind")
    if scene in ("connections", "voice", "model", "general", "topics"):
        send(page, SETTINGS)
        page.run("part => document.querySelector(`#settings-tabs [data-part=${part}]`).click()", "general" if scene == "topics" else scene)
        assert page.run("document.getElementById('settings-panel').checkVisibility()")
    if scene == "general":
        page.run("document.getElementById('facts').open = true")
    if scene == "topics":
        page.run("document.getElementById('settings-news').click()")
        send(page, {"type": "settings", "open": False})
    if scene in ("day", "reminder", "topics", "city", "programs", "week", "looks"):
        assert pop(page), f"{scene} isn't open"
    # A colour that is still on its way to the next one would be neither of the two.
    page.run("document.head.append(Object.assign(document.createElement('style'), {textContent: '*, ::before, ::after { transition: none !important; }'}))")
    settle(page, 0.4)
    assert CALM_SCENES[scene] in page.run("document.body.innerText"), f"{scene} isn't there"


def wear(page: Page, look: str) -> None:                                                                                  # noqa: F811
    """As if the owner had chosen it. Without data-own the window would stay blue, whatever the look is called."""
    page.run("look => { document.documentElement.toggleAttribute('data-own', true); document.documentElement.dataset.look = look; }", look)


@pytest.mark.parametrize("scene", CALM_SCENES)
def test_everything_can_be_read_in_every_look(edge: HeadlessEdge, tmp_path: Path, scene: str) -> None:
    page = new_page(edge)                                                                                                 # noqa: F811
    show(page, tmp_path)
    open_scene(page, scene)
    hard: dict[str, list[str]] = {}
    neons = set()
    for name in LOOKS:
        wear(page, name)
        neons.add(tuple(page.run(OF_LOOK, "--neon")))
        found = page.run(CALM_CONTRAST)
        # In the large view there is the conversation and nothing beside it.
        assert found["looked"] > (20 if scene == "large" else 40)
        if found["bad"] or found["fields"]:
            hard[name] = found["bad"] + found["fields"]
    assert hard == {} and len(neons) == 12 and page.errors() == []
    page.close()


# What the calm window once had too faint
@pytest.mark.parametrize("scene", ["talk", "city"])
def test_violet_words_can_be_read(page: Page, scene: str) -> None:                                                        # noqa: F811
    open_scene(page, scene)
    wear(page, "violet")
    assert page.run(CALM_CONTRAST)["bad"] == []


def test_the_stars_can_be_seen(page: Page) -> None:                                                                       # noqa: F811
    open_scene(page, "launcher")
    assert page.run("[...document.querySelectorAll('.star[aria-pressed=false] svg')].filter(e => e.checkVisibility()).length") > 0
    assert page.run(CALM_CONTRAST)["bad"] == []


@pytest.mark.parametrize("scene", ["city", "day", "voice"])
def test_the_edge_of_a_field_can_be_seen(page: Page, scene: str) -> None:                                                 # noqa: F811
    open_scene(page, scene)
    assert page.run(CALM_CONTRAST)["fields"] == []


# What is drawn and isn't a button: the bars of the voice, and the lines that say how busy the PC is, against the rest of the line
DRAWN = r"""(() => {
  const light = c => { const v = c.map(x => (x /= 255) <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
  const contrast = (a, b) => { const [x, y] = [light(a), light(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const numbers = text => text.match(/rgb\([^)]*\)/g).map(c => c.match(/\d+/g).map(Number));
  const sheet = numbers(getComputedStyle(document.getElementById("system")).backgroundColor)[0], found = [];
  for (const bar of document.querySelectorAll("#wave i")) found.push(["the voice", contrast(numbers(getComputedStyle(bar).backgroundColor)[0], sheet)]);
  for (const [place, part] of [["#cpu i", ""], ["#ram i", ""], ["#energy", "::after"]]) {
    const colours = numbers(getComputedStyle(document.querySelector(place), part).backgroundImage);
    found.push([place, Math.min(contrast(colours[0], colours.at(-1)), contrast(colours[0], sheet))]);
  }
  return {bad: found.filter(([, value]) => value < 3), looked: found.length};
})()"""


def test_what_is_drawn_can_be_seen_in_every_look(desktop: Page) -> None:                                                  # noqa: F811
    hard = {}
    for name in LOOKS:
        wear(desktop, name)
        settle(desktop, 0.3)
        found = desktop.run(DRAWN)
        assert found["looked"] == 8
        if found["bad"]:
            hard[name] = found["bad"]
    assert hard == {}


def test_the_colours_with_jarvis_behind_them(live: Callable[..., Any]) -> None:                                           # noqa: F811
    """What the owner clicks is kept for the next start, and what they say to Jarvis is seen at once."""
    p = live(settings={})
    page, j = p.page, p.jarvis                                                                                            # noqa: F811
    page.wait('document.body.dataset.state === "idle"', seconds=60)
    kept = lambda: json.loads(contents(j.paths.data / "desk.json")) if (j.paths.data / "desk.json").exists() else {}
    click(page, "#colours")
    click(page, "#pop-body [data-look=green]")
    wait_until(lambda: kept().get("look") == "green", 5, "the look in the file")
    # While the browser takes its picture of the old colours, for a few hundredths of a second, nothing can be clicked.
    page.wait(f"{LOOK} === 'green'")
    settle(page, 0.3)
    click(page, "#pop-body .check input")
    wait_until(lambda: kept().get("look_stays") is True, 5, "that it stays")
    turn = j.ask('call colours {"colour": "red", "then": "change"}')
    page.wait(f"{LOOK} === 'red' && !{KEEPS}")
    assert turn.problems == [] and (kept()["look"], kept()["look_stays"]) == ("red", False)
