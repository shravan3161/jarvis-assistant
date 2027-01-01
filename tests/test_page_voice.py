"""The panel for Jarvis's voice and the name in the status line, as the owner sees and uses them (checks H19 and H21 of docs/FEATURE-1-ELEVENLABS.md)."""
from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from desk_data import usual
from devtools import HeadlessEdge, Page
from fake_elevenlabs import FakeElevenLabs
from helpers import contents, wait_until
from page_tools import (FOUR_MODELS, SCRIPT, SIZES, VOICE_NAMES, VOICE_SCENES, LivePage, card, new_page, prepare_voice, send, settle, show, state,
                        taken)
from talking import Talker
from test_looks import CALM_CONTRAST
from test_page import LAYOUT
from test_page_more import CALM_LAYOUT, HELD
from test_page_use import Recorder, api, focus, page, press, shown, tab_to, text_of                                              # noqa: F401

pytestmark = pytest.mark.window

FEW = [{"id": "a1", "name": "Arthur", "about": "male, en-british"}, {"id": "b2", "name": "Colin", "about": "male, British"}, {"id": "c3", "name": "Mum", "about": ""}]

INTRODUCTION = ("ElevenLabs can give Jarvis a more natural voice. That needs a key from your ElevenLabs account. Without one, Jarvis keeps its built-in voice. Open the key page, "
                "sign in and create a key. If you are asked what it may do, allow text to speech, speech to text and reading voices. Copy it straight away. The page shows it only "
                "once. Paste it here and save. Open the key page Your ElevenLabs key Save key")
ALWAYS = ('With ElevenLabs, what you say after "Hey Jarvis" or while Jarvis waits for your answer goes to ElevenLabs as sound, and so does the text Jarvis reads aloud. ElevenLabs '
          'keeps both in the history of your account. Until "Hey Jarvis", nothing you say leaves this PC. It uses the credit of that account, and a free account may not be enough. '
          "You have to be 18 or older. The key is kept in a file on this PC and is only ever sent to ElevenLabs.")
LATER = 'You can also do this later: open Settings at the top right, and there "Voice".'
OPEN = 'document.getElementById("voice-panel").checkVisibility()'


def panel(**more: Any) -> dict[str, Any]:
    return {"type": "voice_panel", "open": True, "has_key": True, "message": "", "kind": "info", "voices": FEW, "chosen": "a1"} | more


NO_KEY = panel(has_key=False, voices=[], chosen="")


def used(text: str = "Voice: Arthur", can_open: bool = True) -> dict[str, Any]:
    return {"type": "voice_used", "text": text, "can_open": can_open}


def words(page: Page) -> str:
    """What stands in the panel, as it was written."""
    text = page.run("""(() => { const texts = document.createTreeWalker(document.getElementById("voice-panel"), NodeFilter.SHOW_TEXT), found = [];
      while (texts.nextNode()) if (texts.currentNode.data.trim() && texts.currentNode.parentElement.checkVisibility()) found.push(texts.currentNode.data);
      return found.join(" "); })()""")
    # A part of the first sentence is only there with Hindi, so the point behind it is a text of its own.
    return re.sub(r" (?=[.,] )", "", re.sub(r"\s+", " ", text)).strip().replace("ElevenLabs key:", "ElevenLabs key")


def controls(page: Page) -> list[tuple[str, str, bool]]:
    """What a screen reader finds in the panel: kind, name, and whether it is chosen."""
    nodes = page.call("Accessibility.getFullAXTree")["nodes"]
    state_of = lambda n: any(p["name"] == "checked" and p["value"].get("value") in (True, "true") for p in n.get("properties", []))
    return [(n["role"]["value"], n["name"]["value"], state_of(n)) for n in nodes if not n["ignored"] and n.get("role", {}).get("value") in ("button", "radio", "textbox")]


# ---------------------------------------------------------------------------------------------------------------------
# H21: how it looks. look.py makes the pictures for the eyes.
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("name", VOICE_SCENES)
def test_h21_nothing_is_cut_off(edge: HeadlessEdge, tmp_path: Path, size: str, name: str) -> None:
    page = new_page(edge, size)
    show(page, tmp_path)
    prepare_voice(page, name)
    # Over the window lies a panel, or nothing. Then it is the calm window itself, with what it does on purpose.
    found = page.run(LAYOUT) if VOICE_SCENES[name] else page.run(CALM_LAYOUT) + page.run(HELD)
    page.close()
    assert found == []


@pytest.mark.parametrize("name", ["voice key", "eight voices"])
def test_h21_contrast(page: Page, name: str) -> None:                                                                    # noqa: F811
    prepare_voice(page, name)
    for kind in ("info", "busy", "error", "ok"):
        send(page, panel(**VOICE_SCENES[name]) | {"kind": kind, "message": "Something to read."})
        settle(page, 0.2)
        result = page.run(CALM_CONTRAST)
        assert result["bad"] == result["fields"] == [] and result["looked"] > 40


# What the calm window once had too faint
def test_save_key_can_be_read_while_it_waits(page: Page) -> None:                                                        # noqa: F811
    prepare_voice(page, "voice key")
    send(page, panel(**VOICE_SCENES["voice key"]) | {"kind": "busy", "message": "Something to read."})
    settle(page, 0.2)
    assert page.run("[...document.querySelectorAll('button:disabled')].some(e => e.textContent === 'Save key' && e.checkVisibility())")
    assert page.run(CALM_CONTRAST)["bad"] == []


@pytest.mark.parametrize("name", ["voice key", "eight voices", "four models"])
def test_the_edge_of_a_field_can_be_seen(page: Page, name: str) -> None:                                                 # noqa: F811
    prepare_voice(page, name)
    assert page.run(CALM_CONTRAST)["fields"] == []


@pytest.mark.parametrize("size", SIZES)
def test_h21_the_name_of_the_voice(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    """It stands in the box "System". A name that is too long ends in "…", and the rest is seen when the mouse rests on it."""
    page = new_page(edge, size)
    show(page, tmp_path)
    prepare_voice(page, "status line")
    height, right, whole, cut, title = page.run("""(e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
      return [r.height, r.right, e.textContent, s.textOverflow === "ellipsis" && e.scrollWidth > e.clientWidth, e.title]; })(document.getElementById("voice-name"))""")
    assert (whole, cut, title) == (VOICE_NAMES[0], True, f"Voice: {VOICE_NAMES[0]}. Choose Jarvis's voice") and height >= 21 and right <= SIZES[size][0]
    cost = page.run("""(e => [e.textContent.replace(/\\s+/g, " ").trim(), e.title])([...document.querySelectorAll("[title]")].find(e => e.textContent.includes("under $0.01")))""")
    assert cost == ["Claude, estimated under $0.01", "What Claude has cost since Jarvis started. ElevenLabs isn't included."]
    page.close()


def test_h21_a_name_is_only_text(page: Page) -> None:                                                                    # noqa: F811
    prepare_voice(page, "eight voices")
    send(page, used(f"Voice: {SCRIPT}"))
    assert page.run('[...document.querySelectorAll("#voice-list bdi")].map(e => e.textContent)') == VOICE_NAMES
    assert page.run('document.getElementById("voice-name").textContent') == SCRIPT
    assert page.run('document.querySelectorAll("#voice-panel img, #voice-name *").length') == 0
    # What makes text run backwards ends with the name.
    row = page.run("""(() => { const bdi = [...document.querySelectorAll("#voice-list bdi")].at(-1), range = document.createRange(); let next = bdi;
      while (!(next = next.nextSibling || next.parentElement.nextSibling).textContent.includes("male")) ;
      range.selectNodeContents(next); return [getComputedStyle(bdi).unicodeBidi, range.getClientRects()[0].left >= bdi.getBoundingClientRect().right - 1]; })()""")
    assert row == ["isolate", True]


# ---------------------------------------------------------------------------------------------------------------------
# 7.2 and 7.3: the words, the buttons and the messages
# ---------------------------------------------------------------------------------------------------------------------

def test_the_words_of_the_voice_panel(page: Page) -> None:                                                               # noqa: F811
    ids = "voice-name voice-panel voice-title voice-open voice-key voice-save voice-status voice-list voice-library voice-change voice-built-in voice-done voice-later".split()
    assert page.run("ids => ids.filter(id => document.querySelectorAll('#' + id).length !== 1)", ids) == [] and not shown(page, "#voice-panel")
    assert text_of(page, "#voice-name") == "built-in" and page.run('document.getElementById("voice-name").disabled') is True
    send(page, NO_KEY)
    assert words(page) == f"Jarvis's voice {INTRODUCTION} {ALWAYS} Skip for now {LATER}"
    assert page.run('(e => [e.type, e.autocomplete, e.placeholder, getComputedStyle(e).colorScheme.includes("dark")])(document.getElementById("voice-key"))') == \
        ["password", "off", "Press Ctrl+V to paste it", True]
    assert page.run('document.getElementById("voice-panel").getAttribute("role")') == "dialog"
    send(page, panel())
    assert words(page) == ("Jarvis's voice The language you talk in Arthur male, en-british Listen Colin male, British Listen Mum Listen Open the voice library Use another key "
                           f"{ALWAYS} Use the built-in voice Done")
    found = controls(page)
    assert [(kind, chosen) for kind, _, chosen in found if kind == "radio"] == [("radio", True), ("radio", False), ("radio", False)]
    assert [name.split()[0] for kind, name, _ in found if kind == "radio"] == ["Arthur", "Colin", "Mum"] and all(re.search("[A-Za-z]{2}", name) for _, name, _ in found)
    send(page, panel(chosen="b2"))
    assert [chosen for kind, _, chosen in controls(page) if kind == "radio"] == [False, True, False]
    send(page, panel(chosen=""))
    assert not any(chosen for _, _, chosen in controls(page))
    page.click("#voice-change")
    settle(page)
    assert words(page) == f"Jarvis's voice {INTRODUCTION} {ALWAYS} Use the built-in voice Done"
    send(page, panel(kind="error", message="Say <b>something</b>."))
    assert shown(page, "#voice-key") and text_of(page, "#voice-status") == "Say <b>something</b>."


def test_the_buttons_of_the_voice_panel(page: Page) -> None:                                                             # noqa: F811
    send(page, used(), state("idle"))
    page.click("#voice-name")
    page.wait("window.taken.some(t => t.name === 'open_voice_panel')")
    send(page, NO_KEY)
    page.click("#voice-open")
    page.click("#voice-key")
    page.type("sk_" + "5" * 30)
    page.click("#voice-save")
    page.wait("window.taken.some(t => t.name === 'save_voice_key')")
    send(page, NO_KEY | {"kind": "busy", "message": "Checking the key..."})
    assert page.run('[document.getElementById("voice-key").value, document.getElementById("voice-save").disabled]') == ["", True]
    assert "5" * 30 not in page.run("document.documentElement.outerHTML + [...document.querySelectorAll('input, textarea')].map(e => e.value)")
    send(page, panel())
    page.click("#voice-library")
    press(page, "Listen", "#voice-list > :nth-child(2)")
    page.click('#voice-list > :nth-child(2) input[type="radio"]')
    page.wait("window.taken.some(t => t.name === 'choose_voice')")
    send(page, panel(kind="busy", message="One moment..."))
    assert page.run('[...document.querySelectorAll("#voice-list button")].map(e => e.disabled)') == [True] * 3
    send(page, panel(chosen="b2", kind="ok", message="Jarvis now speaks as Colin."))
    assert page.run('[...document.querySelectorAll("#voice-list button")].map(e => e.disabled)') == [False] * 3
    page.click("#voice-built-in")
    page.click("#voice-done")
    page.wait("window.taken.some(t => t.name === 'close_voice_panel')")
    page.key("Escape")
    page.wait("window.taken.filter(t => t.name === 'close_voice_panel').length === 2")
    send(page, panel(open=False))
    assert not shown(page, "#voice-panel")
    page.key("Escape")
    page.wait("window.taken.some(t => t.name === 'stop')")
    assert [(t["name"], t["given"]) for t in page.run("window.taken") if t["name"] != "ready"] == [
        ("open_voice_panel", []), ("open_voice_page", ["key"]), ("save_voice_key", ["sk_" + "5" * 30]), ("open_voice_page", ["library"]), ("hear_voice", ["b2"]), ("choose_voice", ["b2"]),
        ("use_built_in_voice", []), ("close_voice_panel", []), ("close_voice_panel", []), ("stop", [])]


def test_when_the_name_can_be_pressed(page: Page) -> None:                                                               # noqa: F811
    """The panel would cover a card or a running countdown. One that is only planned doesn't count."""
    off = lambda: page.run('document.getElementById("voice-name").disabled')
    planned = {"type": "countdown", "text": "Going to sleep", "seconds": 30, "at": "21:10"}
    for event, expected in ((used(), False), (card(), True), (used("Voice: Dev"), True), ({"type": "card_close", "id": "c1"}, False), (planned, False), (planned | {"at": ""}, True),
                            (used(), True), ({"type": "countdown_close"}, False), (used("Voice: built-in", can_open=False), True), (planned, True), ({"type": "countdown_close"}, True),
                            (used("Voice: built-in"), False)):
        send(page, event)
        assert off() is expected, event


def test_notices_lead_to_the_panel(page: Page) -> None:                                                                  # noqa: F811
    notice = {"type": "notice", "id": "elevenlabs-news", "text": "ElevenLabs no longer lets Jarvis use the voice Arthur, so Jarvis has picked Colin.", "action": "voice_panel",
              "action_label": "Choose a voice", "link": ""}
    send(page, notice)
    press(page, "Choose a voice", "#notices")
    page.wait("window.taken.some(t => t.name === 'open_voice_panel')")
    send(page, notice | {"id": "elevenlabs", "action": "link", "action_label": "Open ElevenLabs", "link": "https://elevenlabs.io/app"})
    press(page, "Open ElevenLabs", "#notices")
    page.wait("window.taken.some(t => t.name === 'open_link')")
    assert taken(page, "open_link") == [["https://elevenlabs.io/app"]]


# ---------------------------------------------------------------------------------------------------------------------
# F7: without a mouse
# ---------------------------------------------------------------------------------------------------------------------

def round_trip(page: Page, panel_id: str = "voice-panel") -> list[str]:                                                    # noqa: F811
    """Where Tab leads while the panel is open, until it begins again. What the panel covers may not come."""
    way: list[str] = []
    for _ in range(30):
        page.key("Tab")
        if page.run("document.activeElement === document.body"):
            continue
        assert page.run("id => document.getElementById(id).contains(document.activeElement)", panel_id), f"behind the panel, after {way}"
        name = page.run('(e => e.type === "radio" ? "radio" : e.id || e.getAttribute("aria-label") || e.textContent.trim())(document.activeElement)')
        if way and name == way[0] and len(way) > 2:
            return way
        way.append(name)
        if name != "radio":
            focus(page)
    raise AssertionError(f"no end: {way}")


@pytest.mark.parametrize("size", ["normal", "small"])
def test_f07_the_voice_panel(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    page = new_page(edge, size)
    show(page, tmp_path)
    prepare_voice(page, "status line")
    page.run('document.getElementById("stop").disabled = false; document.getElementById("stop").focus()')
    tab_to(page, "voice-name")
    send(page, NO_KEY)
    way = round_trip(page)
    start = way.index("voice-open")
    assert way[start:] + way[:start] == ["voice-open", "voice-key", "voice-save", "voice-done"]
    send(page, panel(chosen="b2"))
    way = round_trip(page)
    start = way.index("radio")
    assert way[start:] + way[:start] == ["radio", "Listen to Colin", "Listen to Mum", "voice-library", "voice-change", "voice-built-in", "voice-done", "voice-language", "Listen to Arthur"]
    page.run("""document.querySelector('#voice-list input[value="b2"]')?.focus()""")
    page.key("ArrowDown")
    page.wait("window.taken.some(t => t.name === 'choose_voice')")
    assert taken(page, "choose_voice") == [["c3"]]
    send(page, panel(open=False))
    assert focus(page) == "input"
    page.close()


# ---------------------------------------------------------------------------------------------------------------------
# F6: the seven new methods, and what they lead to
# ---------------------------------------------------------------------------------------------------------------------

def test_f06_good_calls_for_the_voice(api: tuple[Any, Recorder, Recorder]) -> None:                                      # noqa: F811
    methods, app, sender = api
    for name, given in (("open_voice_panel", ()), ("close_voice_panel", ()), ("use_built_in_voice", ()), ("open_voice_page", ("key",)), ("open_voice_page", ("library",)),
                        ("save_voice_key", ("x" * 500,)), ("choose_voice", ("y" * 64,)), ("hear_voice", ("z",))):
        assert getattr(methods, name)(*given) is None
    assert sender.calls == [] and app.calls == [("open_voice_panel",), ("close_voice_panel",), ("use_built_in_voice",), ("open_voice_page", "key"), ("open_voice_page", "library"),
                                                ("save_voice_key", "x" * 500), ("choose_voice", "y" * 64), ("hear_voice", "z")]


@pytest.mark.parametrize("name, given", [
    ("open_voice_page", ("",)), ("open_voice_page", ("https://evil.example/",)), ("open_voice_page", (None,)), ("open_voice_page", (["key"],)), ("open_voice_page", ("KEY",)),
    ("save_voice_key", ("x" * 501,)), ("save_voice_key", (None,)), ("save_voice_key", ({},)), ("save_voice_key", (5,)), ("choose_voice", ("y" * 65,)), ("choose_voice", (None,)),
    ("choose_voice", (["a1"],)), ("hear_voice", ("y" * 65,)), ("hear_voice", (True,)), ("hear_voice", ({"id": "a1"},)), ("_post", ("open_voice_panel", ("a1",))), ("_post", ("choose_voice", ())),
    ("_post", ("close_voice_panel", (1,))),
])
def test_f06_bad_calls_for_the_voice(api: tuple[Any, Recorder, Recorder], name: str, given: tuple[Any, ...]) -> None:   # noqa: F811
    methods, app, sender = api
    assert getattr(methods, name)(*given) is None and app.calls == [] and sender.calls == []


# ---------------------------------------------------------------------------------------------------------------------
# H19, with a running App
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def live(edge: HeadlessEdge, talker: Callable[..., Talker], tmp_path: Path) -> Iterator[Callable[..., LivePage]]:
    made: list[LivePage] = []

    def make(**options: Any) -> LivePage:
        made.append(LivePage(new_page(edge), talker(start=False, **options), tmp_path))
        return made[-1]

    yield make
    errors = []
    for each in made:
        errors += each.page.errors()
        each.close()
        each.page.close()
    assert errors == []


def test_h19_the_first_run_in_the_window(live: Callable[..., LivePage], eleven: FakeElevenLabs) -> None:
    p = live(key=None, voice_key=None, settings={})
    page, j = p.page, p.jarvis
    page.wait('document.getElementById("key-panel").checkVisibility()')
    assert page.run('document.getElementById("voice-name").disabled') is True or not page.run(OPEN)
    page.click("#key-input")
    page.type(j.fake.key)
    page.click("#key-save")
    page.wait(f'!document.getElementById("key-panel").checkVisibility() && {OPEN}', seconds=40)
    with_hindi = INTRODUCTION.replace("natural voice.", "natural voice, and with it Jarvis also understands and speaks Hindi, Punjabi, Korean, German and many other languages.")
    assert words(page) == f"Jarvis's voice {with_hindi} {ALWAYS} Skip for now {LATER}" and eleven.requests == []
    page.click("#voice-open")
    wait_until(lambda: j.paths.dry_run_log.exists() and "https://elevenlabs.io/app/developers/api-keys" in contents(j.paths.dry_run_log), 5)
    page.click("#voice-done")
    page.wait(f"!{OPEN}")
    page.wait('document.body.dataset.state === "idle"', seconds=60)
    time.sleep(1)
    assert not page.run(OPEN) and eleven.requests == []
    page.click("#voice-name")
    page.wait(OPEN)
    page.key("Escape")
    page.wait(f"!{OPEN}")
    # A card closes it and can be answered.
    page.click("#voice-name")
    page.wait(OPEN)
    j.app.send_text("call read_clipboard {}", False)
    page.wait(f'document.getElementById("card").checkVisibility() && !{OPEN}')
    assert page.run('document.getElementById("voice-name").disabled') is True
    page.run("new Promise(done => setTimeout(done, 1500))")
    page.click("#card-yes")
    j.events.until("step", 0, 5, label="Reading the clipboard", status="done")
    j.events.until("card_close", 0, 5)
    page.wait('!document.getElementById("voice-name").disabled')


def test_h18_a_key_and_a_choice_in_the_window(live: Callable[..., LivePage], eleven: FakeElevenLabs) -> None:
    p = live(voice_key=None, settings={})
    page, j = p.page, p.jarvis
    page.wait('document.body.dataset.state === "idle"', seconds=60)
    page.click("#voice-name")
    page.wait(OPEN)
    page.click("#voice-key")
    page.type(eleven.key)
    page.click("#voice-save")
    page.wait('document.getElementById("voice-status").textContent === "The key works. Jarvis now speaks as Arthur."', seconds=20)
    page.wait('document.querySelectorAll("#voice-list bdi").length === 7')
    assert text_of(page, "#voice-name") == "Arthur" and [chosen for kind, _, chosen in controls(page) if kind == "radio"] == [True] + [False] * 6
    j.wait_until_silent()
    press(page, "Listen", "#voice-list > :nth-child(6)")
    wait_until(lambda: j.heard()[-1:] == ["E1"], 15, "the sample of Grace")
    page.click('#voice-list > :nth-child(6) input[type="radio"]')
    page.wait('document.getElementById("voice-status").textContent === "Jarvis now speaks as Grace."')
    page.click("#voice-library")
    wait_until(lambda: "https://elevenlabs.io/app/voice-library" in contents(j.paths.dry_run_log), 5)
    page.click("#voice-built-in")
    page.wait('document.getElementById("voice-name").textContent === "built-in"')
    assert not any(chosen for _, _, chosen in controls(page))
    page.key("Escape")
    page.wait(f"!{OPEN}")
    assert eleven.key not in page.run("document.documentElement.outerHTML") and eleven.key not in str(p.scripts)


# ---------------------------------------------------------------------------------------------------------------------
# 5.4 of docs/FEATURE-6-MODEL.md: the panel of the models, built like the one of the voice. How it looks is in H21 above.
# ---------------------------------------------------------------------------------------------------------------------


def models(**more: Any) -> dict[str, Any]:
    return VOICE_SCENES["four models"] | {"before": "", "message": "", "kind": "info"} | more          # type: ignore[operator]


def chosen_model(page: Page) -> list[str]:                                                                               # noqa: F811
    return page.run("""[...document.querySelectorAll('#model-list input[type="radio"]')].filter(e => e.checked).map(e => e.value)""")


def test_q20_the_words_of_the_model_panel(page: Page) -> None:                                                           # noqa: F811
    # With what the PC does, because everything around the name of the model is dim until the first of it has come.
    send(page, *usual(), state("idle"), {"type": "model_used", "text": "Model: Opus 5.6"})
    assert text_of(page, "#model-name") == "Opus 5.6" and not shown(page, "#model-panel")
    send(page, models())
    assert text_of(page, "#model-panel") == (
        "Which Claude thinks for Jarvis The voice, your files, what Jarvis remembers and what it has to ask you stay the same. Your conversation goes on. "
        "Fable 5.2 The most capable, slower, and about twice the price of Opus. About 26 cents to begin, then about 2 cents for a simple request. "
        "Opus 5.6 Strong at long and tricky tasks. Jarvis was built and tried with it. About 13 cents to begin, then about 1 cent for a simple request. "
        "Sonnet 5.6 Quicker, at half the price of Opus. About 6 cents to begin, then less than a cent for a simple request. "
        "Haiku 5.5 The quickest, and it costs next to nothing. For simple requests. Less than a cent to begin, then less than a cent for a simple request. Done Price page")
    assert page.run('(e => [e.getAttribute("role"), document.getElementById(e.getAttribute("aria-labelledby")).textContent])(document.getElementById("model-panel"))') == \
        ["dialog", "Which Claude thinks for Jarvis"] and page.run("document.activeElement.id") == "model-title"
    found = controls(page)
    rows = [(name, chosen) for kind, name, chosen in found if kind == "radio"]
    assert [chosen for _, chosen in rows] == [False, True, False, False] and all(name.startswith(model["name"]) for (name, _), model in zip(rows, FOUR_MODELS, strict=True)), rows
    assert {name for kind, name, _ in found if kind == "button"} == {"Done", "Price page"}, "what the panel covers can't be reached"
    send(page, models(before="Fable 5.2", kind="error", message="Say <b>something</b>."))
    settle(page, 0.2)
    assert page.run(CALM_CONTRAST)["bad"] == []
    assert text_of(page, "#model-before") == "Go back to Fable 5.2" and text_of(page, "#model-status") == "Say <b>something</b>."
    send(page, VOICE_SCENES["nine models"], {"type": "model_used", "text": f"Model: {SCRIPT}"})
    assert page.run('document.querySelectorAll("#model-panel img, #model-name *").length') == 0 and SCRIPT in text_of(page, "#model-list")


def test_q20_the_buttons_of_the_model_panel(page: Page) -> None:                                                         # noqa: F811
    send(page, state("idle"), {"type": "model_used", "text": "Model: Opus 5.6"})
    page.click("#model-name")
    page.wait("window.taken.some(t => t.name === 'open_model_panel')")
    send(page, models())
    page.click('#model-list input[value="claude-sonnet-5-6"]')
    page.wait("window.taken.some(t => t.name === 'choose_model')")
    send(page, models(chosen="claude-sonnet-5-6", kind="busy", message="Checking Sonnet 5.6..."))
    assert chosen_model(page) == ["claude-sonnet-5-6"]
    # Refused: the row from before is chosen again, although the click has marked the other one.
    send(page, models(kind="error", message="Your account can't use Sonnet 5.6, so Jarvis stays with Opus 5.6."))
    assert chosen_model(page) == ["claude-opus-5-6"]
    send(page, models(chosen="claude-sonnet-5-6", before="Opus 5.6", kind="ok", message="Jarvis uses Sonnet 5.6 from your next request on."))
    page.click("#model-before")
    page.click("#model-price")
    page.click("#model-done")
    page.wait("window.taken.some(t => t.name === 'close_model_panel')")
    page.key("Escape")
    page.wait("window.taken.filter(t => t.name === 'close_model_panel').length === 2")
    send(page, models(open=False))
    assert not shown(page, "#model-panel") and page.run("document.activeElement.id") == "input"
    page.key("Escape")
    page.wait("window.taken.some(t => t.name === 'stop')")
    assert [(t["name"], t["given"]) for t in page.run("window.taken") if t["name"] != "ready"] == [
        ("open_model_panel", []), ("choose_model", ["claude-sonnet-5-6"]), ("use_model_before", []), ("open_price_page", []), ("close_model_panel", []), ("close_model_panel", []),
        ("stop", [])]


def test_q23_when_the_model_can_be_changed(page: Page) -> None:                                                          # noqa: F811
    """Its panel would cover a card, or the last seconds before the PC shuts down."""
    off = lambda: page.run('document.getElementById("model-name").disabled')
    planned = {"type": "countdown", "text": "Going to sleep", "seconds": 30, "at": "21:10"}
    for event, expected in (({"type": "model_used", "text": "Model: Opus 5.6"}, False), (card(), True), ({"type": "card_close", "id": "c1"}, False), (planned, False),
                            (planned | {"at": ""}, True), ({"type": "countdown_close"}, False)):
        send(page, event)
        assert off() is expected, event


@pytest.mark.parametrize("size", ["normal", "small"])
def test_f07_the_model_panel(edge: HeadlessEdge, tmp_path: Path, size: str) -> None:
    page = new_page(edge, size)
    show(page, tmp_path)
    prepare_voice(page, "status line")
    page.run('document.getElementById("model-name").focus()')
    page.key("Tab")
    assert focus(page) == "voice-name", "the model stands above the voice"
    page.run('document.getElementById("model-name").focus()')
    send(page, models(before="Fable 5.2"))
    way = round_trip(page, "model-panel")
    assert sorted(way) == sorted(["radio", "model-before", "model-price", "model-done"])
    page.run("""document.querySelector('#model-list input[value="claude-opus-5-6"]').focus()""")
    page.key("ArrowDown")
    page.wait("window.taken.some(t => t.name === 'choose_model')")
    assert taken(page, "choose_model") == [["claude-sonnet-5-6"]]
    page.close()


def test_f06_good_calls_for_the_model(api: tuple[Any, Recorder, Recorder]) -> None:                                      # noqa: F811
    methods, app, sender = api
    for name, given in (("open_model_panel", ()), ("choose_model", ("claude-opus-5-6",)), ("use_model_before", ()), ("open_price_page", ()), ("close_model_panel", ()), ("talk", ())):
        assert getattr(methods, name)(*given) is None
    assert sender.calls == [] and app.calls == [("open_model_panel",), ("choose_model", "claude-opus-5-6"), ("use_model_before",), ("open_price_page",), ("close_model_panel",), ("talk",)]


@pytest.mark.parametrize("name, given", [
    ("choose_model", ()), ("choose_model", (None,)), ("choose_model", (["claude-opus-5-6"],)), ("choose_model", (True,)), ("choose_model", ("m" * 5000,)), ("choose_model", ("a", "b")),
    ("open_model_panel", ("x",)), ("close_model_panel", (1,)), ("use_model_before", ("claude-opus-5-6",)), ("open_price_page", ("https://evil.example/",)), ("talk", ("hello",)),
])
def test_f06_bad_calls_for_the_model(api: tuple[Any, Recorder, Recorder], name: str, given: tuple[Any, ...]) -> None:   # noqa: F811
    methods, app, sender = api
    assert getattr(methods, name)(*given) is None and app.calls == [] and sender.calls == []
