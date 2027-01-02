"""The owner's settings, which are edited by hand, and the few that the window changes."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Literal

from jarvis.store import SaveError, read_bytes, read_json, write_json
from jarvis.tongues import TONGUES

EFFORTS = ("low", "medium", "high", "xhigh", "max")
LOWEST_THRESHOLD, HIGHEST_THRESHOLD = 0.1, 0.9
LAST_SPEAKER = 108
SERVICES = ("auto", "built-in")
# "auto" is whichever language is spoken, "both" is Hindi and English.
LANGUAGES = ("auto", "both", *TONGUES)
# What Jarvis notes down for itself. The owner has never seen these names.
OWN_NOTES = ("model_before", "model_is_new", "model_auto")
LONGEST_NAME = 40
# A longer number in the name of a model is a date.
LONGEST_VERSION = 5


@dataclass(frozen=True)
class Settings:
    model: str = "claude-opus-5-6"
    effort: str = "medium"
    wake_threshold: float = 0.3
    voice_speaker: int = 95
    mic_on: bool = True
    voice_on: bool = True
    voice_service: str = "auto"
    voice_id: str = ""
    voice_name: str = ""
    voice_model: str = "eleven_flash_v2_5"
    language: str = "auto"
    keep_talks: bool = True
    morning_briefing: bool = True
    warnings: bool = True
    model_before: str = ""
    model_is_new: bool = False
    model_auto: bool = True


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fits(form: str) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and re.fullmatch(form, value) is not None


MODEL = r"claude-[a-z0-9.-]+"

ALLOWED: dict[str, Callable[[Any], bool]] = {
    "model": _fits(MODEL),
    "effort": lambda value: value in EFFORTS,
    "wake_threshold": lambda value: _is_number(value) and LOWEST_THRESHOLD <= value <= HIGHEST_THRESHOLD,
    "voice_speaker": lambda value: type(value) is int and 0 <= value <= LAST_SPEAKER,
    "mic_on": lambda value: isinstance(value, bool),
    "voice_on": lambda value: isinstance(value, bool),
    "voice_service": lambda value: value in SERVICES,
    "voice_id": _fits(r"[A-Za-z0-9_-]{0,64}"),
    "voice_name": lambda value: isinstance(value, str) and len(value) <= LONGEST_NAME,
    "voice_model": _fits(r"[a-z0-9_.-]{1,64}"),
    "language": lambda value: value in LANGUAGES,
    "keep_talks": lambda value: isinstance(value, bool),
    "morning_briefing": lambda value: isinstance(value, bool),
    "warnings": lambda value: isinstance(value, bool),
    "model_before": _fits(rf"({MODEL})?"),
    "model_is_new": lambda value: isinstance(value, bool),
    "model_auto": lambda value: isinstance(value, bool),
}

# Files that couldn't be opened at the start. Writing them now could undo what the owner has in them.
_locked: set[Path] = set()
# Two threads that change the file at the same time would undo each other's change.
_saving = threading.Lock()


def load_settings(path: Path) -> tuple[Settings, list[tuple[str, str]]]:
    """Returns the settings and what the owner should know about them, as (notice id, text)."""
    loaded = read_json(path, _parse, {})
    _locked.discard(path)
    notices = []
    if loaded.trouble == "damaged":
        notices.append(("file-settings", damaged_notice("settings", loaded.set_aside, "the standard settings")))
    if loaded.trouble == "locked":
        _locked.add(path)
        notices.append(("file-settings", locked_notice("settings")))
    elif not path.exists():
        try:
            write_json(path, asdict(Settings()))
        except SaveError as error:
            notices.append(("save", str(error)))
    settings, wrong = check_values(loaded.value)
    return settings, notices + wrong


def check_values(given: dict[str, Any]) -> tuple[Settings, list[tuple[str, str]]]:
    """Puts the standard in the place of each value that is missing or can't be used. A notice tells of the latter."""
    values, notices = {}, []
    for name, default in asdict(Settings()).items():
        value = given.get(name, default)
        if not ALLOWED[name](value):
            if name not in OWN_NOTES:
                shown = default if isinstance(default, str) else json.dumps(default)
                instead = f"Jarvis uses {shown} instead." if shown else "Jarvis picks one itself."
                notices.append((f"setting-{name}", rf"In data\settings.json, {name} isn't valid. {instead}"))
            value = default
        values[name] = value
    return Settings(**values), notices


def save_switch(path: Path, name: Literal["mic_on", "voice_on"], on: bool) -> None:
    save_values(path, {name: on})


def save_values(path: Path, values: dict[str, Any]) -> None:
    """Changes only these, in the file as it is now, so that the owner's edits stay."""
    if path in _locked:
        return
    with _saving:
        try:
            before = json.loads(read_bytes(path).decode("utf-8-sig"))
            if not isinstance(before, dict):
                raise ValueError
        except FileNotFoundError:
            before = asdict(Settings())
        except (ValueError, OSError):
            raise SaveError(
                r"Your choice couldn't be saved, because data\settings.json can't be read right now."
            ) from None
        write_json(path, before | values)


def lower_effort(effort: str, most: str) -> str:
    """effort, but no more than most. most: "" if there is no limit."""
    return min(effort, most, key=EFFORTS.index) if most else effort


def model_name(model: str) -> str:
    """What the owner reads: "claude-opus-5-6" is Opus 5.6. A date at the end says nothing to them."""
    line, *rest = model.removeprefix("claude-").split("-")
    numbers = [part for part in rest if part.isdigit() and len(part) <= LONGEST_VERSION]
    return " ".join([line.capitalize(), ".".join(numbers)]).strip()


def damaged_notice(what: str, new_name: str, instead: str) -> str:
    return f"The file with your {what} was damaged. Jarvis has set it aside as {new_name} and started with {instead}."


def locked_notice(what: str) -> str:
    return (
        f"The file with your {what} is in use by another program. Close that program and start Jarvis again. "
        "Until then, changes aren't saved."
    )


def _parse(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("settings.json has to hold an object")
    return {field.name: value[field.name] for field in fields(Settings) if field.name in value}
