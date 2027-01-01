"""Making real documents: Word, Excel, PowerPoint and PDF."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jarvis import office, store
from jarvis.brain.tool import tool
from jarvis.errors import ToolFailed
from jarvis.lines import CREATE_FILE, REPLACE_FILE
from jarvis.pc.base import PcProblem
from jarvis.printing import print_page
from jarvis.safety.approvals import Block, make_card
from jarvis.safety.files import ending, judge_write, resolve
from jarvis.tools.apps import open_path
from jarvis.tools.files import pictures_of_owner
from jarvis.tools.paths import check_again, must_be_file, not_blocked, shown
from jarvis.tools.writing import already_there, keep_old_version, write_new

if TYPE_CHECKING:
    from collections.abc import Collection

    from jarvis.insets import Inset
    from jarvis.safety.approvals import Card
    from jarvis.safety.files import Target
    from jarvis.safety.levels import Level, Ruling
    from jarvis.tools.registry import Services

KINDS = {".docx": "Word file", ".xlsx": "Excel file", ".pptx": "PowerPoint file", ".pdf": "PDF"}
WRONG_ENDING = "The path has to end in .docx, .xlsx, .pptx or .pdf. For plain text use write_file."
ON_THE_WEB = "Only a picture that is on this PC can go into a document, and {path} isn't. Nothing was made."
# With many pictures each of them is made smaller, so that the file can still go by e-mail.
MOST_PICTURES, MANY_PICTURES, SIDE_OF_MANY = 60, 12, 1400


@dataclass(frozen=True)
class NewFile:
    """A file that Jarvis is about to make. path: as Claude has given it. is_own: Jarvis wrote what is there now."""

    path: str
    target: Target
    ruling: Ruling
    is_own: bool


def tools(s: Services) -> list[Any]:
    @tool
    def make_document(path: str, content: str, replace: bool = False, show: bool = True) -> str:
        """Make a Word, Excel, PowerPoint or PDF file out of markdown, making its folder if needed, and open it for the owner. The ending of the path says which: .docx, .xlsx, .pptx or .pdf.

        Args:
            path: The full path, or one that starts with Desktop, Documents, Downloads, Pictures, Music or Videos.
            content: Everything that goes into the file, in markdown: headings, paragraphs, lists, tables, quotes, code, bold, italic and links. A line with nothing but ![caption](path) puts a picture there that is on this PC, such as a photo or a drawing; several in one line stand beside each other, and on a slide they stand beside the text. ![caption](path "small") is for a logo, and "large" for one that needs a whole page. If there is nothing but pictures, such as scans, each line gets a page or a slide to itself. A line such as Chart: columns, Sales per month right below a table draws a chart of it, as columns, bars, lines or pie: the first column of the table names the points, and every other column of numbers is drawn, up to 8. In Excel every table becomes a sheet with the heading above it as its name, and a cell such as =SUM(B2:B9) calculates, as long as Excel 2007 knows the function; the names of the columns are always in row 1, and other text goes below the table. In PowerPoint every heading of the two highest levels begins a slide, a paragraph that starts with Notes: goes into the speaker notes, and a chart takes the place of its table.
            replace: true to put it in the place of a file that is there. Its old content and layout are gone then, but a backup is kept.
            show: false if it needn't be opened, such as when several are made at once.
        """
        new = new_file(s, path, KINDS, WRONG_ENDING, replace)
        # Half a surrogate pair can't be saved in any encoding.
        content = content.encode("utf-8", "replace").decode()
        # Before the owner is asked, so that nobody says yes to something that can't be made.
        data = _made(s, new.target, content)
        kind = KINDS[ending(new.target.path)]
        s.require(new.ruling, lambda level: file_card(s, "make_document", level, new, kind, "Contents", content))
        done = save(s, new, data)
        return f"{done} {opened(s, new.target)}" if show else done

    return [make_document]


def new_file(s: Services, path: str, kinds: Collection[str], wrong_ending: str, may_replace: bool) -> NewFile:
    """Where a file that Jarvis puts together itself is to go. Raises when it can't go there."""
    target = resolve(path, s.paths)
    is_own = s.own_files.has(target.path)
    ruling = not_blocked(judge_write(target, s.paths, is_own=is_own, is_document=True))
    must_be_file(target)
    if ending(target.path) not in kinds:
        raise ToolFailed(wrong_ending)
    if target.exists and not may_replace:
        raise ToolFailed(already_there(target.path, "Set replace to true to replace it, or use another name."))
    return NewFile(path, target, ruling, is_own)


def save(s: Services, new: NewFile, data: bytes) -> str:
    """Writes it, after the rules or the owner have allowed that, and says what was done."""
    check_again(s, {new.path: new.target})
    path, is_own = new.target.path, True
    if new.target.exists:
        # Somebody may have changed it in the meantime.
        is_own = new.is_own and s.own_files.has(path)
        backup = keep_old_version(s, path)
        store.write_bytes(path, data)
        done = f"Replaced {path}. The old version is kept at {backup}."
    else:
        write_new(path, data)
        done = f"Created {path}."
    if is_own:
        s.own_files.note(path, data)
    s.made.append(path)
    return done


def _made(s: Services, target: Target, content: str) -> bytes:
    title, kind = target.path.stem, ending(target.path)
    if kind == ".xlsx":
        return office.make_excel(content, title)
    insets = _insets(s, content)
    match kind:
        case ".docx":
            return office.make_word(content, title, insets)
        case ".pptx":
            return office.make_slides(content, title, insets)
        case _:
            return print_page(office.make_page(content, title, insets), s.paths, s.token)


def _insets(s: Services, content: str) -> dict[str, Inset]:
    paths = office.pictures_in(content)
    if len(paths) > MOST_PICTURES:
        raise ToolFailed(f"That would be {len(paths)} pictures. {MOST_PICTURES} is the most. Nothing was made.")
    for path in paths:
        if "://" in path:
            raise ToolFailed(ON_THE_WEB.format(path=path))
    insets = pictures_of_owner(s, "make_document", paths, "goes into the document")
    if len(insets) > MANY_PICTURES:
        insets = [inset.smaller(SIDE_OF_MANY) for inset in insets]
    return dict(zip(paths, insets, strict=True))


def opened(s: Services, target: Target) -> str:
    try:
        return f"It is open now{open_path(s, target.path)}"
    except PcProblem as problem:
        # The file is there all the same.
        return f"It couldn't be opened: {problem}"


def file_card(
    s: Services, tool_name: str, level: Level, new: NewFile, kind: str, label: str, content: str
) -> Card:
    """kind: what the owner calls such a file. label, content: what the card shows of it."""
    rows = [("File", shown(new.target.path, s.paths)), ("Why you're asked", new.ruling.reason)]
    if new.target.exists:
        title, yes, question = f"Replace this {kind}?", "Yes, replace it", REPLACE_FILE
        rows.append(("Backup", f"The old version is kept in {shown(s.paths.backups, s.paths)}."))
    else:
        title, yes, question = f"Create this {kind}?", "Yes, create it", CREATE_FILE
    return make_card(
        tool=tool_name,
        level=level,
        title=title,
        rows=rows,
        blocks=[Block(label, "text", content)],
        yes=yes,
        spoken=question.en,
        spoken_hindi=question.hi,
    )
