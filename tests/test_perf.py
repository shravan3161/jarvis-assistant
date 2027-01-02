"""What is written down about the time of a request: what the PC took, and what the owner took to answer a card."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis import perf
from jarvis.perf import ToolTimes, write_turn

REPORT = Path(__file__).resolve().parents[1] / "scripts" / "perf_report.py"


def test_waiting_for_the_owner_stands_apart(tmp_path: Path, monkeypatch: Any) -> None:
    clock = [0.0]
    monkeypatch.setattr(perf.time, "monotonic", lambda: clock[0])
    times = ToolTimes()
    times.start("a", "use_app")
    clock[0] = 10.0
    times.end("a", True, "done", 7.0)
    for call_id, status in (("b", "stopped"), ("c", "failed")):
        times.start(call_id, "open_app")
        clock[0] += 1
        times.end(call_id, False, status)
    file = tmp_path / "perf.jsonl"
    write_turn(file, at=datetime(2027, 1, 2), model="m", seconds=14.0, times=times, known=["use_app", "open_app"], dollars=0.01, ended="normal")
    line = json.loads(file.read_text())
    assert (line["total_sec"], line["approval_wait_sec"]) == (14.0, 7.0)
    assert line["tools"][0] == {"name": "use_app", "sec": 10.0, "approval_wait_sec": 7.0, "ok": True, "status": "done"}
    old = {"timestamp": "2027-01-01", "model": "m", "steps": 1, "total_sec": 5, "tools": [{"name": "weather", "sec": 2, "ok": True}], "estimated_cost": 0, "status": "ok"}
    with file.open("a") as out:
        out.write(json.dumps(old) + "\n")
    said = subprocess.run([sys.executable, str(REPORT), str(file)], capture_output=True, text=True, check=True).stdout
    assert "Turns logged   2" in said and "Average time   6.0 s, and 3.5 s waiting" in said and "1 older turns" in said
    row = next(line.split() for line in said.splitlines() if line.strip().startswith("use_app"))
    assert row == ["use_app", "3.0", "3.0", "7.0", "1"]
