"""How the web app looks on a phone, a tablet and a computer: everything in reach of a finger, nothing cut off, names for a
screen reader, and enough contrast. With PICTURES_OF_THE_APP set to a folder, it leaves a picture of every state there."""
from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from app_page import ANDROID, IPHONE, MAC, idle, open_app, press_button, say, turn
from app_server import AppServer
from devtools import HeadlessEdge, Tab
from test_page import CONTRAST

pytestmark = pytest.mark.window

# Each device goes through its sizes one after the other, in the same page, as when it is turned.
SIZES = {"phone": (390, 844), "side": (844, 390), "tablet": (768, 1024), "small": (320, 568), "android": (360, 740), "mac": (1280, 800)}
DEVICES = {"iphone": (IPHONE, ["phone", "side", "tablet", "small"]), "android": (ANDROID, ["android"]), "mac": (MAC, ["mac"])}
ABOVE_KEYBOARD = {"phone": 400, "side": 210, "tablet": 640, "small": 270}
STATES = ["key", "empty", "talk", "card", "cards", "timer", "alarm", "trouble", "thinking", "menu", "voice", "model", "about", "install", "memory", "keyboard"]
CASES = [*(("iphone", s) for s in STATES), *(("mac", s) for s in STATES if s != "keyboard"), *(("android", s) for s in ("key", "voice", "about", "install"))]
PICTURES = os.environ.get("PICTURES_OF_THE_APP", "")

LAYOUT = r"""least => {
  const bad = [];
  const shown = e => e.checkVisibility({checkVisibilityCSS: true, checkOpacity: true});
  const name = e => (e.getAttribute("aria-label") ?? "").trim() || e.innerText?.trim() || (e.labels?.[0]?.textContent ?? "").trim() || e.title;
  const wide = innerWidth, high = innerHeight;
  const open = document.querySelector("dialog[open]");
  if (document.documentElement.scrollWidth > wide || document.body.scrollWidth > wide) bad.push(`the page is ${document.body.scrollWidth} wide`);
  for (const e of (open ?? document.body).querySelectorAll("button, a[href], input:not([type=file]), textarea, select, summary")) {
    if (!shown(e)) continue;
    const r = e.getBoundingClientRect(), called = name(e) || e.id || e.outerHTML.slice(0, 80);
    if (!name(e)) bad.push(`no name: ${called}`);
    if (r.left < -.5 || r.right > wide + .5) bad.push(`beyond the side: ${called} ${Math.round(r.left)} to ${Math.round(r.right)}`);
    const scrolls = (p => { for (; p; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight + 1) return true; return false; })(e);
    if (!scrolls && (r.top < -.5 || r.bottom > high + .5)) bad.push(`beyond the edge: ${called} ${Math.round(r.top)} to ${Math.round(r.bottom)}`);
    const row = e.closest("label") ?? e, room = row.getBoundingClientRect();
    if (Math.min(room.width, room.height) < (e.matches("summary") ? 24 : e.matches("p a, li a, .text a") ? 20 : least) - .5) bad.push(`too small: ${called} ${Math.round(room.width)} x ${Math.round(room.height)}`);
  }
  for (const e of (open ?? document.body).querySelectorAll("label, li, p, h2, h3, button, .notice, .card, .problem")) {
    if (shown(e) && !e.closest(".unseen, #hint, #ring") && getComputedStyle(e).overflowY === "visible" && e.scrollHeight > e.clientHeight + 3 && getComputedStyle(e).display !== "inline") {
      bad.push(`${e.scrollHeight - e.clientHeight} too high: ${e.textContent.trim().slice(0, 40)}`);
    }
  }
  for (const id of ["log", "welcome", "ready", "panel-body", "notices"]) {
    const e = document.getElementById(id);
    if (shown(e) && e.scrollWidth > e.clientWidth + 1) bad.push(`#${id} scrolls sideways: ${e.scrollWidth} in ${e.clientWidth}`);
  }
  const hud = document.querySelector("#hud"), edge = hud.getBoundingClientRect(), margins = getComputedStyle(hud);
  for (const e of document.querySelectorAll("#hud :is(.card, .you, .reply, button, textarea, .notice)")) {
    const r = e.getBoundingClientRect();
    if (shown(e) && !e.closest("#photos, #ring") && (r.left < edge.left + parseFloat(margins.paddingLeft) - 1 || r.right > edge.right - parseFloat(margins.paddingRight) + 1)) bad.push(`over the margin: ${e.id || e.className} to ${Math.round(r.right)}`);
  }
  const large = [...document.querySelectorAll("#ready .large")].filter(shown), box = document.querySelector("#ready").getBoundingClientRect();
  if (!open && large.length && !large.some(e => e.getBoundingClientRect().top >= box.top - 1 && e.getBoundingClientRect().bottom <= box.bottom + 1)) bad.push("the large button is out of sight");
  for (const e of document.querySelectorAll("img, svg")) if (shown(e) && e.tagName === "IMG" && !e.alt) bad.push("a picture without words");
  // Text that is cut off without a sign of it
  for (const e of (open ?? document.body).querySelectorAll("p, b, h1, h2, h3, li, dd, button, span, .button")) {
    const s = getComputedStyle(e);
    if (!shown(e) || !e.textContent.trim() || e.closest(".unseen, #hint") || s.clipPath !== "none") continue;
    if (e.scrollWidth > e.clientWidth + 2 && e.clientWidth && s.overflowX !== "auto" && s.textOverflow !== "ellipsis" && s.display !== "inline") bad.push(`too long: ${e.textContent.slice(0, 40)}`);
  }
  // What stands in the page must not lie on each other
  const parts = ["#top", "#talk", "#ready", "#centre", "#write"].map(s => document.querySelector(s)).filter(shown).map(e => [e.id, e.getBoundingClientRect()]).filter(([, r]) => r.width && r.height);
  for (const [n, [a, x]] of parts.entries()) for (const [b, y] of parts.slice(n + 1)) {
    if (Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1) bad.push(`#${a} lies on #${b}`);
  }
  // On a phone on its side the buttons for other apps take the place of the conversation, all of it.
  const room = document.querySelector("#talk").getBoundingClientRect().height;
  if (!open && room && room < 60) bad.push(`only ${Math.round(room)} for the conversation`);
  return bad;
}"""


@pytest.fixture(scope="module")
def edge(tmp_path_factory: pytest.TempPathFactory) -> Iterator[HeadlessEdge]:
    browser = HeadlessEdge(tmp_path_factory.mktemp("edge"))
    yield browser
    browser.close()


@pytest.fixture
def server() -> Iterator[AppServer]:
    with AppServer() as running:
        yield running


def prepare(edge: HeadlessEdge, server: AppServer, device: str, state: str) -> Tab:
    agent, sizes = DEVICES[device]
    width, height = SIZES[sizes[0]]
    facts = [{"id": "m1", "text": "Call the owner boss.", "added": "2026-12-26"}, {"id": "m2", "text": "Mum is Asha, +919876543210.", "added": "2026-12-26"}]
    page = open_app(edge, server, width, height, agent=agent, touch=device != "mac", is_installed=state != "install", has_key=state != "key", looks=True,
                    kept={"memory": {"facts": facts, "next": 3}} if state == "memory" else None)
    if state in ("talk", "card", "cards", "keyboard"):
        say(page, "play markdown")
        idle(page)
    if state == "keyboard":
        page.run("document.querySelector('#say').focus()")
    if state in ("card", "cards"):
        more = ' ;; call {"number": "+919876543210", "name": "Dad"}' if state == "cards" else ""
        say(page, 'call message {"app": "whatsapp", "number": "+919876543210", "name": "Mum", "text": "I\'m on my way. The train is late, so I\'ll be there at about half past six. Shall I bring something for dinner?"}' + more)
        idle(page)
    if state == "timer":
        say(page, 'call set_timer {"seconds": 600, "label": "tea"} ;; set_reminder {"at": "2027-12-31T17:30", "text": "Call the bank about the card and ask for the new one"}')
        idle(page)
    if state == "alarm":
        say(page, 'call set_timer {"seconds": 1, "label": "tea"}')
        page.wait("document.querySelector('#alarm').open")
    if state == "trouble":
        say(page, "play status_402")
        page.wait("document.querySelector('.problem') !== null")
        idle(page)
    if state == "thinking":
        say(page, "play headers")
    if state in ("menu", "voice", "model", "about", "install", "memory"):
        page.click("#settings")
        page.run("name => [...document.querySelectorAll('#panel .menu button')].find(b => b.textContent.startsWith(name))?.click()",
                 {"menu": "-", "voice": "Voice", "model": "Model", "about": "What Jarvis can do", "install": "Install", "memory": "What Jarvis rem"}[state])
    time.sleep(0.45)
    return page


@pytest.mark.parametrize(("device", "state"), CASES)
def test_everything_is_in_reach_and_can_be_read(edge: HeadlessEdge, server: AppServer, device: str, state: str) -> None:
    page = prepare(edge, server, device, state)
    found = {}
    for size in DEVICES[device][1]:
        width, height = SIZES[size]
        turn(page, width, ABOVE_KEYBOARD[size] if state == "keyboard" else height, touch=device != "mac")
        time.sleep(0.4)
        if PICTURES:
            page.screenshot(Path(PICTURES) / f"{state}-{size}.png")
        contrast = page.run(CONTRAST)
        found[size] = [*page.run(LAYOUT, 24 if device == "mac" else 40), *contrast["bad"], *([] if contrast["looked"] > 3 else ["hardly any text"])]
    page.close()
    assert not any(found.values()), found


def test_less_motion(edge: HeadlessEdge, server: AppServer) -> None:
    page = prepare(edge, server, "iphone", "empty")
    assert page.run("document.getAnimations().filter(a => a.playState === 'running').length") > 0
    page.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
    time.sleep(0.2)
    assert page.run("document.getAnimations().filter(a => a.playState === 'running').length") == 0
    page.close()


@pytest.mark.parametrize("state", ["card", "empty", "timer", "key", "voice", "alarm"])
def test_larger_letters(edge: HeadlessEdge, server: AppServer, state: str) -> None:
    """The owner of the phone has set the text to twice its size, or more. Everything is still there."""
    page = prepare(edge, server, "iphone", state)
    page.run("(sheet => sheet.insertRule('html { font-size: 40px }', sheet.cssRules.length))(document.styleSheets[0]); visualViewport.dispatchEvent(new Event('resize'))")
    found = {}
    for size in ("phone", "small", "side"):
        turn(page, *SIZES[size])
        time.sleep(0.4)
        if PICTURES:
            page.screenshot(Path(PICTURES) / f"{state}-large-{size}.png")
        found[size] = page.run(LAYOUT, 40)
    page.close()
    assert not any(found.values()), found


def test_only_with_the_keyboard(edge: HeadlessEdge, server: AppServer) -> None:
    page = prepare(edge, server, "mac", "empty")
    order = []
    for _ in range(12):
        page.key("Tab")
        order.append(page.run("document.activeElement.id || document.activeElement.textContent.trim().slice(0, 20)"))
    assert order[:4] == ["talks", "settings", "new", "ring"] and "say" in order and "mic" in order
    page.run("document.querySelector('#settings').focus()")
    page.key("Enter")
    assert page.run("document.querySelector('#panel').open && document.activeElement.id") == "panel-title"
    page.key("Escape")
    assert page.run("!document.querySelector('#panel').open && document.activeElement.id") == "settings"
    press_button(page, "Settings")
    page.close()
