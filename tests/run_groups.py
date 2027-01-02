"""Runs the tests in groups: python tests\\run_groups.py [--two] [group ...]

One group after the other, so that the owner can go on working. With --two the others run two at a time after the voice, which takes a little more than half as
long and most of what this PC has.

It judges a group by the results that pytest wrote down, not by the exit code alone. A program on this PC can make a process crash while it ends, after every test
has passed, and the other way round a crash in the middle leaves no results at all."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import limits                                                                                                             # noqa: E402

HERE = Path(__file__).resolve().parent
ALONE = "voice"     # it listens and speaks in real time, and next to another group the speech models would be too slow
GROUPS = {          # in this order, because the pack that the second one makes (2.5) shortens every start in the others
    ALONE: ["test_voice.py", "test_interrupt.py"],
    "pack": ["test_packed.py"],
    "fake": ["test_fake_claude.py", "test_fake_elevenlabs.py"],
    "engine": ["test_engine.py", "test_echo.py", "test_devices.py", "test_memory.py", "test_shared.py", "test_speaker.py", "test_misses.py"],
    "small": ["test_urls.py", "test_approvals.py", "test_text.py", "test_cost.py", "test_sources.py", "test_problems.py", "test_history.py", "test_talks.py", "test_attachments.py", "test_herald.py", "test_skill_checks.py",
              "test_language.py", "test_limits.py", "test_elevenlabs.py", "test_hindi_words.py", "test_what_to_stop.py",
              "test_password_behind_hai.py", "test_a_new_key_keeps_the_voice.py", "test_commands.py", "test_ready.py", "test_route.py", "test_perf.py", "test_ahead.py", "test_orders.py", "test_ending.py"],
    "talk": ["test_conversation.py", "test_seam.py"],
    "service": ["test_speaking.py", "test_hearing.py", "test_voice_panel.py", "test_hindi_talk.py", "test_talk.py"],
    "window": ["test_window.py", "test_with_windows.py"],
    "hour": ["test_voice.py"],
    "skills": ["test_skills.py", "test_guard.py"],
    "start": ["test_startup.py", "test_rest.py"],
    "page": ["test_page.py", "test_page_use.py", "test_page_voice.py", "test_hindi_page.py", "test_ring.py", "test_page_yes.py", "test_page_more.py"],
    "desk": ["test_desk.py", "test_desk_look.py", "test_around.py", "test_desk_page.py", "test_settings_panel.py", "test_beside.py"],
    "hands": ["test_hands_loop.py", "test_hands_doing.py", "test_hands_ways.py", "test_hands_keyboard.py"],
    "tools": ["test_tools.py", "test_calls.py", "test_ordered.py", "test_reading.py", "test_files.py", "test_documents.py", "test_secrets.py", "test_child.py", "test_com.py"],
    "app": ["test_app_code.py", "test_app_files.py", "test_app_install.py", "test_app_looks.py", "test_app_page.py", "test_app_talk.py"],
    "web": ["test_browser_page.py", "test_browser_work.py", "test_whatsapp.py", "test_whatsapp_words.py"],
    "making": ["test_charts.py", "test_drawing.py", "test_drawing_page.py", "test_insets.py", "test_media.py", "test_camera.py", "test_sites.py"],
    "more": ["test_clipboard.py", "test_copying.py", "test_going_on.py", "test_languages.py", "test_languages_talk.py", "test_looks.py", "test_planned_jobs.py",
             "test_plans.py", "test_strip_and_rest.py", "test_study.py"],
    "setup": ["test_setup.py", "test_site.py"],
}
ONLY = {ALONE: "not e16 and not recordings", "hour": "e16 or recordings"}      # Jarvis hears these as fast as it can, so they need no quiet PC


def gathered(bad: list[tuple[str, str]]) -> list[str]:
    """What failed, with everything that failed for the same reason in one entry."""
    reasons: dict[str, list[str]] = {}
    for test, reason in bad:
        reasons.setdefault(reason, []).append(test)
    return [f"{reason}\n        " + ", ".join(tests[:6]) + (f" and {len(tests) - 6} more" if len(tests) > 6 else "") for reason, tests in reasons.items()]


def run(name: str, folder: Path) -> tuple[str, list[str]]:
    """One line about a group, and what failed in it."""
    results = folder / f"{name}.xml"
    began = time.monotonic()
    with open(folder / f"{name}.txt", "wb") as output:
        command = [sys.executable, "-m", "pytest", "-q", "--continue-on-collection-errors", f"--junitxml={results}", "-k", ONLY.get(name, ""),
                   *(str(HERE / file) for file in GROUPS[name])]
        code = subprocess.run(command, cwd=HERE.parent, stdout=output, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}).returncode
    seconds = time.monotonic() - began
    if not results.exists():
        return f"{name:8} NO RESULTS, exit code {code & 0xFFFFFFFF:#x}, {seconds:.0f} s, see {output.name}", ["no results"]
    suite = ET.parse(results).getroot()
    suite = suite if suite.tag == "testsuite" else suite[0]
    count = {k: int(suite.get(k, 0)) for k in ("tests", "failures", "errors", "skipped")}
    bad = [(f"{case.get('classname', '').split('.')[-1]}::{case.get('name')}", (part.get("message") or part.tag).splitlines()[0][:220])
           for case in suite.iter("testcase") for part in case if part.tag in ("failure", "error")]
    passed = count["tests"] - count["failures"] - count["errors"] - count["skipped"]
    note = "" if code == (1 if bad else 0) else f", exit code {code & 0xFFFFFFFF:#x} although the results are complete"
    return f"{name:8} {passed} passed, {count['failures']} failed, {count['errors']} errors, {count['skipped']} skipped, {seconds:.0f} s{note}", gathered(bad)


def forgotten() -> list[str]:
    """The files that are in no group. They would never run, and nobody would notice."""
    return sorted({file.name for file in HERE.glob("test_*.py")} - {file for files in GROUPS.values() for file in files})


def main(names: list[str], at_once: int) -> int:
    limits.hold()           # for all groups together
    folder = Path(tempfile.mkdtemp(prefix="jarvis-results-"))
    chosen = [name for name in GROUPS if not names or name in names]
    waiting: list[str] = []
    lines: list[tuple[str, list[str]]] = []
    lock = threading.Lock()

    def work() -> None:
        while True:
            with lock:
                if not waiting:
                    return
                name = waiting.pop(0)
            result = run(name, folder)
            with lock:
                lines.append(result)
                print(result[0], flush=True)
                for each in result[1]:
                    print("   ", each, flush=True)

    for part in ([ALONE], [name for name in chosen if name != ALONE]):
        waiting += [name for name in part if name in chosen]
        workers = [threading.Thread(target=work) for _ in range(at_once)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
    print("everything pytest printed is in", folder)
    return 1 if any(bad for _, bad in lines) else 0


if __name__ == "__main__":
    names = [name for name in sys.argv[1:] if name != "--two"]
    unknown = set(names) - GROUPS.keys()
    if unknown:
        sys.exit(f"There are no groups called {', '.join(sorted(unknown))}. There are {', '.join(GROUPS)}.")
    if forgotten():
        sys.exit(f"These files are in no group, so add them to GROUPS: {', '.join(forgotten())}.")
    sys.exit(main(names, 2 if "--two" in sys.argv else 1))
