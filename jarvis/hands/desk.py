"""The windows on the desktop, and what the owner and the PC are doing at the moment."""

from __future__ import annotations

import ctypes
import threading
import uuid
from ctypes import wintypes
from typing import Literal

import psutil

from jarvis.hands.link import OWN, AppWindow
from jarvis.pc.windows import (
    class_of,
    description_of,
    is_on_taskbar,
    process_of,
    program_path,
    title_of,
    top_windows,
)

# How many lines a field has.
Lines = Literal["one", "several", "unknown"]

# The browser that shows Jarvis's own page.
WEBVIEW = "msedgewebview2.exe"
OWNERS_DESKTOP = "Default"
SHADOW = "SysShadow"
# The classes of the inner windows of an app that shows a page of a browser in a frame of its own.
FRAME, PAGE_IN_FRAME = "InputSiteWindowClass", "Chrome_WidgetWin_"

GW_OWNER = 4
GA_ROOT = 2
GWL_STYLE = -16
ES_MULTILINE = 0x4
WM_COMMAND = 0x111
# What a list tells its program after a click. A drop-down list also says that the choice is meant.
CHOICES = {"listbox": (1,), "combobox": (9, 1)}
BM_CLICK, EM_SETSEL, EM_REPLACESEL = 0xF5, 0xB1, 0xC2
CB_GETCOUNT, CB_GETLBTEXT, CB_GETLBTEXTLEN, CB_SETCURSEL = 0x146, 0x148, 0x149, 0x14E
CBS_OWNERDRAW, CBS_HASSTRINGS = 0x30, 0x200
SW_SHOWNOACTIVATE = 4
SW_MINIMIZE = 6
SW_RESTORE = 9
UOI_NAME = 2
READ_OBJECTS = 0x1
KEEP_SCREEN_ON = 0x80000002
SCREEN_STATE = "6fe69556-704a-47a0-8f24-c28d936fda47"
SCREEN_OFF = 0
WITH_CALLBACK = 2
SCREEN_SECONDS = 1.0
QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x8
TOKEN_ELEVATION = 20

_user32 = ctypes.WinDLL("user32")
_kernel32 = ctypes.WinDLL("kernel32")
_advapi32 = ctypes.WinDLL("advapi32")
for _name in (
    "IsWindow",
    "IsWindowVisible",
    "IsWindowEnabled",
    "IsIconic",
    "SetForegroundWindow",
    "GetDlgCtrlID",
    "GetParent",
):
    getattr(_user32, _name).argtypes = [wintypes.HWND]
_user32.GetParent.restype = wintypes.HWND
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
_user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetWindow.restype = wintypes.HWND
_user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetAncestor.restype = wintypes.HWND
_user32.GetForegroundWindow.restype = wintypes.HWND
_ForEach = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumChildWindows.argtypes = [wintypes.HWND, _ForEach, wintypes.LPARAM]
_user32.OpenInputDesktop.restype = wintypes.HANDLE
_user32.GetThreadDesktop.restype = wintypes.HANDLE
_user32.CloseDesktop.argtypes = [wintypes.HANDLE]
_user32.GetUserObjectInformationW.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.c_void_p,
]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
_advapi32.GetTokenInformation.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.c_void_p,
]


class Desk:
    def __init__(self, jarvis: int, is_test: bool) -> None:
        """jarvis: its process id. is_test: never sees a window of the owner."""
        self._jarvis = jarvis
        self._is_test = is_test

    def windows(self) -> list[int]:
        """Those an owner would call open. The one that was in front last comes first."""
        if self._is_test and _name_of(_user32.GetThreadDesktop(_kernel32.GetCurrentThreadId())) == OWNERS_DESKTOP:
            return []
        return [handle for handle in top_windows() if title_of(handle) and is_on_taskbar(handle)]

    def describe(self, handle: int) -> AppWindow:
        title, process = title_of(handle), process_of(handle)
        if self.is_own(process):
            return AppWindow(handle, title, OWN, OWN.capitalize(), "", False)
        path = program_path(process)
        return AppWindow(handle, title, path.stem.lower(), description_of(path), str(path), _is_elevated(process))

    def is_own(self, process: int) -> bool:
        """Whether it is Jarvis or shows its page. Another program that Jarvis has started may have such pages too."""
        try:
            checked: psutil.Process | None = psutil.Process(process)
            while checked and checked.name().lower() == WEBVIEW:
                checked = checked.parent()
        except psutil.Error:
            # It has just ended. Whatever can't be checked isn't touched.
            return True
        return checked is not None and checked.pid == self._jarvis

    def is_closed_to_the_owner(self) -> bool:
        """Whether the PC is locked, or Windows itself asks something that covers the whole screen.

        A trial run goes on, because the owner sees nothing of it anyway.
        """
        if self._is_test:
            return False
        desktop = _user32.OpenInputDesktop(0, False, READ_OBJECTS)
        try:
            return _name_of(desktop) != _name_of(_user32.GetThreadDesktop(_kernel32.GetCurrentThreadId()))
        finally:
            _user32.CloseDesktop(desktop)


def keep_screen_on() -> None:
    """For as long as this thread runs. With a dark screen, browsers show nothing of their pages."""
    _kernel32.SetThreadExecutionState(wintypes.DWORD(KEEP_SCREEN_ON))


def is_open(handle: int) -> bool:
    return bool(_user32.IsWindow(handle) and _user32.IsWindowVisible(handle))


def takes_input(handle: int) -> bool:
    """Not while a message box in front of it wants an answer."""
    return bool(_user32.IsWindowEnabled(handle))


def show(handle: int) -> None:
    """Brings a minimised window back, without giving it the keyboard."""
    if _user32.IsIconic(handle):
        _user32.ShowWindow(handle, SW_SHOWNOACTIVATE)


def bring_to_front(handle: int) -> None:
    if _user32.IsIconic(handle):
        _user32.ShowWindow(handle, SW_RESTORE)
    _user32.SetForegroundWindow(handle)


def push_to_front(handle: int) -> None:
    """For when Windows lets the window only blink on the taskbar, because the owner has last used another program.

    A thread that shares its input with the one in front may put a window there. If that doesn't help either, a window
    that comes back from the taskbar does come to the front.
    """
    own = _kernel32.GetCurrentThreadId()
    front = _user32.GetWindowThreadProcessId(_user32.GetForegroundWindow(), None)
    is_joined = front not in (0, own) and _user32.AttachThreadInput(own, front, True)
    try:
        bring_to_front(handle)
    finally:
        if is_joined:
            _user32.AttachThreadInput(own, front, False)
    if front_window() != handle:
        _user32.ShowWindow(handle, SW_MINIMIZE)
        _user32.ShowWindow(handle, SW_RESTORE)


def front_window() -> int:
    return _user32.GetForegroundWindow() or 0


def window_around(handle: int) -> int:
    """The whole window that a part with a handle of its own belongs to."""
    return _user32.GetAncestor(handle, GA_ROOT) or handle


def is_frame_around_a_page(handle: int) -> bool:
    """Whether Windows can't tell in one go what is in it, see Automation.read_in_parts()."""
    classes: list[str] = []

    @_ForEach
    def add(inner: int, _: int) -> bool:
        classes.append(class_of(inner))
        return True

    _user32.EnumChildWindows(handle, add, 0)
    return FRAME in classes and any(name.startswith(PAGE_IN_FRAME) for name in classes)


def popups_of(handle: int) -> list[int]:
    """The dialogs, menus and lists that a window has opened. They are windows of their own, but not on the taskbar."""
    thread = _user32.GetWindowThreadProcessId(handle, None)
    return [
        other
        for other in top_windows()
        if other != handle
        and (_user32.GetWindowThreadProcessId(other, None) == thread or _is_owned_by(other, handle))
        and is_open(other)
        and not is_on_taskbar(other)
        and class_of(other) != SHADOW
        and _has_a_size(other)
    ]


def is_button(handle: int) -> bool:
    """Whether it is a button that is a window of its own, as in older programs."""
    return "button" in class_of(handle).lower()


def click(handle: int) -> None:
    """Asks such a button to be clicked, without waiting for it.

    With UI Automation, some programs would answer only once the message box that the button opens has been closed.
    Until then, Windows says nothing about any window of that program, not even about the message box.
    """
    _user32.PostMessageW(handle, BM_CLICK, 0, 0)


def is_field(handle: int) -> bool:
    """Whether it is an input field of Windows itself. Programs that draw their own have no window for each."""
    return bool(handle) and "edit" in class_of(handle).lower()


def lines_of_window(handle: int) -> Lines:
    if not is_field(handle):
        return "unknown"
    return "several" if _user32.GetWindowLongW(handle, GWL_STYLE) & ES_MULTILINE else "one"


def write_into(handle: int, text: str) -> None:
    """Replaces what is in such a field, the way typing does it.

    UI Automation puts the text there too, but then Windows doesn't tell every program that something has changed.
    """
    buffer = ctypes.create_unicode_buffer(text)
    _user32.SendMessageW(handle, EM_SETSEL, 0, -1)
    _user32.SendMessageW(handle, EM_REPLACESEL, True, ctypes.addressof(buffer))


def is_drop_down_list(handle: int) -> bool:
    """Whether it is one of Windows itself whose entries are texts, not pictures that the program draws."""
    if not handle or "combobox" not in class_of(handle).lower():
        return False
    style = _user32.GetWindowLongW(handle, GWL_STYLE)
    return bool(style & CBS_HASSTRINGS) or not style & CBS_OWNERDRAW


def entries_of(box: int) -> list[str]:
    entries = []
    for place in range(_user32.SendMessageW(box, CB_GETCOUNT, 0, 0)):
        text = ctypes.create_unicode_buffer(_user32.SendMessageW(box, CB_GETLBTEXTLEN, place, 0) + 1)
        _user32.SendMessageW(box, CB_GETLBTEXT, place, ctypes.addressof(text))
        entries.append(text.value)
    return entries


def choose_entry(box: int, place: int) -> None:
    _user32.SendMessageW(box, CB_SETCURSEL, place, 0)
    tell_of_choice(box)


def tell_of_choice(handle: int) -> None:
    """Tells a program that another entry of a list has been chosen. Windows does that only after a click."""
    name = class_of(handle).lower() if handle else ""
    for code in next((codes for kind, codes in CHOICES.items() if kind in name), ()):
        about = code << 16 | _user32.GetDlgCtrlID(handle) & 0xFFFF
        _user32.PostMessageW(_user32.GetParent(handle), WM_COMMAND, about, handle)


def last_input() -> int:
    """When a key or the mouse was used, in milliseconds since Windows started. Jarvis's own keys count too."""
    found = _LastInput(ctypes.sizeof(_LastInput), 0)
    _user32.GetLastInputInfo(ctypes.byref(found))
    return found.time


def seconds_since(moment: int) -> float:
    """The clock of Windows starts again after 49 days."""
    return ((_kernel32.GetTickCount() - moment) & 0xFFFFFFFF) / 1000


def is_screen_off() -> bool:
    """Windows tells every new listener at once how it is."""
    states: list[int] = []
    has_come = threading.Event()

    @_ScreenChanged
    def told(context: int, event: int, setting: ctypes._Pointer[_ScreenSetting]) -> int:
        states.append(setting.contents.state)
        has_come.set()
        return 0

    power = ctypes.WinDLL("powrprof")
    which = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(SCREEN_STATE).bytes_le)
    registration = ctypes.c_void_p()
    listener = _ScreenListener(told, None)
    if power.PowerSettingRegisterNotification(which, WITH_CALLBACK, ctypes.byref(listener), ctypes.byref(registration)):
        return False
    has_come.wait(SCREEN_SECONDS)
    power.PowerSettingUnregisterNotification(registration)
    return states[:1] == [SCREEN_OFF]


class _LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]


class _ScreenSetting(ctypes.Structure):
    _fields_ = [("which", ctypes.c_ubyte * 16), ("length", wintypes.DWORD), ("state", wintypes.DWORD)]


_ScreenChanged = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(_ScreenSetting))


class _ScreenListener(ctypes.Structure):
    _fields_ = [("told", _ScreenChanged), ("context", ctypes.c_void_p)]


def _is_owned_by(window: int, handle: int) -> bool:
    owner = _user32.GetWindow(window, GW_OWNER)
    while owner and owner != handle:
        owner = _user32.GetWindow(owner, GW_OWNER)
    return owner == handle


def _has_a_size(handle: int) -> bool:
    place = wintypes.RECT()
    _user32.GetWindowRect(handle, ctypes.byref(place))
    return place.right - place.left > 1 and place.bottom - place.top > 1


def _name_of(desktop: int | None) -> str:
    name = ctypes.create_unicode_buffer(256)
    if desktop:
        _user32.GetUserObjectInformationW(desktop, UOI_NAME, name, ctypes.sizeof(name), None)
    return name.value


def _is_elevated(process: int) -> bool:
    """Whether it runs as administrator. Windows doesn't even answer this about a program that has more rights."""
    handle = _kernel32.OpenProcess(QUERY_LIMITED_INFORMATION, False, process)
    token, elevated, size = wintypes.HANDLE(), wintypes.DWORD(1), wintypes.DWORD()
    if handle and _advapi32.OpenProcessToken(handle, TOKEN_QUERY, ctypes.byref(token)):
        _advapi32.GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(elevated), 4, ctypes.byref(size))
        _kernel32.CloseHandle(token)
    if handle:
        _kernel32.CloseHandle(handle)
    return elevated.value != 0
