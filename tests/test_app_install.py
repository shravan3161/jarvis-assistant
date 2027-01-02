"""Installing the web app on every kind of device, what a browser without a recognition is told, and the colours."""
from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

import app_files
from app_page import ANDROID, IPHONE, MAC, READY, open_app, press_button, reload, touch
from app_server import AppServer
from devtools import HeadlessEdge, Tab
from test_page import CONTRAST

pytestmark = pytest.mark.window

PICTURES = os.environ.get("PICTURES_OF_THE_APP", "")
PC = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36 Edg/147.0.0.0"
LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36"
LINUX_FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:148.0) Gecko/20100101 Firefox/148.0"
SAMSUNG = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/29.0 Chrome/136.0.0.0 Mobile Safari/537.36"
IPHONE_CHROME = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/147.0.0.0 Mobile/15E148 Safari/604.1"
INSTAGRAM = "Mozilla/5.0 (Linux; Android 14; Pixel 8; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/147.0.0.0 Mobile Safari/537.36 Instagram 400.0"
LOOKS = re.findall(r'^\[data-look="(\w+)"\]', (app_files.APP / "app.css").read_text("utf-8"), re.MULTILINE)


@pytest.fixture(scope="module")
def edge(tmp_path_factory: pytest.TempPathFactory) -> Iterator[HeadlessEdge]:
    browser = HeadlessEdge(tmp_path_factory.mktemp("edge"))
    yield browser
    browser.close()


@pytest.fixture
def server() -> Iterator[AppServer]:
    with AppServer() as running:
        yield running


def without_offer(page: Tab) -> None:
    """Headless, this browser offers by itself to install the page, at a moment of its own. Here only the tests do that."""
    page.call("Page.addScriptToEvaluateOnNewDocument",
              source="addEventListener('beforeinstallprompt', event => { if (event.isTrusted) event.stopImmediatePropagation(); }, true)")
    reload(page)


def panel(page: Tab) -> str:
    return page.run("document.querySelector('#panel').open ? document.querySelector('#panel').innerText : ''")


@pytest.mark.parametrize(("agent", "name", "steps", "copies"), [
    (IPHONE, "iPhone", "Add to Home Screen", False), (IPHONE_CHROME, "iPhone", "open Safari", True), (ANDROID, "phone", "Add to Home screen", False),
    (SAMSUNG, "phone", "Add page to", False), (INSTAGRAM, "phone", "Another app is showing you this page", True), (MAC, "Mac", "Add to Dock", False),
    (LINUX, "computer", "list of applications", False), (LINUX_FIREFOX, "computer", "Firefox can't install it", True), (PC, "computer", "can also use the PC for you", False)])
def test_every_device_is_told_its_own_way(edge: HeadlessEdge, server: AppServer, agent: str, name: str, steps: str, copies: bool) -> None:
    is_phone = "Mobile" in agent
    page = open_app(edge, server, *((390, 844) if is_phone else (1106, 700)), agent=agent, is_installed=False, touch=is_phone)
    without_offer(page)
    assert page.run("document.querySelector('#install').textContent") == f"Install on this {name}"
    page.click("#install")
    assert steps in panel(page), panel(page)
    assert ("Copy the address" in panel(page)) == copies
    page.close()


def test_the_button_does_it_where_the_browser_can(edge: HeadlessEdge, server: AppServer) -> None:
    page = open_app(edge, server, agent=ANDROID, is_installed=False)
    without_offer(page)
    page.click("#install")
    assert "Add to Home screen" in panel(page)
    page.run("""{ window.asked = 0;
        const offer = new Event('beforeinstallprompt', {cancelable: true});
        offer.prompt = () => { asked++; }; offer.userChoice = Promise.resolve({outcome: 'accepted'});
        dispatchEvent(offer); }""")
    assert "Install Jarvis" in panel(page), "the button takes the place of the steps, also when they are open already"
    press_button(page, "Install Jarvis", "#panel")
    page.wait("asked === 1 && !document.querySelector('#panel').open")
    page.run("dispatchEvent(new Event('appinstalled'))")
    assert page.run("document.querySelector('#install').hidden")
    page.close()


def test_from_the_page_for_all_devices(edge: HeadlessEdge, server: AppServer) -> None:
    page = open_app(edge, server, agent=ANDROID, is_installed=False, has_key=False)
    page.call("Page.navigate", url="about:blank")
    page.wait("location.href === 'about:blank'")
    page.call("Page.navigate", url=server.address + "#install")
    page.wait(READY)
    page.wait("document.querySelector('#panel').open")
    assert "Add to Home screen" in panel(page) or "Install Jarvis" in panel(page)
    assert page.run("location.hash") == ""
    page.close()


def test_an_installed_app_doesnt_offer_it(edge: HeadlessEdge, server: AppServer) -> None:
    page = open_app(edge, server)
    assert page.run("document.querySelector('#install').hidden")
    page.close()


def test_a_browser_with_a_recognition_that_nobody_serves(edge: HeadlessEdge, server: AppServer) -> None:
    """Chromium and Brave on Linux. They say "network", and the person is online."""
    page = open_app(edge, server, 1106, 700, agent=LINUX, touch=False, hears=("network",))
    page.click("#ring")
    page.wait("document.querySelector('#notices').innerText.includes('use Google Chrome or Edge')")
    assert "no connection" not in page.run("document.querySelector('#notices').innerText")
    page.close()


def test_every_colour_can_be_read(edge: HeadlessEdge, server: AppServer) -> None:
    page = open_app(edge, server)
    assert len(LOOKS) == 12
    page.click("#settings")
    page.run("[...document.querySelectorAll('#panel .menu button')].find(b => b.textContent.startsWith('Colours')).click()")
    bad = {}
    for look in LOOKS:
        page.click(f".looks [data-look={look}]")
        assert page.run("document.documentElement.dataset.look") == look
        if found := page.run(CONTRAST)["bad"]:
            bad[look] = found
        page.run("document.querySelector('#panel').close()")
        if found := page.run(CONTRAST)["bad"]:
            bad[f"{look}, page"] = found
        if PICTURES:
            page.screenshot(Path(PICTURES) / f"look-{look}.png")
        page.run("document.querySelector('#settings').click()")
        page.run("[...document.querySelectorAll('#panel .menu button')].find(b => b.textContent.startsWith('Colours')).click()")
    page.close()
    assert not bad, bad


def test_the_colour_changes_and_can_stay(edge: HeadlessEdge, server: AppServer) -> None:
    page = open_app(edge, server, settings={"isCalm": True, "lookStays": False})
    look = "document.documentElement.dataset.look"
    first = page.run(look)
    reload(page)
    second = page.run(look)
    assert first in LOOKS and second in LOOKS and first != second, "another one each time it is opened"
    # Two minutes go by at once.
    page.run("{ const real = setTimeout; window.setTimeout = (act, time, ...more) => real(act, time >= 60000 ? 30 : time, ...more); } true")
    page.click("#settings")
    page.run("[...document.querySelectorAll('#panel .menu button')].find(b => b.textContent.startsWith('Colours')).click()")
    page.click(".looks [data-look=gold]")
    page.wait(f"{look} !== 'gold'", seconds=5)
    touch(page, "#panel .choice")
    page.wait("document.querySelector('#panel .choice input').checked")
    kept = page.run(look)
    time.sleep(0.3)
    assert page.run(look) == kept
    reload(page)
    assert page.run(look) == kept
    page.close()


def test_a_file_that_got_lost_on_the_way(edge: HeadlessEdge, server: AppServer) -> None:
    """On a weak connection one file of fifty may not arrive. Once: it loads again by itself. For good: it says so, and a touch tries again."""
    page = open_app(edge, server)
    page.run("navigator.serviceWorker.getRegistrations().then(all => Promise.all(all.map(one => one.unregister())))")
    page.call("Network.enable")
    page.call("Network.setCacheDisabled", cacheDisabled=True)
    page.call("Network.setBlockedURLs", urls=["*js/numbers.js*"])
    page.run("window.isOld = true")
    page.call("Page.reload")
    page.wait("!window.isOld && document.querySelector('#state')?.textContent === 'Not fully loaded'", seconds=30)
    assert page.run("JSON.parse(sessionStorage.getItem('loaded again')).length") == 2
    page.call("Network.setBlockedURLs", urls=[])
    page.click("#ring")
    page.wait(f"{READY} && document.querySelector('#state').textContent === 'Ready'", seconds=30)
    page.run("sessionStorage.clear()")
    page.close()
