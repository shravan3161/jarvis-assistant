"""The helper's own part (hands/doing.py) on a made-up window: what happens between its look at the window and a step.

Nothing here asks Windows for anything, and no key is pressed.
"""
from __future__ import annotations

from _ctypes import COMError
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.hands import desk, doing, keyboard
from jarvis.hands.automation import Automation, ControlProblem, Node, act
from jarvis.hands.link import A_PART, EMPTY, UNKNOWN, AppWindow, Control, Done, HandProblem, StepFailed
from jarvis.hands.reading import LONGEST_TEXT, Place, Reader

ADDRESS = "https://web.whatsapp.com/"
HEADING, FIELD, BOX = 5, 7, 9
TEXT = "I'm ten minutes late"
# What Edge says to an order that makes no sense at the moment.
INVALID = 0x80131509
UNSAID = dict.fromkeys(("ClassName", "AriaProperties", "ValueValue"), "") | {"NativeWindowHandle": 0, "FrameworkId": "Chrome", "IsEnabled": True}


class Part:
    """A control as UI Automation tells it. What it doesn't say is False. refuses: the orders that it doesn't take."""

    def __init__(self, number: int, kind: str, *inner: Part, refuses: str = "", **known: Any) -> None:
        self.id, self.type, self.process, self.known = (number,), kind, 1, UNSAID | known
        self.element = SimpleNamespace(SetFocus=lambda: None)
        self.inner, self.refuses, self.did = inner, refuses, list[str]()
        self.measures: tuple[int, int] | None = (400, 200)

    def get(self, name: str) -> Any:
        return self.known.get(name, False)

    def children(self) -> list[Part]:
        return list(self.inner)

    def size(self) -> tuple[int, int] | None:
        return self.measures

    def pattern(self, name: str) -> Any:
        return SimpleNamespace(**{order: lambda order=order: self._take(order) for order in ("Expand", "Collapse", "Select", "ScrollIntoView")})

    def _take(self, order: str) -> None:
        self.did.append(order)
        if order == self.refuses:
            raise ControlProblem(COMError(INVALID, "", ()))


class Chat:
    """The window of a chat with Asha, and an owner who does something while Jarvis waits for them.

    still_after: how many times Jarvis finds them busy. Right before they are still they do what `owner` says.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, text: str = "", box: Part | None = None) -> None:
        self.page = Part(1, "Document", Name="WhatsApp", ValueValue=ADDRESS)
        self.heading = Part(HEADING, "Text", Name="Asha")
        self.field = Part(FIELD, "Edit", Name="Type a message", ValueValue=text, IsValuePatternAvailable=True, AriaProperties="multiline=true")
        self.box = box
        self.cursor, self.down, self.pointer = self.field, set[int](), (100, 100)
        self.owner: Callable[[], None] = lambda: None
        self.looks = self.still_after = 0
        # How often Jarvis has pushed the window to the front, and after how many times it has the cursor.
        self.pushes, self.enough = 0, 1
        self.sent: list[list[tuple[int, int, int]]] = []
        self.hands = self._hands(text)
        for module, name, value in (
            (desk, "front_window", lambda: 7), (desk, "title_of", lambda handle: "WhatsApp"), (desk, "popups_of", lambda handle: []),
            (desk, "last_input", lambda: 1), (desk, "seconds_since", lambda moment: 60.0), (doing, "is_still", self.is_still),
            (desk, "push_to_front", self.push),
            (doing, "act", lambda do: do() or True), (doing, "PAUSE", 0.001), (doing, "CURSOR_SECONDS", 0.0), (doing, "OPEN_SECONDS", 0.05),
            (keyboard, "front_window", lambda: 7), (keyboard, "window_around", lambda handle: handle), (keyboard, "_user32", self),
            (keyboard, "LETTER_PAUSE", 0),
        ):
            monkeypatch.setattr(module, name, value)

    def _hands(self, text: str) -> doing.Hands:
        hands = doing.Hands.__new__(doing.Hands)
        hands.on_doing = lambda doing: None
        hands._automation = SimpleNamespace(read_again=lambda part, with_all=False: part, focused=lambda: self.cursor)
        hands._desk = SimpleNamespace(is_closed_to_the_owner=lambda: False, is_own=lambda process: False)
        hands._reader = Reader()
        hands._reader.nodes = {HEADING: self.heading, FIELD: self.field, BOX: self.box}
        hands._reader.controls = {
            HEADING: Control(HEADING, 0, "heading", "Asha"), FIELD: Control(FIELD, 0, "field", "Type a message", text, can=("fill", "type")),
            BOX: Control(BOX, 0, "box", "Colour", can=("choose",)),
        }
        hands._app = AppWindow(7, "WhatsApp", "msedge", "Microsoft Edge", "msedge.exe", False)
        hands._way, hands._page, hands._title, hands._address, hands._own_input = [7], self.page, "WhatsApp", ADDRESS, 0
        hands._in_parts, hands._without_address = set(), set()
        return hands

    def is_still(self) -> bool:
        self.looks += 1
        if self.looks == self.still_after:
            self.owner()
        return self.looks > self.still_after

    def push(self, handle: int) -> None:
        self.pushes += 1
        if self.pushes == self.enough:
            self.cursor = self.field

    def SendInput(self, count: int, inputs: Any, size: int) -> int:
        self.sent.append([(each.key.code, each.key.letter, each.key.flags) for each in inputs])
        return count

    def GetAsyncKeyState(self, key: int) -> int:
        return 0x8000 if key in self.down else 0

    def GetCursorPos(self, place: Any) -> int:
        place._obj.x, place._obj.y = self.pointer
        return 1

    @property
    def text(self) -> str:
        return "".join(chr(letter) for inputs in self.sent for _, letter, flags in inputs if flags == 0x4)

    def key(self) -> Done:
        """Enter, after a yes to a card with the name and the text on it."""
        agreed = {0: ("WhatsApp", ADDRESS, True), HEADING: ("Asha", "", False), FIELD: ("Type a message", TEXT, False)}
        return self.hands.key(FIELD, "Enter", agreed)

    def fill(self, text: str, before: str = "") -> Done:
        return self.hands.fill(FIELD, text, False, False, {0: (None, ADDRESS, True), FIELD: ("Type a message", before, False)})


@pytest.mark.parametrize(("part", "known", "line"), [
    ("heading", {"Name": "Ravi"}, HEADING), ("field", {"ValueValue": "Half a sentence of the owner's"}, FIELD),
    ("page", {"ValueValue": "https://web.whatsapp.com/other"}, 0),
])
def test_enter_goes_nowhere_when_the_owner_has_used_the_window_while_jarvis_waited(
    monkeypatch: pytest.MonkeyPatch, part: str, known: dict[str, str], line: int
) -> None:
    chat = Chat(monkeypatch, TEXT)
    chat.still_after, chat.owner = 3, lambda: getattr(chat, part).known.update(known)
    with pytest.raises(StepFailed) as failed:
        chat.key()
    assert (failed.value.kind, failed.value.number, chat.sent) == ("changed", line, [])


@pytest.mark.parametrize("then", [TEXT, f"\ufeff{TEXT} \n"])
def test_enter_is_pressed_when_nothing_has_changed(monkeypatch: pytest.MonkeyPatch, then: str) -> None:
    """Some editors put a sign of their own into a field as soon as it has the cursor."""
    chat = Chat(monkeypatch, TEXT)
    chat.still_after, chat.owner = 3, lambda: chat.field.known.update(ValueValue=then)
    assert chat.key() == Done() and len(chat.sent) == 1


def test_enter_for_a_page_where_there_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = Chat(monkeypatch)
    chat.hands._page = None
    with pytest.raises(StepFailed) as failed:
        chat.hands.key(0, "Enter", {})
    assert failed.value.kind == "unable" and chat.sent == []


def test_a_text_that_the_owner_has_written_while_jarvis_waited_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = Chat(monkeypatch)
    chat.still_after, chat.owner = 3, lambda: chat.field.known.update(ValueValue="A long message of the owner's. " * 5)
    with pytest.raises(StepFailed) as failed:
        chat.fill(TEXT)
    assert (failed.value.kind, chat.sent) == ("changed", [])


@pytest.mark.parametrize("enough", [1, 2, 3])
def test_a_window_that_stays_behind_is_pushed_to_the_front(monkeypatch: pytest.MonkeyPatch, enough: int) -> None:
    """Nobody has to click into it."""
    chat = Chat(monkeypatch)
    chat.cursor, chat.enough = None, enough
    assert chat.fill(TEXT) == Done(typed=len(TEXT)) and chat.pushes == enough and chat.text == TEXT


def test_a_window_that_cannot_be_brought_to_the_front(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = Chat(monkeypatch)
    chat.cursor, chat.enough = None, 0
    with pytest.raises(StepFailed) as failed:
        chat.fill(TEXT)
    assert (failed.value.kind, chat.pushes, chat.sent) == ("no cursor", 3, [])


def test_jarvis_does_not_take_the_window_from_an_owner_who_types(monkeypatch: pytest.MonkeyPatch) -> None:
    """It waits until they are still. If that never happens, it leaves the window where it is."""
    chat = Chat(monkeypatch)
    chat.cursor = None
    busy = chat.looks
    monkeypatch.setattr(doing, "STILL_SECONDS", 0.05)
    monkeypatch.setattr(doing, "is_still", lambda: chat.is_still() and chat.looks <= busy + 1)
    assert chat.fill(TEXT) == Done(typed=0, hindrance="owner") and (chat.pushes, chat.sent) == (0, [])


@pytest.mark.parametrize("before", ["", "\n", "\u200b"])
def test_nothing_is_selected_in_a_field_that_says_it_is_empty(monkeypatch: pytest.MonkeyPatch, before: str) -> None:
    """Google Docs and many editors for code keep their text elsewhere. Ctrl+A would take all of it."""
    chat = Chat(monkeypatch, before)
    assert chat.fill("ok", before) == Done(typed=2) and chat.text == "ok" and len(chat.sent) == 2


def test_a_text_that_is_there_is_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = Chat(monkeypatch, "old")
    assert chat.fill("ok", "old") == Done(typed=2) and [code for code, _, _ in chat.sent[0]] == [0x11, 0x41, 0x41, 0x11]


@pytest.mark.parametrize(("known", "text", "value"), [
    ({"IsTextPatternAvailable": True}, "Dear Asha", "Dear Asha"), ({"IsTextPatternAvailable": True}, "", ""),
    ({"IsTextPatternAvailable": True}, None, UNKNOWN), ({}, None, UNKNOWN), ({"IsValuePatternAvailable": True}, None, ""),
    ({"IsTextPatternAvailable": True, "IsValuePatternAvailable": True}, "Dear Asha", "Dear Asha"),
    ({"IsTextPatternAvailable": True, "IsValuePatternAvailable": True, "FrameworkId": "Chrome"}, "Search", ""),
])
def test_a_field_that_does_not_say_what_it_holds_is_not_empty(known: dict[str, Any], text: str | None, value: str) -> None:
    field = Part(FIELD, "Edit", **{"FrameworkId": "Win32", **known})
    field.text = lambda most: text
    reader = Reader()
    reader.controls = {FIELD: Control(FIELD, 0, "field", "Body")}
    assert reader.state_of(FIELD, field)[1] == value


@pytest.mark.parametrize(("value", "text", "is_put_in"), [
    ("Dear Asha", "Dear Asha", True), ("", "", True), ("", "Dear Asha", False), ("", None, False),
])
def test_only_behind_a_text_that_is_known_as_a_whole_something_is_put_in(
    monkeypatch: pytest.MonkeyPatch, value: str, text: str | None, is_put_in: bool
) -> None:
    """Some fields have a value that is always empty, or don't say what they hold. That would be written over."""
    chat, written = Chat(monkeypatch), list[str]()
    monkeypatch.setattr(doing, "_put_in", lambda field, whole, is_on_page: written.append(whole))
    chat.field.known |= {"FrameworkId": "Win32", "IsTextPatternAvailable": True, "ValueValue": value}
    chat.field.text = lambda most: text
    before = UNKNOWN if text is None else text
    done = chat.hands.fill(FIELD, " PS", True, False, {FIELD: ("Type a message", before, False)})
    assert written == ([value + " PS"] if is_put_in else [])
    if not is_put_in:
        assert done == Done(typed=3) and [code for code, _, _ in chat.sent[0]] == [0x11, 0x23, 0x23, 0x11]


@pytest.mark.parametrize("gives", [None, ValueError("NULL COM pointer access")])
def test_a_program_that_gives_no_text(gives: ValueError | None) -> None:
    """None: Windows gives no part of the control that could be asked."""

    class Silent:
        @property
        def DocumentRange(self) -> Any:
            raise gives

    found = SimpleNamespace(QueryInterface=lambda interface: Silent()) if gives else None
    automation = SimpleNamespace(patterns={"Text": 1}, names=SimpleNamespace(IUIAutomationTextPattern=None))
    assert Node(automation, SimpleNamespace(GetCurrentPattern=lambda number: found)).text(10) is None


def test_a_text_that_comes_later_changes_a_dialog(monkeypatch: pytest.MonkeyPatch) -> None:
    """Many dialogs get their text a moment after title and buttons."""
    chat = Chat(monkeypatch)
    said = Part(31, "Text", Name="Your file is ready. 0:59")
    dialog = Part(3, "Group", said, Part(32, "Button", Name="OK"), Name="Example", AriaRole="dialog")
    chat.hands._reader.nodes[3], chat.hands._reader.controls[3] = dialog, Control(3, 0, "dialog", "Example")
    as_read = {3: chat.hands._reader.state_of(3, dialog)}
    said.known["Name"] = "Your file is ready. 0:07"
    chat.hands._check(as_read)
    dialog.inner += (Part(33, "Group", Part(34, "Text", Name="This deletes all chats.")),)
    with pytest.raises(StepFailed) as failed:
        chat.hands._check(as_read)
    assert (failed.value.kind, failed.value.number) == ("changed", 3)


@pytest.mark.parametrize(("before", "now", "more", "is_same"), [
    ("New Message", "Draft saved", "", True), ("New Message", "Meeting tomorrow", "", True), ("Draft saved", "New Message", "", True), ("Draft saved", "Meeting tomorrow", "", True), ("Draft saved", "Share with everyone", "", False),
    ("New Message", "New Message", "Saving…", True), ("New Message", "Share with everyone", "", False), ("New Message", "", "", False),
    ("New Message", "New Message", "This goes to 300 people.", False),
])
def test_the_window_of_a_mail_that_is_saved(monkeypatch: pytest.MonkeyPatch, before: str, now: str, more: str, is_same: bool) -> None:
    """Some seconds after the last letter it says so in its title, and then it is called after its subject."""
    chat = Chat(monkeypatch)
    title, other = Part(31, "Text", Name=before), Part(35, "Text", Name="")
    body = Part(33, "Edit", Part(34, "Text", Name="Dear Asha"), Name="Message", ValueValue="Dear Asha")
    dialog = Part(3, "Group", title, Part(32, "Edit", Name="Subject", ValueValue="Meeting  tomorrow"), body, other, Name=before, AriaRole="dialog")
    chat.hands._reader.nodes[3], chat.hands._reader.controls[3] = dialog, Control(3, 0, "dialog", before)
    as_read = {3: chat.hands._reader.state_of(3, dialog)}
    assert as_read[3] == (before, "", False), "the text of the mail is none of the dialog's"
    dialog.known["Name"] = title.known["Name"] = now
    body.inner[0].known["Name"] = "Dear Asha,"
    other.known["Name"] = more
    check(chat, as_read, is_same)


@pytest.mark.parametrize(("before", "now", "is_same"), [
    ("Asha online", "Asha typing…", True), ("Asha", "Asha last seen today at 5:02 PM", True), ("Show my last seen to nobody", "Show my last seen to everyone", False), ("Asha ऑनलाइन", "Asha", True),
    ("Asha click here for contact info", "Asha online", True), ("Asha online", "Ravi online", False), ("Asha", "Asha Rao", False),
])
def test_whether_somebody_is_there_at_the_moment(monkeypatch: pytest.MonkeyPatch, before: str, now: str, is_same: bool) -> None:
    """In many chats that is a part of the name in the line above the messages."""
    chat = Chat(monkeypatch)
    chat.heading.known["Name"] = now
    check(chat, {HEADING: (before, "", False)}, is_same)


@pytest.mark.parametrize(("before", "now", "is_same"), [
    ("https://mail.example.com/#inbox?compose=new", "https://mail.example.com/#inbox?compose=CllgC", True),
    ("https://example.com/post-new.php", "https://example.com/post.php?post=7&action=edit", True),
    ("https://docs.example.com/document/create?usp=x", "https://docs.example.com/document/d/7/edit", True),
    ("https://example.com/new", "https://example.org/7", False), ("https://example.com/news", "https://example.com/7", False),
    ("https://new.example.com/a", "https://new.example.com/b", False), ("https://example.com/a-new-hope", "https://example.com/b", False),
    ("https://chat.example.com/#@asha", "https://chat.example.com/#@ravi", False),
])
def test_what_is_saved_for_the_first_time_gets_an_address(monkeypatch: pytest.MonkeyPatch, before: str, now: str, is_same: bool) -> None:
    chat = Chat(monkeypatch)
    chat.page.known["ValueValue"] = now
    check(chat, {0: (None, before, True)}, is_same)


def check(chat: Chat, expected: Any, is_same: bool) -> None:
    if is_same:
        chat.hands._check(expected)
        return
    with pytest.raises(StepFailed) as failed:
        chat.hands._check(expected)
    assert (failed.value.kind, failed.value.number) == ("changed", next(iter(expected)))


@pytest.mark.parametrize(("known", "value", "says_a_part"), [
    ({"ClassName": "inputarea monaco-mouse-cursor-text", "ValueValue": "x = 1"}, "x = 1", True), ({"ClassName": "cm-content cm-lineWrapping"}, UNKNOWN, True),
    ({"ClassName": "form-control content", "ValueValue": "x = 1"}, "x = 1", False), ({"ClassName": "form-control", "IsValuePatternAvailable": True}, "", False),
])
def test_an_editor_for_code_tells_only_a_part(known: dict[str, Any], value: str, says_a_part: bool) -> None:
    (control,) = Reader().list_all([Part(FIELD, "Edit", Name="Text", **known)], Place())
    assert (control.kind, control.value, A_PART in control.states) == ("field", value, says_a_part)


@pytest.mark.parametrize(("char", "count", "is_cut"), [("a", LONGEST_TEXT, True), ("a", LONGEST_TEXT - 1, False), ("😀", LONGEST_TEXT // 2, True)])
def test_a_long_text_is_cut(char: str, count: int, is_cut: bool) -> None:
    """Only a text that has to be asked for. A value comes whole."""
    asked = Part(FIELD, "Document", Name="Text", FrameworkId="WPF", IsTextPatternAvailable=True)
    asked.text = lambda most: char * count
    told = Part(FIELD, "Document", Name="Text", FrameworkId="WPF", IsTextPatternAvailable=True, ValueValue=char * count)
    for field, says_a_part in ((asked, is_cut), (told, False)):
        (control,) = Reader().list_all([field], Place())
        assert (control.value == char * count, A_PART in control.states) == (True, says_a_part)


def shop(frame: str, *inner: Part, size: tuple[int, int] | None = (400, 200)) -> Part:
    """A page with a frame in it, such as one with the name "Map". What lies in it is a page of its own, once it is there."""
    holder = Part(30, "Document", *inner, Name=frame)
    holder.measures = size
    return Part(1, "Document", holder, Name="Shop", ValueValue="https://shop.example/")


def form(*inner: Part, name: str = "") -> Part:
    return Part(31, "Document", *inner, Name=name, ValueValue="https://forms.example/7")


@pytest.mark.parametrize(("page", "name"), [
    (shop("Contact", form()), "Contact"), (shop("", form(name="Contact")), "Contact"), (shop("Form", form(name="Contact")), "Contact"),
    # Many have no name, and Edge doesn't tell the title of the page in it before it has been in view.
    (shop("", form()), "forms.example"), (shop("", form(), size=None), "forms.example"), (shop("", form(), size=(100, 50)), "forms.example"),
    # Without a page in it: it is still loading, or isn't even fetched before it comes into view.
    (shop("Map"), "Map"), (shop(""), ""), (shop("Map", size=(1, 1)), "Map"),
])
def test_a_page_inside_the_page_with_nothing_in_it_yet(monkeypatch: pytest.MonkeyPatch, page: Part, name: str) -> None:
    hands = Chat(monkeypatch).hands
    hands._reader = Reader()
    (part,) = hands._reader.list_all([page], Place())
    assert (part.kind, part.name, part.states) == ("part", name, (EMPTY,))
    assert hands.scroll(part.number, "down") == Done() and page.inner[0].did == ["ScrollIntoView"]


@pytest.mark.parametrize(("page", "names"), [
    (shop("Contact", form(Part(32, "Button", Name="Call me"))), ["", "Call me"]),
    # Some that count visitors, and a part of the page itself that calls itself a document.
    (shop("", form(), size=(1, 1)), [""]), (shop("", form(), size=(0, 0)), [""]), (shop("", size=(400, 0)), [""]),
    (shop("", Part(32, "Button", Name="Close")), ["", "Close"]),
])
def test_pages_inside_the_page_that_need_no_scrolling(page: Part, names: list[str]) -> None:
    reader = Reader()
    controls = reader.list_all([page], Place())
    assert [control.name for control in controls] == names and not reader.empty
    assert not any(EMPTY in control.states for control in controls)


@pytest.mark.parametrize("refuses", ["", "Collapse"])
def test_a_list_that_closes_by_itself_after_a_choice(monkeypatch: pytest.MonkeyPatch, refuses: str) -> None:
    """Then it can't be closed again, but the choice has been made."""
    red, blue = Part(21, "ListItem", Name="Red"), Part(22, "ListItem", Name="Blue")
    box = Part(BOX, "ComboBox", red, blue, refuses=refuses, Name="Colour")
    chat = Chat(monkeypatch, box=box)
    assert chat.hands.choose(BOX, "blue", {}) == Done()
    assert (box.did, red.did, blue.did) == (["Expand", "Collapse"], [], ["Select"])


def test_an_entry_that_is_not_in_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    box = Part(BOX, "ComboBox", *(Part(20 + n, "ListItem", Name=name) for n, name in enumerate(("Red", "Blue", "Blue"))), Name="Colour")
    with pytest.raises(StepFailed) as failed:
        Chat(monkeypatch, box=box).hands.choose(BOX, "Green", {})
    assert (failed.value.kind, failed.value.options, box.did) == ("no option", ("Red", "Blue"), ["Expand", "Collapse"])


def test_a_control_that_does_not_know_such_orders() -> None:
    node = Node(SimpleNamespace(patterns={"Invoke": 1}), SimpleNamespace(GetCurrentPattern=lambda number: None))
    with pytest.raises(ControlProblem) as problem:
        act(lambda: node.pattern("Invoke").Invoke())
    assert problem.value.kind == "unable"


@pytest.mark.parametrize("address, in_browser, before, is_quick", [
    ("", False, "", True), ("", True, "", False), ("", False, ADDRESS, False), (ADDRESS, True, "", True)])
def test_an_app_whose_page_has_no_address_is_read_at_once(monkeypatch: pytest.MonkeyPatch, address: str, in_browser: bool, before: str, is_quick: bool) -> None:
    """Spotify is such a page. Every look at it once took seven seconds. In a browser, the page is still to come."""
    chat = Chat(monkeypatch)
    page = Part(1, "Document", Part(2, "Button", Name="Play"), Name="Spotify", ValueValue=address)
    fronts: list[int] = []
    monkeypatch.setattr(doing, "outermost_pages", lambda root: [page])
    monkeypatch.setattr(doing, "message_box_of", lambda root: None)
    monkeypatch.setattr(doing, "PAGE_SECONDS", 0.05)
    monkeypatch.setattr(doing, "FRONT_SECONDS", 0.05)
    chat.hands._read = lambda handle: page
    chat.hands._address = before
    chat.hands._bring_to_front = fronts.append
    assert chat.hands._look(7, needs_page=True, in_browser=in_browser) is page
    assert fronts == ([] if is_quick else [7])


def test_a_page_that_never_gets_an_address_is_waited_for_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Otherwise every single step in such an app takes seven seconds."""
    chat = Chat(monkeypatch)
    empty = Part(1, "Document", Name="Editor", ValueValue="")
    fronts: list[int] = []
    for name, value in (("outermost_pages", lambda root: [empty]), ("message_box_of", lambda root: None), ("PAGE_SECONDS", 0.02), ("FRONT_SECONDS", 0.02)):
        monkeypatch.setattr(doing, name, value)
    chat.hands._read = lambda handle: empty
    chat.hands._bring_to_front = fronts.append
    for _ in range(3):
        assert chat.hands._look(7, needs_page=True, in_browser=False) is empty
    assert fronts == [7]
    chat.hands._look(7, needs_page=True, in_browser=True)
    assert fronts == [7, 7], "in a browser the page is still to come"


@pytest.mark.parametrize("is_frame", [True, False])
def test_a_window_that_cannot_be_read_in_one_go_is_read_in_parts(monkeypatch: pytest.MonkeyPatch, is_frame: bool) -> None:
    """WhatsApp for Windows. The same question again and again was all that Jarvis did there, until it gave up after 30 seconds."""
    chat = Chat(monkeypatch)
    clock, tries = [0.0], list[str]()
    monkeypatch.setattr(doing, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda seconds: None))
    monkeypatch.setattr(desk, "is_open", lambda handle: True)
    monkeypatch.setattr(desk, "is_frame_around_a_page", lambda handle: is_frame)

    def in_one_go(handle: int, with_all: bool) -> str:
        tries.append("whole")
        clock[0] += 12
        raise ControlProblem(COMError(0x80004005, "", ()))

    chat.hands._automation = SimpleNamespace(read_window=in_one_go, read_in_parts=lambda handle: tries.append("parts") or "window")
    assert [chat.hands._read(7), chat.hands._read(7)] == ["window", "window"]
    assert tries == (["parts", "parts"] if is_frame else ["whole", "parts", "parts"])


def test_the_parts_of_a_window_are_put_together() -> None:
    """The frames level by level, and the page in one go. Asked for together with a frame it fails."""
    asked: list[tuple[str, str]] = []

    class Element:
        def __init__(self, name: str, framework: str, *inner: Element) -> None:
            self.name, self.framework, self.inner = name, framework, inner

        def BuildUpdatedCache(self, scope: str) -> Element:
            asked.append((self.name, scope))
            return self

        def GetCachedPropertyValue(self, number: str) -> str:
            return {"Name": self.name, "FrameworkId": self.framework}[number]

        def GetCachedChildren(self) -> Any:
            return SimpleNamespace(Length=len(self.inner), GetElement=lambda n: self.inner[n]) if self.inner else None

    page = Element("page", "Chrome", Element("chat", "Chrome"))
    window = Element("window", "Win32", Element("title", "Win32"), Element("frame", "XAML", page))
    automation = Automation.__new__(Automation)
    automation.ids, automation._near, automation._all = {name: name for name in ("Name", "FrameworkId")}, "near", "all"
    automation._root = SimpleNamespace(ElementFromHandleBuildCache=lambda handle, scope: window.BuildUpdatedCache(scope))

    def names(node: Node) -> list[Any]:
        return [node.get("Name"), *(names(child) for child in node.children())]

    assert names(automation.read_in_parts(7)) == ["window", ["title"], ["frame", ["page", ["chat"]]]]
    assert asked == [("window", "near"), ("title", "near"), ("frame", "near"), ("page", "all")]


@pytest.mark.parametrize(("does", "goes_on"), [("moves", True), ("types", False), ("clicks", False), ("turns the wheel", False)])
def test_an_owner_who_only_moves_the_mouse_does_not_stop_jarvis(monkeypatch: pytest.MonkeyPatch, does: str, goes_on: bool) -> None:
    """They watch Jarvis at work. Each move of the mouse counted as use of the window, and after 30 seconds the task was over."""
    chat = Chat(monkeypatch)
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += 0.25
        if does == "moves":
            chat.pointer = (100 + int(clock[0] * 40), 100)
        chat.down = {"types": {0x41}, "clicks": {0x01}}.get(does, set())

    monkeypatch.setattr(doing, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    monkeypatch.setattr(desk, "last_input", lambda: 1000 + int(clock[0] * 1000))
    monkeypatch.setattr(desk, "seconds_since", lambda moment: 0.0)
    if goes_on:
        chat.hands._wait_for_the_owner()
        assert clock[0] <= doing.IN_USE_SECONDS + 0.5
    else:
        with pytest.raises(HandProblem) as problem:
            chat.hands._wait_for_the_owner()
        assert problem.value.kind == "in use" and clock[0] >= doing.LONGEST_USE_SECONDS
