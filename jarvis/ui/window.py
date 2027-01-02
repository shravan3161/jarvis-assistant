"""The window: one page in WebView2, which pywebview puts into a form."""

from __future__ import annotations

import contextlib
import ctypes
import threading
import time
import winreg
from collections import deque
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from jarvis import log
from jarvis.desk.rounds import Round
from jarvis.browser.window import BrowserWindow
from jarvis.ui.bridge import PageApi, PageSender, build_page, make_post
from jarvis.ui.split import dock, put_beside
from jarvis.ui.strip import Strip

if TYPE_CHECKING:
    from collections.abc import Callable

    from jarvis.app import App
    from jarvis.browser.downloads import Downloads
    from jarvis.events import Event
    from jarvis.paths import Environment
    from jarvis.single import SingleInstance

TITLE = "Jarvis"
ICON = Path(__file__).with_name("jarvis.ico")
# Without an identity of its own, the taskbar would show Python's icon.
APP_ID = "Jarvis.Desktop"
WIDTH, HEIGHT = 1120, 740
SMALLEST = (780, 560)
SCREEN_EDGE = 12
BACKGROUND = "#090B10"
# What is left of the browser's menu for the right mouse button. Reload, for one, would lose the conversation.
EDITING = ("undo", "redo", "cut", "copy", "paste", "selectAll")

# Where the installer of WebView2 leaves its version
WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_PLACES = (
    (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{WEBVIEW2}"),
    (winreg.HKEY_CURRENT_USER, rf"Software\{WEBVIEW2}"),
)

PAGE_SECONDS = 20
MOST_DEATHS = 4
DEATHS_WITHIN = 600

# How often it is looked at whether other windows hide this one, and at how many places of it
BEHIND_EVERY = 1.0
COLUMNS, ROWS = 6, 5

SPI_GETWORKAREA = 0x30
NORMAL_DPI = 96
WPF_RESTORETOMAXIMIZED = 0x2
SW_SHOWNOACTIVATE = 4
SW_RESTORE = 9
GA_ROOT = 2
FLASHW_TRAY = 0x2
FLASHW_TIMERNOFG = 0xC
DARK_TITLE_BAR = 20
CAPTION_COLOUR = 35
CAPTION_TEXT_COLOUR = 36


class WindowProblem(Exception):
    """The window can't be made."""


class WindowGone(Exception):
    """The window has stopped working and can't be saved."""


def run_window(app: App, env: Environment, single: SingleInstance, minimized: bool) -> None:
    if not webview2_version():
        raise WindowProblem("WebView2 isn't installed")
    ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_ID))
    window = _Window(app, env, minimized)
    single.on_second_launch(window.come_to_front)
    if single.was_asked:
        window.come_to_front()
    window.run()


def webview2_version() -> str:
    """Empty when this PC doesn't have it."""
    for hive, path in WEBVIEW2_PLACES:
        try:
            with winreg.OpenKey(hive, path) as key:
                return str(winreg.QueryValueEx(key, "pv")[0])
        except OSError:
            continue
    return ""


def call_attention(hwnd: int, show: bool = True) -> None:
    """Lets the window's taskbar button flash until the owner comes to it. show: if it is minimised, it comes back too.

    It never takes the focus: what the owner is typing elsewhere mustn't land on a card.
    """
    user = _user32()
    if show and user.IsIconic(hwnd):
        user.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    user.FlashWindowEx(ctypes.byref(_Flash(ctypes.sizeof(_Flash), hwnd, FLASHW_TRAY | FLASHW_TIMERNOFG, 0, 0)))


class _Window:
    def __init__(self, app: App, env: Environment, minimized: bool) -> None:
        import webview

        # The page asks Python to open its links. Nothing else may leave it or get into it.
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["ALLOW_FILE_URLS"] = False
        self._app = app
        self._env = env
        self._minimized = minimized
        self._hwnd = 0
        self._browser: psutil.Process | None = None
        self._has_page = False
        self._is_closing = False
        self._failure: Exception | None = None
        self._deaths: deque[float] = deque(maxlen=MOST_DEATHS)
        self._is_behind = False
        # How the window was before it became a panel beside an app: its border, its state, its smallest size and its place
        self._before_dock: tuple[Any, str, Any, Any] | None = None
        self._shared_with = 0
        self._dock_lock = threading.Lock()
        self._behind_round = Round("behind", BEHIND_EVERY, self._notice_others, lambda: self._sender.is_ready)
        self._sender = PageSender(lambda script: self._window.run_js(script))
        width, height = _fitting_size()
        self._window = webview.create_window(
            TITLE,
            html=build_page(app.desk.look, app.desk.look_stays, has_title_bar=not app.desk.is_full_screen),
            js_api=PageApi(make_post(app, self._sender)),
            width=width,
            height=height,
            min_size=SMALLEST,
            background_color=BACKGROUND,
            text_select=True,
            hidden=env.hidden,
        )
        app.desk.turn_full_screen = self._turn_full_screen
        app.desk.minimise_window = self._minimise
        if not env.hidden:
            app.desk.share_screen = self._share_screen
        app.desk.close_window = self._window.destroy
        self._own_browsers = app.use_browser(self._make_own_browser)
        self._window.events.before_show += self._prepare
        self._window.events.shown += self._come_back_large
        self._window.events.closing += self._begin_closing
        app.bus.subscribe(self._sender.push)
        app.bus.subscribe(self._watch)
        if not env.hidden:
            app.bus.subscribe(Strip(app.stop_everything, self.come_to_front, lambda: app.desk.look).push)

    def run(self) -> None:
        """Returns when the window has closed."""
        import webview

        webview.start(
            self._start_app, private_mode=False, storage_path=str(self._env.paths.webview), icon=str(ICON)
        )
        # Left to itself, the browser would stay for three more seconds in case another window needs it.
        if self._browser:
            with contextlib.suppress(psutil.Error):
                self._browser.kill()
        for browser in self._own_browsers:
            browser.end()
        if self._failure:
            raise self._failure

    def _make_own_browser(self, name: str, downloads: Downloads) -> BrowserWindow:
        """A window that Jarvis works in by itself, or shows something in. It opens when it is needed."""
        folder = self._env.paths.data / "browser"
        return BrowserWindow(
            self._post,
            folder,
            name,
            downloads,
            self._app.open_link,
            is_hidden=self._env.hidden,
            beside=self._app.desk.show_beside,
            apart=self._stop_sharing,
        )

    def _post(self, do: Callable[[], None]) -> None:
        """Runs it soon on the window's own thread."""
        from System import Action

        self._window.native.BeginInvoke(Action(do))

    def _start_app(self) -> None:
        """The page comes first. While the brain and the voice load as well, it needs seconds longer."""
        self._app.start(load=False)
        if not self._env.hidden:
            self._behind_round.start()
        if self._sender.wait_for_page():
            self._app.load()

    def come_to_front(self) -> bool:
        """Jarvis has been started a second time. False: this one is closing, so the other one has to take its place."""
        if self._is_closing:
            return False
        self._minimized = False
        if self._env.hidden:
            return True
        user = _user32()
        if user.IsIconic(self._hwnd):
            user.ShowWindow(self._hwnd, SW_RESTORE)
        user.SetForegroundWindow(self._hwnd)
        return True

    def _turn_full_screen(self, on: bool | None) -> bool:
        """Into full screen or out of it, with None from the one to the other. Gives back which of the two it is now."""
        from System import Action

        form = self._window.native
        if self._before_dock:
            form.Invoke(Action(self._undock))
            if on is None:
                # As large as it was before is what the owner means.
                return _is_full_screen(form)
        if on != _is_full_screen(form):
            form.Invoke(Action(self._change_full_screen))
        return _is_full_screen(form)

    def _share_screen(self, window: int) -> bool:
        """Puts the window of an app at the left and Jarvis beside it. False: that window can't be moved, and Jarvis stays."""
        from System import Action

        with self._dock_lock:
            try:
                area = put_beside(window, self._hwnd)
                if area is None or self._is_closing:
                    return False
                self._window.native.Invoke(Action(self._make_dockable))
                dock(self._hwnd, area)
                self._shared_with = window
            except OSError:
                log.error("split")
                return False
        self._sender.push({"type": "split", "on": True})
        return True

    def _minimise(self) -> None:
        from System import Action

        form = self._window.native
        form.BeginInvoke(Action(lambda: _set_state(form, "Minimized")))

    def _notice_others(self) -> None:
        """Behind other windows the page rests, as it does when it is minimised. Nobody would see what moves in it."""
        is_behind = _is_behind_others(self._hwnd)
        if is_behind != self._is_behind:
            self._is_behind = is_behind
            self._sender.push({"type": "behind", "on": is_behind})

    def _come_back_large(self) -> None:
        # After a start out of the owner's way. The desk needs the whole screen once they come to it.
        if self._minimized and not self._env.hidden:
            _restore_to_full_size(self._hwnd)

    # What follows runs on the window's own thread, up to _begin_closing().

    def _change_full_screen(self) -> None:
        """pywebview has this too, but afterwards its window has lost the size it had before it was maximised."""
        form: Any = self._window.native
        states, borders = type(form.WindowState), type(form.FormBorderStyle)
        border = borders.Sizable if _is_full_screen(form) else getattr(borders, "None")
        # Windows works out anew how large a window may get only when that window becomes maximised.
        form.WindowState = states.Normal
        form.FormBorderStyle = border
        form.WindowState = states.Maximized
        self._tell_title_bar()

    def _tell_title_bar(self) -> None:
        """The page has buttons for the window too, for when Windows draws none. There is never more than one set."""
        self._sender.push({"type": "title_bar", "on": not _is_full_screen(self._window.native)})

    def _make_dockable(self) -> None:
        """Without its border, and free to be narrower than usual."""
        form: Any = self._window.native
        if not self._before_dock:
            state = str(form.WindowState)
            bounds = form.Bounds if state == "Normal" else form.RestoreBounds
            self._before_dock = form.FormBorderStyle, state, form.MinimumSize, bounds
        form.MinimumSize = type(form.MinimumSize)(0, 0)
        _set_state(form, "Normal")
        form.FormBorderStyle = getattr(type(form.FormBorderStyle), "None")
        self._tell_title_bar()

    def _stop_sharing(self, window: int) -> None:
        """That window goes out of sight, so Jarvis needn't be a narrow panel beside it any more."""
        if window == self._shared_with:
            self._undock()

    def _undock(self) -> None:
        if not self._before_dock:
            return
        form: Any = self._window.native
        (border, state, smallest, bounds), self._before_dock = self._before_dock, None
        _set_state(form, "Normal")
        form.FormBorderStyle = border
        form.Bounds = bounds
        form.MinimumSize = smallest
        if state != "Normal":
            _set_state(form, "Maximized")
        self._tell_title_bar()
        self._sender.push({"type": "split", "on": False})

    def _prepare(self) -> None:
        form: Any = self._window.native
        self._hwnd = form.Handle.ToInt64()
        paint_title_bar(self._hwnd)
        form.webview.CoreWebView2InitializationCompleted += self._browser_started
        form.webview.NavigationStarting += self._page_changes
        # pywebview's own switches for these don't work: until the window is shown, Windows takes the state back.
        if self._minimized:
            if self._app.desk.is_full_screen:
                # Then it covers the whole screen as soon as the owner brings it up.
                form.FormBorderStyle = getattr(type(form.FormBorderStyle), "None")
            form.WindowState = type(form.WindowState).Minimized
        elif not self._env.hidden:
            form.WindowState = type(form.WindowState).Maximized
            if self._app.desk.is_full_screen:
                self._change_full_screen()

    def _browser_started(self, sender: Any, args: Any) -> None:
        if args.IsSuccess:
            browser = sender.CoreWebView2
            self._browser = psutil.Process(int(browser.BrowserProcessId))
            browser.Settings.AreDefaultContextMenusEnabled = True
            browser.ContextMenuRequested += _keep_editing
            browser.ProcessFailed += self._process_ended
            form = self._window.native
            if _is_minimised(form) and not self._env.hidden:
                # The browser notices when its window is minimised, but not when it begins like that. Hidden, the page rests.
                sender.Visible = False
                form.Resize += self._resized
        elif not self._is_closing:
            self._close_because(WindowProblem(str(args.InitializationException)))

    def _resized(self, sender: Any, args: Any) -> None:
        from System import Action

        form = self._window.native
        if not form.webview.Visible and not _is_minimised(form):
            # Not at once: while Windows is telling the window its new size, the browser can't be called.
            form.BeginInvoke(Action(self._show_page))

    def _show_page(self) -> None:
        self._window.native.webview.Visible = True

    def _page_changes(self, sender: Any, args: Any) -> None:
        """Lets in Jarvis's own page, which comes first, and no other. pywebview would give any page the functions of
        PageApi, and a file or a link that is dropped on the window would become that page.
        """
        args.Cancel = self._has_page
        self._has_page = True

    def _process_ended(self, sender: Any, args: Any) -> None:
        """Windows ends one of the browser's processes when memory runs out. Without the page's own process, an error page
        of the browser would stand in the window for good.
        """
        kind = str(args.ProcessFailedKind)
        log.event("problem", where="window", ended=kind)
        if kind == "RenderProcessExited":
            self._load_again()
        elif kind == "BrowserProcessExited":
            self._close_because(WindowGone(kind))

    def _load_again(self) -> None:
        self._deaths.append(time.monotonic())
        if len(self._deaths) == MOST_DEATHS and self._deaths[-1] - self._deaths[0] < DEATHS_WITHIN:
            self._close_because(WindowGone("its page has ended again and again"))
            return
        self._sender.page_gone()
        self._has_page = False
        has_title_bar = not _is_full_screen(self._window.native)
        self._window.load_html(build_page(self._app.desk.look, self._app.desk.look_stays, has_title_bar))
        threading.Thread(target=self._wait_for_new_page, name="new-page", daemon=True).start()

    def _close_because(self, failure: Exception) -> None:
        if not self._is_closing:
            self._failure = failure
            self._window.native.Close()

    def _begin_closing(self) -> None:
        # Whoever closes the window at once also interrupts the browser's start. That is no failure.
        self._is_closing = True
        self._behind_round.stop()
        self._sender.stop()
        self._app.begin_stop()

    def _wait_for_new_page(self) -> None:
        if not self._sender.wait_for_page(PAGE_SECONDS) and not self._is_closing:
            self._failure = WindowGone("its page didn't come back")
            self._window.destroy()

    def _watch(self, event: Event) -> None:
        kind = event["type"]
        if kind not in ("card", "reminder") or self._env.hidden or _is_in_front(self._hwnd):
            return
        # The window holds the whole conversation, and the owner may be showing others their screen. So it stays away
        # when the reminder can be heard.
        call_attention(self._hwnd, show=kind == "card" or not self._app.will_be_heard)


def _is_full_screen(form: Any) -> bool:
    # A window without a border that is maximised covers the taskbar too.
    return str(form.FormBorderStyle) == "None"


def _set_state(form: Any, state: str) -> None:
    form.WindowState = getattr(type(form.WindowState), state)


def _is_minimised(form: Any) -> bool:
    return str(form.WindowState) == "Minimized"


def _is_in_front(hwnd: int) -> bool:
    user = _user32()
    # When there is no other window that could take its place, a minimised one stays the foreground window.
    return user.GetForegroundWindow() == hwnd and not user.IsIconic(hwnd)


def _is_behind_others(hwnd: int) -> bool:
    """Whether other windows hide all of it. A narrow rest that still shows may be missed."""
    user = _user32()
    if user.GetForegroundWindow() == hwnd or user.IsIconic(hwnd):
        return False
    area = wintypes.RECT()
    user.GetWindowRect(hwnd, ctypes.byref(area))
    for row in range(ROWS):
        for column in range(COLUMNS):
            x = area.left + (area.right - area.left) * (2 * column + 1) // (2 * COLUMNS)
            y = area.top + (area.bottom - area.top) * (2 * row + 1) // (2 * ROWS)
            if user.GetAncestor(user.WindowFromPoint(wintypes.POINT(x, y)), GA_ROOT) == hwnd:
                return False
    return True


def _keep_editing(sender: Any, args: Any) -> None:
    entries = args.MenuItems
    for place in reversed(range(entries.Count)):
        if entries[place].Name not in EDITING:
            entries.RemoveAt(place)
    if not entries.Count:
        # There is nothing to choose from, so no menu appears.
        args.Handled = True


class _Flash(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.UINT),
        ("window", wintypes.HWND),
        ("flags", wintypes.DWORD),
        ("count", wintypes.UINT),
        ("timeout", wintypes.DWORD),
    ]


class _Placement(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("command", wintypes.UINT),
        ("minimised_at", wintypes.POINT),
        ("maximised_at", wintypes.POINT),
        ("normal", wintypes.RECT),
    ]


def _restore_to_full_size(hwnd: int) -> None:
    """A minimised window fills the screen when the owner brings it back, as if it had done so before."""
    user = _user32()
    placement = _Placement(ctypes.sizeof(_Placement))
    if user.GetWindowPlacement(hwnd, ctypes.byref(placement)) and user.IsIconic(hwnd):
        placement.flags |= WPF_RESTORETOMAXIMIZED
        user.SetWindowPlacement(hwnd, ctypes.byref(placement))


def _user32() -> ctypes.WinDLL:
    user = ctypes.WinDLL("user32")
    for name in ("IsIconic", "SetForegroundWindow"):
        getattr(user, name).argtypes = [wintypes.HWND]
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.FlashWindowEx.argtypes = [ctypes.POINTER(_Flash)]
    user.GetForegroundWindow.restype = user.WindowFromPoint.restype = user.GetAncestor.restype = wintypes.HWND
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    for name in ("GetWindowPlacement", "SetWindowPlacement"):
        getattr(user, name).argtypes = [wintypes.HWND, ctypes.POINTER(_Placement)]
    return user


def _fitting_size() -> tuple[int, int]:
    """The usual size, or less on a small screen, where the input line would lie behind the taskbar."""
    user = _user32()
    # pywebview does the same a little later. Before it, Windows gives sizes for another scale.
    user.SetProcessDPIAware()
    area = wintypes.RECT()
    if not user.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0):
        log.event("problem", where="screen-size")
        return WIDTH, HEIGHT
    scale = user.GetDpiForSystem() / NORMAL_DPI
    free_width = int((area.right - area.left) / scale) - 2 * SCREEN_EDGE
    free_height = int((area.bottom - area.top) / scale) - 2 * SCREEN_EDGE
    return max(SMALLEST[0], min(WIDTH, free_width)), max(SMALLEST[1], min(HEIGHT, free_height))


def paint_title_bar(hwnd: int) -> None:
    """Gives the title bar the colours of the page. An older Windows ignores what it doesn't know."""
    window_manager = ctypes.WinDLL("dwmapi")
    window_manager.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    for attribute, value in (
        (DARK_TITLE_BAR, 1),
        (CAPTION_COLOUR, 0x100B09),
        (CAPTION_TEXT_COLOUR, 0xE0D3C6),
    ):
        setting = ctypes.c_int(value)
        window_manager.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(setting), ctypes.sizeof(setting))
