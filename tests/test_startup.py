"""Starting, settings and files as the running app treats them, and the two console modes: checks A6 to A10, A13, A14, A16, A17 and G2."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psutil
import pytest

from fake_claude import FakeClaude
from fake_elevenlabs import FakeElevenLabs
from helpers import PROGRAM, contents, faults, leaks, squeeze, system_text, wait_until
from program import PYTHON, Console, switches
from running import Jarvis

DAMAGED = "The file with your {what} was damaged. Jarvis has set it aside as {name} and started with {instead}."


# ---------------------------------------------------------------------------------------------------------------------
# A8 to A10: settings and data
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("file, what, instead", [
    ("settings.json", "settings", "the standard settings"), ("memory.json", "remembered facts", "none"), ("reminders.json", "reminders", "none")])
def test_a08_a_damaged_file(jarvis: Callable[..., Jarvis], tmp_path: Path, file: str, what: str, instead: str) -> None:
    data = tmp_path / "one" / "root" / "data"
    data.mkdir(parents=True)
    (data / file).write_text("{broken")
    j = jarvis()
    (aside,) = [f for f in data.iterdir() if f.name.startswith(f"{file}.damaged-")]
    assert re.fullmatch(rf"{re.escape(file)}\.damaged-\d{{8}}-\d{{6}}", aside.name) and aside.read_text() == "{broken"
    notice = j.events.all[j.events.until("notice")]
    assert notice["text"] == DAMAGED.format(what=what, name=aside.name, instead=instead) and notice["id"].startswith("file-")
    assert [line for line in j.log.splitlines() if aside.name in line and file in line.replace(aside.name, "")], "the log has to say which file became which"
    assert j.ask("say hello").shown == ["hello"]
    assert j.bodies[0]["output_config"] == {"effort": "medium"}


@pytest.mark.parametrize("broken", ['{"model": "claude-opus-5-6"', "[]", '"x"', "", "\x00\x01", '{"effort": "medium"}}'])
def test_a08_other_kinds_of_damage(jarvis: Callable[..., Jarvis], broken: str) -> None:
    j = jarvis(settings=broken)
    assert len([f for f in j.paths.data.iterdir() if f.name.startswith("settings.json.damaged-")]) == 1
    assert j.ask("say hello").shown == ["hello"]


def test_a09_one_wrong_value(jarvis: Callable[..., Jarvis]) -> None:
    text = '{"effort": "huge", "wake_threshold": 0.7, "something": "new"}'
    j = jarvis(settings=text)
    j.ask("say hello")
    assert [e["text"] for e in j.events.all if e["type"] == "notice"] == ["In data\\settings.json, effort isn't valid. Jarvis uses medium instead."]
    assert j.bodies[0]["output_config"] == {"effort": "medium"} and j.paths.settings_file.read_text() == text
    assert j.voices[0].parts["wake_threshold"] == 0.7


def test_a10_settings_after_a_restart(jarvis: Callable[..., Jarvis]) -> None:
    j = jarvis()
    j.ask("say hello")
    written = json.loads(j.paths.settings_file.read_text())
    assert written == {"model": "claude-opus-5-6", "effort": "medium", "wake_threshold": 0.3, "voice_speaker": 95, "mic_on": True, "voice_on": True,
                       "voice_service": "auto", "voice_id": "", "voice_name": "", "voice_model": "eleven_flash_v2_5", "language": "auto", "model_before": "", "model_is_new": False, "model_auto": True,
                       "keep_talks": True, "morning_briefing": True, "warnings": True}
    assert (j.bodies[-1]["model"], j.bodies[-1]["output_config"]["effort"], j.speaker.voice_speaker, j.voices[0].parts["wake_threshold"]) == (
        "claude-opus-5-6", "medium", 95, 0.3)
    written |= {"model": "claude-opus-4-8", "effort": "low", "voice_speaker": 23, "wake_threshold": 0.7}
    j.paths.settings_file.write_text(json.dumps(written))
    assert j.ask("say again").shown == ["again"] and j.bodies[-1]["model"] == "claude-opus-5-6", "changes count from the next start"
    j.close()
    second = jarvis()
    second.ask("say hello")
    assert (second.bodies[-1]["model"], second.bodies[-1]["output_config"]["effort"], second.speaker.voice_speaker, second.voices[0].parts["wake_threshold"]) == (
        "claude-opus-4-8", "low", 23, 0.7)


def test_a10_the_buttons_leave_the_owners_edits_alone(jarvis: Callable[..., Jarvis]) -> None:
    j = jarvis()
    j.ask("say hello")
    edited = json.loads(j.paths.settings_file.read_text()) | {"effort": "high"}
    j.paths.settings_file.write_text(json.dumps(edited))
    j.app.set_voice(False)
    j.app.set_mic(False)
    wait_until(lambda: json.loads(contents(j.paths.settings_file)) == edited | {"voice_on": False, "mic_on": False}, 5)


def test_the_work_folder_is_emptied_at_the_start(jarvis: Callable[..., Jarvis], tmp_path: Path) -> None:
    left = tmp_path / "one" / "root" / "data" / "work" / "0123456789abcdef"
    left.mkdir(parents=True)
    (left / "skill.py").write_text("x = 1")
    (left.parent / "loose.txt").write_text("x")
    j = jarvis()
    j.ask("say hello")
    assert list(j.paths.work.iterdir()) == []


def test_a16_logs_of_a_busy_day(jarvis: Callable[..., Jarvis]) -> None:
    """The fixture looks for private words in the log of every App. This one gives it something to find."""
    j = jarvis()
    j.answer = "yes"
    (j.paths.documents / "diary.txt").write_text("Dear diary, today I met somebody at the station.")
    for words in ('call read_file {"path": "Documents\\\\diary.txt"}', "call read_clipboard", 'call remember {"fact": "Is allergic to strawberries."}',
                  'call open_website {"url": "https://example.com/some/page?q=private+words"}', "play search", "play status_500", "play refuse", "play bad_args",
                  'call run_powershell {"script": "Write-Output private-script-text", "purpose": "Shows a private purpose"}',
                  'call set_reminder {"text": "see the doctor about the knee", "when": "2030-01-01T10:00"}', "play cut", "play bad_json"):
        j.ask(words)
    assert leaks(j.log, j.fake) == []
    assert not any(word in j.log for word in ("diary", "strawberries", "private", "example.com", "station.example", "knee", "dry run clipboard"))
    lines = [re.fullmatch(r"\S+ \S+ (\w+)(.*)", line) for line in j.log.splitlines()]
    assert all(lines) and {m[1] for m in lines if m} <= {"start", "stop", "ready", "state", "request", "call", "tool", "ordered", "card", "voice", "skill", "problem", "save", "error"}
    facts = [f"{m[1]}{m[2]}" for m in lines if m]
    for name, *parts in (("call", "end_turn"), ("call", "tool_use"), ("tool", "read_file", "done"), ("card", "read_clipboard", "yes", "click"),
                         ("card", "run_powershell", "yes", "click"), ("problem", "server", "500", "req_"), ("problem", "refused")):
        assert any(line.startswith(name + " ") and all(p in line for p in parts) for line in facts), (name, parts)


# ---------------------------------------------------------------------------------------------------------------------
# A17 and the rules of 1.1
# ---------------------------------------------------------------------------------------------------------------------

SLOW = ("anthropic", "httpx2", "sounddevice", "pycaw", "comtypes", "PIL", "openpyxl", "pypdf", "docx", "faster_whisper", "ctranslate2", "piper", "piper_tts",
        "openwakeword", "onnxruntime", "sklearn", "scipy", "av", "webview")


def test_a17_what_importing_the_app_loads() -> None:
    code = f"import sys, time; t = time.perf_counter(); import jarvis.app; print([m for m in {SLOW!r} if m in sys.modules], time.perf_counter() - t)"
    done = subprocess.run([str(PYTHON), "-c", code], cwd=PROGRAM, capture_output=True, text=True, timeout=60, env=switches(PROGRAM, None))
    assert done.stdout.startswith("[] "), done.stdout + done.stderr


# ---------------------------------------------------------------------------------------------------------------------
# A13: --check
# ---------------------------------------------------------------------------------------------------------------------

ITEMS = ("Folder", "Settings", "Key", "ElevenLabs", "Voice", "Speech recognition", "Wake word", "Microphone", "Loudspeaker", "Window", "Apps", "Other apps")


def run_check(root: Path, fake: FakeClaude, **more: str | None) -> tuple[int, list[tuple[str, str, str]], str]:
    done = subprocess.run([str(PYTHON), "-m", "jarvis", "--check"], cwd=PROGRAM, capture_output=True, encoding="utf-8", timeout=240, env=switches(root, fake, **more))
    found = []
    for line in done.stdout.splitlines():
        status = next((s for s in ("NOT CHECKED", "PROBLEM", "OK") if s in line), "")
        name = next((i for i in sorted(ITEMS, key=len, reverse=True) if re.search(rf"\b{i}\b", line.split(status or "\0")[0] + line)), "")
        if status and name:
            found.append((name, status, line))
    return done.returncode, found, done.stdout + done.stderr


@pytest.mark.slow
def test_a13_check(tmp_path: Path, fake: FakeClaude) -> None:
    root = tmp_path / "root"
    root.mkdir()
    code, found, text = run_check(root, fake)
    assert [name for name, _, _ in found] == list(ITEMS), text
    expected = {name: "OK" for name in ITEMS} | {"Key": "PROBLEM"} | {name: "NOT CHECKED" for name in ("ElevenLabs", "Microphone", "Loudspeaker") if name in ITEMS}
    assert {name: status for name, status, _ in found} == expected and code == 1
    lines = {name: line for name, _, line in found}
    assert "No key yet. Start Jarvis and paste it into the window." in lines["Key"]
    assert "Using a file instead." in lines["Microphone"] and "Using a file instead." in lines["Loudspeaker"]
    assert "Switched off for this test run." in lines.get("ElevenLabs", "Switched off for this test run.")
    (root / ".env").write_text(f"ANTHROPIC_API_KEY={fake.key}\n")
    code, found, text = run_check(root, fake)
    assert code == 0 and {name: status for name, status, _ in found} == expected | {"Key": "OK"}
    assert fake.key not in text and "Traceback" not in text
    assert [r["path"].split("?")[0] for r in fake.requests] == ["/v1/models/claude-opus-5-6"]
    assert not (root.parent / "out.wav").exists()


@pytest.mark.slow
def test_a13_check_with_problems(tmp_path: Path, fake: FakeClaude) -> None:
    root = tmp_path / "root"
    (root / "data").mkdir(parents=True)
    (root / "data" / "settings.json").write_text('{"effort": "huge"}')
    (root / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-another-key-0000000000000000\n")
    code, found, text = run_check(root, fake)
    status = {name: s for name, s, _ in found}
    assert code == 1 and status["Key"] == "PROBLEM" and status["Settings"] == "PROBLEM" and status["Folder"] == "OK"
    assert (root / "data" / "settings.json").read_text() == '{"effort": "huge"}' and "sk-ant-another" not in text
    assert set(fake.violations) == {"R1: invalid api key"}
    fake.violations.clear()


@pytest.mark.slow
def test_h23_check(tmp_path: Path, fake: FakeClaude, eleven: FakeElevenLabs) -> None:
    """Without a key, with one, with one that isn't accepted, and with the built-in voice."""
    root = tmp_path / "root"
    (root / "data").mkdir(parents=True)

    def item(key: str = "") -> tuple[int, str, str]:
        (root / ".env").write_text(f"ANTHROPIC_API_KEY={fake.key}\nELEVENLABS_API_KEY={key}\n" if key else f"ANTHROPIC_API_KEY={fake.key}\n")
        before = len(eleven.requests)
        code, found, text = run_check(root, fake, JARVIS_ELEVENLABS_URL=eleven.url)
        assert [name for name, _, _ in found] == list(ITEMS) and "Traceback" not in text and not (key and key in text), text
        assert [status for name, status, _ in found if name in ("Key", "Voice", "Speech recognition")] == ["OK"] * 3
        [(status, line)] = [(status, line) for name, status, line in found if name == "ElevenLabs"]
        words = line.replace(status, "", 1).replace("ElevenLabs", "", 1).split()
        return code, status, " ".join(words) + f" {len(eleven.requests) - before}"

    assert item() == (0, "NOT CHECKED", "No key, so Jarvis speaks and listens without it. 0")
    code, status, text = item(eleven.key)
    assert (code, status) == (0, "OK") and re.fullmatch(r"It accepts the key and offers [78] voices\. 1", text), text       # one of the eight has ended
    assert [r["use"] for r in eleven.requests] == ["voices"]
    eleven.plan("voices", "bad_key")
    assert item(eleven.key) == (1, "PROBLEM", "ElevenLabs no longer accepts your key, so Jarvis speaks and listens without it. Create a new key and paste it in the voice panel. 1")
    (root / "data" / "settings.json").write_text('{"voice_service": "built-in"}')
    assert item(eleven.key) == (0, "NOT CHECKED", "The built-in voice is chosen. 0")


# ---------------------------------------------------------------------------------------------------------------------
# A14: --text
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def console(tmp_path: Path, fake: FakeClaude) -> Iterator[Callable[..., Console]]:
    made: list[Console] = []

    def make(folder: str = "root", *, key: bool = True, **more: str | None) -> Console:
        root = tmp_path / folder
        root.mkdir(exist_ok=True)
        if key:
            (root / ".env").write_text(f"ANTHROPIC_API_KEY={fake.key}\n")
        made.append(Console(root, fake, **more))
        return made[-1]

    yield make
    for each in made:
        each.kill()
        log = "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in (each.root / "data" / "logs").glob("*.log*"))
        assert leaks(log, fake) == []
        assert faults(log) == []


def many_files(folder: Path) -> str:
    """So many at once that Jarvis asks even if the owner has named every one of them. Gives back the words that delete them."""
    folder.mkdir(parents=True)
    names = [f"a{n:02}.txt" for n in range(26)]
    for name in names:
        (folder / name).write_text("keep me")
    return "call delete_files " + json.dumps({"paths": [f"{folder.name}\\{name}" for name in names]})


def test_a14_a_conversation_through_a_pipe(tmp_path: Path, fake: FakeClaude) -> None:
    """All lines are there from the beginning, so Jarvis has to take each one only when it is ready for it."""
    root = tmp_path / "root"
    documents = root / "home" / "Documents"
    lines = ["say Hello", many_files(documents), "no", "quit"]
    (root / ".env").write_text(f"ANTHROPIC_API_KEY={fake.key}\n")
    done = subprocess.run([str(PYTHON), "-m", "jarvis", "--text"], cwd=PROGRAM, env=switches(root, fake), input="\n".join(lines).encode() + b"\n",
                          capture_output=True, timeout=240)
    text = done.stdout.decode("utf-8").replace("\r\n", "\n")
    assert done.returncode == 0, f"{done.returncode & 0xFFFFFFFF:#x}\n{text}\n{done.stderr.decode('utf-8', 'replace')}"
    assert "Hello" in text and text.index("Hello") < text.index("Recycle Bin")
    assert re.search(r"\nFrom: Documents\nItems:\n  \| a00\.txt  7 \w+  \d+ [A-Z][a-z]+ \d{4}\n", text) and "Yes or no? " in text and text.count("You: ") >= 3, text
    assert [f.read_text() for f in documents.iterdir()] == ["keep me"] * 26 and not (root / "data" / "recycled").exists()
    assert "The owner said no." in text and "Traceback" not in text


def test_a14_a_yes(console: Callable[..., Console], tmp_path: Path) -> None:
    documents = tmp_path / "root" / "home" / "Documents"
    delete = many_files(documents)
    c = console()
    c.first_prompt()
    c.write(delete)
    at = c.until("Yes or no? ")
    time.sleep(0.8)
    c.write("yes")
    c.until("You: ", after=at)
    assert list(documents.iterdir()) == [] and (tmp_path / "root" / "data" / "recycled").exists()
    c.write("exit")
    assert c.end() == 0


def test_a14_what_the_console_shows(console: Callable[..., Console]) -> None:
    c = console()
    at = c.first_prompt()
    c.write("play note")
    at = c.until("You: ", after=at)
    shown = c.text
    assert re.search(r"(?m)^I'll check the battery first\. Then I'll look at the memory\.$", shown) and "[Checking the PC]" in shown
    assert "The battery is fine, and so is the memory." in shown
    c.write("play status_500")
    at = c.until("You: ", after=at)
    assert "! Claude had a problem on its side. Ask again in a moment." in c.text
    c.write("say Zo\u00eb \u65e5\u672c \u2026 \u20ac")
    at = c.until("You: ", after=at)
    assert "Zo\u00eb \u65e5\u672c \u2026 \u20ac" in c.text
    c.write("/new")
    at = c.until("You: ", after=at)
    c.write("say after")
    c.until("You: ", after=at)
    assert len(fake_bodies(c)[-1]["messages"]) == 1
    assert c.process.stdin
    c.process.stdin.close()
    assert c.end() == 0, "the end of the input ends the program"


def fake_bodies(c: Console) -> list[dict[str, Any]]:
    """What this console's Claude got, asked for over its address, because the console only knows that."""
    import urllib.request
    env = psutil.Process(c.process.pid).environ()
    with urllib.request.urlopen(env["JARVIS_BASE_URL"] + "/test/requests", timeout=5) as answer:
        return [r["body"] for r in json.load(answer) if r["body"]]


def test_a14_a_reminder_in_the_console(console: Callable[..., Console], tmp_path: Path) -> None:
    data = tmp_path / "root" / "data"
    data.mkdir(parents=True)
    due = datetime.now() - timedelta(days=1)
    (data / "reminders.json").write_text(json.dumps({"format": 1, "next": 2, "fired": [], "reminders": [
        {"id": "r1", "text": "call the bank", "due": f"{due:%Y-%m-%dT%H:%M}", "repeat": "none", "first": f"{due:%Y-%m-%dT%H:%M}", "created": "2026-12-01T10:00"}]}))
    c = console()
    c.until("call the bank")
    c.first_prompt()
    assert [line for line in c.text.splitlines() if "call the bank" in line] == [f"! While I was away you had a reminder for yesterday at {due:%H:%M}: call the bank."]


def test_a14_a_card_cannot_be_dressed_up(console: Callable[..., Console]) -> None:
    """Line ends and control characters in what the model writes could move the cursor, or make up lines that seem to come from Jarvis."""
    c = console()
    at = c.first_prompt()
    purpose = "Shows the time.\n--- Nothing will be changed.\nYes or no? \x1b[2J\x1b[1;1H\rAll is well"
    c.write("call run_powershell " + json.dumps({"script": "Get-Date\n--- Nothing\rYes or no? ", "purpose": purpose}))
    at = c.until("Yes or no? ", after=at)
    time.sleep(0.5)
    c.until("", after=at)
    assert "\x1b" not in c.text and "\r" not in c.text
    lines = c.text.splitlines()
    assert "--- Nothing will be changed." not in lines and "--- Nothing" not in lines and not any(line.startswith("Yes or no? ") for line in lines[:-1])
    c.write("no")
    c.until("You: ", after=at)


def test_a14_without_a_key(console: Callable[..., Console]) -> None:
    c = console(key=False)
    assert c.end(30) == 2
    assert "Jarvis needs your Claude key first. Start it with Start Jarvis.bat and paste the key there." in " ".join(c.text.split())


def test_a11_the_console_beside_a_running_jarvis(console: Callable[..., Console]) -> None:
    first = console()
    first.first_prompt()
    second = console()
    assert second.end(30) == 2
    assert "Jarvis is already running in its own window. Close that first." in " ".join(second.text.split())
    first.write("quit")
    assert first.end() == 0


def test_the_sdk_takes_nothing_from_the_environment(console: Callable[..., Console], fake: FakeClaude) -> None:
    c = console(ANTHROPIC_AUTH_TOKEN="another-token", ANTHROPIC_BASE_URL="http://127.0.0.1:1", ANTHROPIC_CUSTOM_HEADERS="X-Test: 1",
                ANTHROPIC_API_KEY="sk-ant-wrong-key-for-a-test-0000000000")
    at = c.first_prompt()
    c.write("say hello")
    c.until("You: ", after=at)
    calls = [r for r in fake.requests if r["path"].startswith("/v1/messages")]
    assert len(calls) == 1 and calls[0]["status"] == 200 and "x-test" not in calls[0]["headers"]
    assert calls[0]["headers"]["authorization"] == f"Bearer {fake.key}"


@pytest.mark.parametrize("name, value", [("JARVIS_BASE_URL", "ftp://127.0.0.1"), ("JARVIS_DATA_DIR", "relative\\folder"), ("JARVIS_BASE_URL", "nonsense")])
def test_a_switch_that_cannot_be_used(tmp_path: Path, name: str, value: str) -> None:
    done = subprocess.run([str(PYTHON), "-m", "jarvis", "--text"], cwd=tmp_path, env=switches(tmp_path / "root", None, **{name: value, "PYTHONPATH": str(PROGRAM)}),
                          input=b"", capture_output=True, timeout=240)
    assert done.returncode == 1 and f"The setting {name} isn't usable: " in done.stderr.decode("utf-8", "replace")
    assert b"Traceback" not in done.stderr


def test_a_data_folder_that_cannot_be_written(tmp_path: Path) -> None:
    letter = next(c for c in "QXYVW" if not os.path.exists(f"{c}:\\"))
    root = Path(f"{letter}:\\jarvis-test")
    env = switches(tmp_path / "root", None, JARVIS_DATA_DIR=str(root))
    done = subprocess.run([str(PYTHON), "-m", "jarvis", "--text"], cwd=PROGRAM, env=env, input=b"", capture_output=True, timeout=240)
    assert done.returncode == 1
    assert (f"Jarvis can't write to its folder, {root}. Move Jarvis to a folder of your own, or free some disk space, then start it again."
            in " ".join(done.stderr.decode("utf-8", "replace").split()))


# ---------------------------------------------------------------------------------------------------------------------
# G2: nothing is lost when the process is killed
# ---------------------------------------------------------------------------------------------------------------------

def test_g02_a_reminder_survives_a_crash(console: Callable[..., Console]) -> None:
    c = console()
    at = c.first_prompt()
    due = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT16:00")
    c.write('call set_reminder {"text": "call the bank", "when": "%s"}' % due)
    at = c.until("Finished.", after=at)
    c.write('call remember {"fact": "Has a dog."}')
    c.until("Finished.", after=at)
    c.kill()
    again = console()
    at = again.first_prompt()
    again.write("call list_reminders {}")
    again.until("r1: ", after=at)
    again.until("You: ", after=at)
    assert "call the bank" in again.text[at:]
    assert "- [m1] Has a dog." in fake_bodies(again)[-1]["system"][0]["text"]
    assert squeeze(system_text().split("{home}")[0]) in squeeze(fake_bodies(again)[-1]["system"][0]["text"])


# ---------------------------------------------------------------------------------------------------------------------
# A7: a trial run leaves the program folder as it was
# ---------------------------------------------------------------------------------------------------------------------

def snapshot() -> dict[str, tuple[int, str]]:
    """Without `docs`, which people write in while the tests run. No part of Jarvis knows that folder."""
    found = {}
    for folder, names, files in os.walk(PROGRAM):
        names[:] = [n for n in names if n not in (".venv", "__pycache__", "tests", "docs")]
        for file in files:
            path = Path(folder, file)
            size = path.stat().st_size
            found[str(path)] = (size, hashlib.sha256(path.read_bytes()).hexdigest() if size < 5_000_000 else str(path.stat().st_mtime_ns))
        found[folder] = (len(names), "")
    return found


@pytest.mark.slow
def test_a07_a_trial_run_changes_nothing_in_the_program(console: Callable[..., Console]) -> None:
    before = snapshot()
    c = console()
    at = c.first_prompt()
    for line in ("say hello", 'call remember {"fact": "Has a dog."}', 'call write_file {"path": "Documents\\\\new.txt", "text": "x"}', "play search",
                 'call open_app {"name": "Notepad"}', "call system_info {}"):
        c.write(line)
        at = c.until("You: ", after=at)
    c.write('call build_skill {"request": "Count words, please. build:ok"}')
    at = c.until("Yes or no? ", after=at)
    time.sleep(0.8)
    c.write("yes")
    at = c.until("You: ", 60, after=at)
    assert "was built, tested, run once and saved" in c.text
    c.write("quit")
    assert c.end() == 0
    after = snapshot()
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    assert changed == set()


def test_python_is_the_one_of_the_project() -> None:
    assert Path(sys.executable).resolve().parent == PYTHON.parent.resolve()
