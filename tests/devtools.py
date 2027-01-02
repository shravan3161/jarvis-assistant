"""A small client for the DevTools protocol, and a headless Edge with a profile of its own to use it on."""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil

from limits import PATIENCE, Family
from own_desktop import Desktop

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


class WebSocket:
    """The client's half of RFC 6455, as far as DevTools needs it: text messages, pings and closing."""

    def __init__(self, address: str) -> None:
        host, _, path = address.removeprefix("ws://").partition("/")
        name, _, port = host.partition(":")
        self._socket = socket.create_connection((name.replace("localhost", "127.0.0.1"), int(port)), timeout=10)
        self._socket.settimeout(None)
        key = base64.b64encode(os.urandom(16)).decode()
        self._socket.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                              f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        self._file = self._socket.makefile("rb")
        status = self._file.readline()
        assert b" 101 " in status, status
        while self._file.readline().strip():
            pass
        self._sending = threading.Lock()

    def send(self, text: str, kind: int = 1) -> None:
        data = text.encode()
        length = len(data)
        head = bytes([0x80 | kind]) + (bytes([0x80 | length]) if length < 126 else bytes([0xFE]) + struct.pack(">H", length) if length < 65536
                                       else bytes([0xFF]) + struct.pack(">Q", length))
        mask = os.urandom(4)
        repeated = (mask * (length // 4 + 1))[:length]
        masked = (int.from_bytes(data, "big") ^ int.from_bytes(repeated, "big")).to_bytes(length, "big") if data else b""
        with self._sending:
            self._socket.sendall(head + mask + masked)

    def receive(self) -> str | None:
        """The next message, or None when the other side has closed."""
        message = b""
        while True:
            head = self._file.read(2)
            if len(head) < 2:
                return None
            kind, length = head[0] & 15, head[1] & 127
            if length == 126:
                (length,) = struct.unpack(">H", self._file.read(2))
            elif length == 127:
                (length,) = struct.unpack(">Q", self._file.read(8))
            data = self._file.read(length)
            if kind == 8:
                return None
            if kind == 9:
                self.send(data.decode("latin-1"), 10)
            elif kind != 10:
                message += data
                if head[0] & 0x80:
                    return message.decode("utf-8")

    def close(self) -> None:
        try:
            self._socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._socket.close()


class ScriptError(Exception):
    """An expression raised an exception inside the page."""


class Page:
    """One page, driven from outside."""

    def __init__(self, address: str, patience: float = 20) -> None:
        self._socket = WebSocket(address)
        self._new = threading.Condition()
        self._answers: dict[int, dict[str, Any]] = {}
        self._last = 0
        self._closed = False
        self.events: list[dict[str, Any]] = []
        self.on_binding: Callable[[str], None] | None = None
        threading.Thread(target=self._read, name="devtools", daemon=True).start()
        for domain in ("Page", "Runtime", "Log", "Network"):
            self.call(f"{domain}.enable", patience)

    def _read(self) -> None:
        while True:
            try:
                message = self._socket.receive()
            except (OSError, ValueError):
                message = None
            with self._new:
                if message is None:
                    self._closed = True
                else:
                    value = json.loads(message)
                    if "id" in value:
                        self._answers[value["id"]] = value
                    else:
                        self.events.append(value)
                self._new.notify_all()
            if message is None:
                return
            if value.get("method") == "Runtime.bindingCalled" and self.on_binding:
                self.on_binding(value["params"]["payload"])

    def send(self, method: str, /, **params: Any) -> int:
        """Doesn't wait for the answer. So what comes after it follows at once, however busy this PC is."""
        with self._new:
            self._last += 1
            number = self._last
        self._socket.send(json.dumps({"id": number, "method": method, "params": params}))
        return number

    def call(self, method: str, seconds: float = 20, /, **params: Any) -> dict[str, Any]:
        number = self.send(method, **params)
        with self._new:
            assert self._new.wait_for(lambda: number in self._answers or self._closed, seconds * PATIENCE), f"no answer to {method}"
            answer = self._answers.pop(number, None)
        if answer is None:
            raise ConnectionError(f"the page closed during {method}")
        if "error" in answer:
            raise ScriptError(f"{method}: {answer['error']['message']}")
        return answer["result"]

    def run(self, script: str, *args: Any, seconds: float = 20) -> Any:
        """The value of an expression, or of a function that is given `args`. Waits for promises."""
        if args:
            script = f"({script})({', '.join(json.dumps(a) for a in args)})"
        result = self.call("Runtime.evaluate", seconds, expression=script, returnByValue=True, awaitPromise=True, userGesture=True,
                           allowUnsafeEvalBlockedByCSP=False)
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            raise ScriptError(details.get("exception", {}).get("description") or details["text"])
        return result["result"].get("value")

    def wait(self, script: str, *args: Any, seconds: float = 30) -> Any:
        """Waits until an expression is true. Looks every 20 ms."""
        until = time.monotonic() + seconds * PATIENCE
        while True:
            value = self.run(script, *args)
            if value:
                return value
            assert time.monotonic() < until, f"not within {seconds} s: {script[:200]}"
            time.sleep(0.02)

    def wait_event(self, method: str, seconds: float = 40, after: int = 0) -> dict[str, Any]:
        def found() -> dict[str, Any] | None:
            return next((e for e in self.events[after:] if e["method"] == method), None)
        with self._new:
            assert self._new.wait_for(lambda: found() is not None, seconds * PATIENCE), f"no {method}"
            event = found()
            assert event
            return event["params"]

    # What an owner does --------------------------------------------------------------------------------------------

    def click(self, selector: str, button: str = "left") -> None:
        """A real click in the middle of an element."""
        x, y = self.run("""s => { const e = document.querySelector(s); e.scrollIntoView({block: "nearest"}); const r = e.getBoundingClientRect();
                           return [r.left + r.width / 2, r.top + r.height / 2]; }""", selector)
        self.click_at(x, y, button)

    def click_at(self, x: float, y: float, button: str = "left") -> None:
        for kind in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button=button, clickCount=1)

    def key(self, name: str, ctrl: bool = False, shift: bool = False) -> None:
        codes = {"Enter": 13, "Escape": 27, "Tab": 9, "Space": 32, "End": 35, "Home": 36, "PageDown": 34, "ArrowDown": 40, "ArrowUp": 38, "Backspace": 8, "F5": 116}
        code = codes.get(name, ord(name.upper()) if len(name) == 1 else 0)
        text = {"Enter": "\r", "Space": " "}.get(name, "")
        shared = {"key": " " if name == "Space" else name, "code": name if len(name) > 1 else f"Key{name.upper()}", "windowsVirtualKeyCode": code,
                  "nativeVirtualKeyCode": code, "modifiers": 2 * ctrl + 8 * shift}
        self.call("Input.dispatchKeyEvent", type="keyDown" if text and not ctrl else "rawKeyDown", **shared, **({"text": text} if text and not ctrl else {}))
        self.call("Input.dispatchKeyEvent", type="keyUp", **shared)

    def type(self, text: str) -> None:
        self.call("Input.insertText", text=text)

    def screenshot(self, file: Path) -> None:
        file.write_bytes(base64.b64decode(self.call("Page.captureScreenshot", 30, format="png")["data"]))

    def errors(self) -> list[str]:
        """What went wrong in the page: exceptions and refused things."""
        found = []
        for e in list(self.events):
            if e["method"] == "Runtime.exceptionThrown":
                details = e["params"]["exceptionDetails"]
                found.append(details.get("exception", {}).get("description") or details["text"])
            elif e["method"] == "Log.entryAdded" and e["params"]["entry"]["level"] == "error":
                found.append(e["params"]["entry"]["text"])
        return found

    def close(self) -> None:
        self._socket.close()


def pages_at(port: int, seconds: float = 20, still_there: Callable[[], bool] = lambda: True) -> list[dict[str, Any]]:
    """The pages that a browser offers at its DevTools port, once there is one."""
    until = time.monotonic() + seconds * PATIENCE
    while True:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as answer:
                found = [t for t in json.load(answer) if t["type"] == "page"]
            if found:
                return found
        except (OSError, ValueError):
            pass
        assert still_there(), "the process has ended"
        assert time.monotonic() < until, f"no page at port {port} within {seconds} s"
        time.sleep(0.05)


class Tab(Page):
    """A page in a browser of our own. It has a process of about 30 MB, which ends with it."""

    is_closed = False

    def close(self) -> None:
        if self.is_closed:
            return
        self.is_closed = True
        try:
            self.call("Page.close", 5)
        except (AssertionError, OSError):          # it is gone already
            pass
        super().close()


def _first_word(path: Path) -> str:
    """Empty as long as the file isn't there, is empty, or is held by the program that writes it or by the virus scanner."""
    try:
        return next(iter(path.read_text().split()), "")
    except (FileNotFoundError, PermissionError):
        return ""


class HeadlessEdge:
    """An Edge without a window. It has its own profile, so it has nothing to do with the owner's."""

    running: list[HeadlessEdge] = []

    def __init__(self, profile: Path, *more: str) -> None:
        # What a page makes it download must not end up in the owner's folder for that.
        settings = profile / "Default" / "Preferences"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"download": {"default_directory": str(profile / "downloads"), "prompt_for_download": False}}), encoding="utf-8")
        self._desktop = Desktop()          # where the Explorer doesn't hear of its tabs
        self._process = self._desktop.start([str(EDGE), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--no-first-run",
                                          "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking",
                                          # with as little memory as it can do
                                          "--disable-component-update", "--disable-default-apps", "--in-process-gpu", "--renderer-process-limit=1", "--disable-site-isolation-trials",
                                          "--disable-features=Translate,msEdgeSidebarV2,OptimizationHints", "--mute-audio", "--force-device-scale-factor=1", *more, "about:blank"], os.getcwd(), dict(os.environ))
        self._family: Family | None = None
        self.tabs: list[Tab] = []
        try:
            self._family = Family(int(self._process._handle))
            places = profile / "DevToolsActivePort"
            until = time.monotonic() + 30 * PATIENCE
            while not (port := _first_word(places)):
                assert time.monotonic() < until and self._process.poll() is None, "Edge didn't start"
                time.sleep(0.05)
            self.port = int(port)
        except BaseException:          # also Ctrl+C
            self.close()
            raise
        HeadlessEdge.running.append(self)

    def open(self, width: int = 1106, height: int = 700) -> Tab:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(request, timeout=40 * PATIENCE) as answer:
            page = Tab(json.load(answer)["webSocketDebuggerUrl"])
        self.tabs.append(page)
        page.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
        page.call("Emulation.setFocusEmulationEnabled", enabled=True)
        return page

    def close(self) -> None:
        if self in HeadlessEdge.running:
            HeadlessEdge.running.remove(self)
        family = []
        try:
            family = [*psutil.Process(self._process.pid).children(recursive=True), psutil.Process(self._process.pid)]
        except psutil.Error:
            pass
        if self._family:          # also those whose parent has ended before them, which psutil can't find
            self._family.end()
        for process in family:
            try:
                process.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(family, timeout=20)          # on a busy PC Windows takes its time
        self._process.wait(20)
        self._desktop.close()
