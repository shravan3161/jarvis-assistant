"""Jarvis the way the owner starts it: a process of its own, here with all switches of 11.1, a hidden window and DevTools."""
from __future__ import annotations

import ctypes
import os
import queue
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Any

import psutil

import limits
from limits import PATIENCE
from devtools import Page, ScriptError, pages_at
from fake_claude import FakeClaude
from helpers import PROGRAM, command_line
from own_desktop import Desktop

PYTHON = (PROGRAM / ".venv" / "Scripts" / "python.exe").resolve()      # a copy of Jarvis may use the libraries of another through a link
PYTHONW = PYTHON.with_name("pythonw.exe")
HOME = PYTHON.parents[2]                # where the libraries really are: here, or in the Jarvis that this one is a copy of
WM_CLOSE = 0x0010
PACK = Path(tempfile.gettempdir()) / "jarvis-tests" / "modules.pack"     # check A18 leaves the pack here that it has made
_user = ctypes.WinDLL("user32", use_last_error=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def switches(root: Path, fake: FakeClaude | None, **more: str | None) -> dict[str, str]:
    """This process's environment with every switch set, and without anything that only the tests have."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC", "ELEVENLABS", "JARVIS_", "WEBVIEW2_")) and k.upper() not in limits.SPARING}
    env |= {"JARVIS_DATA_DIR": str(root), "JARVIS_DRY_RUN": "1", "JARVIS_HIDDEN": "1", "JARVIS_AUDIO_IN": str(root.parent / "in.wav"),
            "JARVIS_AUDIO_OUT": str(root.parent / "out.wav"), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(PROGRAM / "tests" / "quiet"),
            "JARVIS_BASE_URL": fake.url if fake else "http://127.0.0.1:9"} | ({} if HOME == PROGRAM else {"JARVIS_PROGRAM_DIR": str(HOME)})
    for name, value in more.items():
        env.pop(name, None)
        if value is not None:
            env[name] = value
    return env


def lend_pack(root: Path) -> None:
    """Gives a trial run the packed modules (2.5), which save it 7 s on this PC. A hard link will do: nobody writes into a pack, and only a window without a
    dry run replaces one. A pack that has gone out of date doesn't matter, because Jarvis has to notice that itself."""
    place = root / "data" / "modules.pack"
    if PACK.exists() and not place.exists():
        place.parent.mkdir(exist_ok=True)
        os.link(PACK, place)


def family(pid: int) -> list[psutil.Process]:
    """A process and everything below it."""
    try:
        top = psutil.Process(pid)
        return [top, *top.children(recursive=True)]
    except psutil.Error:
        return []


def windows_of(pids: set[int]) -> list[tuple[int, str]]:
    """The top-level windows of some processes, hidden ones too, with their titles."""
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(handle: int, _: int) -> bool:
        owner = wintypes.DWORD()
        _user.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value in pids:
            room = ctypes.create_unicode_buffer(200)
            _user.GetWindowTextW(wintypes.HWND(handle), room, 200)
            found.append((handle, room.value))
        return True

    _user.EnumWindows(each, 0)
    return found


class Program:
    """One running Jarvis. Several can use the same data folder, one after the other or at the same time.

    The spec sets a time for the page only (A1, which measures it itself). The limits here are for a PC whose memory is full:
    there the speech models alone took 34 s to load instead of 8."""

    def __init__(self, base: Path, fake: FakeClaude | None, *, key: bool = True, pack: bool = True, desktop: Desktop | None = None,
                 command: list[str] | None = None, folder_of_start: str = str(PROGRAM), **more: str | None) -> None:
        self.fake, self.root = fake, base / "root"
        self._do = desktop.do if desktop else lambda work: work()
        self.root.mkdir(exist_ok=True)
        if pack:
            lend_pack(self.root)
        if key and fake:
            (self.root / ".env").write_text(f"ANTHROPIC_API_KEY={fake.key}\n")
        self.port = free_port()
        env = switches(self.root, fake, **{"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={self.port}", **more})
        self.began = time.monotonic()
        command = command or [str(PYTHONW), "-m", "jarvis"]
        self._errors = base / f"errors-{self.port}.txt"
        if desktop:
            self.process = desktop.start(command, folder_of_start, env)
        else:
            with self._errors.open("wb") as errors:
                self.process = subprocess.Popen(command, cwd=folder_of_start, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors)
        self._page: Page | None = None
        self.seen: dict[int, psutil.Process] = {}

    @property
    def page(self) -> Page:
        if self._page is None:
            target = pages_at(self.port, 90, lambda: self.process.poll() is None)[0]
            self._page = Page(target["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1"))
            self._page.call("Emulation.setFocusEmulationEnabled", enabled=True)
        return self._page

    def ready(self, seconds: float = 90) -> Page:
        self.page.wait('document.body && document.body.dataset.ready === "1"', seconds=seconds)
        return self.page

    def until_state(self, *states: str, seconds: float = 180) -> None:
        try:
            self.page.wait("states => states.includes(document.body.dataset.state)", list(states), seconds=seconds)
        except AssertionError as late:
            written = self._errors if self._errors.exists() else self.root / "data" / "logs" / "console.log"
            stacks = written.read_text(encoding="utf-8", errors="replace").rpartition("Timeout (")[2] if written.exists() else ""
            raise AssertionError(f"{late}\nWhat its threads were doing after a minute: {stacks}") from None

    def send(self, text: str) -> None:
        """Types into the window and presses Enter."""
        self.page.run('document.getElementById("input").focus()')
        self.page.type(text)
        self.page.key("Enter")

    def log_text(self) -> str:
        return self.page.run('document.getElementById("log").innerText')

    def processes(self) -> list[psutil.Process]:
        """All processes of this Jarvis up to now."""
        for p in family(self.process.pid):
            self.seen[p.pid] = p
        return list(self.seen.values())

    def window(self, seconds: float = 20) -> int:
        """The handle of the window, which is there although it is hidden."""
        until = time.monotonic() + seconds * PATIENCE
        while time.monotonic() < until:
            pids = {p.pid for p in self.processes()}
            found = [handle for handle, title in self._do(lambda: windows_of(pids)) if title == "Jarvis"]
            if found:
                return found[0]
            time.sleep(0.05)
        raise AssertionError("no window called Jarvis")

    def close(self) -> tuple[int, float]:
        """Closes the window as a click on its cross does. Gives back the exit code and how long it took."""
        self.processes()
        handle, pressed = self.window(), time.monotonic()
        assert self._do(lambda: _user.PostMessageW(wintypes.HWND(handle), WM_CLOSE, 0, 0))
        code = self.process.wait(20 * PATIENCE)
        return code, time.monotonic() - pressed

    def left(self) -> list[str]:
        """What is still running of it. The browser processes of WebView2 end by themselves, about 3 s after the window (measured)."""
        _, alive = psutil.wait_procs(self.processes(), timeout=1 * PATIENCE)
        names = {p.pid: p.name() for p in alive if p.is_running()}
        _, longer = psutil.wait_procs([p for p in alive if names.get(p.pid) == "msedgewebview2.exe"], timeout=10 * PATIENCE)
        return [name for pid, name in names.items() if name != "msedgewebview2.exe" or pid in {p.pid for p in longer}]

    @property
    def errors(self) -> str:
        """What a hidden Jarvis wrote where another one shows a message box (10.3)."""
        return " ".join(self._errors.read_text(encoding="utf-8", errors="replace").split())

    def page_again(self, seconds: float) -> Page:
        """The page after its process has ended. The connection to the dead one is of no use any more, so each try makes a new one."""
        until = time.monotonic() + seconds * PATIENCE
        while True:
            if self._page:
                self._page.close()
            self._page = None
            try:
                self._page = Page(pages_at(self.port, 5)[0]["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1"), patience=2)
                if self._page.run('document.body ? document.body.dataset.ready : ""', seconds=2) == "1":
                    self._page.call("Emulation.setFocusEmulationEnabled", enabled=True)
                    return self._page
            except (AssertionError, OSError, ScriptError):          # it is dead, or on its way
                pass
            assert time.monotonic() < until, f"the page isn't back within {seconds} s"
            time.sleep(0.05)

    def browser(self, kind: str) -> psutil.Process:
        """One of the browser processes of this Jarvis: "renderer" draws the page, "" is the one that has started the others."""
        found = [q for q in self.processes() if q.is_running() and (line := command_line(q)) and "msedgewebview2.exe" in line.lower()
                 and (f"--type={kind}" in line if kind else "--type=" not in line)]
        assert len(found) == 1, [command_line(q)[:200] for q in found]
        return found[0]

    def logs(self) -> str:
        folder = self.root / "data" / "logs"
        return "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in sorted(folder.glob("*.log*"))) if folder.exists() else ""

    def end(self) -> None:
        """For the end of a test: whatever is still there goes."""
        if self._page:
            self._page.close()
        for p in reversed(self.processes()):
            try:
                p.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(self.processes(), timeout=5 * PATIENCE)
        self.process.wait(5 * PATIENCE)


class Console:
    """`python -m jarvis --text`, with its input and output on pipes."""

    def __init__(self, root: Path, fake: FakeClaude | None, *, pack: bool = True, **more: str | None) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        if pack:
            lend_pack(root)
        self.process = subprocess.Popen([str(PYTHON), "-m", "jarvis", "--text"], cwd=PROGRAM, env=switches(root, fake, **more), stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.text = ""
        self._pieces: queue.Queue[bytes] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout
        while piece := os.read(self.process.stdout.fileno(), 4096):
            self._pieces.put(piece)

    def _take(self) -> str:
        raw = b""
        while not self._pieces.empty():
            raw += self._pieces.get()
        self.text += raw.decode("utf-8", "replace").replace("\r\n", "\n")
        return self.text

    def first_prompt(self) -> int:
        """Before it Jarvis loads the library for Claude: 4,000 modules, which take a laptop that saves power most of a minute."""
        return self.until("You: ", 180)

    def until(self, words: str, seconds: float = 60, after: int = 0) -> int:
        """Waits until some words have been printed. Gives back the place after them."""
        until = time.monotonic() + seconds * PATIENCE
        while words not in self._take()[after:]:
            assert time.monotonic() < until, f"{words!r} didn't come:\n{self.text[-1500:]}"
            time.sleep(0.02)
        return self.text.index(words, after) + len(words)

    def write(self, line: str) -> None:
        assert self.process.stdin
        self.process.stdin.write((line + "\n").encode())
        self.process.stdin.flush()

    def end(self, seconds: float = 15) -> int:
        code = self.process.wait(seconds * PATIENCE)
        time.sleep(0.1)
        self._take()
        return code

    def kill(self) -> None:
        for p in family(self.process.pid):
            try:
                p.kill()
            except psutil.Error:
                pass
        self.process.wait(5)
