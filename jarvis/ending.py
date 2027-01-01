"""How a piece of work ended, in the same words everywhere: below a reply, and for what goes on beside the conversation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from jarvis.lines import Line

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

How = Literal["done", "partly", "failed", "stopped"]

HEADS: dict[How, Line] = {
    "done": Line("Done in {time}.", "{time} में हो गया।"),
    "partly": Line("Ended after {time}, and not every step worked.", "{time} में ख़त्म हुआ, पर हर कदम पूरा नहीं हो पाया।"),
    "failed": Line("Not done. It ended after {time}.", "नहीं हो पाया। {time} बाद रुक गया।"),
    "stopped": Line("Stopped after {time}.", "{time} बाद रोक दिया गया।"),
}
SECONDS = Line("{s} s", "{s} सेकंड")
MINUTES = Line("{m} min {s} s", "{m} मिनट {s} सेकंड")
SAVED = Line("Saved at {path}", "यहाँ सेव है: {path}")
STILL_GOING = "Still working on it. I'll tell you when it ends."


@dataclass(frozen=True)
class Ending:
    """task: what it was, such as "video", in words of Jarvis's own. line: what is said aloud, which has no path in it.
    why: what went wrong, if the line doesn't say so. made: the files or the folder that came out of it."""

    how: How
    seconds: float
    task: str = ""
    line: Line | None = None
    why: str = ""
    made: Sequence[Path] = ()

    @property
    def head(self) -> Line:
        minutes, seconds = divmod(max(round(self.seconds), 1), 60)
        return HEADS[self.how].filled(time=MINUTES.filled(m=minutes, s=seconds) if minutes else SECONDS.filled(s=seconds))

    @property
    def shown(self) -> Line:
        paths = ", ".join(dict.fromkeys(str(path) for path in self.made))
        saved = SAVED.filled(path=paths) if paths else Line("", "")
        line = self.line or Line("", "")
        return Line(
            " ".join(filter(None, (self.head.en, line.en, self.why, saved.en))),
            " ".join(filter(None, (self.head.hi, line.hi, self.why, saved.hi))),
        )
