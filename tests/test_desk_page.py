"""What stands around the conversation, in the page: every button does what it says, every gauge shows its number, and all of it with a running App too."""
from __future__ import annotations

import json
import re
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import desk_data
from desk_data import GB, ICON, gauges, headlines, picture, reminder, usb, usual, weather
from devtools import HeadlessEdge, Page
from helpers import contents, wait_until
from jarvis.desk import desk as desks
from jarvis.desk import news
from jarvis.desk.weather import City
from jarvis.pc.dry_run import DryRunPc
from jarvis.ui import bridge
from jarvis.ui.bridge import PARTS
from page_tools import SIZES, card, new_page, send, settle, show, state
from test_page_use import live, page, press, shown, text_of                                                              # noqa: F401

pytestmark = pytest.mark.window

TODAY = datetime.now()


def is_known(given: list[Any]) -> bool:
    """Whether Python would do anything with a call. It is only asked, nothing is done."""
    desk = desks.Desk.__new__(desks.Desk)
    desk._pc, desk._cities, desk._typed = object.__new__(DryRunPc), [City(str(n), "", 0.0, 0.0) for n in range(3)], deque()
    desk.minimise_window = desk.close_window = lambda: None
    return desk._what_to_do(tuple(given)) is not None


def test_no_name_is_taken_twice() -> None:
    """All scripts of the page are put into one. Of two functions with the same name only the last would be left, and nothing would say so."""
    names: list[str] = []
    for part in PARTS:
        if part.endswith(".js"):
            names += re.findall(r"^(?:async )?(?:function|class|const|let) +([\w$]+)", (Path(bridge.__file__).parent / part).read_text(encoding="utf-8"), re.MULTILINE)
    assert len(names) > 200 and {name for name in names if names.count(name) > 1} == set()


def calls(page: Page) -> list[list[Any]]:                                                                                 # noqa: F811
    """What the page has asked for since the last time. Python has to know every one of them."""
    given = page.run("window.taken.splice(0)")
    assert [call for call in given if call["name"] == "desk" and not is_known(call["given"])] == [], "nobody answers these"
    return [[call["name"], *call["given"]] for call in given]


def desk(*given: Any) -> list[list[Any]]:
    return [["desk", *given]]


def choices(**other: Any) -> dict[str, Any]:
    """The links, the favourites and what else the owner has chosen. The colours stay, so that they don't change in the middle of a test."""
    return next(event for event in usual() if event["type"] == "desk") | {"look": "blue", "look_stays": True} | other


def click(page: Page, selector: str) -> None:                                                                             # noqa: F811
    """A real click in the middle. What lies there has to be the button and nothing else."""
    place = page.run("""s => { const e = document.querySelector(s); if (!e) return "isn't there"; if (e.disabled) return "is disabled"; e.scrollIntoView({block: "nearest"});
      const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2, hit = document.elementFromPoint(x, y);
      return e.contains(hit) ? [x, y] : `is covered by ${hit?.outerHTML.slice(0, 80)}`; }""", selector)
    assert isinstance(place, list), f"{selector} {place}"
    page.click_at(*place)


def pop(page: Page) -> str:                                                                                               # noqa: F811
    """The title of what is open beside something."""
    return page.run('document.getElementById("pop").hidden ? "" : document.getElementById("pop-title").textContent')


def day_words(day: datetime) -> str:
    return f"{day:%A} {day.day} {day:%B}"


@pytest.fixture
def desktop(page: Page) -> Page:                                                                                          # noqa: F811
    """The page of an ordinary PC, with nothing asked for yet."""
    send(page, *usual(), choices(), {"type": "mic", "state": "on"}, {"type": "voice", "on": True}, {"type": "can_stop", "on": True},
         {"type": "voice_used", "text": "Voice: Callum", "can_open": True}, {"type": "model_used", "text": "Opus 5.6"}, state("idle"))
    settle(page)
    # Windows would ask which files now.
    page.run('document.getElementById("files").addEventListener("click", event => { event.preventDefault(); document.body.dataset.files = "asked"; })')
    assert all(call[:2] == ["desk", "icons"] or call == ["ready"] for call in calls(page))
    return page


# ---------------------------------------------------------------------------------------------------------------------
# Every button
# ---------------------------------------------------------------------------------------------------------------------

LINKS = ("Gmail", "WhatsApp", "YouTube", "Meet", "Calendar", "Instagram")
LAUNCHER = '!document.getElementById("launcher").hidden && document.querySelector("#launcher-tabs [aria-selected=true]").dataset.tab'
# In the dock the way to talk stands in the middle, and all apps at the end.
DOCK = {1: "app0", 2: "app1", 3: "app2", 5: "app3", 6: "app4"}
# The button, what the page then asks Python for, and what the owner sees: the title of what opens, or something that is true.
BUTTONS: dict[str, tuple[list[list[Any]], str]] = {
    "#new": ([["new_conversation"]], ""), "#large": ([], 'document.body.classList.contains("large")'), "#mic": ([["set_mic", False]], ""), "#voice": ([["set_voice", False]], ""),
    "#stop": ([["stop"]], ""), "#ring": ([["talk"]], ""), "#send": ([["send_text", "Hello"]], ""), "#voice-name": ([["open_voice_panel"]], ""),
    "#model-name": ([["open_model_panel"]], ""), "#talks": ([["open_talks"]], ""), "#attach": ([], 'document.body.dataset.files === "asked"'),
    "#date": ([], f"pop: {day_words(TODAY)}"), "#clock": ([], "pop: Timer and reminders"), "#city": ([], "pop: Weather for"), "#sky": ([], "pop: New Delhi, partly cloudy"),
    "#orb": ([["talk"]], ""), "#settings": ([["open_settings"]], ""), "#recent-all": ([["open_talks"]], ""), "#remind": ([], f"pop: {day_words(TODAY)}"),
    "#topic": ([], "pop: News"), "#colours": ([], "pop: Colours"), "#links-edit": ([], "pop: Your links"),
    **{f"#{name}": (desk("programs", True), "pop: What is using this PC") for name in ("cpu", "ram", "fan-system")},
    "#fan-disks": (desk("windows_page", "pc"), ""), "#fan-usb": (desk("usb"), ""), "#energy": (desk("windows_page", "battery"), ""),
    "#bin-open": (desk("windows_page", "bin"), ""), "#bin-empty": (desk("empty_bin"), ""), "#net": (desk("windows_page", "network"), ""), "#mute": (desk("mute", True), ""),
    "#refresh": (desk("refresh"), ""), "#minimise": (desk("minimise"), ""), "#full-screen": (desk("full_screen"), ""), "#close": (desk("close"), ""),
    "#picture": (desk("picture", "open"), ""), "[data-picture=run]": (desk("picture", "run", True), ""),
    **{f"[data-picture={name}]": (desk("picture", name), "") for name in ("previous", "next", "folder")},
    "#month-back": ([], "month: -1"), "#month-on": ([], "month: 1"),
    "#drives > :nth-child(1)": (desk("drive", "C:"), ""), "#drives > :nth-child(2)": (desk("drive", "D:"), ""),
    **{f"#links li:nth-child({n + 1}) button": ([["open_link", f"https://{name.lower()}.example/"]], "") for n, name in enumerate(LINKS)},
    **{f"#power [data-power={name}]": (desk("power", name), "") for name in ("shut_down", "restart", "sleep")}, "#power [data-power=lock]": (desk("lock"), ""),
    "#menu": (desk("apps"), f'({LAUNCHER}) === "programs"'),
    **{f"#favourites li:nth-child({n}) button": (desk("open_app", name), "") for n, name in DOCK.items()},
    "#favourites li:nth-child(4) button": ([["talk"]], ""), "#favourites li:nth-child(7) button": (desk("apps"), f'({LAUNCHER}) === "programs"'),
    **{f"#folders [data-folder={name}]": (desk("folder", name), "") for name in desks.FOLDERS},
    **{f"[data-media={name}]": (desk("media", name), "") for name in ("previous", "play_pause", "next")},
    "#pages button:nth-child(3)": ([], 'document.querySelector("#pages button:nth-child(3)").getAttribute("aria-current") === "true"'),
    f"#days li:nth-child({TODAY.day}) button": ([], f"pop: {day_words(TODAY)}"), "#days li:nth-child(1) button": ([], f"pop: {day_words(TODAY.replace(day=1))}"),
    "#days li:nth-child(28) button": ([], f"pop: {day_words(TODAY.replace(day=28))}"),
}


def buttons(page: Page) -> dict[str, tuple[list[list[Any]], str]]:                                                        # noqa: F811
    """With as many headlines as there is room for. They come first, because the next page has others."""
    count = len(titles(page))
    assert count >= 2
    return {f"#headlines li:nth-child({n + 1}) button": ([["open_link", f"https://news.example/{n}"]], "") for n in range(count)} | BUTTONS


def test_every_button_does_something(desktop: Page) -> None:
    """Each one that can be seen stands in the list above, is hit by the mouse, and does exactly what stands there."""
    known = buttons(desktop)
    seen = set(desktop.run("""names => { const known = new Set(names.flatMap(s => [...document.querySelectorAll(s)]));
      return [...document.querySelectorAll("main button, header button")].filter(b => b.checkVisibility() && !known.has(b) && !b.closest("#examples")
        && !b.closest("#days") && !b.closest("#pages")).map(b => b.outerHTML.slice(0, 90)); }""", list(known)))
    assert seen == set(), "nobody has said what these are for"
    wrong = {}
    for name, (asks, shows) in known.items():
        if name == "#send":
            desktop.run('document.getElementById("input").value = "Hello"')
        month = desktop.run('document.getElementById("month-name").textContent')
        click(desktop, name)
        settle(desktop, 0.03)
        got = [call for call in calls(desktop) if call[:2] != ["desk", "icons"]]
        kind, _, what = shows.partition(": ")
        if kind == "pop":
            is_shown = pop(desktop) == what
        elif kind == "month":
            by = int(what)
            first = (TODAY.replace(day=1) + timedelta(days=32 if by > 0 else -1)).replace(day=1)
            is_shown = desktop.run('document.getElementById("month-name").textContent') == f"{first:%B %Y}" != month
            click(desktop, "#month-on" if by < 0 else "#month-back")
        else:
            is_shown = desktop.run(shows) if shows else pop(desktop) == "" and not desktop.run(LAUNCHER)
        if got != asks or not is_shown:
            wrong[name] = got, pop(desktop), shows
        # Back to where it was
        if name == "#large":
            click(desktop, name)
        if pop(desktop) or desktop.run(LAUNCHER):
            desktop.key("Escape")
            settle(desktop, 0.03)
            assert pop(desktop) == "" and not desktop.run(LAUNCHER), name
        desktop.run('document.getElementById("input").value = ""; document.getElementById("send").blur()')
        calls(desktop)
        time.sleep(0.02)
    assert wrong == {}


def test_the_same_with_the_keyboard(desktop: Page) -> None:
    """Whoever can't use a mouse presses Enter. The ring has its own keys, see test_page_use."""
    wrong = {}
    for name, (asks, shows) in buttons(desktop).items():
        if name in ("#send", "#ring", "#large", "#month-back", "#month-on"):
            continue
        desktop.run("s => document.querySelector(s).focus()", name)
        desktop.key("Enter")
        settle(desktop, 0.02)
        got = [call for call in calls(desktop) if call[:2] != ["desk", "icons"]]
        kind, _, what = shows.partition(": ")
        if got != asks or kind == "pop" and pop(desktop) != what:
            wrong[name] = got, pop(desktop)
        if pop(desktop) or desktop.run(LAUNCHER):
            desktop.key("Escape")
            settle(desktop, 0.02)
        calls(desktop)
    assert wrong == {}


MISSED = """(() => {
  const missed = e => {
    e.scrollIntoView({block: "nearest"});
    const r = e.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return e.contains(hit) ? "" : `${e.id || e.textContent.trim() || e.outerHTML.slice(0, 80)}: ${hit?.outerHTML.slice(0, 80)}`;
  };
  return [...document.querySelectorAll("main button, header button, main input, main textarea")].filter(e => e.checkVisibility() && !e.disabled).map(missed).filter(Boolean);
})()"""


@pytest.mark.parametrize("size", SIZES)
def test_the_mouse_reaches_everything(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    """In every size of the window, and with the longest of everything too, nothing lies over the middle of a button or a field."""
    page = new_page(edge, size)                                                                                           # noqa: F811
    show(page, tmp_path)
    missed = {}
    for name in ("usual", "full", "bare"):
        send(page, *getattr(desk_data, name)(), {"type": "mic", "state": "on"}, {"type": "can_stop", "on": True}, state("idle"))
        settle(page)
        if found := page.run(MISSED):
            missed[name] = found
    assert missed == {} and page.errors() == []
    page.close()


@pytest.mark.parametrize("size", SIZES)
def test_the_calm_view(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    """All that can be seen can be reached, also with the longest of everything and while Jarvis works."""
    page = new_page(edge, size)                                                                                           # noqa: F811
    show(page, tmp_path)
    missed = {}
    for name in ("usual", "full", "bare"):
        send(page, *getattr(desk_data, name)(), choices(), {"type": "mic", "state": "on"}, {"type": "can_stop", "on": True}, state("idle"),
             {"type": "step", "id": "s1", "label": "Searching the web", "detail": "", "status": "running", "seconds": 0})
        settle(page)
        assert page.run('["news", "notes", "links"].filter(id => document.getElementById(id).checkVisibility())') == []
        if found := page.run(MISSED):
            missed[name] = found
    assert missed == {} and page.errors() == []
    if size != "small":
        send(page, card())
        settle(page)
        assert page.run('document.getElementById("stop").getBoundingClientRect().right <= document.getElementById("card").getBoundingClientRect().left'), "Stop stays free"
    assert page.run('["view", "ring", "space", "stage"].filter(id => document.getElementById(id))') == [], "nothing is left of the other view"
    page.close()


def calm(edge: HeadlessEdge, folder: Path, size: str = "screen") -> Page:                                                 # noqa: F811
    page = new_page(edge, size)                                                                                           # noqa: F811
    show(page, folder)
    send(page, *usual(), choices(look_stays=False), {"type": "mic", "state": "on"}, state("idle"))
    settle(page)
    return page


def test_the_calm_view_says_things_once(edge: HeadlessEdge, tmp_path: Path) -> None:
    page = calm(edge, tmp_path)                                                                                           # noqa: F811
    assert text_of(page, "#brief") == "Listening ready" and not page.run('document.getElementById("word").checkVisibility()')
    send(page, state("idle") | {"hint": 'Say "Hey Jarvis", click the ring, or type below.'})
    assert text_of(page, "#hint") == 'Say "Hey Jarvis", click the orb, or type below.'
    for name, words in (("listening", "Listening"), ("thinking", "Thinking"), ("speaking", "Speaking"), ("approval", "Needs your OK"), ("error", "Problem")):
        send(page, state(name))
        assert text_of(page, "#brief") == words
    send(page, state("idle"), {"type": "mic", "state": "off"})
    assert text_of(page, "#brief") == "Ready"
    assert page.errors() == []
    page.close()


def test_the_buttons_of_the_calm_view(edge: HeadlessEdge, tmp_path: Path) -> None:
    page = calm(edge, tmp_path)                                                                                           # noqa: F811
    send(page, {"type": "recent_talks", "items": [{"id": "a", "title": "<b>Goa</b>", "when": "Today, 14:03", "is_current": True},
                                                  {"id": "b", "title": "Mars", "when": "Yesterday, 14:03", "is_current": False}]})
    assert text_of(page, "#recent-list") == "<b>Goa</b> Mars" and text_of(page, "#recent-list [aria-current]") == "<b>Goa</b>"
    calls(page)
    click(page, "#recent-list li:last-child button")
    click(page, "#recent-all")
    assert calls(page) == [["open_talk", "b"], ["open_talks"]]
    click(page, "#orb")
    assert calls(page) == [["talk"]]
    assert "Call the dentist" in text_of(page, "#soon")
    click(page, "#remind")
    assert page.run('document.getElementById("pop").checkVisibility()')
    assert page.errors() == []
    page.close()


def test_the_load_in_the_calm_view(edge: HeadlessEdge, tmp_path: Path) -> None:
    """Amber from 75 percent and red from 85, and nothing else is amber."""
    page = calm(edge, tmp_path)                                                                                           # noqa: F811
    seen = 'getComputedStyle(document.querySelector("#cpu b")).color + getComputedStyle(document.querySelector("#cpu b"), "::before").content'
    for percent, colour, words in ((74, "rgb(233, 236, 241)", "none"), (75, "rgb(245, 166, 35)", '"High"'), (84, "rgb(245, 166, 35)", '"High"'), (85, "rgb(242, 85, 90)", '"High"')):
        send(page, gauges(cpu=percent))
        settle(page, .4)
        assert page.run(seen) == colour + words, percent
    page.close()


def test_the_colour_of_the_calm_view(edge: HeadlessEdge, tmp_path: Path) -> None:
    """It has its own, whatever Jarvis started with, until the owner chooses one."""
    page = calm(edge, tmp_path)                                                                                           # noqa: F811
    neon = 'getComputedStyle(document.documentElement).getPropertyValue("--neon").trim()'
    page.run('document.documentElement.dataset.look = "orange"')
    assert page.run(neon) == "#4C8DFF"
    calls(page)
    click(page, "#colours")
    assert page.run('document.querySelector(".looks [aria-pressed=true]").dataset.look') == "blue"
    click(page, ".looks [data-look=green]")
    assert ["desk", "look", "green"] in calls(page) and page.run(neon) != "#4C8DFF"
    page.close()


def test_a_colour_by_voice_in_the_calm_view(edge: HeadlessEdge, tmp_path: Path) -> None:
    """What stays is what the owner sees, and what they ask for comes, also if it is the one Jarvis started with."""
    page = calm(edge, tmp_path)                                                                                           # noqa: F811
    neon, look = 'getComputedStyle(document.documentElement).getPropertyValue("--neon").trim()', "document.documentElement.dataset.look"
    page.run('document.documentElement.dataset.look = "orange"')
    calls(page)
    send(page, choices(look="orange", look_stays=True, look_asked=False))
    page.wait(f'{look} === "blue"')
    assert ["desk", "look", "blue"] in calls(page) and page.run(neon) == "#4C8DFF"
    page.run('document.documentElement.dataset.look = "orange"; document.documentElement.removeAttribute("data-own")')
    send(page, choices(look="orange", look_stays=False, look_asked=True))
    assert page.run(look) == "orange" and page.run(neon) != "#4C8DFF"
    page.close()


def test_finished_steps_are_one_row(edge: HeadlessEdge, tmp_path: Path) -> None:
    """All tasks together in the calm view, and a click shows them."""
    page = calm(edge, tmp_path)                                                                                           # noqa: F811
    for task in ("a", "b"):
        send(page, *({"type": "step", "id": f"{task}{n}", "label": f"Step {task}{n}", "detail": "", "status": "done", "seconds": .5} for n in range(3)), state("idle"))
    settle(page)
    assert text_of(page, "#steps") == "Completed 6 steps · 3.0 s"
    click(page, "#steps .task button")
    assert page.run('[...document.querySelectorAll("#steps .step")].filter(e => e.checkVisibility()).length') == 6
    page.close()


def test_the_newest_conversations_of_a_running_app(live: Callable[..., Any]) -> None:                                    # noqa: F811
    p = live()
    page, j = p.page, p.jarvis                                                                                            # noqa: F811
    titles = '[...document.querySelectorAll("#recent-list button")].map(e => e.textContent)'
    j.ask("say One.")
    page.wait(f'{titles}.join() === "say One."')
    j.app.new_conversation()
    page.wait('!document.querySelector("#recent-list [aria-current]")')
    j.ask("say Two.")
    page.wait(f'{titles}.join() === "say Two.,say One."')
    page.run('document.querySelector("#recent-list li:last-child button").click()')
    page.wait('document.querySelector("#recent-list [aria-current]")?.textContent === "say One."')
    assert "One." in text_of(page, "#log") and "Two." not in text_of(page, "#log")


def test_what_has_no_value_yet_stands_back(page: Page) -> None:                                                           # noqa: F811
    waiting = '[...document.querySelectorAll(".waits")].map(e => e.id).sort()'
    assert page.run(waiting) == sorted(["system", "energy", "drives", "bin", "rail", "net", "traffic", "player", "frame", "notes", "weather", "fan-system", "fan-disks", "fan-usb"])
    send(page, gauges(), {"type": "bin", "items": 0, "bytes": 0})
    assert {"system", "bin", "fan-system"}.isdisjoint(page.run(waiting)) and "drives" in page.run(waiting)
    send(page, *desk_data.bare())
    assert page.run(waiting) == [], "a PC without a battery, sound and internet has said so"


# ---------------------------------------------------------------------------------------------------------------------
# Every gauge
# ---------------------------------------------------------------------------------------------------------------------

# How far each gauge is lit, in percent, and how many of the small pieces beside the reactor
DRAWN = """(() => { const all = place => [...document.querySelectorAll(place)], part = e => Math.round(parseFloat(e.getAttribute("stroke-dasharray")) * 10) / 10;
  const lit = all(".arcs .piece").map(e => e.classList.contains("bright")), count = pieces => pieces.filter(Boolean).length;
  return {...Object.fromEntries(["date", "energy", "net", "sky"].map(id => [id, all(`#${id} .value`).map(part)])), system: all("#fan-system [pathLength]").map(part),
    disk: all("#fan-disks [pathLength]").map(part), battery: count(lit.slice(0, 30)), memory: count(lit.slice(30)),
    lines: ["cpu", "ram", "swap"].map(id => document.getElementById(id).style.getPropertyValue("--at"))}; })()"""


def texts(page: Page) -> dict[str, str]:                                                                                  # noqa: F811
    """What stands in the places for values. A value that has several places is the same in all of them."""
    found: dict[str, str] = {}
    for name, text in page.run('[...document.querySelectorAll("[data-now]")].map(e => [e.dataset.now, e.textContent])'):
        assert found.setdefault(name, text) == text, f"{name} is {found[name]} in one place and {text} in another"
    return found


def words_in(page: Page, place: str) -> list[str]:                                                                        # noqa: F811
    """The words that are drawn there."""
    return page.run("s => [...document.querySelectorAll(`${s} text`)].map(e => e.textContent)", place)


def test_the_gauges_show_their_numbers(page: Page) -> None:                                                               # noqa: F811
    threads = page.run("navigator.hardwareConcurrency")
    cores = [min(100, 7 * n + 3) for n in range(threads)]
    send(page, gauges(cpu=73, cores=cores, ghz=2.9, memory={"percent": 91, "used": 7.0, "total": 7.7}, swap={"percent": 38, "used": 6.1, "total": 16.0},
                      battery={"percent": 17, "charging": False, "minutes": 95}, on_for=2 * 86400 + 5 * 3600 + 60, disk={"read": 5_500_000, "write": 300_000},
                      net={"down": 1_250_000, "up": 900, "all_down": 4_350_000_000, "all_up": 999}))
    time.sleep(1.1)         # the time since the start is counted with the clock
    now, drawn = texts(page), page.run(DRAWN)
    expected = {"cpu": "73%", "ghz-number": "2.9", "ram": "91%", "swap": "38%", "battery": "17%", "charging": "1:35 left", "down": "1.2 MB/s", "up": "900 B/s", "all-down": "4.1 GB",
                "all-up": "999 B", "uptime": "2 d 5 h", "read": "5.2", "write": "0.3", "card": "Wi-Fi", "address": "192.168.0.110"}
    assert {name: now[name] for name in expected} == expected
    # The same in the fan at the left of the reactor, on the arcs around it, and beside it
    assert words_in(page, "#fan-system") == ["SYSTEM DIAGNOSTICS", "CPU 73%", "GHZ 2.9", "DOWN 1.2 MB/s", "UP 900 B/s"] and words_in(page, ".arcs") == ["ENERGY 17%", "MEMORY 91%"]
    assert drawn["system"] == [73, 72.5, 100, 4.4, *cores] and (drawn["battery"], drawn["memory"]) == (5, 22) and drawn["lines"] == ["73%", "91%", "38%"]
    assert drawn["energy"] == [17] and drawn["net"] == [4.4, 100] and drawn["disk"] == [100, 7.2]
    assert page.run('["cpu", "ram"].map(id => document.getElementById(id).getAttribute("aria-label"))') == [
        "Processor 73%, 312 programs are running. What is using it", "Memory 7 of 7.7 GB. What is using it"]
    assert page.run('["swap", "net"].map(id => document.getElementById(id).title)') == [
        "Memory on the disk: 6.1 of 16 GB in use", "Wi-Fi, 192.168.0.110. Network settings of Windows"]

    send(page, gauges(cpu=0, cores=[0] * threads, memory={"percent": 50, "used": 4.0, "total": 8.0}, battery={"percent": 17, "charging": True, "minutes": None}, on_for=3660))
    time.sleep(1.1)
    now, drawn = texts(page), page.run(DRAWN)
    assert (now["cpu"], now["charging"], now["uptime"]) == ("0%", "Charging", "1 h 1 m") and drawn["system"][0] == 0 and drawn["memory"] == 12


def test_a_pc_without_battery_and_internet(page: Page) -> None:                                                           # noqa: F811
    send(page, gauges(battery={"percent": 60, "charging": False, "minutes": None}))
    assert texts(page)["charging"] == "On battery", "Windows doesn't know yet for how long"
    send(page, gauges(battery=None, ghz=None, address="", card="", programs=0, net={"down": 0, "up": 0, "all_down": 0, "all_up": 0}))
    now, drawn = texts(page), page.run(DRAWN)
    assert (now["battery"], now["charging"], now["ghz-number"], now["address"], now["down"]) == ("MAINS", "No battery", "--", "Offline", "0 B/s")
    assert drawn["energy"] == [100] and drawn["battery"] == 30 and drawn["net"][0] == 0
    assert page.run('["cpu", "net"].map(id => document.getElementById(id).title)') == ["What is using the processor", "Network settings of Windows"]


WARNS = """(() => { const loud = ["rgb(255, 176, 46)", "rgb(255, 85, 96)"], parts = {cpu: "#cpu i", ram: "#ram i", swap: "#swap i", battery: "#energy .value", drive: "#drives .bar i"};
  return Object.keys(parts).filter(name => { const s = getComputedStyle(document.querySelector(parts[name]));
    return [s.stroke, s.backgroundColor, s.backgroundImage].some(colour => loud.some(one => colour.includes(one))); }); })()"""


def test_what_turns_amber_and_when(page: Page) -> None:                                                                   # noqa: F811
    def warns(percent: int, battery: dict[str, Any] | None, free: int) -> list[str]:
        send(page, gauges(cpu=percent, memory={"percent": percent, "used": 1.0, "total": 1.0}, swap={"percent": percent, "used": 1.0, "total": 1.0}, battery=battery),
             {"type": "disks", "items": [{"drive": "C:", "name": "Local Disk", "removable": False, "free": free * GB, "total": 1000 * GB}]})
        return page.run(WARNS)

    hot = '[...document.querySelectorAll("#system .critical")].map(line => line.id)'
    assert warns(74, {"percent": 21, "charging": False, "minutes": 40}, 101) == []
    assert warns(75, {"percent": 21, "charging": False, "minutes": 40}, 101) == ["cpu", "ram"] and page.run(hot) == []
    assert warns(85, {"percent": 21, "charging": False, "minutes": 40}, 101) == ["cpu", "ram"] and page.run(hot) == ["cpu", "ram"]
    assert warns(90, {"percent": 20, "charging": False, "minutes": 40}, 100) == ["cpu", "ram", "swap", "battery", "drive"]
    assert warns(100, {"percent": 5, "charging": True, "minutes": None}, 0) == ["cpu", "ram", "swap", "drive"], "a battery that is charging is no reason to worry"
    assert warns(0, None, 1000) == []


def test_the_clock(page: Page) -> None:                                                                                   # noqa: F811
    seen = set()
    for _ in range(12):
        before = datetime.now()
        shown_time, seconds, ring, day = page.run('[document.querySelector("#digital b").textContent, document.querySelector("#digital small").textContent, '
                                                  '...[...document.querySelectorAll("#date .value")].map(e => parseFloat(e.getAttribute("stroke-dasharray")))]')
        seen.add(seconds)
        assert abs((datetime.strptime(f"{before:%Y-%m-%d} {shown_time}:{seconds}", "%Y-%m-%d %H:%M:%S") - before).total_seconds()) < 1.6
        assert abs(ring - int(seconds) / 60 * 100) < 0.01 and abs(day - (int(shown_time[:2]) * 60 + int(shown_time[3:])) / 14.4) < 0.01
        time.sleep(0.25)
    assert len(seen) >= 3, "it goes on every second"
    now = texts(page)
    assert (now["month"], now["day"], now["weekday"], now["timer"]) == (f"{TODAY:%B}", str(TODAY.day), f"{TODAY:%A}", "Timer")
    assert text_of(page, "#clock b") == now["time"], "beside the reactor too"
    assert page.run('document.querySelector("#days .today").textContent') == f"{TODAY.day:02d}"


INK = """way => { const c = document.querySelector(`[data-graph=${way}]`), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data, tops = [];
  for (let x = 0; x < c.width; x++) { let top = c.height; for (let y = c.height - 1; y >= 0; y--) if (d[(y * c.width + x) * 4 + 3] > 60) top = y; tops.push(1 - top / c.height); }
  return tops; }"""


def test_the_graphs_follow_the_traffic(page: Page) -> None:                                                               # noqa: F811
    """The newest second stands on the right, and the most of the last 90 seconds reaches the top."""
    speeds = [0] * 40 + [1_000_000] * 10 + [500_000] * 10
    for speed in speeds:
        page.run(f"jarvis.receive([{json.dumps(gauges(net={'down': speed, 'up': 0, 'all_down': 1, 'all_up': 1}))}])")
    tops = page.run(INK, "down")
    step = len(tops) / 89
    at = lambda seconds_ago: tops[int(len(tops) - 1 - seconds_ago * step)]
    assert at(15) > 0.85 and 0.35 < at(4) < 0.65 and at(40) < 0.15 and at(75) == 0, "nothing is drawn for the time before the start"
    assert max(page.run(INK, "up")) < 0.15
    drawn = page.run(DRAWN)
    assert drawn["net"] == [0, 50] and drawn["system"][2:4] == [50, 0], "the round ones say how much that is of the most"


DRIVES = """[...document.querySelectorAll("#drives > *")].map(b => [b.querySelector("b").textContent, ...[...b.querySelectorAll("p span")].map(e => e.textContent),
  Math.round(parseFloat(b.querySelector("i").style.width) / .58), b.title])"""


def test_the_drives_in_both_places(desktop: Page) -> None:
    """At the left all of them, and in the fan below the reactor the first three."""
    assert desktop.run(DRIVES) == [["C", "Total:", "475 GB", "Free:", "336 GB", 29, "C: Local Disk: 139 GB of 475 GB in use. Open it"],
                                   ["D", "Total:", "32.0 GB", "Free:", "13.0 GB", 59, "D: ESD-USB: 19.0 GB of 32.0 GB in use. Open it"]]
    assert words_in(desktop, "#fan-disks") == ["DISK STATUS", "C:", "29%", "D:", "59%", "R", "5.2", "W", "0.3", "MB/S"]
    send(desktop, {"type": "disks", "items": [{"drive": f"{letter}:", "name": "x", "removable": False, "free": n * GB, "total": 4 * GB} for n, letter in enumerate("CDEF")]})
    assert [row[0] for row in desktop.run(DRIVES)] == list("CDEF") and words_in(desktop, "#fan-disks g:first-of-type") == ["C:", "100%", "D:", "75%", "E:", "50%"]


def test_the_bin_in_the_window(desktop: Page) -> None:
    assert texts(desktop)["bin"] == "3 items\n4.3 MB"
    send(desktop, {"type": "bin", "items": 1, "bytes": 512})
    assert texts(desktop)["bin"] == "1 item\n512 B" and not desktop.run('document.getElementById("bin-empty").disabled')
    send(desktop, {"type": "bin", "items": 0, "bytes": 0})
    assert texts(desktop)["bin"] == "0 items\n0 B" and desktop.run('document.getElementById("bin-empty").disabled')


def test_what_is_plugged_in(page: Page) -> None:                                                                          # noqa: F811
    label = '(e => [e.getAttribute("aria-label"), e.title])(document.getElementById("fan-usb"))'
    send(page, {"type": "usb", "items": []})
    assert words_in(page, "#fan-usb") == ["USB INFORMATION", "No devices"] and page.run(label) == ["USB: no devices", "USB: no devices. Bluetooth and devices of Windows"]
    long = "A camera with a name that is much too long for this place"
    send(page, {"type": "usb", "items": [usb("ESD-USB", "D:", 13 * GB, 32 * GB), usb("Mouse"), usb(long)]})
    _, stick, mouse, camera = words_in(page, "#fan-usb")
    assert re.fullmatch(r"D: ESD.* 59%", stick) and mouse == "Mouse" and re.fullmatch(r"A camera.*…", camera) and long.startswith(camera[:-1])
    # A fan is narrow. The whole names are there when the mouse rests on it.
    whole = f"USB: ESD-USB, Mouse, {long}"
    assert page.run(label) == [whole, f"{whole}. Bluetooth and devices of Windows"]
    send(page, {"type": "usb", "items": [usb(f"{'W' * 40} {n}", "E:", GB, 2 * GB) for n in range(9)]})
    assert len(words_in(page, "#fan-usb")) == 6, "there is room for five"
    ends = page.run('[...document.querySelectorAll("#fan-usb g text")].map(e => Number(e.getAttribute("x")) + e.getComputedTextLength())')
    assert max(ends) <= 197 and all(words.endswith("… 50%") for words in words_in(page, "#fan-usb")[1:]), "nothing reaches over the edge of the fan"


FRAME = """(() => { const button = document.getElementById("picture"), image = button.querySelector("img"), run = document.querySelector("[data-picture=run]");
  return {can_open: !button.disabled, has_picture: image.checkVisibility() && image.naturalWidth > 0, says: button.getAttribute("aria-label"),
    runs: run.getAttribute("aria-pressed") === "true", sign: run.querySelector("use").getAttribute("href")}; })()"""


def test_the_picture_frame(desktop: Page) -> None:
    def frame() -> tuple[str, str, dict[str, Any]]:
        now = texts(desktop)
        return now["picture"], now["picture-number"], desktop.run(FRAME)

    assert frame() == ("Holiday", "3 / 23", {"can_open": True, "has_picture": True, "says": "Holiday. Open this picture", "runs": False, "sign": "#i-play"})
    send(desktop, picture(runs=True))
    assert frame()[2] | {"says": ""} == {"can_open": True, "has_picture": True, "says": "", "runs": True, "sign": "#i-pause"}
    click(desktop, "[data-picture=run]")
    assert calls(desktop) == desk("picture", "run", False)
    send(desktop, picture(kind="wallpaper", name="", number=0))
    assert frame() == ("Your wallpaper", "", {"can_open": True, "has_picture": True, "says": "Your wallpaper. Open this picture", "runs": False, "sign": "#i-play"})
    send(desktop, picture(picture="", name="", number=0, count=0, kind="none"))
    words, number, now = frame()
    assert (words, number, now["can_open"], now["has_picture"]) == ("No pictures yet", "", False, False)
    # The keys still answer. Python says why nothing comes.
    click(desktop, "[data-picture=next]")
    assert calls(desktop) == desk("picture", "next")


def test_the_weather(desktop: Page) -> None:
    now = texts(desktop)
    assert (now["degrees"], now["sky"], now["weather-time"], now["wind"]) == ("23°", "Partly cloudy", "Updated 14:30", "SE 9 KM/H")
    assert text_of(desktop, "#city") == "New Delhi" and desktop.run(DRAWN)["sky"] == [66, 2] and words_in(desktop, ".compass")[-1] == "WIND SE 9 KM/H"
    assert desktop.run('document.querySelector("#sky .sign use").getAttribute("href")') == "#s-partly"
    assert desktop.run('document.querySelector(".card-of").style.rotate') == "-135deg", "the compass has turned to where the wind comes from"
    assert desktop.run('[document.getElementById("sky").getAttribute("aria-label"), document.getElementById("sky").title]') == [
        "23 degrees, Partly cloudy. The weather of the next days", "Humidity 66%, chance of rain 2%. The next days"]
    # What was there stays when the connection is gone, and it says so.
    send(desktop, {"type": "no_weather", "city": "New Delhi", "region": "India", "text": "There is no connection."})
    now = texts(desktop)
    assert (now["degrees"], now["sky"], now["weather-time"]) == ("23°", "Partly cloudy", "There is no connection.")
    # At night the moon shines, in its shape of that day.
    send(desktop, weather(is_day=False, sky="clear", words="Clear", moon=0.5))
    assert desktop.run('document.querySelectorAll("#sky .sign circle").length') == 5
    send(desktop, weather(is_day=False, sky="rain", words="Light rain"))
    assert desktop.run('document.querySelector("#sky .sign use").getAttribute("href")') == "#s-rain", "and rain is rain"


def test_the_weather_of_the_next_days(desktop: Page) -> None:
    click(desktop, "#sky")
    details = '[...document.querySelectorAll("#pop-body .details div")].map(e => [e.querySelector("dt").textContent, e.querySelector("dd").textContent])'
    expected = {"Humidity": "66%", "Feels like": "24°", "Rain": "2%", "Visibility": "7 km", "Wind": "9 km/h SE", "Sunrise": "07:12", "Sunset": "17:31", "UV index": "3.55",
                "Moon": "Waning gibbous"}
    assert dict(desktop.run(details)) == expected
    days = desktop.run('[...document.querySelectorAll("#pop-body .forecast li")].map(e => [e.querySelector("use").getAttribute("href"), ...[...e.children].slice(1).map(part => part.innerText.replace(/\\s+/g, " "))])')
    names = ["Tomorrow"] + [f"{TODAY + timedelta(days=n):%A}" for n in range(2, 7)]
    assert days[0] == ["#s-rain", "Tomorrow Light rain", "22° / 8° Rain 12%"] and [day[1].split()[0] for day in days] == names
    # A new report comes into it while it is open.
    send(desktop, weather(humidity=70, sight=None, uv=None))
    assert dict(desktop.run(details)) == expected | {"Humidity": "70%", "Visibility": "--", "UV index": "--"}


def test_without_any_weather(page: Page) -> None:                                                                         # noqa: F811
    send(page, {"type": "no_weather", "city": "New Delhi", "region": "India", "text": "The weather service can't be reached."})
    now = texts(page)
    assert (now["degrees"], now["sky"], now["weather-time"]) == ("--", "No weather yet", "The weather service can't be reached.")
    click(page, "#sky")
    assert pop(page) == "Weather" and text_of(page, "#pop-body") == "There is no weather yet."


def test_music(desktop: Page) -> None:
    place = 'parseFloat(document.querySelector("#player .track i").style.width)'
    assert (texts(desktop)["song"], texts(desktop)["artist"]) == ("Clair de lune", "Claude Debussy, Spotify")
    assert desktop.run('document.querySelector("[data-media=play_pause] use").getAttribute("href")') == "#i-pause"
    before, minutes = desktop.run(place), texts(desktop)["song-time"]
    assert re.fullmatch(r"1:0\d / 5:03", minutes)
    time.sleep(2.2)
    assert desktop.run(place) > before and texts(desktop)["song-time"] != minutes, "it goes on by itself between two looks"
    # An app that wrote the time down a minute ago, and plays faster than usual
    paused = {"type": "playing", "title": "Clair de lune", "artist": "", "app": "Spotify", "on": False, "at": 100, "as_of": int(time.time()) - 60, "speed": 1.5, "length": 303}
    send(desktop, paused | {"on": True})
    assert texts(desktop)["song-time"] in ("3:10 / 5:03", "3:11 / 5:03", "3:12 / 5:03")
    send(desktop, paused | {"on": True, "as_of": int(time.time()) - 86400})
    assert (texts(desktop)["song-time"], desktop.run(place)) == ("5:03 / 5:03", 100), "never more than there is"
    send(desktop, paused)
    before = texts(desktop)["song-time"]
    time.sleep(1.2)
    assert before == texts(desktop)["song-time"] == "1:40 / 5:03" and desktop.run('document.querySelector("[data-media=play_pause] use").getAttribute("href")') == "#i-play"
    send(desktop, paused | {"at": 4330, "length": 7300})
    assert texts(desktop)["song-time"] == "\u221249:30", "of a film only what is left, because there is little room"
    send(desktop, paused | {"title": "", "app": "", "at": 0, "length": 0})
    assert (texts(desktop)["song"], texts(desktop)["song-time"], desktop.run(place)) == ("Nothing is playing", "", 0)


# ---------------------------------------------------------------------------------------------------------------------
# The notepad
# ---------------------------------------------------------------------------------------------------------------------

NOTE = 'document.getElementById("note").value'
SAVED = 'document.querySelector("[data-now=note-state]").textContent === "Saved"'


def test_the_notepad_is_saved_after_a_pause(desktop: Page) -> None:
    assert desktop.run(NOTE) == "Buy bread." and texts(desktop)["note-state"] == ""
    click(desktop, "#note")
    desktop.key("End", ctrl=True)
    for word in ("\nMilk", " and", " eggs", "."):
        desktop.type(word)
        time.sleep(0.1)
    assert calls(desktop) == [] and texts(desktop)["note-state"] == "Writing", "not after every letter"
    desktop.wait(SAVED, seconds=5)
    assert calls(desktop) == desk("note", "Buy bread.\nMilk and eggs.")
    time.sleep(0.9)
    assert calls(desktop) == [], "once is enough"
    desktop.key("j")
    assert desktop.run("document.activeElement.id") == "note", "the letters stay here, and don't go to Jarvis"


def test_the_notepad_is_saved_when_the_owner_leaves(desktop: Page) -> None:
    click(desktop, "#note")
    desktop.key("End", ctrl=True)
    desktop.type(" Now")
    click(desktop, "#folders [data-folder=music]")
    assert calls(desktop) == [*desk("note", "Buy bread. Now"), *desk("folder", "music")] and texts(desktop)["note-state"] == "Saved"
    time.sleep(0.9)
    assert calls(desktop) == []
    click(desktop, "#note")
    click(desktop, "#folders [data-folder=music]")
    assert calls(desktop) == desk("folder", "music"), "nothing was written"


def test_a_line_from_jarvis_while_the_owner_writes(desktop: Page) -> None:
    """Both stay, and the next letter goes to where the owner was."""
    click(desktop, "#note")
    desktop.key("End", ctrl=True)
    desktop.type(" And")
    send(desktop, {"type": "notes", "text": "Buy bread.\nCall the bank"})
    desktop.type(" milk")
    assert desktop.run(NOTE) == "Buy bread. And milk\nCall the bank"
    desktop.wait(SAVED, seconds=5)
    assert calls(desktop) == desk("note", "Buy bread. And milk\nCall the bank")
    # The same when they are only thinking about the next word
    send(desktop, {"type": "notes", "text": "Buy bread. And milk\nCall the bank\nPay the rent"})
    desktop.type("!")
    assert desktop.run(NOTE) == "Buy bread. And milk!\nCall the bank\nPay the rent"
    desktop.wait(SAVED, seconds=5)
    calls(desktop)
    # What Jarvis has changed or taken off takes the place of everything, but not of what is just being written.
    send(desktop, {"type": "notes", "text": "Call the bank"})
    assert desktop.run(NOTE) == "Call the bank"
    desktop.key("End", ctrl=True)
    desktop.type("er")
    send(desktop, {"type": "notes", "text": ""})
    assert desktop.run(NOTE) == "Call the banker"
    desktop.wait(SAVED, seconds=5)
    assert calls(desktop) == desk("note", "Call the banker")


# ---------------------------------------------------------------------------------------------------------------------
# Sound and brightness
# ---------------------------------------------------------------------------------------------------------------------

def slider_at(page: Page, name: str, part: float) -> tuple[float, float]:                                                 # noqa: F811
    left, top, width, height = page.run("id => { const r = document.getElementById(id).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }", name)
    assert height > 60 > width, "they stand upright"
    return left + width / 2, top + height * (1 - part)


def mouse(page: Page, kind: str, place: tuple[float, float]) -> None:                                                     # noqa: F811
    page.call("Input.dispatchMouseEvent", type=kind, x=place[0], y=place[1], button="left", buttons=0 if kind == "mouseReleased" else 1, clickCount=1)


def test_the_sound_follows_the_slider(desktop: Page) -> None:
    mouse(desktop, "mousePressed", slider_at(desktop, "volume", 0.65))
    for step in range(12):
        mouse(desktop, "mouseMoved", slider_at(desktop, "volume", 0.65 - step * 0.05))
        time.sleep(0.05)
    # What Windows says meanwhile doesn't pull it out of the owner's hand.
    send(desktop, {"type": "sound", "volume": 65, "muted": False})
    held = desktop.run('Number(document.getElementById("volume").value)')
    while_held = calls(desktop)
    mouse(desktop, "mouseReleased", slider_at(desktop, "volume", 0.1))
    settle(desktop)
    last = calls(desktop)
    assert held < 25 and 3 <= len(while_held) <= 8 and [call[:2] for call in while_held + last] == [["desk", "volume"]] * len(while_held + last)
    values = [call[2] for call in while_held + last]
    assert values == sorted(values, reverse=True) and values[-1] == desktop.run('Number(document.getElementById("volume").value)') and len(last) == 1
    assert texts(desktop)["volume"] == f"{values[-1]}"
    send(desktop, {"type": "sound", "volume": 80, "muted": False})
    assert desktop.run('[Number(document.getElementById("volume").value), document.getElementById("volume").style.getPropertyValue("--at")]') == [80, "80%"]


def test_the_sound_that_goes_back(desktop: Page) -> None:
    """Let go where it was taken: Windows still has to hear of it, because it followed the mouse on its way."""
    mouse(desktop, "mousePressed", slider_at(desktop, "volume", 0.65))
    settle(desktop)
    calls(desktop)
    for part in (0.5, 0.35, 0.5, 0.65):
        mouse(desktop, "mouseMoved", slider_at(desktop, "volume", part))
        time.sleep(0.03)
    value = desktop.run('Number(document.getElementById("volume").value)')
    mouse(desktop, "mouseReleased", slider_at(desktop, "volume", 0.65))
    settle(desktop)
    assert calls(desktop)[-1] == ["desk", "volume", value]
    send(desktop, {"type": "sound", "volume": 20, "muted": False})
    assert (desktop.run('Number(document.getElementById("volume").value)'), texts(desktop)["volume"]) == (20, "20"), "it is free again"


def test_brightness_waits_for_the_end(desktop: Page) -> None:
    mouse(desktop, "mousePressed", slider_at(desktop, "brightness", 0.4))
    for step in range(8):
        mouse(desktop, "mouseMoved", slider_at(desktop, "brightness", 0.4 + step * 0.07))
        time.sleep(0.04)
    assert calls(desktop) == []
    mouse(desktop, "mouseReleased", slider_at(desktop, "brightness", 0.9))
    settle(desktop)
    asked = calls(desktop)
    assert len(asked) == 1 and asked[0][:2] == ["desk", "brightness"] and asked[0][2] >= 80 and asked[0][2] % 5 == 0


def test_the_sliders_with_the_keyboard(desktop: Page) -> None:
    desktop.run('document.getElementById("volume").focus()')
    desktop.key("ArrowUp")
    desktop.key("ArrowUp")
    settle(desktop)
    assert [call for call in calls(desktop)][-1] == ["desk", "volume", 67]
    desktop.run('document.getElementById("brightness").focus()')
    desktop.key("ArrowDown")
    settle(desktop)
    assert calls(desktop) == desk("brightness", 35)


def test_muted_and_without_sound(desktop: Page) -> None:
    sign = 'document.querySelector("#mute use").getAttribute("href")'
    assert desktop.run(sign) == "#i-speaker"
    send(desktop, {"type": "sound", "volume": 65, "muted": True})
    assert texts(desktop)["volume"] == "Off" and desktop.run('document.getElementById("mute").getAttribute("aria-pressed")') == "true" and desktop.run(sign) == "#i-quiet"
    click(desktop, "#mute")
    assert calls(desktop) == desk("mute", False)
    send(desktop, {"type": "sound", "volume": None, "muted": False}, {"type": "brightness", "percent": None})
    assert desktop.run('["volume", "brightness", "mute"].every(id => document.getElementById(id).disabled)') and texts(desktop)["volume"] == texts(desktop)["brightness"] == "--"


# ---------------------------------------------------------------------------------------------------------------------
# Reminders and the timer
# ---------------------------------------------------------------------------------------------------------------------

def test_the_timer(desktop: Page) -> None:
    click(desktop, "#clock")
    assert desktop.run('document.activeElement.getAttribute("aria-label")') == "For what"
    press(desktop, "5 min", "#pop-body")
    desktop.type("  tea ")
    press(desktop, "10 min", "#pop-body")
    assert calls(desktop) == [["desk", "remind", "Your 5 minute timer is up", "+5", "none"]] + desk("remind", "tea", "+10", "none")
    desktop.run("""document.querySelector('#pop-body [aria-label="Minutes"]').focus()""")
    for typed in ("0", "1441", "2.5", ""):
        desktop.run("t => { document.activeElement.value = t; }", typed)
        desktop.key("Enter")
        settle(desktop, 0.03)
        assert calls(desktop) == [], typed
    desktop.run("""document.querySelector('#pop-body [aria-label="Minutes"]').focus()""")
    desktop.type("7")
    desktop.key("Enter")
    settle(desktop)
    assert calls(desktop) == desk("remind", "Your 7 minute timer is up", "+7", "none")
    # What comes back is in the list at once, and the clock counts down.
    send(desktop, {"type": "reminders", "items": [reminder(1, "Call the dentist", 90), reminder(9, "Tea", 5)], "past": []})
    assert "Tea" in text_of(desktop, "#pop-body ul") and re.fullmatch(r"[0-5]:\d\d", texts(desktop)["timer"]) and "Tea" in texts(desktop)["next"]


def test_deleting_asks_twice(desktop: Page) -> None:
    click(desktop, "#clock")
    press(desktop, "Delete", "#pop-body li:first-child")
    assert calls(desktop) == [] and "Sure?" in text_of(desktop, "#pop-body ul")
    press(desktop, "Sure?", "#pop-body")
    assert calls(desktop) == desk("unremind", "r1")
    press(desktop, "Delete", "#pop-body li:first-child")
    time.sleep(4.2)
    assert "Sure?" not in text_of(desktop, "#pop-body ul"), "after four seconds the first click is forgotten"
    press(desktop, "Delete", "#pop-body li:first-child")
    assert calls(desktop) == []


def test_a_reminder_for_a_day(desktop: Page) -> None:
    click(desktop, "#month-on")
    day = (TODAY.replace(day=1) + timedelta(days=32)).replace(day=15)
    click(desktop, "#days li:nth-child(15) button")
    assert pop(desktop) == day_words(day) and ("No reminders on this day." in text_of(desktop, "#pop-body") or "Water the plants" in text_of(desktop, "#pop-body"))
    press(desktop, "Add reminder", "#pop-body")
    assert calls(desktop) == [], "about what?"
    desktop.run("""document.querySelector('#pop-body [aria-label="What"]').focus()""")
    desktop.type("Pay the rent")
    desktop.run("""document.querySelector('#pop-body [aria-label="Time"]').value = "18:30"; document.querySelector('#pop-body [aria-label="How often"]').value = "monthly";
      document.querySelector('#pop-body [aria-label="What"]').focus()""")
    desktop.key("Enter")
    settle(desktop)
    assert calls(desktop) == desk("remind", "Pay the rent", f"{day:%Y-%m-%d}T18:30", "monthly")
    send(desktop, {"type": "reminders", "items": [{"id": "r7", "text": "Pay the rent", "due": f"{day:%Y-%m-%d}T18:30:00", "repeat": "monthly"}], "past": []})
    assert "18:30 Pay the rent" in text_of(desktop, "#pop-body ul") and desktop.run('[...document.querySelectorAll("#days .busy")].map(e => e.textContent)') == ["15"]
    click(desktop, "#pop-close")
    assert pop(desktop) == "" and desktop.run("document.activeElement.textContent") == "15", "back to the day that was clicked"
    click(desktop, "#month-on")
    assert desktop.run('[...document.querySelectorAll("#days .busy")].map(e => e.textContent)') == ["15"], "it comes back every month"


def test_a_job_for_a_day(desktop: Page) -> None:
    """Jarvis does it by itself, and the day says so."""
    click(desktop, "#month-on")
    day = (TODAY.replace(day=1) + timedelta(days=32)).replace(day=15)
    click(desktop, "#days li:nth-child(15) button")
    assert desktop.run("""[...document.querySelector('#pop-body [aria-label="Who does it"]').options].map(o => o.textContent)""") == ["Remind me", "Jarvis does it"]
    desktop.run("""const who = document.querySelector('#pop-body [aria-label="Who does it"]'); who.value = "plan"; who.dispatchEvent(new Event("change", {bubbles: true}));
      document.querySelector('#pop-body [aria-label="Time"]').value = "08:00"; document.querySelector('#pop-body [aria-label="How often"]').value = "weekly";
      document.querySelector('#pop-body [aria-label="What"]').focus()""")
    assert desktop.run("""document.querySelector('#pop-body [aria-label="What"]').placeholder""") == "What should Jarvis do then?"
    desktop.type("Tell me the news")
    press(desktop, "Plan it", "#pop-body")
    assert calls(desktop) == desk("plan", "Tell me the news", f"{day:%Y-%m-%d}T08:00", "weekly")
    send(desktop, {"type": "reminders", "items": [{"id": "j1", "text": "Tell me the news", "due": f"{day:%Y-%m-%d}T08:00:00", "repeat": "weekly", "job": True}], "past": []})
    assert "08:00 Tell me the news Every week, Jarvis does it" in text_of(desktop, "#pop-body ul")
    press(desktop, "Delete", "#pop-body li")
    press(desktop, "Sure?", "#pop-body li")
    assert calls(desktop) == desk("unremind", "j1")


def test_a_day_that_is_over(desktop: Page) -> None:
    click(desktop, "#month-back")
    click(desktop, "#days li:nth-child(3) button")
    assert text_of(desktop, "#pop-body") == "Nothing is left of that day." and desktop.run('document.querySelectorAll("#pop-body input").length') == 0


@pytest.mark.parametrize("repeat, first, on", [
    ("daily", "2027-01-30", [30, 31]), ("weekdays", "2027-01-01", [1, 4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 18, 19, 20, 21, 22, 25, 26, 27, 28, 29]),
    ("weekly", "2027-01-05", [5, 12, 19, 26]), ("monthly", "2026-12-31", [31]), ("yearly", "2026-01-09", [9]), ("none", "2027-01-20", [20])])
def test_the_days_with_reminders(page: Page, repeat: str, first: str, on: list[int]) -> None:                              # noqa: F811
    """January 2027, which begins on a Friday."""
    months = (2027 - TODAY.year) * 12 + 1 - TODAY.month
    for _ in range(abs(months)):
        click(page, "#month-on" if months > 0 else "#month-back")
    assert page.run('document.getElementById("month-name").textContent') == "January 2027"
    send(page, {"type": "reminders", "items": [{"id": "r1", "text": "x", "due": f"{first}T09:00:00", "repeat": repeat}], "past": []})
    assert page.run('[...document.querySelectorAll("#days .busy")].map(e => Number(e.textContent))') == on


def test_the_31st_in_a_shorter_month(page: Page) -> None:                                                                 # noqa: F811
    months = (2027 - TODAY.year) * 12 + 2 - TODAY.month
    for _ in range(abs(months)):
        click(page, "#month-on" if months > 0 else "#month-back")
    send(page, {"type": "reminders", "items": [{"id": "r1", "text": "x", "due": "2026-12-31T09:00:00", "repeat": "monthly"}], "past": []})
    assert page.run('[...document.querySelectorAll("#days .busy")].map(e => Number(e.textContent))') == [28] and page.run('document.querySelectorAll("#days li").length') == 28


def test_the_days_with_the_arrow_keys(desktop: Page) -> None:
    """One stop for the Tab key, not 31. A reminder that comes meanwhile doesn't take the focus away."""
    stops = 'document.querySelectorAll("#days button:not([tabindex=\\"-1\\"])").length'
    assert desktop.run(stops) == 1
    desktop.run('document.querySelector("#days button[tabindex=\\"0\\"]").focus()')
    where = "Number(document.activeElement.textContent)"
    assert desktop.run(where) == TODAY.day
    desktop.key("Home")
    assert desktop.run(where) == 1
    desktop.key("ArrowRight")
    desktop.key("ArrowRight")
    assert desktop.run(where) == 3 and desktop.run(stops) == 1
    send(desktop, {"type": "reminders", "items": [], "past": []})
    assert desktop.run(where) == 3
    desktop.key("ArrowLeft")
    desktop.key("End")
    assert desktop.run(where) == desktop.run('document.querySelectorAll("#days li").length')
    desktop.key("ArrowRight")
    assert desktop.run(where) == desktop.run('document.querySelectorAll("#days li").length'), "there is nothing behind the last one"


# ---------------------------------------------------------------------------------------------------------------------
# Opening things
# ---------------------------------------------------------------------------------------------------------------------

def test_the_list_of_apps(desktop: Page) -> None:
    click(desktop, "#menu")
    assert "Getting the list" in text_of(desktop, "#launcher-note") and desktop.run("document.activeElement.id") == "launcher-search"
    send(desktop, desk_data.apps(60))
    assert desktop.run('document.querySelectorAll("#launcher-list li").length') == 60 and "60 apps" in text_of(desktop, "#launcher-note")
    settle(desktop, 0.3)
    asked = [name for call in calls(desktop) if call[:2] == ["desk", "icons"] for name in call[2]]
    assert 6 < len(asked) < 60 and len(set(asked)) == len(asked), "icons only for those that can be seen"
    send(desktop, {"type": "icon", "id": asked[0], "picture": ICON})
    assert desktop.run("id => document.querySelectorAll(`#launcher [data-icon=\"${id}\"] img`).length", asked[0]) == 1
    desktop.type("note")
    settle(desktop)
    names = desktop.run('[...document.querySelectorAll("#launcher-list .name")].map(e => e.textContent)')
    assert names and all("note" in name.lower() for name in names)
    desktop.key("Enter")
    settle(desktop)
    assert calls(desktop)[-1] == ["desk", "open_app", "app2"] and not desktop.run(LAUNCHER)
    assert desktop.run("document.activeElement.id") == "input", "the next words go to Jarvis"


def test_opening_and_closing_the_launcher(desktop: Page) -> None:
    """The round button and the one in the dock are for the same thing. What is clicked twice closes again."""
    click(desktop, "#menu")
    click(desktop, "#launcher-tabs [data-tab=settings]")
    assert desktop.run(LAUNCHER) == "settings"
    click(desktop, "#menu")
    assert desktop.run(LAUNCHER) == "programs"
    click(desktop, "#favourites li:nth-child(7) button")
    assert not desktop.run(LAUNCHER)
    click(desktop, "#favourites li:nth-child(7) button")
    click(desktop, "#launcher-close")
    assert not desktop.run(LAUNCHER)
    click(desktop, "#menu")
    desktop.type("nothing like this")
    settle(desktop)
    assert text_of(desktop, "#launcher-note").startswith(("Getting the list", "Nothing with that name"))


def test_the_dock(desktop: Page) -> None:
    """Up to seven apps, with the way to talk in the middle and all apps at the end. The maker's name leaves no room for the app's."""
    dock = '[...document.querySelectorAll("#favourites button")].map(b => [b.querySelector(".name").textContent, b.title])'
    assert desktop.run(dock) == [["Chrome", "Open Google Chrome"], ["VS Code", "Open Visual Studio Code"], ["File Explorer", "Open File Explorer"],
                                 ["Talk", "Click and talk (Ctrl+Space)"], ["Notepad", "Open Notepad"], ["Calculator", "Open Calculator"], ["All apps", "All apps"]]
    assert desktop.run('document.querySelectorAll("#favourites [data-icon=app0] img").length') == 1
    send(desktop, choices(favourites=[]))
    assert [name for name, _ in desktop.run(dock)] == ["Talk", "All apps"]
    send(desktop, choices(favourites=[{"id": f"app{n}", "name": f"App {n}"} for n in range(7)]))
    assert [name for name, _ in desktop.run(dock)] == ["App 0", "App 1", "App 2", "App 3", "Talk", "App 4", "App 5", "App 6", "All apps"]


def test_an_app_for_the_dock(desktop: Page) -> None:
    click(desktop, "#menu")
    send(desktop, desk_data.apps(12))
    calls(desktop)
    star = "id => { const b = document.querySelector(`#launcher-list [data-app=\"${id}\"] .star`); b.click(); return b.getAttribute('aria-pressed'); }"
    assert desktop.run(star, "app0") == "true" and desktop.run(star, "app5") == "false"
    assert [call for call in calls(desktop) if call[1] == "favourite"] == [["desk", "favourite", "app0", False], ["desk", "favourite", "app5", True]]


@pytest.mark.parametrize("tab", ["folders", "settings"])
def test_every_place_in_the_launcher(desktop: Page, tab: str) -> None:
    """Python knows all of them, and there is none that only Python knows."""
    asked = []
    count = 0
    while True:
        click(desktop, "#menu")
        click(desktop, f"#launcher-tabs [data-tab={tab}]")
        calls(desktop)
        names = desktop.run('[...document.querySelectorAll("#launcher-list .open")].map(e => e.textContent)')
        if count == len(names):
            break
        count += 1
        desktop.run("n => document.querySelectorAll('#launcher-list .open')[n].click()", count - 1)
        asked += calls(desktop)
        assert not desktop.run(LAUNCHER)
    places = {tuple(call[1:]) for call in asked}
    if tab == "folders":
        assert places == {("folder", name) for name in desks.FOLDERS} | {("windows_page", "pc"), ("windows_page", "bin")}
    else:
        assert places == {("windows_page", name) for name in desks.WINDOWS_PAGES if name not in ("pc", "bin")}


def test_what_is_using_this_pc(desktop: Page) -> None:
    click(desktop, "#ram")
    assert calls(desktop) == desk("programs", True) and "Looking what is running" in text_of(desktop, "#pop-body")
    send(desktop, desk_data.programs())
    rows = desktop.run('[...document.querySelectorAll("#pop-body li")].map(e => e.innerText.replace(/\\s+/g, " "))')
    assert len(rows) == 14 and rows[0] == "Program 0 CPU 100% 97.6 GB Close" and "Close" not in rows[1], "one without a window can't be asked to close"
    press(desktop, "Close", "#pop-body li:first-child")
    send(desktop, desk_data.programs())
    assert calls(desktop) == [] and "Sure?" in text_of(desktop, "#pop-body li:first-child"), "the new list doesn't take the button away"
    press(desktop, "Sure?", "#pop-body")
    assert calls(desktop) == desk("close_program", "program0.exe")
    desktop.key("Escape")
    assert calls(desktop) == desk("programs", False) and desktop.run("document.activeElement.id") == "ram"


def test_the_same_list_from_another_button(desktop: Page) -> None:
    """With the mouse the first one is closed before the click. With the keyboard both happen at once, and the list has to be filled all the same."""
    for name in ("#ram", "#cpu"):
        desktop.run("name => document.querySelector(name).focus()", name)
        desktop.key("Enter")
    assert calls(desktop) == [["desk", "programs", True], ["desk", "programs", False], ["desk", "programs", True]] and pop(desktop) == "What is using this PC"
    desktop.run("document.querySelector('#cpu').focus()")
    desktop.key("Enter")
    assert calls(desktop) == desk("programs", False) and pop(desktop) == "", "the same one again closes it"


def test_another_city(desktop: Page) -> None:
    click(desktop, "#city")
    desktop.key("Enter")
    assert calls(desktop) == []
    desktop.type("Pune")
    desktop.key("Enter")
    settle(desktop)
    assert calls(desktop) == desk("find_city", "Pune") and "Searching" in text_of(desktop, "#pop-body ul")
    send(desktop, {"type": "cities", "items": [], "text": 'No place called "Pune" was found.'})
    assert "No place called" in text_of(desktop, "#pop-body ul")
    send(desktop, desk_data.cities())
    desktop.run('document.querySelectorAll("#pop-body .choice")[2].click()')
    assert calls(desktop) == desk("choose_city", 2) and pop(desktop) == "" and texts(desktop)["weather-time"] == "Getting the weather"


def test_links(desktop: Page) -> None:
    click(desktop, "#links-edit")
    desktop.type("github.com")
    desktop.run("""document.querySelector('#pop-body [aria-label="Name"]').focus()""")
    desktop.type("GitHub")
    desktop.key("Enter")
    settle(desktop)
    assert calls(desktop) == desk("add_link", "GitHub", "github.com") and desktop.run('[...document.querySelectorAll("#pop-body input")].every(e => !e.value)')
    press(desktop, "Remove", "#pop-body li:nth-child(2)")
    press(desktop, "Sure?", "#pop-body")
    assert calls(desktop) == desk("remove_link", "https://whatsapp.example/")
    send(desktop, choices(links=[{"name": "GitHub", "url": "https://github.com/"}]))
    assert text_of(desktop, "#links ul") == "GitHub" and "https://github.com/" in text_of(desktop, "#pop-body ul")


def test_searching_the_web(desktop: Page) -> None:
    """The words go to Google in the owner's own browser, and nowhere else."""
    click(desktop, "#search-words")
    desktop.key("Enter")
    desktop.type("   ")
    desktop.key("Enter")
    assert calls(desktop) == [], "for what?"
    desktop.type("tea & cake? #1")
    desktop.key("Enter")
    assert calls(desktop) == [["open_link", "https://www.google.com/search?q=tea%20%26%20cake%3F%20%231"]]
    desktop.type("चाय")
    desktop.key("Enter")
    assert calls(desktop) == [["open_link", "https://www.google.com/search?q=%E0%A4%9A%E0%A4%BE%E0%A4%AF"]]


# ---------------------------------------------------------------------------------------------------------------------
# The news
# ---------------------------------------------------------------------------------------------------------------------

def titles(page: Page) -> list[str]:                                                                                      # noqa: F811
    return page.run('[...document.querySelectorAll("#headlines .title")].map(e => e.textContent)')


# For a page with this, a second is over after a twentieth of one. Everything that moves keeps its time.
QUICK = "const later = window.setTimeout; window.setTimeout = (job, time, ...more) => later(job, job.name === 'tick' ? time / 20 : time, ...more);"


def test_the_pages_of_the_news(edge: HeadlessEdge, tmp_path: Path) -> None:
    """They turn by themselves, and stand still while the mouse is on them."""
    page = new_page(edge)                                                                                                 # noqa: F811
    page.call("Page.addScriptToEvaluateOnNewDocument", source=QUICK)
    show(page, tmp_path)
    send(page, *usual(), choices())
    first = titles(page)
    assert first[0].startswith("1. ") and len(first) >= 2
    page.wait("one => document.querySelector('#headlines .title')?.textContent !== one", first[0], seconds=5)
    assert titles(page)[0].startswith(f"{len(first) + 1}. ")
    x, y = page.run('(r => [r.left + 20, r.top + 20])(document.getElementById("headlines").getBoundingClientRect())')
    page.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    now = titles(page)
    time.sleep(3.5)
    assert titles(page) == now
    assert page.errors() == []
    page.close()


CHOSEN = """[...document.querySelectorAll('#pop-body [aria-pressed="true"]')].map(e => e.textContent)"""


def test_another_topic(desktop: Page) -> None:
    click(desktop, "#topic")
    assert desktop.run(CHOSEN) == ["Top", "English"]
    press(desktop, "Sport", "#pop-body")
    assert calls(desktop) == desk("news", "sport", "en")
    send(desktop, choices(topic="sport"))
    assert text_of(desktop, "#headlines") == "Getting the news" and text_of(desktop, "#topic") == "Sport" and desktop.run(CHOSEN) == ["Sport", "English"]
    late = {"type": "news", "topic": "top", "language": "en", "as_of": 1, "items": headlines(5, "Late", "x")}
    send(desktop, late)
    assert text_of(desktop, "#headlines") == "Getting the news", "what comes for the topic before doesn't count any more"
    send(desktop, late | {"topic": "sport", "items": []})
    assert text_of(desktop, "#headlines") == "There is no news here."
    send(desktop, late | {"topic": "sport", "items": headlines(5, "In time", "x")})
    assert titles(desktop)[0] == "1. In time"
    send(desktop, {"type": "no_news", "topic": "sport", "language": "en", "text": "There is no connection."})
    assert titles(desktop)[0] == "1. In time", "old news are better than none"
    press(desktop, "हिन्दी", "#pop-body")
    assert calls(desktop) == desk("news", "sport", "hi")
    send(desktop, choices(topic="sport", language="hi"), {"type": "no_news", "topic": "sport", "language": "hi", "text": "There is no connection."})
    assert desktop.run('document.getElementById("headlines").lang') == "hi" and text_of(desktop, "#headlines") == "There is no connection."


def test_every_topic_with_the_keyboard(desktop: Page) -> None:
    """All that Python knows, in both languages. After a choice the focus stays, so that the next one is only a key away."""
    click(desktop, "#topic")
    asked = []
    for n in range(10):
        desktop.run("n => document.querySelectorAll('#pop-body li button')[n].focus()", n)
        desktop.key("Enter")
        asked += [call[2:] for call in calls(desktop)]
        send(desktop, choices(topic=asked[-1][0], language=asked[-1][1]))
        assert desktop.run("n => document.activeElement === document.querySelectorAll('#pop-body li button')[n]", n), asked[-1]
    assert [topic for topic, _ in asked[:8]] == list(news.TOPICS) and {language for _, language in asked[8:]} == {"en", "hi"}


# ---------------------------------------------------------------------------------------------------------------------
# What strangers have written, and what lies on top
# ---------------------------------------------------------------------------------------------------------------------

def test_strange_names_stay_text(page: Page) -> None:                                                                     # noqa: F811
    """Whoever names an app, a song, a drive, a stick, a picture or a headline can't bring a script or a picture into the window."""
    bad = '<img src=x onerror="window.hit = 1">'
    send(page, *usual(), choices(links=[{"name": bad, "url": "https://a.example/"}], favourites=[{"id": bad, "name": bad}]),
         {"type": "disks", "items": [{"drive": "C:", "name": bad, "removable": False, "free": 1, "total": 2}]}, gauges(card=bad, address=bad),
         {"type": "usb", "items": [usb(bad)]}, picture(name=bad), {"type": "notes", "text": bad}, {"type": "model_used", "text": bad},
         {"type": "playing", "title": bad, "artist": bad, "app": bad, "on": True, "at": 1, "length": 9}, weather(city=bad, region=bad, words=bad),
         {"type": "news", "topic": "top", "language": "en", "as_of": 1, "items": [{"title": bad, "source": bad, "url": "https://a.example/", "at": 0}]},
         {"type": "reminders", "items": [reminder(1, bad, 30)], "past": []})
    places = ["links", "favourites", "net", "fan-usb", "frame", "player", "headlines", "next-up", "city", "weather", "model-name"]
    assert page.run("ids => ids.filter(id => !document.getElementById(id).textContent.includes('<img src'))", places) == []
    assert page.run(NOTE) == bad and bad in page.run('document.querySelector("#drives button").title')
    click(page, "#cpu")
    send(page, {"type": "programs", "items": [{"program": bad, "name": bad, "cpu": 1, "memory": 1, "can_close": True}]})
    assert "<img src=x" in text_of(page, "#pop-body")
    click(page, "#city")
    send(page, {"type": "cities", "items": [{"name": bad, "region": bad}], "text": ""})
    assert "<img src=x" in text_of(page, "#pop-body")
    page.key("Escape")
    click(page, "#sky")
    assert "<img src=x" in pop(page).lower()
    click(page, "#menu")
    send(page, {"type": "apps", "items": [{"id": bad, "name": bad}]})
    assert "<img src=x" in text_of(page, "#launcher-list")
    assert page.run("[window.hit, document.querySelectorAll('img[src=\"x\"]').length]") == [None, 0]


def test_a_card_comes_first(desktop: Page) -> None:
    """Whatever lies open closes when Jarvis asks something, so that the question can't be missed. The PC around it goes on."""
    click(desktop, "#clock")
    send(desktop, state("approval"), card())
    assert pop(desktop) == "" and shown(desktop, "#card")
    click(desktop, "#menu")
    assert desktop.run(LAUNCHER) == "programs"
    assert desktop.run("""(([a, b]) => a.right <= b.left || b.right <= a.left)(["launcher", "card"].map(id => document.getElementById(id).getBoundingClientRect()))"""), \
        "in the wide window there is room beside the card"
    click(desktop, "#launcher-search")
    click(desktop, "#launcher-close")
    calls(desktop)
    desktop.key("Escape")
    assert calls(desktop) == [["answer_card", "c1", "no"]], "for a card, Esc is a clear no"


def test_a_click_beside_it_closes_it(desktop: Page) -> None:
    click(desktop, "#clock")
    desktop.click_at(*desktop.run('(r => [r.left + r.width / 2, r.top + 4])(document.getElementById("log").getBoundingClientRect())'))
    assert pop(desktop) == ""
    click(desktop, "#clock")
    click(desktop, "#clock")
    assert pop(desktop) == "", "the same click again closes it"


OPENERS = ("#clock", "#sky", "#city", "#topic", "#colours", "#links-edit", "#cpu", "#fan-system", "#date", "#days li:nth-child(1) button", "#days li:last-child button")
MARGINS = """(r => [r.left, r.top, innerWidth - r.right, innerHeight - r.bottom].map(Math.round))(document.getElementById("pop").getBoundingClientRect())"""


@pytest.mark.parametrize("size", ["small", "here", "screen"])
def test_what_opens_stays_inside_the_window(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    """Also when its button stands at the edge, and when more comes into it while it is open."""
    page = new_page(edge, size)                                                                                           # noqa: F811
    show(page, tmp_path)
    little = [*usual(), choices(links=[]), {"type": "reminders", "items": [], "past": []}]
    send(page, *little)
    seen = [name for name in OPENERS if page.run("s => document.querySelector(s).checkVisibility()", name)]
    assert len(seen) == (3 if size == "small" else len(OPENERS))
    outside = {}
    for name in seen:
        click(page, name)
        for what, more in (("opened", []), ("filled", [desk_data.programs(), desk_data.cities(), *desk_data.full()])):
            send(page, *more)
            settle(page)
            assert pop(page), name
            if min(box := page.run(MARGINS)) < 0:
                outside[name, what] = box
        page.key("Escape")
        send(page, *little)
    assert outside == {} and page.errors() == []
    page.close()


def test_the_page_says_when_nobody_can_see_it(desktop: Page) -> None:
    hide = 'is => { Object.defineProperty(document, "hidden", {get: () => is, configurable: true}); document.dispatchEvent(new Event("visibilitychange")); }'
    desktop.run(hide, True)
    assert calls(desktop) == desk("seen", False)
    desktop.run(hide, False)
    assert calls(desktop) == desk("seen", True)
    # The browser doesn't notice when other windows lie over this one. Python does.
    send(desktop, {"type": "behind", "on": True})
    assert calls(desktop) == desk("seen", False)
    desktop.run(hide, True)
    send(desktop, {"type": "behind", "on": False})
    assert calls(desktop) == [*desk("seen", False), *desk("seen", False)]
    desktop.run(hide, False)
    assert calls(desktop) == desk("seen", True)


def test_everything_is_there_soon_after_the_start(edge: HeadlessEdge, tmp_path: Path) -> None:
    """The parts come in one after another. Nobody has to wait long for them, and none of them stays half there. The first
    picture of a browser that has just been started can take 2 s, and by then an animation may be over, so the times come from its style."""
    page = new_page(edge)                                                                                                 # noqa: F811
    page.call("Page.addScriptToEvaluateOnNewDocument", source="""Animation.prototype.finish = () => {}; window.begun = {};
      addEventListener("animationstart", event => {
        const {animationName, animationDelay, animationDuration} = getComputedStyle(event.target, event.pseudoElement || null);
        const at = animationName.split(", ").indexOf(event.animationName), time = list => parseFloat(list.split(", ")[at]) * 1000;
        begun[event.animationName] = Math.max(begun[event.animationName] ?? 0, time(animationDelay) + time(animationDuration)); }, true);""")
    show(page, tmp_path)
    page.wait('["unfold", "light-up", "grow"].every(name => name in begun)')
    assert max(page.run('["unfold", "light-up", "grow"].map(name => begun[name])')) < 2100
    page.wait('document.getAnimations().every(one => !["unfold", "light-up", "grow"].includes(one.animationName))', seconds=8)
    send(page, *usual())
    settle(page, 0.8)         # what has its value now comes forward
    faint = page.run("""["rail", "left", "second", "centre", "talk", "project", "weather", "links", "right", "dock", "ring", "clock", "fan-system", "fan-disks", "fan-usb"].filter(id =>
      { const s = getComputedStyle(document.getElementById(id)); return Number(s.opacity) !== 1 || !["none", "1"].includes(s.scale); })""")
    assert faint == [] and page.errors() == []
    page.close()


# ---------------------------------------------------------------------------------------------------------------------
# With a running App, which only writes down what it would do to the PC
# ---------------------------------------------------------------------------------------------------------------------

def agree(page: Page) -> None:                                                                                            # noqa: F811
    """A click on the yes of a card that the owner has had in front of them long enough."""
    page.run("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(done, 750))))")          # from its first frame on
    click(page, "#card-yes")


def told(p: Any) -> list[tuple[Any, ...]]:
    """What Windows would have been told."""
    if not p.jarvis.paths.dry_run_log.exists():
        return []
    lines = [json.loads(line) for line in contents(p.jarvis.paths.dry_run_log).splitlines()]
    looks = {"installed_apps", "windows", "volume", "brightness", "bin_content", "app_icon", "clipboard_text"}
    return [(line["action"], *line["args"].values()) for line in lines if line["action"] not in looks]


# Six of the apps of a dry run, the way to talk, and all apps
FILLED = 'document.querySelectorAll("#favourites li").length === 8 && document.querySelector("#cpu b").textContent !== "--"'


@pytest.fixture
def running(live: Callable[..., Any]) -> Any:                                                                             # noqa: F811
    p = live(settings={})
    p.page.wait('document.body.dataset.state === "idle"', seconds=60)
    p.page.wait(FILLED)
    return p


def test_real_clicks_reach_windows(running: Any) -> None:
    page, paths = running.page, running.jarvis.paths                                                                      # noqa: F811
    click(page, "#favourites li:nth-child(5) button")
    wait_until(lambda: ("open_app", "Notepad") in told(running), 5, "the app")
    page.wait('document.getElementById("line").textContent === "Opening Notepad."')
    for place in ("#folders [data-folder=downloads]", "#folders [data-folder=music]", "#energy", "#fan-disks", "#fan-usb", "[data-media=next]", "[data-picture=folder]",
                  "#power [data-power=lock]"):
        click(page, place)
    done = [("open_app", "Notepad"), ("open_path", str(paths.downloads)), ("open_path", str(paths.music)), ("open_in_windows", "ms-settings:batterysaver"),
            ("open_in_windows", "shell:MyComputerFolder"), ("open_in_windows", "ms-settings:connecteddevices"), ("media_key", "next"), ("open_path", str(paths.pictures)), ("lock",)]
    # The pictures take a moment, so another thread does what is clicked there.
    wait_until(lambda: sorted(told(running)) == sorted(done), 5, "the rest")
    assert [action for action in told(running) if action != done[7]] == done[:7] + done[8:], "in the order of the clicks"
    click(page, "#menu")
    page.wait('document.querySelectorAll("#launcher-list li").length === 7')
    page.type("calc")
    page.key("Enter")
    wait_until(lambda: told(running)[-1] == ("open_app", "Calculator"), 5, "the calculator")
    click(page, "#links li:nth-child(3) button")
    wait_until(lambda: told(running)[-1] == ("open_url", "https://www.youtube.com/"), 5, "the link")
    click(page, "#search-words")
    page.type("train times")
    page.key("Enter")
    wait_until(lambda: told(running)[-1] == ("open_url", "https://www.google.com/search?q=train%20times"), 5, "the search")


def test_the_window_does_what_its_buttons_say(running: Any) -> None:
    """The window puts what it can do into the desk. Here is none, so somebody else takes notes."""
    page, desk_of_app, done = running.page, running.jarvis.app.desk, []                                                   # noqa: F811
    desk_of_app.minimise_window, desk_of_app.close_window = lambda: done.append("minimise"), lambda: done.append("close")
    desk_of_app.turn_full_screen = lambda on: done.append("full screen") or True
    for place in ("#minimise", "#full-screen", "#close"):
        click(page, place)
    page.key("F11")
    wait_until(lambda: len(done) == 4, 5, "the window")
    assert done == ["minimise", "full screen", "close", "full screen"]


def test_shutting_down_and_changing_ones_mind(running: Any) -> None:
    """A click, the card, a yes, the countdown over the conversation, and Stop it."""
    page = running.page                                                                                                   # noqa: F811
    click(page, "#power [data-power=shut_down]")
    page.wait('document.getElementById("card").checkVisibility() && document.body.dataset.state === "approval"')
    assert text_of(page, "#card-title") == "Shut down the PC?" and "30 second countdown" in text_of(page, "#card-body")
    page.key("Escape")
    page.wait('!document.getElementById("card").checkVisibility()')
    time.sleep(0.3)
    assert not running.jarvis.app._power.running
    click(page, "#power [data-power=shut_down]")
    page.wait('document.getElementById("card").checkVisibility()')
    agree(page)
    page.wait('document.getElementById("countdown").checkVisibility()')
    assert running.jarvis.app._power.running and "Shutting down" in text_of(page, "#countdown")
    click(page, "#countdown-stop")
    page.wait('!document.getElementById("countdown").checkVisibility()')
    assert not running.jarvis.app._power.running and told(running) == []


def test_the_bin(running: Any) -> None:
    page = running.page                                                                                                   # noqa: F811
    send(page, {"type": "bin", "items": 3, "bytes": 4_500_000})           # a dry run doesn't look by itself
    # Words that were meant for something else, and are sent just as the card opens, don't delete anything.
    page.click("#input")
    page.type("yes")
    page.run("""(() => { const look = () => document.getElementById("card").checkVisibility()
      ? document.getElementById("input").dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true, cancelable: true})) : requestAnimationFrame(look); look(); })()""")
    click(page, "#bin-empty")
    page.wait('document.getElementById("card").checkVisibility()')
    assert "for good" in text_of(page, "#card") and "3 items, 4.3 MB" in text_of(page, "#card-body")
    page.wait('document.getElementById("line").textContent.startsWith("Answer the card first")')
    assert told(running) == [] and page.run('[document.getElementById("card").checkVisibility(), document.getElementById("input").value]') == [True, "yes"]
    agree(page)
    page.wait('document.querySelector("[data-now=bin]").textContent.startsWith("0 items")')
    assert told(running) == [("empty_bin",)]


def test_a_timer_with_everything_behind_it(running: Any) -> None:
    """The reminder of a click is the same as one from the conversation: Claude finds it, and it is there after a new start."""
    page, j = running.page, running.jarvis                                                                                # noqa: F811
    click(page, "#clock")
    page.type("Turn off the oven")
    press(page, "1 min", "#pop-body")
    page.wait('document.querySelector("[data-now=next]").textContent.includes("Turn off the oven")')
    assert re.fullmatch(r"0:\d\d|1:00", texts(page)["timer"])
    assert [r.text for r in j.app._reminders.active()] == ["Turn off the oven"] and "Turn off the oven" in contents(j.paths.reminders_file)
    turn = j.ask("call list_reminders {}")
    assert any("Turn off the oven" in json.dumps(body, ensure_ascii=False) for body in j.bodies) and turn.problems == []
    page.key("Escape")
    # A page that had to be loaded again is told everything once more.
    before = texts(page)
    page.run(f"jarvis.receive([{json.dumps(gauges(memory={'percent': 1, 'used': 1.0, 'total': 1.0}))}])")
    page.wait('document.querySelector("#ram b").textContent !== "1%"')
    assert texts(page)["next"] == before["next"]


def test_the_notepad_with_jarvis_behind_it(running: Any) -> None:
    """What the owner types is in the file, and Jarvis finds it. What Jarvis writes is on the page, also after it was loaded again."""
    page, j = running.page, running.jarvis                                                                                # noqa: F811
    page.wait('!document.getElementById("notes").classList.contains("waits")')
    click(page, "#note")
    page.type("Buy bread")
    file = j.paths.data / "notes.txt"
    wait_until(lambda: file.exists() and contents(file) == "Buy bread", 5, "the file")
    turn = j.ask('call notepad {"action": "add", "text": "Call the bank"}')
    page.wait(f'{NOTE} === "Buy bread\\nCall the bank"')
    assert turn.problems == [] and contents(file) == "Buy bread\nCall the bank"
    click(page, "#note")
    page.key("End", ctrl=True)
    page.type(" on Monday")
    page.run('document.getElementById("note").blur()')
    wait_until(lambda: contents(file).endswith("bank on Monday"), 5, "the file")
    j.ask('call notepad {"action": "get"}')
    assert "Call the bank on Monday" in json.dumps(j.bodies[-1], ensure_ascii=False)


def test_the_sound_from_the_window_to_windows(running: Any) -> None:
    page = running.page                                                                                                   # noqa: F811
    running.jarvis.app.use_desk(("mute", False))                          # in a dry run nobody has asked for the sound yet
    page.wait('!document.getElementById("volume").disabled')
    page.click_at(*slider_at(page, "volume", 0.8))
    wait_until(lambda: any(action[0] == "set_volume" for action in told(running)), 5, "the sound")
    page.wait('/^(7[5-9]|8[0-5])$/.test(document.querySelector("[data-now=volume]").textContent)')
    settle(page, 0.3)
    value = [action[1] for action in told(running) if action[0] == "set_volume"][-1]
    assert page.run('Number(document.getElementById("volume").value)') == value and 75 <= value <= 85


def test_a_page_that_is_loaded_again(running: Any, tmp_path: Path) -> None:
    page = running.page                                                                                                   # noqa: F811
    click(page, "#note")
    page.type("Buy bread")
    page.run('document.getElementById("note").blur()')
    wait_until(lambda: (running.jarvis.paths.data / "notes.txt").exists(), 5, "the notepad")
    show(page, tmp_path)
    page.run('window.toPython(JSON.stringify(["ready", []]))')
    page.wait(FILLED)
    page.wait(f'document.querySelectorAll("#links li").length === 6 && document.body.dataset.state === "idle" && {NOTE} === "Buy bread"')
