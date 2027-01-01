"""Earlier conversations and attached files, as the page of the window shows them."""
from __future__ import annotations

import base64
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import desk_data
from devtools import HeadlessEdge, Page
from page_tools import SCRIPT, SIZES, LivePage, conversation, new_page, send, settle, show, state, taken
from running import Jarvis
from test_page import LAYOUT
from test_page_use import press, shown, text_of

pytestmark = pytest.mark.window

TALKS = [{"id": "20261227-140300", "title": "Plan a trip to Goa", "when": "Today, 14:03", "about": "Plan a trip to Goa Three days in January."},
         {"id": "20261226-090000", "title": SCRIPT, "when": "Yesterday, 09:00", "about": ""}]
PANEL = {"type": "talks_panel", "open": True, "items": TALKS, "message": "", "keep": True}
OPEN = 'document.getElementById("talks-panel").checkVisibility()'
# A file made in the page, which then goes through the same hands as one from the disk
MAKE = """(name, letters, kind) => { const files = new DataTransfer(); files.items.add(new File([letters], name, {type: kind})); window.given = files; return files.files.length; }"""


@pytest.fixture
def page(edge: HeadlessEdge, tmp_path: Path) -> Iterator[Page]:
    made = new_page(edge)
    show(made, tmp_path)
    yield made
    errors = made.errors()
    made.close()
    assert errors == []


@pytest.fixture
def live(edge: HeadlessEdge, jarvis: Callable[..., Jarvis], tmp_path: Path) -> Iterator[LivePage]:
    made = LivePage(new_page(edge), jarvis(start=False), tmp_path)
    yield made
    errors = made.page.errors()
    made.close()
    made.page.close()
    assert errors == []


# Earlier conversations

def test_the_panel(page: Page) -> None:
    assert not shown(page, "#talks-panel")
    page.click("#talks")
    page.key("h", ctrl=True)
    assert taken(page, "open_talks") == [[], []]
    send(page, PANEL)
    assert shown(page, "#talks-panel") and page.run("document.activeElement.id") == "talks-words"
    assert text_of(page, "#talks-list") == f"Plan a trip to Goa Today, 14:03 Plan a trip to Goa Three days in January. {SCRIPT} Yesterday, 09:00"
    assert page.run('document.querySelectorAll("#talks-list img").length') == 0
    page.type("goa")
    page.wait('window.taken.some(t => t.name === "find_talks")')
    assert taken(page, "find_talks") == [["goa"]]
    send(page, PANEL | {"items": TALKS[:1]})
    assert page.run('document.getElementById("talks-words").value') == "goa", "a new list leaves the words alone"
    page.click("#talks-list .open")
    page.click("#talks-list .icon")
    page.click("#talks-keep")
    assert (taken(page, "open_talk"), taken(page, "delete_talk"), taken(page, "keep_talks")) == ([[TALKS[0]["id"]]], [[TALKS[0]["id"]]], [[False]])
    page.key("Escape")
    press(page, "Done")
    assert taken(page, "close_talks") == [[], []] and taken(page, "stop") == []
    send(page, PANEL | {"open": False, "items": []})
    assert not shown(page, "#talks-panel") and page.run("document.activeElement.id") == "input"
    send(page, PANEL)
    assert page.run('document.getElementById("talks-words").value') == "", "it begins anew"


def test_none_yet(page: Page) -> None:
    send(page, PANEL | {"items": [], "message": "There are none yet.", "keep": False})
    assert text_of(page, "#talks-status") == "There are none yet." and page.run('document.getElementById("talks-keep").checked') is False


def test_one_comes_back(page: Page) -> None:
    turns = [{"who": "owner", "text": SCRIPT, "time": "14:03", "spoken": True}, {"who": "jarvis", "text": "**Three** days.\n\n- one\n- two", "time": "14:04", "spoken": False}]
    send(page, {"type": "cleared"}, {"type": "recalled", "id": "a", "when": "Yesterday, 14:03", "turns": turns}, state("idle"))
    settle(page)
    words = text_of(page, "#log")
    assert "earlier conversation, yesterday, 14:03" in words.lower() and SCRIPT in words and "14:04" in words
    assert page.run('[document.querySelectorAll("#log strong").length, document.querySelectorAll("#log li").length, document.querySelectorAll("#log img").length]') == [1, 2, 0]
    send(page, {"type": "user", "text": "And then?", "spoken": False, "time": "15:00"})
    assert text_of(page, "#log").endswith("And then?")


def test_a_job_that_began_by_itself(page: Page) -> None:
    """It isn't the owner who has written that just now."""
    turns = [{"who": "owner", "text": "Tell me the news", "time": "08:00", "spoken": False, "planned": True}, {"who": "jarvis", "text": "Here it is.", "time": "08:01", "spoken": False}]
    send(page, {"type": "cleared"}, {"type": "recalled", "id": "a", "when": "Yesterday, 08:00", "turns": turns}, state("idle"))
    send(page, {"type": "user", "text": "Look at the price", "spoken": False, "time": "15:00", "planned": True}, {"type": "user", "text": "Thanks", "spoken": False, "time": "15:01"})
    settle(page)
    words = text_of(page, "#log")
    assert words.lower().count("planned job") == 2 and words.endswith("Thanks") and "Planned job" not in words.rpartition("Look at the price")[2]


# Attached files

def pieces(page: Page) -> dict[str, tuple[str, bytes]]:
    """Each file that the page has handed over: its name and what is in it."""
    files: dict[str, dict[int, Any]] = {}
    names, counts = {}, {}
    for file_id, name, number, of, data in taken(page, "attach"):
        files.setdefault(file_id, {})[number] = data
        names[file_id], counts[file_id] = name, of
    assert all(sorted(parts) == list(range(counts[file_id])) for file_id, parts in files.items())
    return {file_id: (names[file_id], base64.b64decode("".join(parts[n] for n in sorted(parts)))) for file_id, parts in files.items()}


def choose(page: Page, name: str, letters: str, kind: str = "text/plain") -> None:
    page.run(MAKE, name, letters, kind)
    page.run('(() => { const box = document.getElementById("files"); box.files = window.given.files; box.dispatchEvent(new Event("change")); })()')


def test_chosen(page: Page) -> None:
    big = "0123456789" * 200_000
    choose(page, "big.txt", big)
    choose(page, "empty.txt", "")
    choose(page, "नोट.txt", "नमस्ते")
    page.wait('window.taken.filter(t => t.name === "attach").length >= 5')
    settle(page, 0.2)
    assert sorted(pieces(page).values()) == sorted([("big.txt", big.encode()), ("empty.txt", b""), ("नोट.txt", "नमस्ते".encode())])
    assert max(len(given[4]) for given in taken(page, "attach")) <= 2**20


def test_dropped_and_pasted(page: Page) -> None:
    drop = """kind => { const event = new DragEvent(kind, {bubbles: true, cancelable: true, dataTransfer: window.given}); document.getElementById("log").dispatchEvent(event);
              return event.defaultPrevented; }"""
    paste = """() => { const event = new ClipboardEvent("paste", {bubbles: true, cancelable: true, clipboardData: window.given}); document.getElementById("input").dispatchEvent(event);
               return event.defaultPrevented; }"""
    page.run(MAKE, "a.txt", "dropped", "text/plain")
    assert page.run(drop, "dragover") and taken(page, "attach") == []
    assert page.run(drop, "drop")
    page.wait('window.taken.filter(t => t.name === "attach").length === 1')
    page.run(MAKE, "image.png", "pasted", "image/png")
    assert page.run(f"({paste})()")
    page.wait('window.taken.filter(t => t.name === "attach").length === 2')
    assert sorted(pieces(page).values()) == [("a.txt", b"dropped"), ("image.png", b"pasted")]
    # Cells of Excel come as text and as a picture of them.
    page.run('window.given.setData("text/plain", "1\\t2")')
    assert not page.run(f"({paste})()"), "the text goes into the box, as always"
    send(page, PANEL)
    page.run(MAKE, "b.txt", "x", "text/plain")
    page.run(drop, "drop")
    settle(page, 0.2)
    assert len(taken(page, "attach")) == 2, "nothing goes to what a panel covers"


def test_what_the_page_shows_of_them(page: Page) -> None:
    items = [{"id": "f1", "name": "plan.docx", "state": "ready"}, {"id": "f2", "name": SCRIPT, "state": "unread"}, {"id": "f3", "name": "c.pdf", "state": "reading"}]
    assert not shown(page, "#attached")
    page.click("#send")
    assert taken(page, "send_text") == []
    send(page, {"type": "attached", "items": items})
    assert text_of(page, "#attached") == f"plan.docx {SCRIPT} c.pdf" and page.run('document.querySelectorAll("#attached img").length') == 0
    page.click("#attached li:nth-child(2) button")
    page.click("#send")
    assert taken(page, "detach") == [["f2"]] and taken(page, "send_text") == [[""]], "a file alone is enough"
    send(page, {"type": "attached", "items": []}, {"type": "user", "text": "", "spoken": False, "time": "14:32", "files": ["plan.docx", SCRIPT]})
    assert not shown(page, "#attached") and text_of(page, "#log .files") == f"plan.docx, {SCRIPT}"


def test_enter_waits_for_a_file(page: Page) -> None:
    page.run("""(() => { const real = window.pywebview.api.attach; window.pywebview.api.attach = (...given) => new Promise(done => { window.arrive = () => { real(...given); done(null); }; }); })()""")
    choose(page, "a.txt", "x")
    page.wait("!!window.arrive")
    page.click("#input")
    page.type("Read this")
    for _ in range(3):
        page.key("Enter")
    assert taken(page, "send_text") == []
    page.run("window.arrive()")
    page.wait('window.taken.some(t => t.name === "send_text")')
    settle(page, 0.2)
    assert taken(page, "send_text") == [["Read this"]]


def test_a_file_that_breaks_off(page: Page) -> None:
    """The USB stick it is on is pulled out."""
    page.run("""(() => { const real = FileReader.prototype.readAsDataURL; let n = 0;
                FileReader.prototype.readAsDataURL = function(piece) { ++n < 2 ? real.call(this, piece) : this.onerror(new Event("error")); }; })()""")
    choose(page, "big.txt", "0123456789" * 100_000)
    page.wait("""document.getElementById("line").textContent === "big.txt can't be read." """)
    (file_id, *_), = taken(page, "attach")
    assert taken(page, "detach") == [[file_id]]
    page.click("#input")
    page.type("Go on")
    page.key("Enter")
    assert taken(page, "send_text") == [["Go on"]]


def test_too_large(page: Page) -> None:
    page.run("""(() => { const files = [{name: "film.mp4", size: 31 * 1024 * 1024}], event = new Event("drop", {bubbles: true, cancelable: true});
                Object.defineProperty(event, "dataTransfer", {value: {files, types: ["Files"], dropEffect: "none"}}); document.getElementById("log").dispatchEvent(event); })()""")
    page.wait('document.getElementById("line").textContent.startsWith("film.mp4 has more than 30 MB")')
    assert taken(page, "attach") == []


# How it looks

def _calm_layout() -> str:
    """LAYOUT of test_page.py, which was written for the window before this one, with what the calm window does on purpose. Everything else counts as it did."""
    changes = {
        '"voice-panel", "model-panel"': '"voice-panel", "talks-panel", "model-panel"',
        # Words for those who have the window read to them. They are cut down to nothing, so they can neither lie on something nor be cut off.
        "const shown = e =>": 'const shown = e => !e.closest("#system > * > span") || getComputedStyle(e.closest("#system > * > span")).clipPath !== "inset(50%)" ? visible(e) : false;\n  const visible = e =>',
        # The space around the letters of the clock and of the battery, and around a few buttons, reaches into the empty edge of their card. HELD looks at them.
        "if (style.display ===": 'if (e.matches("#digital, #energy > .faint, #recent > .head, #system > p:has(#voice-name)") || innerWidth < 1080 && e.matches("#system > p:has(#model-name)")) continue;\n    if (style.display ===',
    }
    layout = LAYOUT
    for old, new in changes.items():
        assert layout.count(old) == 1, old
        layout = layout.replace(old, new)
    return layout


CALM_LAYOUT = _calm_layout()
# What may stick out of its own box has to stay inside of its card, with everything in it. The line of the clock is higher than its digits, which leave a seventh free above and below.
HELD = """[["#digital b", "#hud"], ["#energy, #energy > .faint", "#system"], ["#recent > .head, #recent > .head *", "#recent"], ["#system > p:has(#voice-name) *", "#system"],
  ...(innerWidth < 1080 ? [["#system > p:has(#model-name) *", "#system"]] : [])]
  .flatMap(([what, card]) => [...document.querySelectorAll(what)].filter(e => e.checkVisibility({checkVisibilityCSS: true})).filter(e => {
    const r = e.getBoundingClientRect(), c = document.querySelector(card).getBoundingClientRect(), free = e.matches("#digital b") ? r.height / 7 : 0;
    return r.left < c.left || r.right > c.right || r.top + free < c.top || r.bottom - free > c.bottom; }).map(e => `${what}: ${e.textContent.trim().slice(0, 30)} out of ${card}`))"""
LONG_NAMES = ["plan.docx", "a very long name of a file that goes on and on until nobody reads it any more 2026-12-27.xlsx", "photo.jpg", "W" * 100]


def attached(names: list[str]) -> dict[str, Any]:
    return {"type": "attached", "items": [{"id": f"f{n}", "name": name, "state": "ready"} for n, name in enumerate(names)]}


@pytest.mark.parametrize("size", SIZES)
def test_nothing_is_cut_off(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    page = new_page(edge, size)
    show(page, tmp_path)
    send(page, *desk_data.usual(), *[e for e in conversation() if e["type"] not in ("agents", "countdown")], state("idle"))
    send(page, attached(LONG_NAMES))
    settle(page, 0.4)
    assert page.run(CALM_LAYOUT) == [] and page.run(HELD) == []
    long = {"id": "20261225-000000", "title": "W" * 80, "when": "Friday, 25 December 2026, 00:00", "about": "x" * 200}
    send(page, PANEL | {"items": [*TALKS, *[long | {"id": str(n)} for n in range(30)]], "message": "The 100 newest of 240 are shown. Search for others."})
    settle(page, 0.4)
    assert page.run(CALM_LAYOUT) == [] and page.run(HELD) == []
    page.close()


@pytest.mark.parametrize("size", SIZES)
def test_the_first_attached_files_are_whole(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    """More of them can be scrolled to, but the first row stands there with its edges."""
    page = new_page(edge, size)
    show(page, tmp_path)
    send(page, attached(LONG_NAMES))
    settle(page, 0.2)
    for view in ("usual", "large"):
        chip, cross, box = page.run('["#attached li", "#attached li button", "#attached"].map(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.top, r.bottom]; })')
        assert box[0] - .5 <= chip[0] <= cross[0] and cross[1] <= chip[1] <= box[1] + .5, f"{view}: {cross} in {chip} in {box}"
        assert cross[1] - cross[0] >= 24, "large enough to hit"
        page.click("#large")
        settle(page, 0.2)
    page.close()


def test_the_title_of_a_source_can_be_read(page: Page) -> None:
    send(page, *conversation())
    settle(page, 0.2)
    title, address = "A title that goes on for a very long time, because some pages have titles like that", "https://www.station.example/map"
    assert page.run("""(b => [b.title, b.querySelector("bdi").scrollWidth > b.querySelector("bdi").clientWidth])([...document.querySelectorAll(".sources button")].at(-1))""") == [
        f"{title}\n{address}", True]
    page.run("""[...document.querySelectorAll(".sources button")].at(-1).click()""")
    assert taken(page, "open_link") == [[address]], "a click still leads to the address alone"


# With a running Jarvis behind it

def test_all_the_way(live: LivePage) -> None:
    page, j = live.page, live.jarvis
    j.events.wait(lambda: j.app.ready, 20, "the brain")
    choose(page, "list.txt", "eggs and milk")
    page.wait('document.querySelector("#attached li")?.dataset.state === "ready"')
    page.click("#input")
    page.type("say Got it.")
    page.key("Enter")
    page.wait('document.getElementById("log").innerText.includes("Got it.")')
    j.events.wait(lambda: j.events.find("reply_close"), 20, "the end")
    assert "eggs and milk" in j.bodies[-1]["messages"][-1]["content"][1]["text"] and not shown(page, "#attached")
    page.click("#new")
    page.wait('!document.getElementById("log").innerText.includes("Got it.")')
    page.key("h", ctrl=True)
    page.wait(OPEN)
    page.wait('!!document.querySelector("#talks-list .open")')
    page.click("#talks-list .open")
    page.wait(f'!{OPEN} && document.getElementById("log").innerText.includes("Got it.")')
    assert "list.txt" in text_of(page, "#log")
    page.click("#input")
    page.type("say Still here.")
    page.key("Enter")
    page.wait('document.getElementById("log").innerText.includes("Still here.")')
    # The owner's own words are there before Claude has them.
    asked = lambda: [body["messages"] for body in j.bodies if "Still here." in str(body["messages"][-1])]
    j.events.wait(asked, 20, "the second question")
    messages = asked()[0]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"] and "Got it." in messages[1]["content"][0]["text"]
