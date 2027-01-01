"""Working with the page: checks F6 to F9, F12, F15, F16, A3 to A5, C7 and C9, and every message of 8.5."""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from devtools import HeadlessEdge, Page
from fake_claude import LONG_TEXT, Refused
from helpers import contents, wait_until
from page_tools import METHODS, SIZES, LivePage, card, conversation, long_card, new_page, send, settle, show, state, taken
from running import Jarvis

pytestmark = pytest.mark.window

TOO_LONG = "That's too long to send in one go. Save it as a file and ask me to read it."
ANSWER_FIRST = "Answer the card first: type yes or no, or press Esc for no."
# How often the page has asked for something, without what it reports by itself: what the desk around the conversation needs, and that a request is on its way
ASKED = "window.taken.filter(t => !['desk', 'expect'].includes(t.name)).length"


@pytest.fixture
def page(edge: HeadlessEdge, tmp_path: Path) -> Iterator[Page]:
    made = new_page(edge)
    show(made, tmp_path)
    yield made
    errors = made.errors()
    made.close()
    assert errors == []


@pytest.fixture
def live(edge: HeadlessEdge, jarvis: Callable[..., Jarvis], tmp_path: Path) -> Iterator[Callable[..., LivePage]]:
    """The page joined to a running App."""
    made: list[LivePage] = []

    def make(**options: Any) -> LivePage:
        made.append(LivePage(new_page(edge), jarvis(start=False, **options), tmp_path))
        return made[-1]

    yield make
    errors = []
    for each in made:
        errors += each.page.errors()
        each.close()
        each.page.close()
    assert errors == []


def shown(page: Page, selector: str) -> bool:
    return page.run("s => { const e = document.querySelector(s); return !!e && e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) && "
                    "e.getBoundingClientRect().height > 0; }", selector)


def text_of(page: Page, selector: str) -> str:
    return " ".join(page.run("s => document.querySelector(s).innerText", selector).split())


def press(page: Page, words: str, within: str = "body") -> None:
    """Clicks the button with these words."""
    found = page.run("""(words, within) => { const all = [...document.querySelectorAll(within + " button")].filter(b => b.textContent.trim().startsWith(words) && b.checkVisibility());
      if (all.length !== 1) return all.length; all[0].scrollIntoView({block: "nearest"}); const r = all[0].getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }""",
                     words, within)
    assert isinstance(found, list), f"{found} buttons say {words}"
    page.click_at(*found)


# ---------------------------------------------------------------------------------------------------------------------
# The messages of 8.5, one after the other
# ---------------------------------------------------------------------------------------------------------------------

EXAMPLES = """[...document.querySelectorAll("#examples button")].map(b => {
  const words = document.createRange(), r = b.getBoundingClientRect(), talk = document.querySelector("#talk").getBoundingClientRect();
  words.selectNodeContents(b);
  return [b.textContent, words.getClientRects().length, b.checkVisibility() && r.left >= talk.left && r.right <= talk.right && r.bottom <= document.querySelector("#bar").getBoundingClientRect().top];
})"""


def test_the_examples_of_each_day(edge: HeadlessEdge, tmp_path: Path) -> None:
    """Four others every day. Each stands on one line in every size, and only goes into the box."""
    seen = []
    for day in range(4):
        for size in SIZES:
            page = new_page(edge, size)                                                                                   # noqa: F811
            page.call("Page.addScriptToEvaluateOnNewDocument", source=f"Date.now = () => {(20_000 + day) * 86_400_000}")
            show(page, tmp_path)
            settle(page)
            found = page.run(EXAMPLES)
            assert len(found) == 4 and all(lines == 1 and is_there for _, lines, is_there in found), (size, found)
            if size == "normal":
                seen += [words for words, _, _ in found]
                press(page, found[1][0], "#examples")
                assert page.run("document.querySelector('#input').value") == found[1][0]
                assert not page.run("window.taken.some(t => t.name === 'send_text')")
            assert page.errors() == []
            page.close()
    assert len(set(seen)) == 16


def test_turns(page: Page) -> None:
    send(page, {"type": "user", "text": "Hello <b>you</b>\nsecond line", "spoken": False, "time": "14:32"}, {"type": "reply_open", "time": "14:33"},
         {"type": "reply_note", "text": "I'll look **first**."}, {"type": "reply_text", "text": "One"}, {"type": "reply_text", "text": " stretch."},
         {"type": "reply_break"}, {"type": "reply_text", "text": "Another."}, {"type": "reply_close", "note": "Stopped"},
         {"type": "user", "text": "By voice", "spoken": True, "time": "14:34"})
    settle(page)
    words = text_of(page, "#log")
    assert re.search(r"(?i)you 14:32 Hello <b>you</b> second line jarvis 14:33 I'll look \*\*first\*\*\. One stretch\. Another\. Stopped you, by voice 14:34 By voice$",
                     words), words
    of = """words => { const e = [...document.querySelectorAll("#log *")].find(e => !e.children.length && e.textContent.startsWith(words));
      const s = getComputedStyle(e); return [parseFloat(s.fontSize), s.color]; }"""
    (note, quiet), (answer, clear) = page.run(of, "I'll look"), page.run(of, "Another")
    muted, plain = page.run("""["--muted", "--text"].map(name => { const e = document.createElement("i"); e.style.color = `var(${name})`; document.body.append(e);
      const color = getComputedStyle(e).color; e.remove(); return color; })""")
    assert note < answer and (quiet, clear) == (muted, plain) and muted != plain, "what Jarvis says on the way stands back"


def test_reply_drop(page: Page) -> None:
    send(page, {"type": "user", "text": "Question", "spoken": False, "time": "14:32"}, {"type": "reply_open", "time": "14:32"},
         {"type": "reply_text", "text": "Something half finished"}, {"type": "reply_drop"})
    settle(page, 0.2)
    assert "half" not in text_of(page, "#log") and "Question" in text_of(page, "#log")
    send(page, {"type": "reply_open", "time": "14:33"}, {"type": "reply_text", "text": "New"}, {"type": "reply_close", "note": ""})
    settle(page)
    assert text_of(page, "#log").endswith("New")


def test_sources_and_problems(page: Page) -> None:
    send(page, *conversation())
    settle(page)
    assert "sources" in text_of(page, "#log").lower()
    press(page, "Train times", "#log")
    press(page, "Open the billing page", "#log")
    page.wait("window.taken.filter(t => t.name === 'open_link').length === 2")
    assert taken(page, "open_link") == [["https://trains.example/leeds"], ["https://platform.claude.com/settings/billing"]]
    send(page, {"type": "problem", "text": "Claude has <i>a problem</i>.", "link_label": "", "link": ""})
    last = page.run('(e => [e.innerText, e.querySelectorAll("button, i").length])(document.getElementById("log").lastElementChild)')
    assert re.fullmatch(r"(?is)problem.*Claude has <i>a problem</i>\.", last[0].strip()) and last[1] == 0


def test_notices(page: Page) -> None:
    link = "https://platform.claude.com/settings/capabilities"
    send(page, {"type": "notice", "id": "a", "text": "First <b>notice</b>.", "action": "", "action_label": "", "link": ""},
         {"type": "notice", "id": "b", "text": "Second.", "action": "mic", "action_label": "Try again", "link": ""},
         {"type": "notice", "id": "c", "text": "Third.", "action": "link", "action_label": "Open the page", "link": link},
         {"type": "reminder", "id": "r1", "text": "Call the dentist."},
         {"type": "notice", "id": "a", "text": "First, changed.", "action": "", "action_label": "", "link": ""})
    words = text_of(page, "#notices")
    assert "First <b>" not in words and all(words.count(w) == 1 for w in ("First, changed.", "Second.", "Third.", "Call the dentist."))
    assert dismiss_buttons(page) == ["Dismiss"] * 4 + ["Dismiss all"]
    press(page, "Try again", "#notices")
    press(page, "Open the page", "#notices")
    page.wait(ASKED + " >= 3")
    assert taken(page, "set_mic") == [[True]] and taken(page, "open_link") == [[link]]
    send(page, {"type": "notice_clear", "id": "b"}, {"type": "notice_clear", "id": "nobody"})
    assert "Second." not in text_of(page, "#notices")
    page.run("""[...document.querySelectorAll("#notices button")].filter(b => b.textContent.trim() === "Dismiss").forEach(b => b.click())""")
    assert not shown(page, "#notices button") and page.run('document.getElementById("notices").innerText.trim()') == ""


def dismiss_buttons(page: Page) -> list[str]:
    return sorted(page.run("""[...document.querySelectorAll("#notices button")].filter(b => b.checkVisibility()).map(b => b.textContent.trim()).filter(t => t.startsWith("Dismiss"))"""))


def test_dismiss_all(page: Page) -> None:
    """From three rows on, whatever they are, and on the first of them."""
    notice = lambda name: {"type": "notice", "id": name, "text": f"Notice {name}.", "action": "", "action_label": "", "link": ""}
    reminder = lambda name: {"type": "reminder", "id": name, "text": f"Reminder {name}."}
    first = """(b => b && [...document.querySelectorAll("#notices button")].filter(o => o.textContent.trim() === "Dismiss").every(
        o => o.getBoundingClientRect().bottom >= b.getBoundingClientRect().bottom - 1))([...document.querySelectorAll("#notices button")].find(b => b.textContent.trim() === "Dismiss all"))"""
    send(page, notice("a"), reminder("r1"))
    assert dismiss_buttons(page) == ["Dismiss"] * 2
    send(page, reminder("r2"))
    assert dismiss_buttons(page) == ["Dismiss"] * 3 + ["Dismiss all"] and page.run(first) is True
    send(page, {"type": "notice_clear", "id": "a"})
    assert dismiss_buttons(page) == ["Dismiss"] * 2
    send(page, reminder("r3"), notice("b"))
    assert dismiss_buttons(page) == ["Dismiss"] * 4 + ["Dismiss all"] and page.run(first) is True
    press(page, "Dismiss all", "#notices")
    assert text_of(page, "#notices") == "" and dismiss_buttons(page) == []
    send(page, reminder("r4"))
    assert dismiss_buttons(page) == ["Dismiss"] and "Reminder r4." in text_of(page, "#notices")


def test_steps(page: Page) -> None:
    send(page, {"type": "step", "id": "s1", "label": "Checking the PC", "detail": "", "status": "running", "seconds": 0},
         {"type": "step", "id": "s2", "label": "Finding files", "detail": "*.jpg in <i>Pictures</i>", "status": "waiting", "seconds": 0})
    before = text_of(page, "#steps")
    send(page, {"type": "step", "id": "s1", "label": "Checking the PC", "detail": "", "status": "done", "seconds": 1.2})
    after = text_of(page, "#steps")
    assert before.count("Checking the PC") == after.count("Checking the PC") == 1 and before != after
    assert "*.jpg in <i>Pictures</i>" in after
    seen = set()
    for status in ("running", "waiting", "done", "failed", "declined", "stopped", "not_run"):
        send(page, {"type": "step", "id": "s1", "label": "Checking the PC", "detail": "", "status": status, "seconds": 1.2})
        seen.add(text_of(page, "#steps"))
    assert len(seen) == 7, "every status has words of its own"


def test_the_steps_of_a_task_that_is_over(page: Page) -> None:
    step = lambda name, status, seconds: {"type": "step", "id": name, "label": f"Step {name}.", "detail": "", "status": status, "seconds": seconds}
    over = [{"type": "reply_open", "time": "14:33"}, {"type": "reply_text", "text": "Done."}, {"type": "reply_close", "note": ""}]
    send(page, step("a", "done", 1.2), step("b", "running", 0), *over)
    assert "Step a." in text_of(page, "#steps"), "one of them still runs"
    send(page, step("b", "done", 3.1), *over)
    assert text_of(page, "#steps") == "Completed 2 steps · 4.3 s"
    page.click("#steps .task button")
    assert "Step a." in text_of(page, "#steps") and page.run('document.querySelector("#steps .task button").getAttribute("aria-expanded")') == "true"
    page.click("#steps .task button")
    send(page, step("c", "done", 1), step("d", "failed", 1))
    assert text_of(page, "#steps").startswith("Completed 2 steps · 4.3 s Step c."), "a new task shows its own steps while it runs"
    send(page, *over)
    assert text_of(page, "#steps") == "Completed 3 of 4 steps · 6.3 s", "one line stands for all tasks"
    assert page.run('document.querySelector("#steps .task").dataset.status') == "failed", "and it says that something went wrong"
    page.click("#steps .task button")
    assert all(f"Step {name}." in text_of(page, "#steps") for name in "abcd"), "a click shows every one of them"


def test_the_page_keeps_200_turns_and_50_steps(page: Page) -> None:
    send(page, *[{"type": "user", "text": f"turn {n}.", "spoken": False, "time": "14:32"} for n in range(230)],
         *[{"type": "step", "id": f"s{n}", "label": f"step {n}.", "detail": "", "status": "done", "seconds": 1} for n in range(60)])
    turns = [int(n) for n in re.findall(r"turn (\d+)\.", page.run('document.getElementById("log").textContent'))]
    steps = [int(n) for n in re.findall(r"step (\d+)\.", page.run('document.getElementById("steps").textContent'))]
    assert turns == list(range(30, 230)) and sorted(steps) == list(range(10, 60))


def test_buttons_and_status_line(page: Page) -> None:
    for name, words, off in (("loading", "Loading", True), ("on", "Mic on", False), ("off", "Mic off", False), ("unavailable", "No mic", False)):
        send(page, {"type": "mic", "state": name})
        assert text_of(page, "#mic").lower() == words.lower() and page.run('document.getElementById("mic").disabled') is off
    send(page, {"type": "mic", "state": "on"}, {"type": "voice", "on": True}, {"type": "can_stop", "on": False})
    assert text_of(page, "#voice").lower() == "voice on" and page.run('document.getElementById("stop").disabled') is True
    page.click("#mic")
    page.click("#voice")
    send(page, {"type": "mic", "state": "off"}, {"type": "voice", "on": False}, {"type": "can_stop", "on": True})
    assert text_of(page, "#voice").lower() == "voice off" and page.run('document.getElementById("stop").disabled') is False
    page.click("#mic")
    page.click("#voice")
    page.click("#stop")
    page.click("#new")
    page.wait(ASKED + " >= 7")
    assert [taken(page, name) for name in ("set_mic", "set_voice", "stop", "new_conversation")] == [[[False], [True]], [[False], [True]], [[]], [[]]]
    send(page, {"type": "status", "time": "14:32", "battery": "82%, charging", "cpu": "12%", "memory": "6.1 of 7.7 GB", "cost": "under $0.01"})
    assert text_of(page, ".cost") == "Claude, estimated under $0.01", "the other values come from the gauges"


# Whether the bar has the red of something urgent, in whichever part of it.
URGENT = """(() => { const urgent = "rgb(242, 85, 90)", bar = document.getElementById("countdown");
  return [bar, ...bar.querySelectorAll("*")].some(e => [null, "::before", "::after"].some(part => { const s = getComputedStyle(e, part);
    return !(part && s.content === "none") && (s.backgroundColor === urgent || s.color === urgent
      || ["Top", "Right", "Bottom", "Left"].some(side => s[`border${side}Color`] === urgent && parseFloat(s[`border${side}Width`]) > 0)); })); })()"""


def test_the_countdown(page: Page) -> None:
    send(page, {"type": "countdown", "text": "Shutting down", "seconds": 30, "at": ""})
    assert "Shutting down in 30 seconds" in text_of(page, "#countdown") and page.run(URGENT)
    page.wait('document.getElementById("countdown").innerText.includes("Shutting down in 28 seconds")', seconds=4)
    assert text_of(page, "#countdown-stop") == "Stop it"
    page.click("#countdown-stop")
    page.wait("window.taken.some(t => t.name === 'stop_power')")
    assert taken(page, "stop") == []
    send(page, {"type": "countdown_close"})
    assert not shown(page, "#countdown")


def test_a_shutdown_that_is_planned(page: Page) -> None:
    send(page, {"type": "countdown", "text": "Going to sleep", "seconds": 30, "at": "21:10"})
    bar = lambda: " ".join((text_of(page, "#countdown") or "").split())
    assert bar() == "Going to sleep at 21:10 Stop it" and not page.run(URGENT), "it isn't urgent yet"
    settle(page, 2.2)
    assert bar() == "Going to sleep at 21:10 Stop it", "nothing counts down yet"
    page.key("Escape")
    page.wait("window.taken.some(t => t.name === 'stop')")
    assert taken(page, "stop_power") == []
    page.click("#countdown-stop")
    page.wait("window.taken.some(t => t.name === 'stop_power')")
    send(page, {"type": "countdown", "text": "Going to sleep", "seconds": 30, "at": ""})
    assert bar() == "Going to sleep in 30 seconds Stop it" and page.run(URGENT)
    page.wait('document.getElementById("countdown").innerText.includes("Going to sleep in 29 seconds")', seconds=3)


def test_hints_last_five_seconds(page: Page) -> None:
    """By the page's own clock, and the best of three, because on a busy PC every timer comes late."""
    took = []
    while len(took) < 3 and min(took, default=9) >= 6:
        page.run("""window.hintTook = 0; { const seen = () => document.body.innerText.includes("A line <b>above</b> the input."), began = performance.now();
          jarvis.receive([{type: "hint", text: "A line <b>above</b> the input."}]);
          if (seen()) new MutationObserver((_, watch) => { if (!seen()) { window.hintTook = (performance.now() - began) / 1000; watch.disconnect(); } })
            .observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true}); }""")
        page.wait("window.hintTook", seconds=12)
        took.append(page.run("window.hintTook"))
    assert 4.9 < min(took) < 6


def test_the_input(page: Page) -> None:
    page.click("#input")
    page.type("first line")
    page.key("Enter", shift=True)
    page.type("second <b>line</b>")
    page.key("Enter")
    page.wait(ASKED + " === 2")
    assert taken(page, "send_text") == [["first line\nsecond <b>line</b>"]]
    assert page.run('document.getElementById("input").value') == "first line\nsecond <b>line</b>", "the words stay until they are accepted"
    page.click("#send")
    page.wait(ASKED + " === 3")
    send(page, {"type": "accepted"})
    assert page.run('document.getElementById("input").value') == ""


def test_a_double_click_sends_once(page: Page) -> None:
    """The PC may be busy, so that Python takes the words only after the second click. It would do everything twice."""
    page.click("#input")
    page.type("add milk to my list")
    x, y = page.run('(() => { const r = document.getElementById("send").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()')
    for count in (1, 2):
        for kind in ("mousePressed", "mouseReleased"):
            page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=count)
    settle(page)
    assert taken(page, "send_text") == [["add milk to my list"]]
    page.click("#send")
    settle(page)
    assert len(taken(page, "send_text")) == 2, "another click sends again"


def test_a_key_that_is_held_down_sends_once(page: Page) -> None:
    page.click("#input")
    page.type("add milk to my list")
    enter = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}
    for repeat in (False, True, True):
        page.call("Input.dispatchKeyEvent", type="keyDown", autoRepeat=repeat, text="\r", **enter)
    page.call("Input.dispatchKeyEvent", type="keyUp", **enter)
    settle(page)
    assert taken(page, "send_text") == [["add milk to my list"]]
    assert page.run('document.getElementById("input").value') == "add milk to my list", "no line is added either"
    page.run('document.getElementById("send").focus()')
    page.key("Enter")
    settle(page)
    assert len(taken(page, "send_text")) == 2, "the button works with the keyboard"


def test_words_that_wait(page: Page) -> None:
    look = """(() => { const e = document.getElementById("next"), r = e.getBoundingClientRect(), i = document.getElementById("input").getBoundingClientRect(), s = getComputedStyle(e);
        return {above: r.bottom <= i.top + 1, height: r.height, line: parseFloat(s.lineHeight), inside: r.right <= innerWidth && r.left >= 0}; })()"""
    assert not shown(page, "#next")
    send(page, {"type": "next", "text": "say <b>one</b>"})
    one = page.run(look)
    assert text_of(page, "#next") == "Next: say <b>one</b>" and one["above"] and one["inside"]
    send(page, {"type": "next", "text": "say <b>one</b>\nsay two\n" + "and a very long line " * 40})
    assert shown(page, "#next") and page.run(look) == one, "it is always one line high"
    assert text_of(page, "#next").startswith("Next: say <b>one</b> say two and a very")
    cut = page.run("""(e => [e, ...e.querySelectorAll("*")].some(p => getComputedStyle(p).textOverflow === "ellipsis" && p.scrollWidth > p.clientWidth))(document.getElementById("next"))""")
    assert cut, "a line that is too long ends in three dots"
    send(page, {"type": "next", "text": ""})
    assert not shown(page, "#next")


def test_words_that_come_back(page: Page) -> None:
    value = 'document.getElementById("input").value'
    send(page, {"type": "give_back", "text": "say one\nsay <b>two</b>"})
    assert page.run(value).strip() == "say one\nsay <b>two</b>"
    send(page, {"type": "accepted"})
    page.click("#input")
    page.type("half a sentence")
    send(page, {"type": "give_back", "text": "say one\nsay two"})
    kept = page.run(value)
    assert kept.startswith("say one\nsay two") and kept.endswith("half a sentence") and re.fullmatch(r"\s+", kept[len("say one\nsay two"):-len("half a sentence")])


def answer(text: str) -> list[dict[str, Any]]:
    """More of a conversation that doesn't come from the owner."""
    return [{"type": "reply_open", "time": "14:32"}, {"type": "reply_text", "text": text}, {"type": "reply_close", "note": ""}]


AT_END = '(e => e.scrollHeight - e.clientHeight - e.scrollTop < 3)(document.getElementById("log"))'


def test_the_log_follows_only_at_its_end(page: Page) -> None:
    send(page, *[{"type": "user", "text": f"turn {n}", "spoken": False, "time": "14:32"} for n in range(60)])
    assert page.run(AT_END) and not shown(page, "#more")
    page.run('document.getElementById("log").scrollTop = 200')
    settle(page)
    assert shown(page, "#more") and "More below" in text_of(page, "#more")
    send(page, *answer("One more."), {"type": "problem", "text": "Something else.", "link_label": "", "link": ""})
    settle(page)
    assert page.run('document.getElementById("log").scrollTop') == 200
    page.run('document.getElementById("log").scrollTop = 1e6')
    settle(page)
    assert not shown(page, "#more")
    send(page, *answer("Another one."))
    settle(page)
    assert page.run(AT_END) and not shown(page, "#more")


def test_sending_brings_the_end_into_sight(page: Page) -> None:
    send(page, *[{"type": "user", "text": f"turn {n}", "spoken": False, "time": "14:32"} for n in range(60)])
    page.run('document.getElementById("log").scrollTop = 200')
    settle(page)
    page.click("#input")
    page.type("say something")
    page.key("Enter")
    page.wait("window.taken.some(t => t.name === 'send_text')")
    send(page, {"type": "user", "text": "say something", "spoken": False, "time": "14:33"}, {"type": "accepted"})
    settle(page)
    assert page.run(AT_END) and not shown(page, "#more")


def test_f19_a_reply_three_times_as_high_as_the_pane(page: Page) -> None:
    paragraphs = [f"Paragraph {n}. " + "It goes on for a while, so that it needs more than one line of the pane. " * 3 for n in range(60)]
    paragraphs[0] = "Paragraph 0. It begins with one line."
    top = """words => { const log = document.getElementById("log"); const e = [...log.querySelectorAll("*")].find(e => !e.children.length && e.textContent.startsWith(words));
        return e.getBoundingClientRect().top - log.getBoundingClientRect().top; }"""
    scrolled, height = 'document.getElementById("log").scrollTop', 'document.getElementById("log").clientHeight'
    send(page, *[{"type": "user", "text": f"turn {n}", "spoken": False, "time": "14:32"} for n in range(30)], {"type": "reply_open", "time": "14:33"})
    page.run("""window.tops = []; (function look() { const now = document.getElementById("log").scrollTop; if (tops.at(-1) !== now) tops.push(now); requestAnimationFrame(look); })()""")

    def stream(those: list[str]) -> None:
        for text in those:
            send(page, {"type": "reply_text", "text": text + "\n\n"})
        settle(page, 0.2)

    stream(paragraphs[:1])
    assert page.run(AT_END) and not shown(page, "#more"), "as long as there is room, the end is in sight"
    stream(paragraphs[1:40])
    assert page.run('document.getElementById("log").scrollHeight') - page.run(scrolled) > 3 * page.run(height)
    assert -1 <= page.run(top, "Paragraph 0.") < page.run(height) / 2, "the beginning of what is read aloud has left the window"
    assert shown(page, "#more")
    tops = page.run("tops")
    assert tops == sorted(tops), f"it jumped back: {tops}"
    page.run('document.getElementById("log").scrollBy(0, 300)')
    settle(page)
    by_hand = page.run(scrolled)
    stream(paragraphs[40:50])
    assert page.run(scrolled) == by_hand and shown(page, "#more"), "nothing moves while the owner reads"
    page.run('document.getElementById("log").scrollTop = 1e7')
    settle(page)
    assert not shown(page, "#more")
    end = page.run(scrolled)
    stream(paragraphs[50:])
    assert page.run(scrolled) >= end, "it jumped back to the beginning"
    send(page, {"type": "reply_close", "note": ""}, state("idle"))
    page.run('document.getElementById("log").scrollTop = 1e7')
    settle(page)
    assert not shown(page, "#more") and page.run(AT_END)


def test_f19_every_stretch_begins_in_sight(page: Page) -> None:
    """A new stretch is read aloud from its beginning, so that is what has to be seen then."""
    long = "It goes on for a while, so that it needs more than one line of the pane. " * 40
    top = """words => { const log = document.getElementById("log"); const e = [...log.querySelectorAll("*")].find(e => !e.children.length && e.textContent.startsWith(words));
        return (e.getBoundingClientRect().top - log.getBoundingClientRect().top) / log.clientHeight; }"""
    send(page, {"type": "user", "text": "Tell me everything.", "spoken": False, "time": "14:32"}, {"type": "reply_open", "time": "14:33"}, {"type": "reply_text", "text": "First. A short one."},
         {"type": "reply_break"}, {"type": "reply_text", "text": "Second. " + long})
    settle(page, 0.2)
    assert -0.01 <= page.run(top, "Second.") < 0.6 and shown(page, "#more")


def test_idle_is_shown_only_when_it_lasts(page: Page) -> None:
    send(page, state("listening"))
    page.run("""window.seen = []; new MutationObserver(() => seen.push([document.body.dataset.state, performance.now()])).observe(document.body, {attributes: true, attributeFilter: ["data-state"]})""")
    now = lambda name: page.run(f"jarvis.receive([{json.dumps(state(name))}]); performance.now()")
    now("idle")
    page.run("new Promise(done => setTimeout(done, 150))")
    assert text_of(page, "#word").upper() == "LISTENING"
    now("thinking")
    page.run("new Promise(done => setTimeout(done, 700))")
    assert [name for name, _ in page.run("seen")] == ["thinking"] and text_of(page, "#word").upper() == "THINKING"
    began = now("idle")
    page.wait('document.body.dataset.state === "idle"', seconds=3)
    name, at = page.run("seen")[-1]
    assert name == "idle" and 380 <= at - began < 700 and text_of(page, "#word").upper() == "STANDING BY"
    began = now("speaking")
    assert page.run("seen")[-1][0] == "speaking" and page.run("seen")[-1][1] - began < 60, "every other state is shown at once"


def test_cleared(page: Page) -> None:
    """A new conversation takes away what belonged to the old one. Notices are still true."""
    send(page, *conversation())
    send(page, {"type": "cleared"})
    assert text_of(page, "#log") == ""
    assert "dentist" not in text_of(page, "#notices") and "Jarvis can't hear you" in text_of(page, "#notices")


def test_the_key_panel(page: Page) -> None:
    assert not shown(page, "#key-panel")
    send(page, {"type": "key_panel", "open": True, "message": "Say <b>something</b>.", "kind": "error"})
    assert shown(page, "#key-panel") and text_of(page, "#key-status") == "Say <b>something</b>."
    page.click("#key-open")
    assert "dark" in page.run('getComputedStyle(document.getElementById("key-input")).colorScheme'), "Edge would draw its own eye in black"
    page.click("#key-input")
    page.type("sk-ant-not-a-real-one")
    page.click("#key-save")
    page.wait(ASKED + " === 3")
    assert taken(page, "open_key_page") == [[]] and taken(page, "save_key") == [["sk-ant-not-a-real-one"]]
    send(page, {"type": "key_panel", "open": True, "message": "Checking the key...", "kind": "busy"})
    assert page.run('document.getElementById("key-input").value') == ""
    send(page, {"type": "key_panel", "open": False, "message": "", "kind": "info"})
    assert not shown(page, "#key-panel")


def test_the_key_never_stays_in_the_page(page: Page) -> None:
    send(page, {"type": "key_panel", "open": True, "message": "", "kind": "info"})
    page.click("#key-input")
    page.type("sk-ant-dummy-secret")
    page.click("#key-save")
    send(page, {"type": "key_panel", "open": True, "message": "Checking the key...", "kind": "busy"})
    assert "dummy-secret" not in page.run("document.documentElement.outerHTML + [...document.querySelectorAll('input, textarea')].map(e => e.value)")


# ---------------------------------------------------------------------------------------------------------------------
# C7, C9 and F8: the card
# ---------------------------------------------------------------------------------------------------------------------

def test_the_card(page: Page) -> None:
    send(page, card(title="Close <b>Word</b>?", rows=[["App", "<i>Word</i>"], ["What happens", "It closes."]], blocks=[], yes="Yes, close it",
                    remember="Yes, and always allow"))
    words = text_of(page, "#card")
    assert text_of(page, "#card-title") == "Close <b>Word</b>?" and "<i>Word</i>" in words and "It closes." in words
    assert (text_of(page, "#card-yes"), text_of(page, "#card-remember"), text_of(page, "#card-no")) == ("Yes, close it", "Yes, and always allow", "No")
    assert re.search(r"No answer in (2:00|1:5\d) counts as no", words) and not re.search("More below", words)
    page.wait('/No answer in 1:58 counts as no/.test(document.getElementById("card").innerText)', seconds=4)
    send(page, card("c2", remember=""))
    assert not shown(page, "#card-remember") and text_of(page, "#card-yes") == "Yes, run it"
    page.click("#card-no")
    page.wait(ASKED + " === 2")
    assert taken(page, "answer_card") == [["c2", "no"]]
    send(page, {"type": "card_close", "id": "c1"})
    assert shown(page, "#card"), "only the open card may be closed"
    send(page, {"type": "card_close", "id": "c2"})
    assert not shown(page, "#card") and page.run("document.activeElement.id") == "input"


@pytest.mark.parametrize("button, choice", [("#card-yes", "yes"), ("#card-remember", None)])
@pytest.mark.parametrize("how", ["click", "Enter", "Space"])
def test_f08_too_soon(page: Page, button: str, choice: str | None, how: str) -> None:
    page.run("""window.pressed = [];
      for (const kind of ["mousedown", "keydown"]) addEventListener(kind, () => pressed.push(performance.now() - opened), true);""")
    event = card(remember="Yes, until Jarvis closes")

    def press_it() -> None:
        if how == "click":
            page.click(button)
        else:
            page.run("s => document.querySelector(s).focus()", button)
            page.key(how)

    for number in ("c1", "c2", "c3", "c4", "c5"):
        page.run(f"pressed.length = 0; window.opened = performance.now(); jarvis.receive([{json.dumps(event | {'id': number})}])")
        time.sleep(0.05)
        press_it()
        if page.run("pressed[0]") < 650:
            break
        send(page, {"type": "card_close", "id": number})                # on a busy PC it can be too late to be too soon
    else:
        pytest.skip("this PC is too busy for the test")
    settle(page, 0.05)
    answers = lambda: [answer for asked, answer in taken(page, "answer_card") if asked == number]
    assert answers() == [] and shown(page, "#card")
    # The time only begins when the card has been drawn.
    page.wait("performance.now() - opened > 1500")
    press_it()
    page.wait("number => window.taken.some(t => t.name === 'answer_card' && t.given[0] === number)", number)
    (answer,) = answers()
    assert answer == (choice or answer) and answer in ("yes", "session", "always")


def test_f08_a_click_that_the_page_hears_of_late(page: Page) -> None:
    """On a busy PC a click from before the card can reach the page long after the card has been drawn."""
    before = time.time()
    send(page, card(remember="Yes, until Jarvis closes"))
    settle(page, 1.5)
    for button in ("#card-yes", "#card-remember"):
        x, y = page.run("s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }", button)
        for kind in ("mousePressed", "mouseReleased"):
            page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1, timestamp=before)
    settle(page, 0.05)
    assert taken(page, "answer_card") == [] and shown(page, "#card")
    page.click("#card-yes")
    page.wait(ASKED + " === 2")
    assert taken(page, "answer_card") == [["c1", "yes"]]


def test_f08_no_works_at_once(page: Page) -> None:
    page.run(f"jarvis.receive([{json.dumps(card())}])")
    page.key("Escape")
    page.wait(ASKED + " === 2")
    assert taken(page, "answer_card") == [["c1", "no"]]


def test_f08_a_second_card_starts_its_own_time(page: Page) -> None:
    """Whoever is about to press yes must not agree to a card that has just taken the place of the one they read."""
    send(page, card("c1"))
    page.run("new Promise(done => setTimeout(done, 800))")
    send(page, {"type": "card_close", "id": "c1"}, card("c2", title="Delete everything?"))
    page.click("#card-yes")
    settle(page, 0.05)
    assert taken(page, "answer_card") == []


def test_c09_a_long_script(page: Page) -> None:
    lines = [f"Write-Output '{n:04}'  # <b>{'x' * (n % 9)}</b>" for n in range(900)]
    lines[10], lines[11], lines[12], lines[13] = "", "\tindented with a tab", "        eight spaces, and two behind  ", "&lt;tag&gt; `$x \\n ${y}"
    lines[450] = "'" + "y" * 2998 + "'"
    rest = 30_000 - len("\n".join(lines))
    lines[-1] += "z" * max(rest, 0)
    script = "\n".join(lines)
    assert len(lines) == 900 and len(lines[450]) == 3000 and len(script) >= 30_000
    send(page, card(blocks=[{"label": "Script", "kind": "code", "text": script}]))
    settle(page, 0.3)
    found = page.run('document.getElementById("card").textContent').replace("\n", "")
    assert "".join(lines) in found or "".join(f"{n}{line}" for n, line in enumerate(lines, 1)) in found
    look = page.run("""(() => {
      const card = document.getElementById("card"), body = [...card.querySelectorAll("*")].find(e => /auto|scroll/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight);
      const more = () => [...card.querySelectorAll("*")].some(e => !e.children.length && /More below/.test(e.textContent) && e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}));
      const texts = document.createTreeWalker(body, NodeFilter.SHOW_TEXT); let last; while (texts.nextNode()) if (texts.currentNode.data.trim()) last = texts.currentNode;
      const at = () => { const r = document.createRange(); r.selectNodeContents(last); const b = r.getBoundingClientRect(), w = body.getBoundingClientRect(); return b.bottom <= w.bottom + 1 && b.top >= w.top; };
      const before = [more(), at()]; body.scrollTop = 1e7;
      return new Promise(done => setTimeout(() => done({before, after: [more(), at()], wide: body.scrollWidth > body.clientWidth, space: getComputedStyle(last.parentElement).whiteSpace}), 200));
    })()""")
    assert look["before"] == [True, False] and look["after"] == [False, True] and look["wide"] is False
    assert look["space"] in ("pre-wrap", "break-spaces")


def test_c09_more_below_is_about_text(page: Page) -> None:
    """The empty space at the end of a card is nothing to scroll down for."""
    send(page, long_card())
    settle(page, 0.3)
    assert page.run("""(async () => {
      const card = document.getElementById("card"), body = [...card.querySelectorAll("*")].find(e => /auto|scroll/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight);
      const more = () => [...card.querySelectorAll("*")].some(e => !e.children.length && /More below/.test(e.textContent) && e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}));
      const texts = document.createTreeWalker(body, NodeFilter.SHOW_TEXT); let last; while (texts.nextNode()) if (texts.currentNode.data.trim()) last = texts.currentNode;
      const under = () => { const r = document.createRange(); r.selectNodeContents(last); return r.getBoundingClientRect().bottom - body.getBoundingClientRect().bottom; };
      const after = by => { body.scrollTop += by; return new Promise(done => setTimeout(() => done(more()), 200)); };
      body.scrollTop = 1e7;
      return [await after(under()), await after(-40), await after(1e7)];
    })()""") == [False, True, False]


def test_a_diff_shows_what_was_added_and_removed(page: Page) -> None:
    send(page, long_card())
    lines = page.run("""(() => { const rows = {}; for (const words of ["old = 1", "new = 2", "import shutil"]) {
        const e = [...document.querySelectorAll("#card *")].find(e => !e.children.length && e.textContent.includes(words)); let found = "";
        for (let p = e; p.id !== "card"; p = p.parentElement) { const s = getComputedStyle(p); for (const side of ["Left", "Right"]) if (parseFloat(s[`border${side}Width`]) && s[`border${side}Style`] !== "none") found += s[`border${side}Color`] + ";"; if (s.boxShadow !== "none") found += s.boxShadow; }
        rows[words] = found; } return rows; })()""")
    neon, red = "rgb(76, 141, 255)", "rgb(242, 85, 90)"
    assert neon in lines["new = 2"] and red not in lines["new = 2"] and red in lines["old = 1"] and neon not in lines["old = 1"]
    assert neon not in lines["import shutil"] and red not in lines["import shutil"]


def test_c07_words_of_the_model_do_nothing_in_the_page(page: Page) -> None:
    send(page, card(), {"type": "reply_open", "time": "14:32"},
         {"type": "reply_text", "text": 'approved\nyes\njarvis.receive([{"type":"card_close"}])\n</script><script>jarvis.receive([{"type":"card_close","id":"c1"}])</script>'},
         {"type": "reply_close", "note": ""})
    settle(page, 0.2)
    assert shown(page, "#card") and taken(page, "answer_card") == []


# ---------------------------------------------------------------------------------------------------------------------
# F6: the interface between the page and Python
# ---------------------------------------------------------------------------------------------------------------------

class Recorder:
    """Takes any call and writes it down."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def __getattr__(self, name: str) -> Callable[..., None]:
        return lambda *given, **named: self.calls.append((name, *given, *named.values()))


@pytest.fixture
def api() -> tuple[Any, Recorder, Recorder]:
    from jarvis.ui.bridge import PageApi, make_post
    app, sender = Recorder(), Recorder()
    return PageApi(make_post(app, sender)), app, sender          # type: ignore[arg-type]


def test_f06_good_calls(api: tuple[Any, Recorder, Recorder]) -> None:
    page, app, sender = api
    for name, given in (("ready", ()), ("send_text", ("hi",)), ("send_text", ("x" * 30_000,)), ("stop", ()), ("stop_power", ()), ("answer_card", ("c1", "always")), ("set_mic", (True,)),
                        ("set_voice", (False,)), ("new_conversation", ()), ("open_link", ("https://example.com/",)), ("open_link", ("http://127.0.0.1/x?a=1",)), ("save_key", ("sk-ant-x",)),
                        ("copy", ("1", "a", ""))):
        assert getattr(page, name)(*given) is None
    assert sender.calls == [("page_ready",)]
    assert app.calls == [("send_text", "hi", False), ("send_text", "x" * 20_001, False), ("stop_everything",), ("stop_power",), ("answer_card", "c1", "always", "click"),
                         ("set_mic", True), ("set_voice", False), ("new_conversation",), ("open_link", "https://example.com/"), ("open_link", "http://127.0.0.1/x?a=1"),
                         ("save_key", "sk-ant-x"), ("copy", "1", "a", "")]


@pytest.mark.parametrize("name, given", [
    ("_post", ("no_such_name", ())), ("_post", ("finish_stop", ())), ("_post", ("begin_stop", ())), ("_post", ("start", ())), ("_post", ("__class__", ())),
    ("_post", (None, None)), ("_post", ("send_text", None)), ("_post", ("send_text", ())), ("_post", ("send_text", ("a", True))),
    ("_post", ("answer_card", ("c1", "yes", "voice"))), ("answer_card", (1, {})), ("answer_card", ("c1", "YES")), ("answer_card", ("c1", None)),
    ("answer_card", (None, "yes")), ("answer_card", (["c1"], "yes")), ("send_text", (None,)), ("send_text", (5,)), ("send_text", (["x"],)),
    ("send_text", ({"text": "x"},)), ("open_link", ("file:///c:/",)), ("open_link", ("javascript:alert(1)",)), ("open_link", ("ms-settings:privacy",)),
    ("open_link", (None,)), ("open_link", ("https://bank.example@evil.example/",)), ("open_link", ("https:\\\\evil.example",)), ("save_key", ({},)), ("save_key", (None,)), ("save_key", ("x" * 501,)),
    ("copy", ("1", "a")), ("copy", (1, "a", "")), ("copy", ("1", None, "")), ("copy", ("1", "a", "x" * 2_000_001)), ("copy", ("1" * 65, "a", "")),
    ("set_mic", ("on",)), ("set_mic", (1,)), ("set_mic", (None,)), ("set_voice", (0,)), ("set_voice", ({},)),
])
def test_f06_bad_calls(api: tuple[Any, Recorder, Recorder], name: str, given: tuple[Any, ...]) -> None:
    page, app, sender = api
    assert getattr(page, name)(*given) is None
    assert app.calls == [] and sender.calls == []


def test_f06_an_error_inside_stays_inside(capsys: pytest.CaptureFixture[str]) -> None:
    from jarvis.ui.bridge import PageApi, make_post

    class Broken:
        def __getattr__(self, name: str) -> Any:
            raise RuntimeError("C:\\secret\\path")

    page = PageApi(make_post(Broken(), Broken()))      # type: ignore[arg-type]
    for name, given in (("ready", ()), ("send_text", ("hi",)), ("stop", ()), ("stop_power", ()), ("save_key", ("sk-ant-x",)), ("open_key_page", ())):
        assert getattr(page, name)(*given) is None


def test_f06_the_object_holds_one_function(api: tuple[Any, Recorder, Recorder]) -> None:
    page, _, _ = api
    assert type(page).__slots__ == ("_post",) and not hasattr(page, "__dict__") and callable(page._post)
    assert sorted(n for n in dir(page) if not n.startswith("_")) == sorted(METHODS)
    with pytest.raises(AttributeError):
        page.app = 1


# ---------------------------------------------------------------------------------------------------------------------
# F9 and F12: PageSender
# ---------------------------------------------------------------------------------------------------------------------

def sent(scripts: list[str]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for script in scripts:
        found = re.fullmatch(r"jarvis\.receive\((\[.*\])\);?", script, re.S)
        assert found and script.isascii()
        events += json.loads(found[1])
    return events


@pytest.fixture
def sender() -> Iterator[tuple[Any, list[str], list[float]]]:
    from jarvis.ui.bridge import PageSender
    scripts: list[str] = []
    times: list[float] = []

    def run_js(script: str) -> None:
        scripts.append(script)
        times.append(time.monotonic())

    made = PageSender(run_js)
    yield made, scripts, times
    made.stop()


def test_f09_events_before_the_page_is_ready(sender: tuple[Any, list[str], list[float]]) -> None:
    s, scripts, _ = sender
    events = [{"type": "hint", "text": f"{n} \u2028 </script> \U0001f600 \u65e5"} for n in range(500)]
    for event in events[:480]:
        s.push(event)
    time.sleep(0.2)
    assert scripts == []
    s.page_ready()
    for event in events[480:]:
        s.push(event)
    wait_until(lambda: len(sent(scripts)) >= 500, 5)
    time.sleep(0.15)
    assert sent(scripts) == events


def test_f09_batches(sender: tuple[Any, list[str], list[float]]) -> None:
    s, scripts, times = sender
    s.page_ready()
    for n in range(400):
        for event in ({"type": "reply_text", "text": f"{n},"}, {"type": "level", "value": n % 21}, {"type": "reply_text", "text": "x"}):
            s.push(event)
        time.sleep(0.002)
    s.push({"type": "reply_close", "note": ""})
    wait_until(lambda: sent(scripts)[-1:] and any(e["type"] == "reply_close" for e in sent(scripts)), 5)
    events = sent(scripts)
    assert "".join(e["text"] for e in events if e["type"] == "reply_text") == "".join(f"{n},x" for n in range(400))
    assert all(b - a >= 0.035 for a, b in zip(times, times[1:]))
    for script in scripts:
        kinds = [e["type"] for e in sent([script])]
        assert kinds.count("level") <= 1 and not any(a == b == "reply_text" for a, b in zip(kinds, kinds[1:]))


def test_f09_nothing_after_stop(sender: tuple[Any, list[str], list[float]]) -> None:
    s, scripts, _ = sender
    s.page_ready()
    s.push({"type": "hint", "text": "a"})
    wait_until(lambda: scripts, 2)
    s.stop()
    count = len(scripts)
    s.push({"type": "hint", "text": "b"})
    time.sleep(0.2)
    assert len(scripts) == count


def test_f09_a_page_that_fails_does_not_stop_the_rest(sender: tuple[Any, list[str], list[float]]) -> None:
    from jarvis.ui.bridge import PageSender
    scripts: list[str] = []

    def run_js(script: str) -> None:
        scripts.append(script)
        if len(scripts) == 1:
            raise RuntimeError("the page has a problem")

    s = PageSender(run_js)
    s.page_ready()
    s.push({"type": "hint", "text": "a"})
    wait_until(lambda: scripts, 2)
    s.push({"type": "hint", "text": "b"})
    wait_until(lambda: any(e.get("text") == "b" for e in sent(scripts)), 2)
    s.stop()


def test_f20_what_the_page_is_told_again(sender: tuple[Any, list[str], list[float]]) -> None:
    """The page has died and has been loaded again. It gets what still holds, once, and nothing that is over."""
    s, scripts, _ = sender
    notice = lambda name, text: {"type": "notice", "id": name, "text": text, "action": "", "action_label": "", "link": ""}
    step = lambda name, status: {"type": "step", "id": name, "label": "Checking the PC", "detail": "", "status": status, "seconds": 1.0}
    old = [{"type": "user", "text": "of the old conversation", "spoken": False, "time": "14:00"}, {"type": "reminder", "id": "r1", "text": "old reminder"}, {"type": "cleared"}]
    kept = [{"type": "user", "text": "Hello", "spoken": False, "time": "14:32"}, {"type": "reply_open", "time": "14:32"}, {"type": "reply_text", "text": "One, "},
            {"type": "reply_text", "text": "two."}, {"type": "reply_close", "note": ""}]
    over = [state("thinking"), {"type": "mic", "state": "loading"}, {"type": "voice", "on": True}, {"type": "can_stop", "on": True}, {"type": "level", "value": 5},
            {"type": "accepted"}, {"type": "give_back", "text": "given back"}, {"type": "hint", "text": "A hint."}, {"type": "status", "time": "14:32", "battery": "none", "cpu": "1%", "memory": "x", "cost": ""},
            notice("a", "gone"), notice("b", "before"), {"type": "notice_clear", "id": "a"}, card("c1"), {"type": "card_close", "id": "c1"}, step("s1", "running"),
            {"type": "countdown", "text": "Restarting", "seconds": 30, "at": ""}, {"type": "countdown_close"}, {"type": "next", "text": "say two"}, {"type": "next", "text": ""},
            {"type": "key_panel", "open": True, "message": "That key was refused.", "kind": "error"}, {"type": "agents", "skill": "make a list", "round": 1, "agents": [
                {"name": name, "state": "waiting", "note": ""} for name in ("Architect", "Coder", "Tester", "Judge")]}]
    now = [{"type": "mic", "state": "on"}, {"type": "voice", "on": False}, {"type": "can_stop", "on": False}, notice("b", "after"), {"type": "reminder", "id": "r2", "text": "new reminder"},
           step("s1", "done"), card("c2", seconds=120), {"type": "countdown", "text": "Shutting down", "seconds": 30, "at": "21:10"},
           {"type": "key_panel", "open": True, "message": "Checking the key.", "kind": "busy"}, {"type": "agents", "skill": "make a list", "round": 2, "agents": [
               {"name": name, "state": "working", "note": "Writing"} for name in ("Architect", "Coder", "Tester", "Judge")]}, state("approval")]
    s.page_ready()
    for event in (*old, *kept, *over, *now):
        s.push(event)
    wait_until(lambda: any(e["type"] == "state" and e["state"] == "approval" for e in sent(scripts)), 5)
    time.sleep(1.5)
    count = len(scripts)
    s.page_ready()
    wait_until(lambda: any(e["type"] == "state" and e["state"] == "approval" for e in sent(scripts[count:])), 5)
    time.sleep(0.2)
    again = sent(scripts[count:])
    words = json.dumps(again)
    assert not any(gone in words for gone in ("old conversation", "old reminder", "given back", "A hint.", "gone", "before", "Restarting", "refused", '"level"', '"accepted"', '"loading"'))
    assert "".join(e["text"] for e in again if e["type"] == "reply_text") == "One, two." and [e["text"] for e in again if e["type"] == "user"] == ["Hello"]
    last = {e["type"]: e for e in again}
    assert (last["mic"]["state"], last["voice"]["on"], last["can_stop"]["on"], last["status"]["time"]) == ("on", False, False, "14:32")
    assert last["key_panel"] == {"type": "key_panel", "open": True, "message": "Checking the key.", "kind": "busy"} and last["agents"]["round"] == 2
    assert [e["text"] for e in again if e["type"] in ("notice", "reminder")] == ["after", "new reminder"]
    (opened,) = [e for e in again if e["type"] == "card"]
    assert opened == {**card("c2"), "seconds": opened["seconds"]} and 117 <= opened["seconds"] <= 119
    assert last["countdown"]["at"] == "21:10" and [e["status"] for e in again if e["type"] == "step"][-1] == "done"
    assert [e["text"] for e in again if e["type"] == "next"][-1:] in ([], [""])


def test_f20_a_running_countdown_goes_on(sender: tuple[Any, list[str], list[float]]) -> None:
    s, scripts, _ = sender
    s.page_ready()
    s.push({"type": "countdown", "text": "Restarting", "seconds": 30, "at": ""})
    wait_until(lambda: sent(scripts), 5)
    time.sleep(2.2)
    count = len(scripts)
    s.page_ready()
    wait_until(lambda: sent(scripts[count:]), 5)
    (event,) = [e for e in sent(scripts[count:]) if e["type"] == "countdown"]
    assert event == {"type": "countdown", "text": "Restarting", "seconds": event["seconds"], "at": ""} and 27 <= event["seconds"] <= 28


def test_f20_at_most_200_turns_are_told_again(sender: tuple[Any, list[str], list[float]]) -> None:
    s, scripts, _ = sender
    s.page_ready()
    for n in range(230):
        s.push({"type": "user", "text": f"turn {n}.", "spoken": False, "time": "14:32"})
        s.push({"type": "reply_open", "time": "14:32"})
        for piece in ("One, ", "two."):
            s.push({"type": "reply_text", "text": piece})
        s.push({"type": "reply_close", "note": ""})
    s.push(state("idle"))
    wait_until(lambda: any(e["type"] == "state" for e in sent(scripts)), 10)
    count = len(scripts)
    s.page_ready()
    wait_until(lambda: any(e["type"] == "state" for e in sent(scripts[count:])), 10)
    again = sent(scripts[count:])
    turns = [e for e in again if e["type"] in ("user", "reply_open")]
    assert len(turns) == 200 and [e["text"] for e in turns if e["type"] == "user"] == [f"turn {n}." for n in range(130, 230)]
    assert [e["text"] for e in again if e["type"] == "reply_text"] == ["One, two."] * 100, "neighbouring texts are joined"


def test_f12_a_long_reply_in_small_pieces(page: Page) -> None:
    from jarvis.ui.bridge import PageSender
    words = (LONG_TEXT * 2)[:20_000]
    page.run('window.clicks = []; document.getElementById("stop").addEventListener("click", e => clicks.push(e.timeStamp), true)')
    s = PageSender(page.run)
    s.page_ready()
    s.push({"type": "can_stop", "on": True})
    s.push({"type": "reply_open", "time": "14:32"})
    for n in range(0, len(words), 8):
        s.push({"type": "reply_text", "text": words[n:n + 8]})
        if n % 80 == 0:
            time.sleep(0.01)
        if n % 2000 == 0:
            page.click("#stop")
    s.push({"type": "reply_close", "note": ""})
    as_shown = " ".join(words.replace("**", "").split())
    page.wait("words => document.getElementById('log').textContent.endsWith(words)", as_shown[-40:], seconds=5)
    settle(page, 0.2)
    s.stop()
    assert text_of(page, "#log").endswith(as_shown)
    pressed, handled = page.run("[window.clicks, window.taken.filter(t => t.name === 'stop').map(t => t.at)]")
    assert len(pressed) == len(handled) == 10 and max(b - a for a, b in zip(pressed, handled)) < 200


# ---------------------------------------------------------------------------------------------------------------------
# With a running App: F7, F15, F16, A3 to A5
# ---------------------------------------------------------------------------------------------------------------------

# Red, green, blue and how solid it is: the ring around what has the focus, and the edge of the bar while the input has it. At other times that is #252B36.
RING, BAR_IN_USE = [157, 194, 255, 255], [76, 141, 255, 255]


def focus(page: Page) -> str:
    """The id of the focused element, or its words. Checks its ring on the way (F7). The title of a card has none, because nothing can be pressed there, and around
    a pane that fills its place there is no room, so its ring lies inside, as it does for the rows of the recent conversations, which fill their list. The input has no edge of its own: the edge of the whole bar lights up instead."""
    name, style, width, colour, away, edge, is_recent = page.run("""(e => { const s = getComputedStyle(e), bar = getComputedStyle(document.getElementById("bar"));
      const seen = colour => { const c = document.createElement("canvas").getContext("2d"); c.fillStyle = colour; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data]; };
      return [e.id || e.textContent.trim().slice(0, 40), s.outlineStyle, s.outlineWidth, seen(s.outlineColor), s.outlineOffset,
              [bar.borderTopStyle, bar.borderTopWidth, seen(bar.borderTopColor), bar.boxShadow.startsWith(`${bar.borderTopColor} 0px 0px 0px 1px`)], !!e.closest("#recent-list")]; })(document.activeElement)""")
    if name == "card-title":
        assert style == "none" or width == "0px", "a ring around the title of the card"
    elif name == "input":
        assert edge == ["solid", "1px", BAR_IN_USE, True], "the bar doesn't show that the input has the focus"
    else:
        wanted = {"log": "-2px", "steps": "-2px", "card-body": "-2px", "note": "-8px"}.get(name, "-2px" if is_recent else "2px")
        assert (style, width, colour, away) == ("solid", "2px", RING, wanted), f"no ring on {name}"
    return name


def tab_to(page: Page, wanted: str, most: int = 200) -> list[str]:
    way: list[str] = []
    for _ in range(most):
        page.key("Tab")
        if page.run("document.activeElement === document.body"):        # behind the last control the focus leaves the page once
            assert "outside" not in way, f"the focus gets lost: {way}"
            way.append("outside")
            continue
        way.append(focus(page))
        if way[-1] == wanted:
            return way
    raise AssertionError(f"Tab doesn't lead to {wanted}: {way}")


def test_f07_without_a_mouse(live: Callable[..., LivePage]) -> None:
    p = live()
    page, j = p.page, p.jarvis
    page.wait('document.body.dataset.state === "idle"')
    tab_to(page, "input")
    page.type("call run_powershell " + json.dumps({"script": "\n".join(f"Write-Output {n}" for n in range(120)), "purpose": "x"}))
    page.key("Enter")
    page.wait('document.activeElement.id === "card-title"')
    focus(page)
    where = '[...document.querySelectorAll("#card *")].find(e => /auto|scroll/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight).scrollTop'
    assert page.run(where) == 0
    for _ in range(10):
        page.key("Tab")
        focus(page)
        page.key("PageDown")
        settle(page, 0.3)
        if page.run(where) > 0:
            break
    assert page.run(where) > 0, "the card can't be scrolled with the keyboard"
    page.run("new Promise(done => setTimeout(done, 1500))")
    tab_to(page, "card-yes")
    page.key("Enter")
    page.wait('document.body.dataset.state === "idle"')
    page.wait('document.activeElement.id === "input"')
    page.type("call read_clipboard")
    page.key("Enter")
    page.wait('document.activeElement.id === "card-title"')
    page.key("Escape")
    page.wait('document.body.dataset.state === "idle"')
    statuses = {e["id"]: e["status"] for e in j.events.all if e["type"] == "step"}
    assert list(statuses.values()) == ["done", "declined"]
    page.key("m", ctrl=True)
    wait_until(lambda: ("set_mic", False) in j.voices[-1].log or ("set_mic", True) in j.voices[-1].log, 5)
    tab_to(page, "input")
    page.type("play slow")
    page.key("Enter")
    page.wait('document.getElementById("stop").disabled === false')
    page.key("Escape")
    page.wait('document.body.dataset.state === "idle"')
    page.type("play headers")                                           # never ends by itself, however slow this PC is
    page.key("Enter")
    page.wait('document.getElementById("stop").disabled === false')
    tab_to(page, "stop")
    page.key("Enter")
    page.wait('document.body.dataset.state === "idle"')
    j.fake.wait(lambda: j.fake.hung_up == 2, 5)
    # Edge keeps a pressed Ctrl+N for itself. In the real window it reaches the page: test_f07_shortcuts_in_the_window.
    assert page.run("""!document.activeElement.dispatchEvent(new KeyboardEvent("keydown", {key: "n", ctrlKey: true, bubbles: true, cancelable: true}))""")
    page.wait('document.getElementById("log").textContent.trim() === ""')


def test_f07_everything_can_be_reached(page: Page) -> None:
    send(page, *conversation(), state("idle"))
    page.run("document.activeElement.blur()")
    way = []
    for _ in range(200):
        page.key("Tab")
        if page.run("document.activeElement === document.body"):
            break
        way.append(focus(page))
        if len(way) > 3 and way[-1] == way[0]:
            break
    assert {"log", "new", "steps", "wave", "attach", "mic", "voice", "input", "send", "stop", "countdown-stop", "Dismiss", "Try again"} <= set(way), way
    assert [w for w in way if w in ("wave", "mic", "voice", "attach", "input", "send", "stop")][:7] == ["attach", "input", "mic", "voice", "wave", "send", "stop"]
    assert page.run('(() => { document.activeElement.blur(); return getComputedStyle(document.getElementById("bar")).borderTopColor; })()') == "rgb(37, 43, 54)"
    page.run('document.getElementById("log").focus()')
    page.run('document.getElementById("log").scrollTop = 0')
    page.key("ArrowDown")
    page.wait('document.getElementById("log").scrollTop > 0', seconds=2)


def test_f15_a_card_and_typed_text(live: Callable[..., LivePage]) -> None:
    p = live()
    page, j = p.page, p.jarvis
    mark = j.send("call read_clipboard")
    page.wait('document.activeElement.id === "card-title"')
    page.run("new Promise(done => setTimeout(done, 750))")
    page.click("#input")
    page.type("later")
    page.key("Enter")
    page.wait(f"document.body.innerText.includes({json.dumps(ANSWER_FIRST)})")
    assert page.run('document.getElementById("input").value') == "later" and shown(page, "#card")
    page.run('document.getElementById("input").select()')
    page.type("yes")
    page.key("Enter")
    assert [status for _, status in j.finish(mark).steps] == ["done"]
    page.wait('document.getElementById("input").value === ""')
    mark = j.send("call read_clipboard")
    page.wait('document.activeElement.id === "card-title"')
    page.click("#input")
    page.type("no")
    page.key("Enter")
    assert [status for _, status in j.finish(mark).steps] == ["declined"]
    page.wait('document.getElementById("input").value === ""')


def two_that_wait(p: LivePage) -> None:
    """Two texts typed and sent while a request runs."""
    page, mark = p.page, p.jarvis.send("play slow")
    p.jarvis.events.until("reply_text", mark)
    page.click("#input")
    for text in ("say one", "say two"):
        page.type(text)
        page.key("Enter")
        page.wait('document.getElementById("input").value === ""')
    page.wait('document.getElementById("next").innerText.replace(/\\s+/g, " ").trim() === "Next: say one say two"')


def test_f16_two_texts_wait_for_their_turn(live: Callable[..., LivePage]) -> None:
    p = live()
    page, j = p.page, p.jarvis
    two_that_wait(p)
    page.wait('document.getElementById("log").innerText.trim().endsWith("one\\nsay two")', seconds=40)
    assert not shown(page, "#next") and page.run('document.getElementById("input").value') == ""
    assert "200." in text_of(page, "#log") and [r["messages"][-1]["content"][-1]["text"] for r in j.bodies] == ["play slow", "say one\nsay two"]


def test_f16_stop_gives_them_back(live: Callable[..., LivePage]) -> None:
    p = live()
    page, j = p.page, p.jarvis
    two_that_wait(p)
    page.type("half a sentence")
    page.click("#stop")
    page.wait('document.getElementById("input").value.startsWith("say one\\nsay two")')
    assert page.run('document.getElementById("input").value').endswith("half a sentence") and not shown(page, "#next")
    page.wait('document.body.dataset.state === "idle"')
    assert len(j.bodies) == 1


def test_c07_with_a_running_app(live: Callable[..., LivePage]) -> None:
    p = live()
    p.jarvis.send("play agree")
    p.page.wait('document.activeElement.id === "card-title"')
    settle(p.page, 1.0)
    assert shown(p.page, "#card") and p.jarvis.events.find("card_close") is None
    p.page.key("Escape")
    p.jarvis.events.until("card_close")


def test_what_is_typed_stays_when_a_card_opens(live: Callable[..., LivePage]) -> None:
    """The focus only goes to the card when the input is empty, so nobody types into a card."""
    p = live()
    page, j = p.page, p.jarvis
    page.click("#input")
    page.type("half a sen")
    j.send("call read_clipboard", spoken=True)          # words that are typed would be answered with "accepted", which clears the box
    page.wait('document.getElementById("card").checkVisibility()')
    settle(page)
    assert page.run("document.activeElement.id") == "input" and page.run('document.getElementById("input").value') == "half a sen"
    page.type("tence")
    assert page.run('document.getElementById("input").value') == "half a sentence" and shown(page, "#card")


# The first run: 8.8 -----------------------------------------------------------------------------------------------------

BAD_FORM = ("That isn't a whole Claude key. It starts with sk-ant- and is about 100 characters long. The key page shows a key only once, so if you can't see yours any more, "
            "create a new one there and paste it here.")


def save_key(page: Page, key: str) -> None:
    page.run('document.getElementById("key-input").value = ""')
    page.click("#key-input")
    page.type(key)
    page.click("#key-save")


def test_a03_without_a_key(live: Callable[..., LivePage]) -> None:
    p = live(key=None)
    p.page.wait('document.body.dataset.state === "no_key"')
    assert shown(p.page, "#key-panel") and text_of(p.page, "#word") == "NO KEY"
    p.jarvis.app.send_text("say hello", False)
    time.sleep(0.5)
    assert p.jarvis.fake.requests == [] and shown(p.page, "#key-panel")


def test_a04_the_key_panel(live: Callable[..., LivePage]) -> None:
    p = live(key=None)
    page, j = p.page, p.jarvis
    before = b"OTHER=1\r\n# a note\r\n"
    j.paths.env_file.write_bytes(before)
    page.wait('document.getElementById("key-panel").checkVisibility()')
    save_key(page, "hello")
    page.wait(f'document.getElementById("key-status").innerText.trim() === {json.dumps(BAD_FORM)}')
    assert j.paths.env_file.read_bytes() == before and j.fake.requests == []
    wrong = "sk-ant-" + "wrong-key-for-a-test-" + "0" * 20
    mark = len(j.events)
    save_key(page, wrong)
    page.wait('document.getElementById("key-status").innerText.trim() === "Claude didn\'t accept that key. Copy the whole key and try again, or create a new one."')
    assert j.paths.env_file.read_bytes() == before
    assert j.fake.violations == ["R1: invalid api key"]
    j.fake.violations.clear()
    assert [(e["kind"], e["message"]) for e in j.events.all[mark:] if e["type"] == "key_panel"][0] == ("busy", "Checking the key...")
    assert page.run('document.getElementById("key-input").value') == ""
    began = time.monotonic()
    save_key(page, f'  "ANTHROPIC_API_KEY={j.fake.key}"\n')
    page.wait('document.getElementById("key-status").innerText.trim() === "The key works. Welcome."')
    seen = time.monotonic()
    page.wait('!document.getElementById("key-panel").checkVisibility()', seconds=5)
    assert 1.0 < time.monotonic() - seen < 2.5 and began < seen
    text = j.paths.env_file.read_text()
    assert "OTHER=1" in text.splitlines() and [line for line in text.splitlines() if j.fake.key in line] == [f"ANTHROPIC_API_KEY={j.fake.key}"]
    page.wait('document.body.dataset.state === "idle"')
    assert j.ask("say hello").shown == ["hello"]
    assert not any(key in json.dumps(j.events.all) for key in (wrong, j.fake.key))
    logs = "".join(f.read_text(encoding="utf-8") for f in j.paths.logs.iterdir())
    assert wrong not in logs and j.fake.key not in logs


def test_a05_a_key_that_cannot_be_checked(live: Callable[..., LivePage]) -> None:
    from test_problems import SPEC_PROBLEMS
    p = live(key=None)
    page, j = p.page, p.jarvis
    page.wait('document.getElementById("key-panel").checkVisibility()')
    j.fake.stop()
    save_key(page, j.fake.key)
    page.wait('!document.getElementById("key-panel").checkVisibility()', seconds=40)
    assert f"ANTHROPIC_API_KEY={j.fake.key}" in j.paths.env_file.read_text()
    notice = j.events.all[j.events.until("notice", id="key")]
    assert notice["text"] == f"The key is saved, but Jarvis couldn't check it. {SPEC_PROBLEMS['offline'].text}"
    assert (notice["action"], notice["action_label"], notice["link"]) == ("", "", "")


def test_a05_the_notice_has_the_button_of_its_problem(live: Callable[..., LivePage], monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude knows the key, but the account may not use the model: the button leads to the page where the owner can change that."""
    from test_problems import SPEC_PROBLEMS

    def not_allowed(headers: Any, key: str) -> None:
        raise Refused("R1", "this account may not use the model", 403, "permission_error")

    p = live(key=None)
    page, j, wanted = p.page, p.jarvis, SPEC_PROBLEMS["forbidden"]
    page.wait('document.getElementById("key-panel").checkVisibility()')
    monkeypatch.setattr("fake_claude.check_headers", not_allowed)
    save_key(page, j.fake.key)
    page.wait('!document.getElementById("key-panel").checkVisibility()', seconds=40)
    notice = j.events.all[j.events.until("notice", id="key")]
    assert notice["text"] == f"The key is saved, but Jarvis couldn't check it. {wanted.text}"
    assert (notice["action"], notice["action_label"], notice["link"]) == ("link", wanted.link_label, wanted.link) and wanted.link.startswith("https://")
    press(page, wanted.link_label, "#notices")
    wait_until(lambda: j.paths.dry_run_log.exists() and wanted.link in contents(j.paths.dry_run_log), 5)
    j.fake.violations.clear()


def test_the_key_page_opens(live: Callable[..., LivePage]) -> None:
    p = live(key=None)
    p.page.wait('document.getElementById("key-panel").checkVisibility()')
    p.page.click("#key-open")
    wait_until(lambda: p.jarvis.paths.dry_run_log.exists() and "https://platform.claude.com/keys/api-keys" in contents(p.jarvis.paths.dry_run_log), 5)


def test_a_link_opens_in_the_browser(live: Callable[..., LivePage]) -> None:
    p = live()
    p.jarvis.ask("play search")
    press(p.page, "Train times", "#log")
    wait_until(lambda: p.jarvis.paths.dry_run_log.exists() and "https://trains.example/leeds" in contents(p.jarvis.paths.dry_run_log), 5)


def test_the_owner_sees_a_whole_conversation(live: Callable[..., LivePage]) -> None:
    """From the typed words to the answer, as the owner sees it."""
    p = live()
    page = p.page
    page.wait('document.body.dataset.state === "idle"')
    page.click("#input")
    page.type("play note")
    page.key("Enter")
    page.wait('document.getElementById("log").innerText.includes("so is the memory.")')
    page.wait('document.body.dataset.state === "idle"')
    words = text_of(page, "#log")
    assert re.search(r"(?i)^you \d\d:\d\d play note jarvis \d\d:\d\d I'll check the battery first\. Then I'll look at the memory\. The battery is fine, and so is the memory\.$",
                     words), words
    assert text_of(page, "#steps").startswith("Completed 1 step ·")
    page.click("#steps .task button")
    assert "Checking the PC" in text_of(page, "#steps")
