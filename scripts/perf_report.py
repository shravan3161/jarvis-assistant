"""Shows how fast Jarvis is and what it costs, from data\\logs\\perf.jsonl.

    .venv\\Scripts\\python.exe scripts\\perf_report.py [another file]

It only reads that file, and needs nothing but Python.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, NamedTuple

TOP = 5
SLOW_TOOL = 10.0  # seconds on average
OFTEN_FAILS = 0.25  # of the calls, from three calls on
NOT_FAILED = {"done", "stopped", "declined", "timeout"}  # the last three are the owner's doing


class Call(NamedTuple):
    """sec: what the PC took, without the time in which a card waited for the owner."""

    name: str
    sec: float
    waited: float
    failed: bool


def default_file() -> Path:
    root = os.environ.get("JARVIS_DATA_DIR", "").strip() or Path(__file__).resolve().parents[1]
    return Path(root, "data", "logs", "perf.jsonl")


def read(file: Path) -> tuple[list[dict[str, Any]], int]:
    """The turns, and how many lines couldn't be read, such as one that was cut off when the PC went out."""
    turns, bad = [], 0
    for line in file.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            tools = [call_of(t) for t in raw["tools"]]
            # Cards can be open at the same time as others, so the sum isn't always what the turn has waited.
            waited = min(float(raw.get("approval_wait_sec", 0.0)), float(raw["total_sec"]))
            turns.append(
                {
                    "timestamp": str(raw["timestamp"]),
                    "model": str(raw["model"]),
                    "steps": int(raw["steps"]),
                    "sec": float(raw["total_sec"]) - waited,
                    "waited": waited,
                    "knows_waits": "approval_wait_sec" in raw,
                    "cost": float(raw["estimated_cost"]),
                    "status": str(raw["status"]),
                    "tools": tools,
                }
            )
        except (ValueError, KeyError, TypeError):
            bad += 1
    return turns, bad


def call_of(raw: dict[str, Any]) -> Call:
    """Older lines don't say how long a card was open, nor whether the owner had stopped the call."""
    waited = float(raw.get("approval_wait_sec", 0.0))
    failed = raw["status"] not in NOT_FAILED if "status" in raw else not raw["ok"]
    return Call(str(raw["name"]), max(float(raw["sec"]) - waited, 0.0), waited, failed)


def table(title: str, heads: list[str], rows: list[list[str]]) -> None:
    """The first column stands at the left, the numbers at the right."""
    print(f"\n{title}")
    if not rows:
        print("  (nothing yet)")
        return
    wide = [max(len(row[n]) for row in [heads, *rows]) for n in range(len(heads))]
    for row in [heads, ["-" * w for w in wide], *rows]:
        print("  " + "  ".join(cell.ljust(w) if n == 0 else cell.rjust(w) for n, (cell, w) in enumerate(zip(row, wide))))


def turn_rows(turns: list[dict[str, Any]]) -> list[list[str]]:
    return [
        [t["timestamp"][:19].replace("T", " "), f"{t['sec']:.1f}", f"{t['waited']:.1f}", f"${t['cost']:.4f}", str(t["steps"]), t["model"], t["status"]]
        for t in turns
    ]


def hints(turns: list[dict[str, Any]], tools: dict[str, list[Call]]) -> list[str]:
    found = []
    for name, calls in sorted(tools.items(), key=lambda item: -sum(call.sec for call in item[1])):
        average = sum(call.sec for call in calls) / len(calls)
        failed = sum(call.failed for call in calls)
        if average > SLOW_TOOL:
            found.append(f"{name} takes {average:.1f} s on average ({len(calls)} calls).")
        if len(calls) >= 3 and failed / len(calls) >= OFTEN_FAILS:
            found.append(f"{name} failed in {failed} of {len(calls)} calls.")
    small = [t for t in turns if "opus" in t["model"].lower() and t["steps"] <= 1]
    if small:
        cost = sum(t["cost"] for t in small)
        found.append(f'Opus did {len(small)} turns with at most one step, for ${cost:.4f}. "Auto" in the list of models lets quicker ones do what is small.')
    total, in_tools = sum(t["sec"] for t in turns), sum(call.sec for t in turns for call in t["tools"])
    if total:
        share = min(in_tools / total, 1)
        found.append(f"{share:.0%} of the time went into tools, and {1 - share:.0%} into Claude thinking and writing.")
    if waited := sum(t["waited"] for t in turns):
        found.append(f"Cards waited {waited:.1f} s for your answer in all. The times here leave that out.")
    if old := sum(not t["knows_waits"] for t in turns):
        found.append(f"{old} older turns don't say how long a card was open. Their times have it in them, and a call that you stopped counts as failed.")
    return found


def main() -> int:
    file = Path(sys.argv[1]) if len(sys.argv) > 1 else default_file()
    if not file.is_file():
        print(f"There is no {file} yet. Start Jarvis, ask it something, and run this again.")
        return 1
    turns, bad = read(file)
    if not turns:
        print(f"No turns could be read in {file}.")
        return 1

    cost, seconds = sum(t["cost"] for t in turns), sum(t["sec"] for t in turns)
    ended = Counter(t["status"] for t in turns)
    print(f"Jarvis: speed and cost, {turns[0]['timestamp'][:10]} to {turns[-1]['timestamp'][:10]}")
    print(f"\n  Turns logged   {len(turns)} ({', '.join(f'{n} {status}' for status, n in ended.most_common())})")
    print(f"  Average time   {seconds / len(turns):.1f} s, and {sum(t['waited'] for t in turns) / len(turns):.1f} s waiting for your answer on a card")
    print(f"  Average cost   ${cost / len(turns):.4f}")
    print(f"  Total cost     ${cost:.4f}")
    if bad:
        print(f"  Left out       {bad} lines that couldn't be read")

    tools: dict[str, list[Call]] = defaultdict(list)
    for turn in turns:
        for call in turn["tools"]:
            tools[call.name].append(call)
    slowest = sorted(tools.items(), key=lambda item: -sum(call.sec for call in item[1]) / len(item[1]))[:TOP]
    table(
        f"Top {TOP} slowest tools",
        ["Tool", "Avg s", "Max s", "Avg wait for you", "Calls"],
        [[n, f"{sum(x.sec for x in c) / len(c):.1f}", f"{max(x.sec for x in c):.1f}", f"{sum(x.waited for x in c) / len(c):.1f}", str(len(c))] for n, c in slowest],
    )
    heads = ["When", "Sec", "Wait for you", "Cost", "Steps", "Model", "Status"]
    table(f"Top {TOP} slowest turns", heads, turn_rows(sorted(turns, key=lambda t: -t["sec"])[:TOP]))
    table(f"Top {TOP} most expensive turns", heads, turn_rows(sorted(turns, key=lambda t: -t["cost"])[:TOP]))
    print("\nBiggest Bottlenecks")
    for hint in hints(turns, tools):
        print(f"  - {hint}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
