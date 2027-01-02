"""UI Automation, the way Windows tells screen readers what is in a window. This module starts it and speaks to it."""

from __future__ import annotations

import ctypes
import shutil
import sys
import threading
import types
from _ctypes import COMError
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

# CUIAutomation8. The interface is the newest that this version of comtypes and Windows 10 both have.
AUTOMATION = "{e22ad333-b25f-460c-83d0-0581107395c9}"
# How long a program may take to say what is in its window. Windows keeps one value for the whole process.
ANSWER_MS = 15_000
ACT_SECONDS = 3.0

# What is asked about every control, all in one go. Asking one by one would take minutes in a large window.
PROPERTIES = (
    "RuntimeId Name ControlType ClassName FrameworkId NativeWindowHandle HeadingLevel AriaRole AriaProperties "
    "IsOffscreen IsEnabled IsPassword HasKeyboardFocus IsKeyboardFocusable IsInvokePatternAvailable "
    "IsValuePatternAvailable ValueValue ValueIsReadOnly IsTextPatternAvailable IsTogglePatternAvailable "
    "ToggleToggleState IsSelectionItemPatternAvailable SelectionItemIsSelected IsExpandCollapsePatternAvailable "
    "ExpandCollapseExpandCollapseState IsRangeValuePatternAvailable RangeValueValue RangeValueIsReadOnly "
    "IsScrollPatternAvailable ScrollHorizontallyScrollable ScrollVerticallyScrollable LegacyIAccessibleDefaultAction"
).split()

# Around a page that an app shows in a frame of its own there are parts of these. Everything else is read in one go.
FRAMES = ("", "Win32", "XAML")

UNSUPPORTED = 0x80040204
# What Windows says when a step has certainly not happened. After anything else nobody can tell.
REFUSALS = {
    0x80040200: "greyed out",
    UNSUPPORTED: "unable",
    0x80131509: "unable",
    0x80004001: "unable",
    0x80070005: "unable",
    0x80070057: "unable",
}
GONE = 0x80040201
SILENT = 0x80131505


class ControlProblem(Exception):
    """kind: "gone", "greyed out", "unable", "silent", or "unclear" for anything else."""

    def __init__(self, error: COMError) -> None:
        code = error.hresult & 0xFFFFFFFF
        super().__init__(f"{code:08X}")
        self.kind = {GONE: "gone", SILENT: "silent"}.get(code) or REFUSALS.get(code, "unclear")


class Node:
    """A control of a window, with everything that was asked about it when the window was read."""

    __slots__ = ("_automation", "_known", "element", "inner")

    def __init__(self, automation: Automation, element: Any) -> None:
        self._automation = automation
        self._known: dict[str, Any] = {}
        self.element = element
        # What is directly in it, if that was read on its own.
        self.inner: list[Node] | None = None

    def get(self, name: str) -> Any:
        """An empty text for what the control doesn't say."""
        if name not in self._known:
            value = self.element.GetCachedPropertyValue(self._automation.ids[name])
            self._known[name] = "" if value is None else value
        return self._known[name]

    @property
    def type(self) -> str:
        """Such as "Button"."""
        return self._automation.types.get(self.get("ControlType"), "")

    @property
    def id(self) -> tuple[int, ...]:
        """No other control has the same one for as long as this one is there."""
        return tuple(self.get("RuntimeId"))

    @property
    def process(self) -> int:
        with _own_errors():
            return self.element.CurrentProcessId

    def children(self) -> list[Node]:
        return self.children_told() if self.inner is None else self.inner

    def children_told(self) -> list[Node]:
        """Those that Windows told together with this one."""
        found = self.element.GetCachedChildren()
        # Without any it is NULL, not an empty list.
        return [Node(self._automation, found.GetElement(n)) for n in range(found.Length)] if found else []

    def pattern(self, name: str) -> Any:
        """Such as "Invoke": the part of a control that takes orders of this kind. For act() only."""
        found = self.element.GetCurrentPattern(self._automation.patterns[name])
        if not found:
            raise COMError(UNSUPPORTED, "", ())
        return found.QueryInterface(getattr(self._automation.names, f"IUIAutomation{name}Pattern"))

    def size(self) -> tuple[int, int] | None:
        """Width and height in pixels. This is asked of the program at this moment. None: it doesn't say."""
        try:
            box = self.element.CurrentBoundingRectangle
        except COMError:
            return None
        return box.right - box.left, box.bottom - box.top

    def text(self, most: int) -> str | None:
        """What a field holds that tells it only in this way. This is asked of the program at this moment.

        None: it doesn't say. That is something else than an empty field.
        """
        try:
            return self.pattern("Text").DocumentRange.GetText(most) or ""
        except (COMError, ValueError):
            # comtypes raises ValueError when the program gives back nothing at all.
            return None


class Automation:
    """The connection to UI Automation. All threads may use it, and the same controls."""

    def __init__(self, folder: Path) -> None:
        """folder: for the modules that comtypes generates. They would otherwise go into the folder .venv."""
        self.names = _generated_names(folder)
        import comtypes.client

        self._root = comtypes.client.CreateObject(AUTOMATION, interface=self.names.IUIAutomation6)
        # With it every step would take two seconds and pull the window to the front.
        self._root.AutoSetFocus = False
        self._root.TransactionTimeout = ANSWER_MS
        self.ids = {name: getattr(self.names, f"UIA_{name}PropertyId") for name in PROPERTIES}
        self.types = _numbered(self.names, "ControlTypeId")
        self.patterns = {name: number for number, name in _numbered(self.names, "PatternId").items()}
        self._all = self._request(self.names.TreeScope_Subtree)
        self._near = self._request(self.names.TreeScope_Element | self.names.TreeScope_Children)
        self._one = self._request(self.names.TreeScope_Element)

    def read_window(self, handle: int, with_all: bool = True) -> Node:
        """A window with everything that is in it, or only with what is directly in it."""
        with _own_errors():
            request = self._all if with_all else self._near
            return Node(self, self._root.ElementFromHandleBuildCache(handle, request))

    def read_in_parts(self, handle: int) -> Node:
        """The same as read_window(), for a window that can't be read in one go.

        Some apps, such as WhatsApp, are a frame of Windows around a page that belongs to a browser. Asked for both at
        once, Windows thinks for 12 seconds and then fails, every time. Each on its own takes a moment.
        """
        with _own_errors():
            window = Node(self, self._root.ElementFromHandleBuildCache(handle, self._near))
            waiting = [window]
            while waiting:
                around = waiting.pop()
                around.inner = []
                for part in around.children_told():
                    is_frame = part.get("FrameworkId") in FRAMES
                    read = Node(self, part.element.BuildUpdatedCache(self._near if is_frame else self._all))
                    around.inner.append(read)
                    if is_frame:
                        waiting.append(read)
            return window

    def read_again(self, node: Node, with_all: bool = False) -> Node:
        """The same control as it is now, on its own or with everything that is in it."""
        with _own_errors():
            return Node(self, node.element.BuildUpdatedCache(self._all if with_all else self._one))

    def focused(self) -> Node | None:
        with _own_errors():
            found = self._root.GetFocusedElementBuildCache(self._one)
            return Node(self, found) if found else None

    def _request(self, scope: int) -> Any:
        request = self._root.CreateCacheRequest()
        for number in self.ids.values():
            request.AddProperty(number)
        request.TreeScope = scope
        # For a browser a page without a title is no control. What is on it would seem to be on the page around it, and
        # that one has another address.
        is_page = self._root.CreatePropertyCondition(self.ids["ControlType"], self.names.UIA_DocumentControlTypeId)
        request.TreeFilter = self._root.CreateOrCondition(self._root.ControlViewCondition, is_page)
        return request


def act(do: Callable[[], object]) -> bool:
    """Gives a control an order, and says whether the program has answered.

    Some programs answer only once the message box that they opened has been closed. So this waits for a moment and then
    leaves the thread to itself.
    """
    raised: list[Exception] = []

    def run() -> None:
        use_com()
        try:
            do()
        except Exception as error:
            raised.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(ACT_SECONDS)
    has_answered = not thread.is_alive()
    if raised:
        with _own_errors():
            raise raised[0]
    return has_answered


def use_com() -> None:
    """Every thread has to do this once before it speaks to UI Automation."""
    ctypes.WinDLL("ole32").CoInitializeEx(None, 0)


@contextmanager
def _own_errors() -> Iterator[None]:
    try:
        yield
    except COMError as error:
        raise ControlProblem(error) from error


def _generated_names(folder: Path) -> Any:
    """Has comtypes read what UI Automation consists of. The order matters: comtypes crashes in any other one."""
    # So that all threads may use the same controls.
    sys.coinit_flags = 0
    generated = types.ModuleType("comtypes.gen")
    generated.__path__ = [str(folder)]
    sys.modules["comtypes.gen"] = generated
    import comtypes

    comtypes.gen = generated
    # A stop can end this process while the modules are being written, and half a module would fail for ever.
    complete = folder / f"complete-{comtypes.__version__}"
    if not complete.exists():
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
    import comtypes.client

    comtypes.client.GetModule("UIAutomationCore.dll")
    complete.touch()
    from comtypes.gen import UIAutomationClient

    return UIAutomationClient


def _numbered(names: Any, kind: str) -> dict[int, str]:
    """All constants of a kind, such as 50000: "Button" for UIA_ButtonControlTypeId."""
    return {
        number: name.removeprefix("UIA_").removesuffix(kind)
        for name, number in vars(names).items()
        if name.startswith("UIA_") and name.endswith(kind)
    }
