"""An Edge that nobody sees, in which Jarvis looks at its own sites. It has a profile of its own, so it knows nothing of
the owner, and it is driven through two pipes, so that no other program can get at it."""

from __future__ import annotations

import base64
import json
import msvcrt
import os
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jarvis import log
from jarvis.pc.child import Job
from jarvis.pc.unseen import start_unseen

if TYPE_CHECKING:
    from jarvis.cancel import CancelToken

PLACES = (
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
)
# With as little memory as it can do, without a sound, and without anything that it does by itself on the network.
SWITCHED_OFF = (
    "Translate", "MediaRouter", "OptimizationHints", "SpareRendererForSitePerProcess", "AudioServiceOutOfProcess",
    "CalculateNativeWinOcclusion", "msEdgeSidebarV2", "msSmartScreenProtection",
    "msEdgeUpdateLaunchServicesPreferredVersion",
    "msUndersideButton", "msStartupBoost", "msWebOOUI", "msPdfOOUI", "msShoppingTrigger", "msImplicitSignin",
)
FLAGS = (
    "--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
    "--disable-background-networking", "--disable-component-update", "--disable-default-apps", "--disable-breakpad",
    "--disable-component-extensions-with-background-pages", "--disable-client-side-phishing-detection",
    "--no-service-autorun", "--password-store=basic", "--renderer-process-limit=1",
    "--disable-site-isolation-trials", "--mute-audio", "--force-device-scale-factor=1", "--hide-scrollbars",
    "--enable-features=NetworkServiceInProcess2", f"--disable-features={','.join(SWITCHED_OFF)}",
)
MOST_MEMORY = 3 * 1024**3
# With less free memory than this, a second browser would bring the PC to a standstill.
LEAST_MEMORY = 160 * 2**20
PATIENCE = 10.0
START_SECONDS = 40.0
ANSWER_SECONDS = 30.0
MOST_PIXELS_HIGH = 6_000

Event = dict[str, Any]


class BrowserGone(Exception):
    """It couldn't be started, or it has ended or stopped answering."""


class PageError(Exception):
    """A script that Jarvis ran in the page has failed."""


def find_browser() -> Path | None:
    places = (Path(os.path.expandvars(place)) for place in PLACES)
    return next((place for place in places if place.is_file()), None)


# These would stop the page until somebody answers, and nobody is there.
NOTHING_BLOCKS = """
for (const name of ["alert", "confirm", "prompt"]) {
  window[name] = () => {
    console.error(`${name}() is used. It stops the whole page, so use toast() or a dialog instead.`);
    return name === "confirm";
  };
}
window.print = () => {};
window.open = () => null;
"""


class Browser:
    """One browser with one page. profile: a folder for it alone. When it is used again, the start is quicker."""

    def __init__(self, profile: Path, token: CancelToken) -> None:
        program = find_browser()
        if not program:
            raise BrowserGone
        self._token = token
        self._news = threading.Condition()
        self._answers: dict[int, Event] = {}
        self._last = 0
        self._is_over = False
        self._session = ""
        self._sending = threading.Lock()
        self.events: list[Event] = []
        self._job = Job(MOST_MEMORY)
        try:
            self._start(program, profile)
            self._unregister = token.on_cancel(self._wake)
            self._session = self._first_page()
            for domain in ("Page", "Runtime", "Log", "Network"):
                self.call(f"{domain}.enable")
            self.call("Emulation.setFocusEmulationEnabled", enabled=True)
            self.call("Page.addScriptToEvaluateOnNewDocument", source=NOTHING_BLOCKS)
        except BaseException:
            self.close()
            raise

    def _start(self, program: Path, profile: Path) -> None:
        to_read, self._out = os.pipe()
        self._in, to_write = os.pipe()
        theirs = [msvcrt.get_osfhandle(end) for end in (to_read, to_write)]
        for handle in theirs:
            os.set_handle_inheritable(handle, True)
        args = [
            str(program), *FLAGS, f"--user-data-dir={profile}", "--remote-debugging-pipe",
            f"--remote-debugging-io-pipes={theirs[0]},{theirs[1]}", "about:blank",
        ]
        try:
            self._process = start_unseen(
                args, self._job, handles=theirs, priority=subprocess.BELOW_NORMAL_PRIORITY_CLASS
            )
        except OSError as error:
            raise BrowserGone from error
        finally:
            os.close(to_read)
            os.close(to_write)
        threading.Thread(target=self._read, name="site-browser", daemon=True).start()

    def _first_page(self) -> str:
        until = time.monotonic() + START_SECONDS
        while True:
            targets = self.call("Target.getTargets", START_SECONDS)["targetInfos"]
            page = next((target for target in targets if target["type"] == "page"), None)
            if page:
                return self.call("Target.attachToTarget", targetId=page["targetId"], flatten=True)["sessionId"]
            if time.monotonic() > until:
                raise BrowserGone
            self._token.wait(0.05)
            self._token.check()

    # ---- talking to it ----

    def _read(self) -> None:
        rest = b""
        while True:
            try:
                data = os.read(self._in, 1 << 16)
            except OSError:
                data = b""
            if not data:
                break
            *messages, rest = (rest + data).split(b"\0")
            with self._news:
                for message in messages:
                    value = json.loads(message)
                    if "id" in value:
                        self._answers[value["id"]] = value
                    else:
                        self.events.append(value)
                self._news.notify_all()
        with self._news:
            self._is_over = True
            self._news.notify_all()

    def _wake(self) -> None:
        with self._news:
            self._news.notify_all()

    def call(self, method: str, seconds: float = ANSWER_SECONDS, /, **params: Any) -> dict[str, Any]:
        self._token.check()
        with self._news:
            self._last += 1
            number = self._last
        message: Event = {"id": number, "method": method, "params": params}
        if self._session:
            message["sessionId"] = self._session
        data = json.dumps(message).encode() + b"\0"
        try:
            with self._sending:
                while data:
                    data = data[os.write(self._out, data) :]
        except OSError as error:
            raise BrowserGone from error
        with self._news:
            self._news.wait_for(lambda: number in self._answers or self._is_over or self._token.is_set, seconds)
            answer = self._answers.pop(number, None)
        self._token.check()
        if answer is None:
            raise BrowserGone
        if "error" in answer:
            raise PageError(f"{method}: {answer['error'].get('message')}")
        return answer["result"]

    def run(self, script: str, *args: Any, seconds: float = ANSWER_SECONDS) -> Any:
        """The value of an expression, or of a function that is given args. Waits for promises."""
        if args:
            script = f"({script})({', '.join(json.dumps(arg) for arg in args)})"
        result = self.call(
            "Runtime.evaluate", seconds,
            expression=script, returnByValue=True, awaitPromise=True, userGesture=True,
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            raise PageError(details.get("exception", {}).get("description") or details["text"])
        return result["result"].get("value")

    def until(self, script: str, seconds: float) -> bool:
        """Waits until an expression is true, but no longer than this."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with suppress(PageError):
                if self.run(script):
                    return True
            self._token.wait(0.05)
        return False

    # ---- what one does with a page ----

    def resize(self, width: int, height: int, is_phone: bool) -> None:
        self.call(
            "Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=is_phone
        )
        self.call("Emulation.setTouchEmulationEnabled", enabled=is_phone)

    def go(self, address: str) -> None:
        """Loads an address, and waits for the page and what it is made of."""
        self._load("Page.navigate", url=address)

    def reload(self) -> None:
        self._load("Page.reload")

    def _load(self, method: str, **params: Any) -> None:
        with self._news:
            before = len(self.events)
        self.call(method, **params)
        self.wait_for("Page.loadEventFired", 30, before)

    def wait_for(self, method: str, seconds: float, after: int = 0) -> Event | None:
        def found() -> Event | None:
            return next((event for event in self.events[after:] if event["method"] == method), None)

        with self._news:
            self._news.wait_for(lambda: found() or self._is_over or self._token.is_set, seconds)
            event = found()
        self._token.check()
        return event["params"] if event else None

    def click(self, x: float, y: float) -> None:
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.call(
                "Input.dispatchMouseEvent", type=kind, x=x, y=y, clickCount=int(kind != "mouseMoved"),
                button="none" if kind == "mouseMoved" else "left",
            )

    def type(self, text: str) -> None:
        self.call("Input.insertText", text=text)

    def press(self, key: str) -> None:
        codes = {"Enter": 13, "Escape": 27, "Tab": 9, "ArrowDown": 40}
        about = {"key": key, "code": key, "windowsVirtualKeyCode": codes[key], "nativeVirtualKeyCode": codes[key]}
        text = {"text": "\r"} if key == "Enter" else {}
        self.call("Input.dispatchKeyEvent", type="keyDown" if text else "rawKeyDown", **about, **text)
        self.call("Input.dispatchKeyEvent", type="keyUp", **about)

    def picture(self, scale: float = 1.0, whole: bool = False, quality: int = 72) -> bytes:
        """A JPEG of what is on the screen, or of the whole page down to a limit."""
        size = self.run(
            "({ width: innerWidth, height: innerHeight, whole: document.documentElement.scrollHeight, top: scrollY })"
        )
        height = min(size["whole"], MOST_PIXELS_HIGH) if whole else size["height"]
        clip = {"x": 0, "y": 0 if whole else size["top"], "width": size["width"], "height": height, "scale": scale}
        answer = self.call(
            "Page.captureScreenshot", 60, format="jpeg", quality=quality, clip=clip, captureBeyondViewport=whole
        )
        return base64.b64decode(answer["data"])

    def close(self) -> None:
        """Ends the browser and everything it has started."""
        with suppress(AttributeError):
            self._unregister()
        self._job.terminate()
        process = getattr(self, "_process", None)
        if process:
            with suppress(subprocess.TimeoutExpired):
                process.wait(20)
        self._job.close()
        for end in ("_out", "_in"):
            pipe = self.__dict__.pop(end, None)
            if pipe is not None:
                with suppress(OSError):
                    os.close(pipe)


class Hidden:
    """The hidden browser for one piece of work. begin() starts it beforehand, because that takes long on a weak PC."""

    def __init__(self, profile: Path, token: CancelToken) -> None:
        self._profile = profile
        self._token = token
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(1, "site-browser-start")
        self._coming: Future[Browser | None] | None = None
        self._is_short = False

    def begin(self) -> None:
        with self._lock:
            if self._coming is None:
                self._coming = self._pool.submit(self._start)

    def take(self) -> Browser | None:
        """The browser, or None when there is none. When memory was too short for one, it gets a moment to become
        free."""
        self.begin()
        assert self._coming
        browser = self._coming.result()
        until = time.monotonic() + PATIENCE
        while not browser and self._is_short and time.monotonic() < until:
            self._token.wait(1.0)
            self._token.check()
            with self._lock:
                self._coming = self._pool.submit(self._start)
            browser = self._coming.result()
        return browser

    def _start(self) -> Browser | None:
        import psutil

        self._is_short = psutil.virtual_memory().available < LEAST_MEMORY
        if self._is_short:
            log.event("site-browser", skipped="memory")
            return None
        try:
            return Browser(self._profile, self._token)
        except (BrowserGone, OSError):
            log.event("site-browser", skipped="start")
            return None

    def close(self) -> None:
        with self._lock:
            coming = self._coming
        if coming:
            with suppress(Exception):
                browser = coming.result()
                if browser:
                    browser.close()
        self._pool.shutdown()
