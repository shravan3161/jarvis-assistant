"""How a piece of work ended: the line below a reply, and what is told of work beside the conversation."""
from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.loop import _how_it_ended, _Request
from jarvis.ending import STILL_GOING, Ending
from jarvis.lines import VIDEO_READY
from jarvis.tools.registry import Outcome
from helpers import wait_until
from running import Jarvis

FILE = Path("C:/Users/Ann/{odd} name.pdf")


def ended(*work: dict[str, Any], seconds: float = 0) -> str:
    request = _Request("x", False, False, began=time.monotonic() - seconds)
    request.work += [Outcome(**({"status": "done", "content": [], "summary": "x", "is_task": True} | one)) for one in work]
    return _how_it_ended(request)


def test_what_is_shown() -> None:
    assert Ending("done", 125.2, "video", VIDEO_READY, made=(FILE,)).shown.en == f"Done in 2 min 5 s. Your video is ready. Saved at {FILE}"
    assert Ending("failed", 0.1, why="The disk is full.").shown.en == "Not done. It ended after 1 s. The disk is full."
    assert "{" not in Ending("stopped", 42).shown.hi


@pytest.mark.parametrize(("work", "seconds", "line"), [
    ((), 60, ""), (({},), 2, ""), (({},), 42, "Done in 42 s."), (({"made": (FILE,)},), 2, f"Done in 2 s. Saved at {FILE}"),
    (({"status": "failed"},), 2, "Not done. It ended after 2 s."), (({"status": "declined"},), 60, ""),
    (({"status": "failed"}, {}), 42, "Ended after 42 s, and not every step worked."), (({"goes_on": True},), 2, STILL_GOING)])
def test_the_line_below_a_reply(work: tuple[dict[str, Any], ...], seconds: float, line: str) -> None:
    assert ended(*work, seconds=seconds) == line


def test_work_beside_the_conversation_is_shown_said_and_known_to_claude(jarvis: Callable[..., Jarvis]) -> None:
    j = jarvis()
    for n in (1, 2):
        mark = len(j.events.all)
        j.app._tell_ending(Ending("done", 42, "video", VIDEO_READY, made=(FILE,)))
        at = j.events.until("notice", mark, id=f"ending-{n}")
        assert j.events.all[at]["text"] == f"Done in 42 s. Your video is ready. Saved at {FILE}"
    wait_until(lambda: ("announce", VIDEO_READY.en) in j.voices[-1].log, 5)
    j.ask("say hello")
    asked = str(j.bodies[-1]["messages"][-1])
    assert "The video: Done in 42 s." in asked and "{odd}" not in asked, "names of files don't go to Claude as the app's own words"
