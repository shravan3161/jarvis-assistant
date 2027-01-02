"""How long each request took and what it cost, one line of JSON per request, for scripts\\perf_report.py.

Only names, times and numbers are kept: never what the owner or Claude said, nor what a tool was given or gave back.
Whatever goes wrong here is only written down, because a request must never fail for want of a measurement.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any

from jarvis import log

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime
    from pathlib import Path

    from jarvis.paths import Paths

STATUS = {"normal": "ok", "stopped": "cancelled"}
# What runs at Claude's, so that Jarvis's own tools don't have it
AT_CLAUDES = ("web_search", "web_fetch", "code_execution")
NO_MODEL = "none"


def perf_file(paths: Paths) -> Path:
    return paths.logs / "perf.jsonl"


class ToolTimes:
    """The tool calls of one request, in the order in which they began."""

    def __init__(self) -> None:
        self._calls: list[dict[str, Any]] = []
        self._open: dict[str, tuple[dict[str, Any], float]] = {}

    def start(self, call_id: str, name: str) -> None:
        call = {"name": name, "sec": 0.0, "approval_wait_sec": 0.0, "ok": False, "status": "stopped"}
        self._calls.append(call)
        self._open[call_id] = call, time.monotonic()

    def end(self, call_id: str, ok: bool, status: str = "", waited: float = 0.0) -> None:
        """status: how it ended, because one that the owner has stopped or declined hasn't failed. waited: how much of the
        time a card was open. "sec" has that in it too."""
        if call_id in self._open:
            call, since = self._open.pop(call_id)
            seconds = time.monotonic() - since
            call |= {
                "sec": round(seconds, 2),
                "approval_wait_sec": round(min(waited, seconds), 2),
                "ok": ok,
                "status": status or ("done" if ok else "failed"),
            }

    def all(self) -> list[dict[str, Any]]:
        """Also ends what never came to an end, such as a search that was cut off."""
        for call_id in list(self._open):
            self.end(call_id, ok=False, status="stopped")
        return self._calls


def write_turn(
    file: Path,
    *,
    at: datetime,
    model: str,
    seconds: float,
    times: ToolTimes,
    known: Collection[str],
    dollars: float,
    ended: str,
) -> None:
    """known: the names of Jarvis's tools. Any other name was made up by Claude, and could be anything."""
    try:
        names = {*known, *AT_CLAUDES}
        tools = [call | {"name": call["name"] if call["name"] in names else "unknown"} for call in times.all()]
        line = {
            "timestamp": at.isoformat(timespec="seconds"),
            "model": model,
            "steps": len(tools),
            "total_sec": round(seconds, 2),
            "approval_wait_sec": round(sum(call["approval_wait_sec"] for call in tools), 2),
            "tools": tools,
            "estimated_cost": round(dollars, 6),
            "status": STATUS.get(ended, "error"),
        }
        with file.open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(line) + "\n")
    except Exception:
        log.error("perf")
