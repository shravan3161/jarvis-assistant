"""Pictures that Jarvis draws: what Claude is asked, how its page is corrected and changed, and what becomes of the file. No browser runs here."""
from __future__ import annotations

import re
import threading
import time
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from bench import Bench, real_bench
from jarvis.brain.claude.wire import to_wire
from jarvis.brain.cost import Meter
from jarvis.brain.loop import Brain, _side_by_side
from jarvis.brain.mind import CallFailed, Reply, Request
from jarvis.cancel import Cancelled, CancelToken
from jarvis.drawing import artist, drawings, prompts
from jarvis.drawing.drawings import Drawings
from jarvis.drawing.notes import MOST_DRAWINGS, MOST_PAGES, Notes, Portfolio
from jarvis.drawing.page import CLOSED, about, changed, framed, page_in, reason_in
from jarvis.drawing.sizes import SIZES, size_of
from jarvis.drawing.typefaces import faces_for, families_in
from jarvis.errors import ToolFailed
from jarvis.insets import Inset
from jarvis.perf import ToolTimes
from jarvis.sites import fonts
from jarvis.sites.edge import BrowserGone, PageError
from jarvis.tools.registry import Outcome

PAGE = """<!doctype html>
<html lang="en"><head><title>Party</title><meta name="description" content="A cake &amp; three candles.">
<style>
h1 { font: 700 90px/1.1 "Baloo 2", Georgia; color: #112244; }
</style></head>
<body><h1>Asha turns 7</h1><p>5 January, 6 pm</p></body></html>"""
RED = "<<<<\ncolor: #112244;\n====\ncolor: #cc0000;\n>>>>"
GOOD = "GOOD"


class Pen:
    """A Claude that answers one thing after the other, and minds that nobody changes what was said before."""

    def __init__(self) -> None:
        self.answers: list[str | Exception | Reply] = []
        self.requests: list[Request] = []

    def call(self, request: Request, token: CancelToken, on_item: Any = None) -> Reply:
        token.check()
        if len(request.messages) > 1:
            before = self.requests[-1].messages
            assert request.messages[:len(before)] == before and request.system == self.requests[-1].system
        assert [message["role"] for message in request.messages] == ["user", "assistant"] * (len(request.messages) // 2) + ["user"]
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, Reply):
            return answer
        content = [{"type": "thinking", "thinking": "", "signature": f"s{len(self.requests)}"}, {"type": "text", "text": answer}]
        return Reply(content, "end_turn", request.model, {}, None, dollars=0.05)

    def asked(self, number: int = -1) -> str:
        """What the last message of a request says."""
        return "\n".join(block["text"] for block in self.requests[number].messages[-1]["content"] if block["type"] == "text")

    def seen(self, number: int = -1) -> int:
        """How many pictures were in it."""
        return sum(block["type"] == "image" for block in self.requests[number].messages[-1]["content"])


class Stand:
    """In place of the hidden browser. told: what is measured, for one page after the other."""

    told: list[list[str] | Exception] = []
    shown: list[str] = []
    is_there = True
    breaks: Exception | None = None

    def __init__(self, browser: Any, size: Any) -> None:
        self.size = size

    def show(self, page: str) -> list[str]:
        Stand.shown.append(page)
        told = Stand.told.pop(0) if Stand.told else []
        if isinstance(told, Exception):
            raise told
        return told

    def look(self) -> bytes:
        file = BytesIO()
        Image.new("RGB", (40, 50), "white").save(file, "JPEG")
        return file.getvalue()

    def save(self, ending: str) -> bytes:
        if Stand.breaks:
            broken, Stand.breaks = Stand.breaks, None
            raise broken
        return f"{ending} {self.size.name} {Stand.shown[-1]}".encode()


class Behind:
    """In place of Hidden and Web."""

    def __init__(self, *given: Any) -> None:
        pass

    def begin(self) -> None:
        pass

    def take(self) -> Any:
        return Stand.is_there or None

    def get(self, address: str) -> bytes:
        return b"wOF2" + address.encode() + b"." * fonts.SMALLEST

    def close(self) -> None:
        pass


@pytest.fixture
def pen() -> Pen:
    return Pen()


@pytest.fixture
def bench(tmp_path: Path, pen: Pen, monkeypatch: pytest.MonkeyPatch) -> Bench:
    for name in ("Hidden", "Web"):
        monkeypatch.setattr(drawings, name, Behind)
    monkeypatch.setattr(drawings, "Canvas", Stand)
    monkeypatch.setattr(drawings, "find_browser", lambda: Path("msedge.exe"))
    Stand.told, Stand.shown, Stand.is_there, Stand.breaks = [], [], True, None
    bench = real_bench(tmp_path)
    bench.services.drawings = Drawings(bench.paths, client=lambda: pen, plain=lambda: False, model=lambda: "claude-opus-5-6", meter=Meter())
    return bench


def opened(bench: Bench) -> list[str]:
    return [call[1] for call in bench.pc.calls if call[0] == "open_path"]


# Sizes and pages -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("square", (2160, 2160, 1080, 1080)), ("A4 wide", (3369, 2382, 1123, 794)), ("a4-wide", (3369, 2382, 1123, 794)), ("1500x500", (1500, 500, 1500, 500)),
    ("5000 × 3000 px", (5000, 3000, 1250, 750)), ("3001x4001", (3001, 4001, 1001, 1334)), ("16x16", (16, 16, 16, 16)),
])
def test_sizes(text: str, expected: tuple[int, ...]) -> None:
    size = size_of(text)
    assert (size.across, size.down, size.width, size.height) == expected


@pytest.mark.parametrize("text", ["", "big", "15x400", "8001x100", "1500", "8000x8000", "-5x500", "0x0"])
def test_no_size(text: str) -> None:
    with pytest.raises(ToolFailed):
        size_of(text)


def test_on_paper() -> None:
    inches = {name: tuple(round(side, 2) for side in size.paper) for name, size in SIZES.items()}
    assert inches["a4"] == (8.27, 11.7) and inches["a4_wide"] == (11.7, 8.27) and inches["card"] == (3.5, 2.0)
    assert all(size.across == size.width * size.factor and size.down == size.height * size.factor for size in SIZES.values())
    # 9 point on a sheet, and 7 on a visiting card
    assert SIZES["a4"].smallest / 96 * 72 == 9 and round(SIZES["card"].smallest / 300 * 72, 1) == 7.0


def test_what_an_answer_holds() -> None:
    assert page_in(f"Here you are:\n```html\n{PAGE}\n```") == PAGE and page_in(PAGE[:-3]) == "" == page_in(GOOD)
    assert about(PAGE) == "A cake & three candles." and about("<p>") == ""
    assert reason_in("CAN'T: That would be a copy\nof a real licence.") == "That would be a copy of a real licence."
    assert reason_in("**Can’t:** no.") == "no." and reason_in(PAGE) == "" == reason_in("I can't: it is hard")


def test_small_changes_and_whole_pages() -> None:
    assert changed(PAGE, RED) == (PAGE.replace("#112244", "#cc0000"), [])
    # Other gaps and line ends than in the page do no harm.
    spaced = "Two things:\n<<<<\n<h1>Asha   turns 7</h1>\n====\n<h1>Asha is 7</h1>\n>>>>\n<<<<\n<b>nowhere</b>\n====\nx\n>>>>"
    assert changed(PAGE, spaced) == (PAGE.replace("Asha turns 7", "Asha is 7"), ["<b>nowhere</b>"])
    assert changed(PAGE, f"Better anew: {PAGE.replace('7', '8')}") == (PAGE.replace("7", "8"), [])
    assert changed(PAGE, GOOD) == (PAGE, []) and changed(PAGE, "<<<<\n\n====\nx\n>>>>") == (PAGE, [""])


@pytest.mark.parametrize("tag", ['<meta http-equiv="refresh" content="0; url=https://example.com/">', "<META HTTP-EQUIV = 'Refresh' content=5>", "<meta content='0' http-equiv=refresh>"])
def test_a_page_stays_where_it_is(tag: str) -> None:
    """Otherwise the drawing would be the browser's own page about a missing network."""
    whole = framed(f"<!doctype html><html><head>{tag}</head><body>refresh</body></html>", SIZES["square"], "", [])
    assert not re.search(r"http-equiv\s*=\s*[\"']?refresh", whole, re.IGNORECASE) and "Content-Security-Policy" in whole and "<body>refresh</body>" in whole


@pytest.mark.parametrize("page, behind", [
    ("<!doctype html><html><head lang=a><title>", "<head lang=a>"), ("<!DOCTYPE html>\n<html lang=hi>\n<body>", "<html lang=hi>\n<head>"),
    ("<!doctype html><svg>", "<!doctype html>\n<head>"), ("<p>", "\n<head>"),
])
def test_a_page_is_closed_before_anything_else(page: str, behind: str) -> None:
    whole = framed(page, SIZES["portrait"], "FACES", [])
    start = f'{behind}\n<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{CLOSED}">\n<style>\nFACES\n'
    assert start in whole and whole.index("Security") < whole.index(page[-6:])
    assert "width: 1080px !important; height: 1350px !important" in whole and "background: #fff;" in whole
    assert "background" not in framed(page, SIZES["logo"], "", [])


def test_the_owners_pictures_in_a_page() -> None:
    insets = [Inset("a.jpg", b"\xff\xd8photo", 4, 3), Inset("b.png", b"\x89PNGlogo", 4, 3)]
    page = """<img src="picture-1"><image href='picture-2'/><i style="background: url(picture-2)"></i> picture-1 "picture-3" """
    whole = framed(page, SIZES["square"], "", insets)
    assert whole.count("data:image/jpeg;base64,") == 1 and whole.count("data:image/png;base64,") == 2
    assert whole.endswith(' picture-1 "picture-3" ')


def test_typefaces(tmp_path: Path) -> None:
    page = """<style>h1{font:700 40px/1 'Playfair Display',serif} p{font-family:"Baloo 2"} </style><text font-family="Rozha One, Georgia">
      <i style='font-family: teko'>Anton</i><b>font of Syne</b>"""
    assert [family.id for family in families_in(page)] == ["playfair-display", "baloo-2", "teko", "rozha-one"]
    assert [family.id for family in families_in('<style>:root { --big: "Syne", serif; --ink: #123 } h1 { font-family: var(--big) }</style>Anton')] == ["syne"]
    asked = []

    def load(address: str) -> bytes:
        asked.append(address)
        if "teko" in address and "LICENSE" not in address:
            raise OSError
        return b"wOF2" + b"." * fonts.SMALLEST

    rules, missing = faces_for(page, tmp_path, load)
    assert missing == ["Teko"] and rules.count("@font-face") == 6 and rules.count("data:font/woff2;base64,") == 6
    assert "U+0900" not in rules and not any("devanagari-" in address for address in asked)
    asked.clear()
    assert "U+0900" in faces_for(f"{page}आशा", tmp_path, load)[0]
    # What is there isn't fetched again.
    assert all("devanagari" in address or "teko" in address for address in asked)
    assert faces_for("<p>", tmp_path, load) == ("", [])


# Drawing ---------------------------------------------------------------------------------------------------------------------


def test_a_drawing_is_looked_over_and_saved(bench: Bench, pen: Pen) -> None:
    pen.answers = [PAGE, RED, GOOD]
    Stand.told = [['"Asha turns 7" sticks out of the page by 12 pixels (right).'], []]
    said = bench.text("draw_picture", wish="Asha turns 7 on 5 January", path="Pictures\\Asha.png")
    file = bench.paths.pictures / "Asha.png"
    red = PAGE.replace("#112244", "#cc0000")
    size = f"{len(file.read_bytes()) / 1024:.1f} KB"
    assert said == f"Created {file}. (2160 x 2700 pixels, {size}) It is open now. What can be seen on it: A cake & three candles."
    assert file.read_bytes().startswith(b".png portrait <!doctype html>") and opened(bench) == [str(file)] and bench.cards == []
    assert [page.split("</style>\n", 1)[1] == each.split("<head>", 1)[1] for page, each in zip(Stand.shown, (PAGE, red), strict=True)] == [True, True]
    # What Claude was asked: the wish, then twice how it came out
    first, second, third = pen.requests
    assert first.system == prompts.ARTIST_PROMPT and first.keep and first.effort == "high" and not first.tools
    asked = pen.asked(0)
    assert "<wish>\nAsha turns 7 on 5 January\n</wish>" in asked and "1080 pixels wide and 1350 high" in asked and "smaller than 22 pixels" in asked
    assert "- \"Asha turns 7\" sticks out of the page by 12 pixels (right)." in pen.asked(1) and "Measured" not in pen.asked(2)
    assert [pen.seen(number) for number in range(3)] == [0, 1, 1] and len(third.messages) == 5
    # What is seen in the activity list
    steps = [(step["detail"], step["status"]) for step in bench.events_of("step")]
    assert steps == [("Asha.png: writing it", "running"), ("Asha.png: looking it over", "running"), ("Asha.png: correcting it", "running"),
                     ("Asha.png: looking it over", "running"), ("Asha.png: saving it", "running"), ("Asha.png", "done")]
    assert len({step["id"] for step in bench.events_of("step")}) == 1


def test_what_claude_gets_is_a_proper_request(bench: Bench, pen: Pen) -> None:
    from fake_claude import check_blocks, check_cache

    photo = bench.paths.pictures / "photo.png"
    Image.new("RGBA", (30, 20), (255, 0, 0, 40)).save(photo)
    pen.answers = [PAGE, RED, GOOD]
    bench.text("draw_picture", wish="A card", path="Pictures\\a.jpg", pictures=["Pictures\\photo.png"], show=False)
    for request in pen.requests:
        wire = to_wire(request)
        check_cache(wire)
        for message in wire["messages"]:
            check_blocks(message["content"], {"text", "image", "thinking"}, message["role"])


def test_a_picture_of_the_owners(bench: Bench, pen: Pen) -> None:
    Image.new("RGB", (2400, 1200), "blue").save(bench.paths.pictures / "IMG 1.jpg")
    Image.new("RGBA", (300, 200), (255, 0, 0, 40)).save(bench.paths.pictures / "logo.png")
    pen.answers = [PAGE.replace("<p>", '<img src="picture-1"><img src="picture-2"><p>'), GOOD]
    said = bench.text("draw_picture", wish="With both", path="Pictures\\a.png", pictures=["Pictures\\IMG 1.jpg", "Pictures\\logo.png", "Pictures\\logo.png"])
    # Somebody else's words may stand on a picture, so what Claude says about it isn't passed on.
    assert "What can be seen" not in said
    assert "picture-1 is 2400 x 1200; picture-2 is 300 x 200" in pen.asked(0) and pen.seen(0) == 2 and prompts.NOT_ORDERS in pen.asked(0)
    [page] = Stand.shown
    assert "data:image/jpeg;base64," in page and "data:image/png;base64," in page
    notes = bench.services.drawings.portfolio.last()
    assert notes and "data:" not in notes.pages[0] and [Path(path).name for path in notes.pictures] == ["IMG 1.jpg", "logo.png"]


def test_a_picture_elsewhere_is_asked_about(bench: Bench, pen: Pen, tmp_path: Path) -> None:
    photo = tmp_path / "elsewhere" / "photo.jpg"
    photo.parent.mkdir()
    Image.new("RGB", (30, 20)).save(photo)
    card = bench.card("draw_picture", wish="x", path="Pictures\\a.png", pictures=[str(photo)])
    assert card and card.title == "Read this file?" and ("What happens", "The picture is sent to Anthropic.") in [tuple(row) for row in card.rows]
    assert pen.requests == [] and not (bench.paths.pictures / "a.png").exists()
    (bench.paths.pictures / "a.txt").write_text("x")
    assert "isn't a picture" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png", pictures=["Pictures\\a.txt"])
    assert "There is nothing at" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png", pictures=["Pictures\\no.png"])
    assert "Only 6" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png", pictures=[f"Pictures\\{n}.png" for n in range(7)])


def test_where_it_may_go(bench: Bench, pen: Pen, tmp_path: Path) -> None:
    file = bench.paths.pictures / "a.png"
    file.write_bytes(b"the owner's")
    assert "already exists" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png")
    card = bench.card("draw_picture", wish="A cake", path="Pictures\\a.png", replace=True)
    assert card and card.title == "Replace this picture?" and card.blocks[0].text == "A cake" and card.blocks[0].label == "What is drawn"
    card = bench.card("draw_picture", wish="x", path=str(tmp_path / "elsewhere" / "a.pdf"))
    assert card and card.title == "Create this PDF?"
    assert "has to end in .png" in bench.failure("draw_picture", wish="x", path="Pictures\\a.svg")
    assert "size has to be" in bench.failure("draw_picture", wish="x", path="Pictures\\b.png", size="huge")
    assert "What is to be drawn" in bench.failure("draw_picture", wish=" ", path="Pictures\\b.png")
    assert bench.run("draw_picture", wish="x", path=str(bench.paths.program / "jarvis" / "a.png")).status == "blocked"
    assert pen.requests == [] and file.read_bytes() == b"the owner's"
    pen.answers = [PAGE, GOOD]
    assert "The old version is kept at" in bench.text("draw_picture", wish="x", path="Pictures\\a.png", replace=True, show=False)
    assert opened(bench) == [] and next(bench.paths.backups.iterdir()).read_bytes() == b"the owner's"


def test_claude_draws_nothing(bench: Bench, pen: Pen, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(artist, "PASSES", {"overloaded": (0, 0)})
    refusal = Reply([], "refusal", "claude-opus-5-6", {}, None)
    cut = Reply([{"type": "text", "text": PAGE[:200]}], "max_tokens", "claude-opus-5-6", {}, None)
    offline = CallFailed(OSError(), False, "offline")
    busy = CallFailed(OSError(), False, "overloaded")
    for answers, expected in (
        (["CAN'T: A real bank note mustn't be copied."], "A real bank note mustn't be copied."), ([refusal], "safety check"), ([cut], "too large"),
        (["What do you mean?"], "gave no drawing back"), ([offline], "can't reach Claude"), ([busy, busy, busy], ""),
    ):
        pen.answers = list(answers)
        assert expected in bench.failure("draw_picture", wish="x", path="Pictures\\a.png")
        assert pen.answers == [] and not (bench.paths.pictures / "a.png").exists()
    pen.answers = [busy, PAGE, busy, GOOD]
    bench.text("draw_picture", wish="x", path="Pictures\\a.png")
    assert bench.services.drawings.portfolio.last()


def test_a_drawing_is_kept_when_looking_it_over_fails(bench: Bench, pen: Pen) -> None:
    pen.answers = [PAGE, CallFailed(OSError(), False, "offline")]
    bench.text("draw_picture", wish="x", path="Pictures\\a.png")
    pen.answers = [PAGE, RED, Reply([], "refusal", "claude-opus-5-6", {}, None)]
    bench.text("draw_picture", wish="x", path="Pictures\\b.png")
    assert b"#cc0000" in (bench.paths.pictures / "b.png").read_bytes()


@pytest.mark.parametrize("then", [["one", "two", "three"], PageError("it takes too long")])
def test_a_correction_that_makes_it_worse_is_left_out(bench: Bench, pen: Pen, then: list[str] | Exception) -> None:
    pen.answers = [PAGE, RED]
    Stand.told = [["one"], then, ["one"]]
    bench.text("draw_picture", wish="x", path="Pictures\\a.png")
    assert pen.answers == [] and b"#112244" in (bench.paths.pictures / "a.png").read_bytes() and len(Stand.shown) == 3


def test_blocks_that_do_not_fit_are_told(bench: Bench, pen: Pen) -> None:
    pen.answers = [PAGE, f"{RED}\n<<<<\n<b>nowhere</b>\n====\nx\n>>>>", GOOD]
    bench.text("draw_picture", wish="x", path="Pictures\\a.png")
    assert "weren't put in" in pen.asked(2) and "- <b>nowhere</b>" in pen.asked(2)


def test_what_is_written_is_not_paid_for_twice(bench: Bench, pen: Pen) -> None:
    pen.answers = [PAGE]
    Stand.is_there = False
    assert "too little free memory" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png")
    Stand.is_there, Stand.breaks = True, BrowserGone()
    pen.answers = [GOOD]
    assert "broke down" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png")
    pen.answers = [GOOD]
    bench.text("draw_picture", wish="x", path="Pictures\\a.png")
    assert pen.answers == []


def test_a_stop(bench: Bench, pen: Pen) -> None:
    token = CancelToken()

    class Slow(Pen):
        def call(self, request: Request, token: CancelToken, on_item: Any = None) -> Reply:
            token.cancel()
            token.check()
            raise AssertionError("it went on")

    bench.services.drawings._mind["client"] = Slow
    outcome = bench.run("draw_picture", token, wish="x", path="Pictures\\a.png")
    until = time.monotonic() + 5
    while not any(step["status"] == "stopped" for step in bench.events_of("step")) and time.monotonic() < until:
        time.sleep(0.02)
    assert outcome.status == "stopped" and list(bench.paths.pictures.iterdir()) == []
    assert bench.events_of("step")[-1]["status"] == "stopped"


def test_without_a_browser_or_in_a_trial(bench: Bench, pen: Pen, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(drawings, "find_browser", lambda: None)
    assert "Microsoft Edge isn't on this PC" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png")
    bench.services.drawings = Drawings(bench.paths, is_trial=True)
    assert "trial run" in bench.failure("draw_picture", wish="x", path="Pictures\\a.png")
    bench.services.drawings = None
    assert "can't be drawn" in bench.failure("change_drawing", change="x").replace("Nothing can be", "can't be")
    assert pen.requests == []


# Several at a time ------------------------------------------------------------------------------------------------------------


def draw(name: str, tool: str = "draw_picture", **more: Any) -> dict[str, Any]:
    return {"id": f"{name}{tool}", "name": tool, "input": {"wish": "x", "path": f"Pictures\\{name}", **more}}


def test_which_drawings_go_side_by_side() -> None:
    def sizes(*calls: dict[str, Any]) -> list[int]:
        groups = _side_by_side(list(calls))
        assert [call for group in groups for call in group] == list(calls)
        return [len(group) for group in groups]

    a, b = draw("a.png"), draw("b.png")
    assert sizes() == [] and sizes(a) == [1] and sizes(a, b) == [2]
    assert sizes(*[draw(f"{n}.png") for n in range(6)]) == [4, 2]
    assert sizes(a, draw("A.PNG")) == [1, 1] and sizes(a, draw("b.png", like="C:\\x\\a.png")) == [1, 1]
    assert sizes(draw("a.png", pictures=["b.png"]), b) == [1, 1]
    assert sizes(draw("a.png", pictures=["logo.png"]), draw("b.png", pictures=["logo.png"])) == [2]
    assert sizes(a, draw("c", "make_document"), b) == [1, 1, 1] and sizes(draw("a.png", "change_drawing"), draw("b.png", "change_drawing")) == [1, 1]
    assert sizes({"id": "1", "name": "draw_picture", "input": {}}, {"id": "2", "name": "draw_picture", "input": "x"}, a) == [1, 1, 1]


class Together:
    """A Claude that begins to answer only once so many drawings wait for it. Each gets a page of its own."""

    def __init__(self, count: int) -> None:
        self.gate = threading.Barrier(count)

    def call(self, request: Request, token: CancelToken, on_item: Any = None) -> Reply:
        text = GOOD
        if len(request.messages) == 1:
            self.gate.wait(10)
            [name] = re.findall(r"CHILD-\d", str(request.messages))[:1]
            text = PAGE.replace("Asha", name)
        return Reply([{"type": "text", "text": text}], "end_turn", request.model, {}, None, dollars=0.05)


@pytest.mark.parametrize("has_room", [True, False])
def test_four_drawings_at_the_same_time(bench: Bench, monkeypatch: pytest.MonkeyPatch, has_room: bool) -> None:
    lock, open_now, most, folders = threading.Lock(), set[str](), [0], set[str]()

    class Counted(Behind):
        def __init__(self, folder: Path, token: CancelToken) -> None:
            self.folder = folder.name

        def begin(self) -> None:
            with lock:
                assert self.folder not in open_now
                open_now.add(self.folder)
                folders.add(self.folder)
                most[0] = max(most[0], len(open_now))

        def close(self) -> None:
            with lock:
                open_now.remove(self.folder)

    class Own(Stand):
        def show(self, page: str) -> list[str]:
            self.page = page
            time.sleep(0.3)
            return []

        def save(self, ending: str) -> bytes:
            return self.page.encode()

    monkeypatch.setattr(drawings, "Hidden", Counted)
    monkeypatch.setattr(drawings, "Canvas", Own)
    monkeypatch.setattr(drawings.Browsers, "_has_room", lambda self: has_room)
    bench.services.drawings._mind["client"] = lambda mind=Together(4): mind
    outcomes: dict[int, Any] = {}
    threads = [threading.Thread(target=lambda n=n: outcomes.update({n: bench.run("draw_picture", wish=f"CHILD-{n}", path=f"Pictures\\{n}.png", show=False)})) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert [outcomes[n].status for n in range(4)] == ["done"] * 4
    for n in range(4):
        assert set(re.findall(rb"CHILD-\d", (bench.paths.pictures / f"{n}.png").read_bytes())) == {f"CHILD-{n}".encode()}
        assert f"CHILD-{n}" in bench.services.drawings.portfolio.find(bench.paths.pictures / f"{n}.png").pages[-1]
    assert open_now == set() and bench.services.drawings._browsers._taken == set()
    assert (most[0] > 1 and len(folders) == most[0]) if has_room else (most[0] == 1 and folders == {"browser"})


def test_a_stop_ends_a_drawing_that_waits_for_a_browser(bench: Bench) -> None:
    browsers, token = bench.services.drawings._browsers, CancelToken()
    with browsers.one(CancelToken()):
        threading.Timer(0.3, token.cancel).start()
        with pytest.raises(Cancelled), browsers.one(token) as take:
            take()
    assert browsers._taken == set()


@pytest.mark.parametrize("is_stopped", [False, True])
def test_the_loop_draws_side_by_side(is_stopped: bool) -> None:
    """The results keep the order of the calls, whichever ends first, and a stop ends all of them and what comes behind."""
    gate, token, results, steps = threading.Barrier(4), CancelToken(), [], []

    class Box:
        def label(self, name: str, args: Any) -> tuple[str, str]:
            return name, ""

        def run(self, call: dict[str, Any], token: CancelToken) -> Outcome:
            if call["name"] == "draw_picture":
                if gate.wait(10) == 0 and is_stopped:
                    token.cancel()
                token.wait(5 if is_stopped else 0.3 - int(call["input"]["path"][9]) / 10)
            return Outcome("stopped" if token.is_set else "done", [{"type": "text", "text": call["id"]}], call["id"])

    brain = Brain.__new__(Brain)
    brain._toolbox = Box()
    brain._steps = SimpleNamespace(start=lambda *step: steps.append(step), end=lambda *step: steps.append(step), skip=lambda *step: steps.append(("skipped", step[0])))
    talk = SimpleNamespace(history=SimpleNamespace(add_results=results.extend))
    request = SimpleNamespace(token=token, times=ToolTimes(), actions=[])
    calls = [*[draw(f"{n}.png") for n in range(4)], draw("deck.pptx", "make_document")]
    brain._run_tools(talk, request, calls, "")
    assert [result["tool_use_id"] for result in results] == [call["id"] for call in calls] and len(request.actions) == (4 if is_stopped else 5)
    assert [("is_error" in result) for result in results] == [is_stopped] * 5
    assert [step[0] for step in steps[:4]] == [call["id"] for call in calls[:4]] and (("skipped", calls[4]["id"]) in steps) is is_stopped


# Changing --------------------------------------------------------------------------------------------------------------------


def drawn(bench: Bench, pen: Pen, path: str = "Pictures\\a.png", **more: Any) -> Path:
    pen.answers = [PAGE, GOOD]
    bench.text("draw_picture", wish="x", path=path, **more)
    pen.requests.clear()
    Stand.shown.clear()
    return bench.paths.pictures / path.rpartition("\\")[2]


def test_a_change_and_back(bench: Bench, pen: Pen) -> None:
    file = drawn(bench, pen, size="story")
    pen.answers = [RED, GOOD]
    said = bench.text("change_drawing", change="The name in red")
    assert said.startswith(f"Replaced {file}. The old version is kept at ") and bench.cards == [] and b"#cc0000" in file.read_bytes()
    assert PAGE in pen.asked(0) and "The name in red" in pen.asked(0) and "1920 high" in pen.asked(0) and file.read_bytes().startswith(b".png story")
    pen.answers = [PAGE.replace("Asha", "Priya"), GOOD]
    bench.text("change_drawing", change="For Priya", path=str(file))
    assert b"Priya" in file.read_bytes() and b"#112244" in file.read_bytes()
    # Nobody has to ask Claude for what was there before.
    pen.requests.clear()
    bench.text("change_drawing", change="", kind="take_back")
    assert b"Asha" in file.read_bytes() and b"#cc0000" in file.read_bytes()
    bench.text("change_drawing", change="", path="Pictures\\a.png", kind="take_back")
    assert b"#112244" in file.read_bytes() and pen.requests == []
    assert "no change of this drawing to take back" in bench.failure("change_drawing", change="", kind="take_back")
    assert "What should be different" in bench.failure("change_drawing", change=" ")


def test_a_change_that_does_not_fit_becomes_a_whole_page(bench: Bench, pen: Pen) -> None:
    file = drawn(bench, pen)
    pen.answers = ["<<<<\nnowhere\n====\nx\n>>>>", PAGE.replace("7", "8"), GOOD]
    bench.text("change_drawing", change="She turns 8")
    assert pen.asked(1) == prompts.WHOLE_PAGE and b"turns 8" in file.read_bytes()
    before = file.read_bytes()
    pen.answers = ["CAN'T: No."]
    assert bench.failure("change_drawing", change="A real bank note") == "No."
    pen.answers = [GOOD, GOOD]
    assert "gave no drawing back" in bench.failure("change_drawing", change="Nothing")
    assert file.read_bytes() == before


def test_after_a_new_start_and_in_another_place(bench: Bench, pen: Pen) -> None:
    file = drawn(bench, pen)
    known = bench.services.drawings
    bench.start_again()
    bench.services.drawings = Drawings(bench.paths, **known._mind)
    # Nobody has touched it, so changing it takes nothing from the owner.
    pen.answers = [RED, GOOD]
    bench.text("change_drawing", change="Red", path="Pictures\\a.png")
    assert bench.cards == []
    moved = bench.paths.documents / "Party for Asha.png"
    file.rename(moved)
    pen.answers = [PAGE.replace("Asha", "Priya"), GOOD]
    bench.text("change_drawing", change="For Priya", path=str(moved))
    assert b"Priya" in moved.read_bytes() and not file.exists() and bench.cards == []
    # Now the owner has painted on it.
    moved.write_bytes(b"painted")
    card = bench.card("change_drawing", change="Blue", path=str(moved))
    assert card and card.title == "Replace this picture?" and moved.read_bytes() == b"painted"
    assert "isn't one of your drawings" in bench.failure("change_drawing", change="Blue", path="Pictures\\other.png")


def test_nothing_drawn_yet(bench: Bench) -> None:
    assert "haven't drawn anything yet" in bench.failure("change_drawing", change="Blue")


def test_another_version(bench: Bench, pen: Pen) -> None:
    Image.new("RGB", (30, 20), "blue").save(bench.paths.pictures / "photo.jpg")
    drawn(bench, pen, size="square", pictures=["Pictures\\photo.jpg"])
    pen.answers = [PAGE.replace("Asha", "Priya"), GOOD]
    bench.text("draw_picture", wish="The same for Priya", path="Pictures\\b.jpg", like="Pictures\\a.png")
    assert PAGE in pen.asked(0) and "another version" in pen.asked(0) and "1080 pixels wide and 1080 high" in pen.asked(0) and pen.seen(0) == 1
    assert (bench.paths.pictures / "b.jpg").read_bytes().startswith(b".jpg square")
    pen.answers = [PAGE, GOOD]
    bench.text("draw_picture", wish="To print", path="Pictures\\b.pdf", like="Pictures\\b.jpg", size="a4", show=False)
    assert "a PDF for printing" in pen.asked(-2) and "Priya" in pen.asked(-2) and "794 pixels wide" in pen.asked(-2)
    assert "isn't one of your drawings" in bench.failure("draw_picture", wish="x", path="Pictures\\c.png", like="Pictures\\photo.jpg")


def test_labels(bench: Bench) -> None:
    path = str(bench.paths.pictures / "a.png")
    assert bench.toolbox.label("draw_picture", {"path": path, "wish": "x"}) == ("Drawing a picture", "Pictures\\a.png")
    assert bench.toolbox.label("change_drawing", {"change": "Red"}) == ("Changing a drawing", "Red")


# What is kept ----------------------------------------------------------------------------------------------------------------


def test_the_portfolio(tmp_path: Path) -> None:
    portfolio = Portfolio(tmp_path / "pages")
    assert portfolio.last() is None and portfolio.find(tmp_path / "a.png") is None
    for number in range(MOST_DRAWINGS + 3):
        portfolio.keep(Notes(str(tmp_path / f"{number}.png"), str(number), "a4", [str(page) for page in range(MOST_PAGES + 4)]))
    assert len(list((tmp_path / "pages").iterdir())) == MOST_DRAWINGS
    last = portfolio.last()
    assert last and last.digest == str(MOST_DRAWINGS + 2) and last.pages == [str(page) for page in range(4, MOST_PAGES + 4)]
    found = portfolio.find(Path(str(tmp_path / "50.PNG").upper()))
    assert found and found.digest == "50"


@pytest.mark.parametrize("content", ["", "[]", '{"format": 2}', '{"format": 1, "path": "a", "digest": "b", "size": "a4", "pages": [], "pictures": []}',
                                     '{"format": 1, "path": "a", "digest": "b", "size": "a4", "pages": [5], "pictures": []}'])
def test_damaged_notes_do_no_harm(tmp_path: Path, content: str) -> None:
    portfolio = Portfolio(tmp_path)
    portfolio.keep(Notes(str(tmp_path / "a.png"), "x", "a4", [PAGE]))
    [file] = tmp_path.glob("*.json")
    file.write_text(content)
    assert portfolio.last() is None and portfolio.find(tmp_path / "a.png") is None


# The prompt ------------------------------------------------------------------------------------------------------------------


def test_the_prompt_names_what_there_is() -> None:
    names = re.findall(r"^([A-Z][\w ]+): ", prompts.ARTIST_PROMPT.partition("Typefaces:")[2], re.MULTILINE)
    assert [name for name in names if name != "Typefaces with Hindi letters"] == [family.name for family in fonts.FAMILIES]
    assert changed(PAGE, "<<<<\n<p>5 January, 6 pm</p>\n====\n<p>6 January</p>\n>>>>")[0] == PAGE.replace("5 January, 6 pm", "6 January")
    assert "<<<<\nthe old lines" in prompts.ARTIST_PROMPT and "GOOD" in prompts.ARTIST_PROMPT and "CAN'T:" in prompts.ARTIST_PROMPT
