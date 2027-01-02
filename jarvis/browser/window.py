"""The window of Jarvis's own browser: a WebView2 control in a form, with a bar above it, on the main thread."""

from __future__ import annotations

import contextlib
import ctypes
import json
import threading
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jarvis import log
from jarvis.browser.wire import Sent, WireProblem

if TYPE_CHECKING:
    from collections.abc import Callable

    from jarvis.browser.downloads import Coming, Downloads
    from jarvis.browser.wire import Heard

ICON = Path(__file__).parents[1] / "ui" / "jarvis.ico"
# Sizes for a screen at 100 %. Colours and fonts are those of the main window.
BAR, BUTTON, WIDE_BUTTON, GAP = 44, 34, 176, 6
LARGEST, SMALLEST = (1240, 860), (560, 420)
SHARE_OF_SCREEN = (0.64, 0.9)
MARGIN = 28
NORMAL_DPI = 96
BACKGROUND, FIELD, RAISED = 0x01070C, 0x0B1520, 0x112131
TEXT, FAINT, CYAN = 0xDCE8F2, 0x7FA3BA, 0x4FD8FF
TEXT_FONT, ICON_FONT = "Segoe UI", "Segoe MDL2 Assets"
BACK, FORWARD, RELOAD = "\ue72b", "\ue72a", "\ue72c"
TITLE = "Jarvis's browser"

# On a PC that is short of memory, the first start of the day takes more than half a minute.
START_SECONDS = 90.0
END_SECONDS = 5.0
APPEAR_SECONDS = 5.0
MOST_DEATHS, DEATHS_WITHIN = 4, 600.0
LANGUAGE = "en-US"
# A page goes on as if it could be seen when something covers it. Jarvis works in it while the owner does other things.
ARGUMENTS = (
    "--disable-features=ElasticOverscroll,CalculateNativeWinOcclusion "
    "--disable-backgrounding-occluded-windows --disable-renderer-backgrounding"
)
BLANK = "about:blank"
# Without a window that anybody sees
FAR_AWAY = -32000

SW_HIDE, SW_SHOWNOACTIVATE, SW_MINIMIZE = 0, 4, 6
HWND_BOTTOM, HWND_TOPMOST, HWND_NOTOPMOST = 1, -1, -2
ON_TOP_ONLY, MOVE_ONLY = 0x1 | 0x2 | 0x10, 0x1 | 0x10
NO_ORDER = 0x4 | 0x10
GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE = -20, 0x80, 0x40000, 0x08000000


class NoWindow(Exception):
    """The window couldn't be made. The message is one plain sentence."""


class ControlWire:
    """The line to the page in a WebView2 control, which may only be used on the thread of the windows."""

    def __init__(self, core: Any, post: Callable[[Callable[[], None]], None]) -> None:
        from System.Threading.Tasks import TaskScheduler

        self._core = core
        self._post = post
        self._scheduler = TaskScheduler.FromCurrentSynchronizationContext()
        self._lock = threading.Lock()
        self._under_way: set[Sent] = set()
        self._receivers: dict[str, Any] = {}
        self._is_gone = False

    def send(self, method: str, params: dict[str, Any], session: str = "") -> Sent:
        sent = Sent(method)
        with self._lock:
            if self._is_gone:
                sent.answer(WireProblem("gone"))
                return sent
            self._under_way.add(sent)
        text = json.dumps(params)
        try:
            self._post(lambda: self._begin(sent, method, text, session))
        except Exception:
            # The form is being closed at this moment.
            self._finish(sent, WireProblem("gone"))
        return sent

    def listen(self, event: str, heard: Heard) -> None:
        def begin() -> None:
            receiver = self._core.GetDevToolsProtocolEventReceiver(event)
            receiver.DevToolsProtocolEventReceived += lambda sender, args: heard(
                json.loads(args.ParameterObjectAsJson), args.SessionId or ""
            )
            self._receivers[event] = receiver

        self._post(begin)

    def end(self) -> None:
        """The page has gone, and nobody will answer what is under way."""
        with self._lock:
            self._is_gone = True
            left, self._under_way = self._under_way, set()
        for sent in left:
            sent.answer(WireProblem("gone"))

    def interrupt(self) -> None:
        """The page's process has ended. The next one can be spoken to over the same line."""
        with self._lock:
            left, self._under_way = self._under_way, set()
        for sent in left:
            sent.answer(WireProblem("gone"))

    def _begin(self, sent: Sent, method: str, params: str, session: str) -> None:
        from System import Action, String
        from System.Threading.Tasks import Task

        try:
            if session:
                task = self._core.CallDevToolsProtocolMethodForSessionAsync(session, method, params)
            else:
                task = self._core.CallDevToolsProtocolMethodAsync(method, params)
            task.ContinueWith(Action[Task[String]](lambda done: self._answered(sent, done)), self._scheduler)
        except Exception as error:
            self._finish(sent, WireProblem("refused", _first_line(error)))

    def _answered(self, sent: Sent, task: Any) -> None:
        if task.IsFaulted or task.IsCanceled:
            self._finish(sent, WireProblem("refused", _first_line(task.Exception)))
        else:
            self._finish(sent, json.loads(task.Result))

    def _finish(self, sent: Sent, value: dict[str, Any] | WireProblem) -> None:
        with self._lock:
            if sent not in self._under_way:
                return
            self._under_way.discard(sent)
        sent.answer(value)


class BrowserWindow:
    """Can be used from any thread. It is made when it is needed for the first time, and again after it was closed."""

    def __init__(
        self,
        post: Callable[[Callable[[], None]], None],
        folder: Path,
        name: str,
        downloads: Downloads,
        open_elsewhere: Callable[[str], None],
        is_hidden: bool = False,
        beside: Callable[[int], None] = lambda handle: None,
        apart: Callable[[int], None] = lambda handle: None,
    ) -> None:
        """post: runs something soon on the thread of the windows. folder: holds who is signed in, for all windows
        together. name: under which this one remembers its place. open_elsewhere: opens a page in the owner's browser,
        and returns at once. beside: puts the window with this handle beside Jarvis when the owner is to see it.
        apart: is told on the thread of the windows when it goes out of sight again.
        """
        self._post = post
        self._folder = folder
        self._place_file = folder / f"{name}.json"
        self._downloads = downloads
        self._open_elsewhere = open_elsewhere
        self._is_hidden = is_hidden
        self._beside = beside
        self._apart = apart
        # Out of sight it works all the same. And where it stands, or will stand, when the owner sees it.
        self._is_away = True
        self._spot: Any = None
        self._making = threading.Lock()
        self._form: Any = None
        self._view: Any = None
        self._wire: ControlWire | None = None
        self._started = threading.Event()
        self._failure = ""
        self._process: Any = None
        self._deaths: deque[float] = deque(maxlen=MOST_DEATHS)
        self._scale = 1.0
        self._was_in_front = False
        self.address = ""
        self.handle = 0
        # Is told when the page's process has ended and a new one is there.
        self.on_new_page: Callable[[], None] = lambda: None

    @property
    def is_open(self) -> bool:
        return self._wire is not None

    @property
    def is_shown(self) -> bool:
        """Whether it stands on the screen, in front or behind others."""
        return self.is_open and not self._is_away

    @property
    def is_looked_at(self) -> bool:
        """Whether the owner has had it in front of them since it opened, and hasn't put it away."""
        return self._was_in_front and not _user32().IsIconic(self.handle)

    def wire(self) -> ControlWire:
        """The line to its page. Opens the window if it isn't there, and raises NoWindow if that doesn't work."""
        with self._making:
            wire = self._wire
            if wire:
                return wire
            self._started.clear()
            self._failure = ""
            self._post(self._make)
            if not self._started.wait(START_SECONDS):
                self._post(self._close)
                raise NoWindow("Jarvis's browser didn't open in time, probably because the PC is short of memory.")
            if self._failure or self._wire is None:
                raise NoWindow(self._failure or "Jarvis's browser closed right away.")
            return self._wire

    def show(self) -> None:
        """Brings it to the front, without taking the keyboard from what the owner is typing in."""
        if self.is_open and not self._is_hidden:
            self._post(self._come_to_front)
            self._beside(self.handle)

    def show_beside(self, put: Callable[[int], bool]) -> bool:
        """Lets the owner watch, and returns when it stands still: a page that changes its size isn't clicked in.

        put: puts the window with this handle beside Jarvis, and says whether that has worked. If not, a window that was
        out of sight goes back there, and nothing covers Jarvis.
        """
        if not self.is_open or self._is_hidden:
            return False
        was_away, has_appeared, is_there = self._is_away, threading.Event(), False

        def appear() -> None:
            self._appear()
            has_appeared.set()

        self._post(appear)
        try:
            is_there = has_appeared.wait(APPEAR_SECONDS) and put(self.handle)
        finally:
            # Also when the owner says stop just then.
            if was_away and not is_there:
                self.step_back()
        return is_there

    def step_back(self) -> None:
        """The owner has done their part in it, so it goes out of sight again, and works on there."""
        if self.is_open and not self._is_hidden:
            self._post(self._put_away)

    def wake(self) -> None:
        """A page in a minimised window takes no clicks. It comes back behind all others, or stays out of sight."""
        if self.is_open:
            self._post(self._wake)

    def rest(self) -> None:
        """Nothing is being done in it for now, so the PC may have its memory back. The page stays as it is."""
        if self.is_open:
            self._post(lambda: self._use_memory(is_little=True))

    def close(self) -> None:
        self._post(self._close)

    def end(self) -> None:
        """The program ends, and its windows have closed. The browser notes who is signed in, and then it has to go."""
        import psutil

        if self._process:
            with contextlib.suppress(psutil.Error):
                try:
                    self._process.wait(END_SECONDS)
                except psutil.TimeoutExpired:
                    self._process.kill()

    # What follows runs on the thread of the windows.

    def _make(self) -> None:
        try:
            self._build()
        except Exception as error:
            log.error("browser-window")
            self._fail(f"Jarvis's browser couldn't be opened: {_first_line(error)}")

    def _build(self) -> None:
        _load_libraries()
        from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2
        from System.Drawing import Icon, Size
        from System.Windows.Forms import DockStyle, Form, FormStartPosition

        self._folder.mkdir(parents=True, exist_ok=True)
        self._was_in_front, self._is_away = False, True
        self._scale = _user32().GetDpiForSystem() / NORMAL_DPI
        form = Form()
        form.Text = TITLE
        form.Icon = Icon(str(ICON))
        form.BackColor = _colour(BACKGROUND)
        form.MinimumSize = Size(*(self._px(side) for side in SMALLEST))
        form.StartPosition = FormStartPosition.Manual
        self._place(form)

        view = WebView2()
        properties = CoreWebView2CreationProperties()
        properties.UserDataFolder = str(self._folder)
        properties.Language = LANGUAGE
        properties.AdditionalBrowserArguments = ARGUMENTS
        view.CreationProperties = properties
        view.DefaultBackgroundColor = _colour(BACKGROUND)
        view.Dock = DockStyle.Fill
        form.Controls.Add(view)
        form.Controls.Add(self._make_bar())
        view.CoreWebView2InitializationCompleted += self._browser_started
        form.Activated += self._activated
        form.FormClosing += self._closing
        form.FormClosed += self._closed
        self._form, self._view = form, view
        self.handle = form.Handle.ToInt64()
        _paint_title_bar(self.handle)
        # Nobody sees it until show(), and it has no button in the taskbar before that.
        _keep_out_of_the_way(self.handle, True)
        user = _user32()
        user.ShowWindow(self.handle, SW_SHOWNOACTIVATE)
        user.SetWindowPos(self.handle, HWND_BOTTOM, 0, 0, 0, 0, ON_TOP_ONLY)
        view.EnsureCoreWebView2Async(None)

    def _make_bar(self) -> Any:
        from System.Drawing import Font, Point, Size
        from System.Windows.Forms import (
            AnchorStyles,
            BorderStyle,
            Button,
            DockStyle,
            FlatStyle,
            Panel,
            TextBox,
            ToolTip,
        )

        px = self._px
        bar = Panel()
        bar.Dock = DockStyle.Top
        bar.Height = px(BAR)
        bar.BackColor = _colour(BACKGROUND)
        bar.Width = self._form.ClientSize.Width if self._form else px(LARGEST[0])
        tips = ToolTip()

        def button(caption: str, about: str, font: str, size: float, width: int, press: Callable[[], None]) -> Any:
            made = Button()
            made.Text = caption
            made.AccessibleName = about
            made.Font = Font(font, size)
            made.Size = Size(width, px(BUTTON))
            made.FlatStyle = FlatStyle.Flat
            made.FlatAppearance.BorderSize = 0
            made.FlatAppearance.MouseOverBackColor = _colour(RAISED)
            made.FlatAppearance.MouseDownBackColor = _colour(FIELD)
            made.BackColor = _colour(BACKGROUND)
            made.ForeColor = _colour(CYAN)
            made.TabStop = False
            made.Click += lambda sender, args: press()
            tips.SetToolTip(made, about)
            bar.Controls.Add(made)
            return made

        top, side = px(BAR - BUTTON) // 2, px(BUTTON)
        left = px(GAP)
        self._back = button(BACK, "Back", ICON_FONT, 10, side, lambda: self._view.CoreWebView2.GoBack())
        self._forward = button(FORWARD, "Forward", ICON_FONT, 10, side, lambda: self._view.CoreWebView2.GoForward())
        again = button(RELOAD, "Load this page again", ICON_FONT, 10, side, lambda: self._view.CoreWebView2.Reload())
        for made in (self._back, self._forward, again):
            made.Location = Point(left, top)
            left += side + px(GAP) // 2
        about = "Open this page in your own browser"
        other = button("Open in my browser", about, TEXT_FONT, 9, px(WIDE_BUTTON), self._leave)
        other.Location = Point(bar.Width - px(WIDE_BUTTON) - px(GAP), top)
        other.Anchor = AnchorStyles.Top | AnchorStyles.Right

        field = Panel()
        field.BackColor = _colour(FIELD)
        field.Location = Point(left + px(GAP), top)
        field.Size = Size(other.Left - left - 3 * px(GAP), px(BUTTON))
        field.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
        box = TextBox()
        box.AccessibleName = "Address"
        box.BorderStyle = getattr(BorderStyle, "None")
        box.Font = Font(TEXT_FONT, 10)
        box.BackColor = _colour(FIELD)
        box.ForeColor = _colour(TEXT)
        box.Location = Point(px(12), (px(BUTTON) - box.PreferredHeight) // 2)
        box.Width = field.Width - px(24)
        box.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
        box.KeyDown += self._address_typed
        field.Controls.Add(box)
        bar.Controls.Add(field)
        self._address_box = box
        self._tips = tips
        return bar

    def _browser_started(self, sender: Any, args: Any) -> None:
        if not args.IsSuccess:
            self._fail(f"Jarvis's browser couldn't be opened: {_first_line(args.InitializationException)}")
            self._close()
            return
        import psutil

        core = self._view.CoreWebView2
        with contextlib.suppress(psutil.Error):
            self._process = psutil.Process(int(core.BrowserProcessId))
        settings = core.Settings
        settings.AreDevToolsEnabled = False
        settings.IsPasswordAutosaveEnabled = False
        core.SourceChanged += self._address_changed
        core.HistoryChanged += self._history_changed
        core.DocumentTitleChanged += self._title_changed
        core.NewWindowRequested += self._new_window
        core.DownloadStarting += self._download_starts
        core.PermissionRequested += _refuse
        core.LaunchingExternalUriScheme += _stay_here
        core.ProcessFailed += self._process_ended
        self._wire = ControlWire(core, self._post)
        self._started.set()

    def _address_changed(self, sender: Any, args: Any) -> None:
        self.address = str(self._view.CoreWebView2.Source)
        if not self._address_box.Focused:
            self._address_box.Text = "" if self.address == BLANK else self.address

    def _history_changed(self, sender: Any, args: Any) -> None:
        core = self._view.CoreWebView2
        for button, works in ((self._back, core.CanGoBack), (self._forward, core.CanGoForward)):
            button.ForeColor = _colour(CYAN if works else FAINT)

    def _title_changed(self, sender: Any, args: Any) -> None:
        title = str(self._view.CoreWebView2.DocumentTitle)
        self._form.Text = f"{title} - {TITLE}" if title and title != BLANK else TITLE

    def _address_typed(self, sender: Any, args: Any) -> None:
        from System.Windows.Forms import Keys

        if args.KeyCode != Keys.Enter:
            return
        args.SuppressKeyPress = True
        if address := as_address(str(self._address_box.Text)):
            self._view.CoreWebView2.Navigate(address)
            self._view.Focus()

    def _new_window(self, sender: Any, args: Any) -> None:
        """What wants a window of its own opens in this one, so that nothing gets lost behind it."""
        args.Handled = True
        address = str(args.Uri)
        if address.lower().startswith(("http://", "https://")):
            self._view.CoreWebView2.Navigate(address)

    def _download_starts(self, sender: Any, args: Any) -> None:
        operation = args.DownloadOperation
        coming = self._downloads.begin(Path(str(args.ResultFilePath)).name, _whole(operation.TotalBytesToReceive))
        args.Handled = True
        if coming is None:
            log.event("problem", where="browser", text="a page gave a program that nobody had asked for")
            args.Cancel = True
            return
        args.ResultFilePath = str(coming.path)
        operation.StateChanged += lambda sender, args: self._download_changes(coming, operation)
        operation.BytesReceivedChanged += lambda sender, args: self._download_changes(coming, operation)

    def _download_changes(self, coming: Coming, operation: Any) -> None:
        states = {"InProgress": "coming", "Completed": "done", "Interrupted": "failed"}
        self._downloads.update(coming, states[str(operation.State)], _whole(operation.BytesReceived))

    def _process_ended(self, sender: Any, args: Any) -> None:
        """Windows ends one of its processes when memory runs out. Then the page is loaded again."""
        kind = str(args.ProcessFailedKind)
        log.event("problem", where="browser", ended=kind)
        if kind not in ("RenderProcessExited", "BrowserProcessExited"):
            return
        self._deaths.append(time.monotonic())
        is_hopeless = len(self._deaths) == MOST_DEATHS and self._deaths[-1] - self._deaths[0] < DEATHS_WITHIN
        if kind == "BrowserProcessExited" or is_hopeless:
            self._close()
        elif self._wire:
            self._wire.interrupt()
            self._view.CoreWebView2.Reload()
            self.on_new_page()

    def _leave(self) -> None:
        if self.address.startswith(("http://", "https://")):
            self._open_elsewhere(self.address)

    def _activated(self, sender: Any, args: Any) -> None:
        self._was_in_front = not self._is_away
        self._use_memory(is_little=False)

    def _appear(self) -> None:
        """A window like any other again, but still where no screen is. So it is seen only once it stands in its place."""
        if not self._form:
            return
        self._was_in_front = True
        if self._is_away:
            user, handle = _user32(), self.handle
            # The taskbar notices another style only when the window appears.
            user.ShowWindow(handle, SW_HIDE)
            _keep_out_of_the_way(handle, False)
            self._is_away = False
            user.ShowWindow(handle, SW_SHOWNOACTIVATE)

    def _come_to_front(self) -> None:
        if not self._form:
            return
        was_away = self._is_away
        self._appear()
        user, handle = _user32(), self.handle
        if was_away:
            spot = self._spot
            user.SetWindowPos(handle, None, spot.X, spot.Y, spot.Width, spot.Height, NO_ORDER)
        if user.IsIconic(handle) or not user.IsWindowVisible(handle):
            user.ShowWindow(handle, SW_SHOWNOACTIVATE)
        # Only a window above all others may pass the one in front. It stays there when it is a normal one again.
        for place in (HWND_TOPMOST, HWND_NOTOPMOST):
            user.SetWindowPos(handle, place, 0, 0, 0, 0, ON_TOP_ONLY)

    def _use_memory(self, is_little: bool) -> None:
        from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level

        if self._wire:
            self._view.CoreWebView2.MemoryUsageTargetLevel = Level.Low if is_little else Level.Normal

    def _wake(self) -> None:
        self._use_memory(is_little=False)
        if self.handle and _user32().IsIconic(self.handle):
            self._go_behind()

    def _put_away(self) -> None:
        if self._is_away or not self._form:
            return
        user, handle = _user32(), self.handle
        bounds = self._bounds()
        if bounds.X != FAR_AWAY:
            self._spot = bounds
        self._was_in_front, self._is_away = False, True
        # Minimised for a moment, it gives the keyboard to the window that the owner had before.
        if user.GetForegroundWindow() == handle:
            user.ShowWindow(handle, SW_MINIMIZE)
        user.ShowWindow(handle, SW_HIDE)
        _keep_out_of_the_way(handle, True)
        # Neither minimised nor as large as the screen, it can stand where no screen is.
        user.SetWindowPos(handle, HWND_BOTTOM, FAR_AWAY, FAR_AWAY, 0, 0, MOVE_ONLY)
        user.ShowWindow(handle, SW_SHOWNOACTIVATE)
        user.SetWindowPos(handle, HWND_BOTTOM, FAR_AWAY, FAR_AWAY, 0, 0, MOVE_ONLY)
        self._apart(handle)

    def _bounds(self) -> Any:
        """Without being minimised or as large as the screen."""
        return self._form.Bounds if str(self._form.WindowState) == "Normal" else self._form.RestoreBounds

    def _go_behind(self) -> None:
        self._was_in_front = False
        user, handle = _user32(), self.handle
        if user.IsIconic(handle):
            user.ShowWindow(handle, SW_SHOWNOACTIVATE)
        where, flags = (FAR_AWAY, MOVE_ONLY) if self._is_away else (0, ON_TOP_ONLY)
        user.SetWindowPos(handle, HWND_BOTTOM, where, where, 0, 0, flags)

    def _place(self, form: Any) -> None:
        """Out of sight at first. Once it is shown: where it was the last time, or else at the right of the
        screen, so that the main window can be seen too.
        """
        from System.Drawing import Rectangle
        from System.Windows.Forms import Screen

        free = Screen.PrimaryScreen.WorkingArea
        width, height = (
            min(self._px(largest), int(side * share))
            for largest, side, share in zip(LARGEST, (free.Width, free.Height), SHARE_OF_SCREEN)
        )
        margin = self._px(MARGIN)
        usual = Rectangle(free.Right - width - margin, free.Top + (free.Height - height) // 2, width, height)
        self._spot = usual
        form.Bounds = Rectangle(FAR_AWAY, FAR_AWAY, width, height)
        try:
            place = json.loads(self._place_file.read_text(encoding="utf-8"))
            last = Rectangle(*(int(place[side]) for side in ("left", "top", "width", "height")))
            is_seen = any(_is_mostly_on(screen.WorkingArea, last) for screen in Screen.AllScreens)
            if is_seen:
                self._spot = last
                form.Size = last.Size
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _closing(self, sender: Any, args: Any) -> None:
        if self._is_hidden:
            return
        bounds = self._spot if self._is_away else self._bounds()
        place = {"left": bounds.Left, "top": bounds.Top, "width": bounds.Width, "height": bounds.Height}
        try:
            self._place_file.write_text(json.dumps(place), encoding="utf-8")
        except OSError:
            log.event("problem", where="browser", text="the place of the window couldn't be saved")

    def _closed(self, sender: Any, args: Any) -> None:
        wire, self._wire = self._wire, None
        if wire:
            wire.end()
        view, self._view, self._form = self._view, None, None
        self.address, self.handle = "", 0
        if view:
            view.Dispose()
        # Somebody may still be waiting for it to open.
        self._started.set()

    def _close(self) -> None:
        if self._form:
            self._form.Close()

    def _fail(self, text: str) -> None:
        self._failure = text
        self._started.set()

    def _px(self, size: int) -> int:
        return round(size * self._scale)


def as_address(typed: str) -> str:
    """What the owner types into the bar: an address, or words to search for."""
    from urllib.parse import quote_plus

    from jarvis.safety.levels import Level
    from jarvis.safety.urls import judge_url

    typed = typed.strip()
    if not typed:
        return ""
    ruling, address = judge_url(typed)
    return address if ruling.level != Level.BLOCK else f"https://www.google.com/search?q={quote_plus(typed)}"


def _load_libraries() -> None:
    """Those of WebView2 are there already, because the main window is made of them too."""
    import clr

    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")


def _refuse(sender: Any, args: Any) -> None:
    """Pages ask whether they may send notifications, know where the PC is, and so on. Nobody is there to be asked."""
    if str(args.PermissionKind) not in ("Microphone", "Camera", "ClipboardRead"):
        args.State = type(args.State).Deny


def _stay_here(sender: Any, args: Any) -> None:
    """No page starts another program of this PC."""
    args.Cancel = True


def _is_mostly_on(screen: Any, window: Any) -> bool:
    from System.Drawing import Rectangle

    seen = Rectangle.Intersect(screen, window)
    return 2 * seen.Width * seen.Height > window.Width * window.Height > 0


def _whole(number: Any) -> int:
    """A count that may be unknown."""
    return int(number) if number is not None and int(number) > 0 else 0


def _colour(rgb: int) -> Any:
    from System.Drawing import Color

    return Color.FromArgb(255, rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255)


def _first_line(error: Any) -> str:
    """Of an exception, without the lines that say where it came from."""
    inner = getattr(error, "InnerException", None) or error
    return (str(getattr(inner, "Message", "") or inner).splitlines() or [""])[0]


def _paint_title_bar(handle: int) -> None:
    from jarvis.ui.window import paint_title_bar

    paint_title_bar(handle)


def _keep_out_of_the_way(handle: int, on: bool) -> None:
    """Neither in the taskbar nor under Alt+Tab, and never with the keyboard. Or else like any other window."""
    user = _user32()
    style, apart = user.GetWindowLongW(handle, GWL_EXSTYLE), WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    style = (style | apart) & ~WS_EX_APPWINDOW if on else (style | WS_EX_APPWINDOW) & ~apart
    user.SetWindowLongW(handle, GWL_EXSTYLE, style)


def _user32() -> ctypes.WinDLL:
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = wintypes.HWND
    user.IsIconic.argtypes = user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    return user
