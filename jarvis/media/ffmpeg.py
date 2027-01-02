"""ffmpeg, which does the work on videos and sound: where it is, what a file holds, and running it with its progress."""

from __future__ import annotations

import importlib.util
import re
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from jarvis import log
from jarvis.errors import ToolFailed
from jarvis.pc.child import child_environment, run_child

if TYPE_CHECKING:
    from collections.abc import Callable

    from jarvis.cancel import CancelToken
    from jarvis.paths import Paths
    from jarvis.pc.base import ChildResult

PACKAGE = "imageio_ffmpeg"
LOOK_SECONDS = 30.0
# A film in 4K needs that long on a small laptop. The owner can stop it at any time.
LONGEST_SECONDS = 2 * 3600.0
MEMORY = 3 * 1024**3
TRIAL = ["-f", "lavfi", "-i", "color=size=320x240:rate=25:duration=0.4", "-vf", "format=nv12"]

STREAM = re.compile(r"^  Stream #0:\d+[^:]*: (Video|Audio): (.*)$", re.MULTILINE)
DURATION = re.compile(r"^  Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", re.MULTILINE)
SIZE = re.compile(r"\b(\d{2,5})x(\d{2,5})\b")
SHAPE_OF_DOTS = re.compile(r"\[SAR (\d+):(\d+) ")
RATE = re.compile(r"([\d.]+)(k?) (?:fps|tbr)\b")
CODEC = re.compile(r"\w+")
FIRST_PACKET = re.compile(r"^0,\s*-?\d+,\s*(-?\d+),", re.MULTILINE)
TIME_BASE = re.compile(r"^#tb 0: (\d+)/(\d+)", re.MULTILINE)
TURNED = re.compile(r"rotation of (-?[\d.]+) degrees")
HDR = ("arib-std-b67", "smpte2084")
USUAL_RATE, HIGHEST_RATE = 30.0, 60.0
# A picture counts as a video of one frame.
SHORTEST_VIDEO = 0.1

MISSING = "The program that edits videos isn't there. Start setup.cmd again, which brings the package imageio-ffmpeg."
UNREADABLE = "{name} isn't a video, a sound or a picture that Jarvis can read, or it is damaged."
NOT_A_VIDEO = "{name} is a picture and not a video. edit_picture changes pictures."
FULL = "The disk is full, so nothing was made."
FAILED = "The video couldn't be made: {why}"
TOO_LONG = "That took longer than two hours, so it was stopped, and nothing was made."


@dataclass(frozen=True)
class Media:
    """What a file holds. width and height are as one sees it, already turned, and 0 when it has no picture."""

    path: Path
    seconds: float = 0.0
    width: int = 0
    height: int = 0
    rate: float = 0.0
    has_sound: bool = False
    is_hdr: bool = False
    # How the picture and the sound are written, such as h264 and aac
    codecs: tuple[str, ...] = field(default=(), compare=False)

    @property
    def has_picture(self) -> bool:
        return self.width > 0


class Ffmpeg:
    # Whether the graphics chip of this PC can write videos. That is found out with the first one.
    _has_chip: ClassVar[bool | None] = None

    def __init__(self, paths: Paths, token: CancelToken) -> None:
        self._paths = paths
        self._token = token

    def look(self, path: Path) -> Media:
        """Raises ToolFailed when there is nothing in it to work with."""
        found = read_about(path, self.run(["-i", str(path)], path.parent, LOOK_SECONDS).err)
        if not (found.has_picture or found.has_sound):
            raise ToolFailed(UNREADABLE.format(name=path.name))
        if not found.seconds:
            # What a web page has recorded doesn't say how long it is. Reading it once tells, and is quick.
            done = [0.0]
            with suppress(MakeFailed):
                self.make(["-i", str(path), "-c", "copy", "-f", "null", "-"], path.parent, done.append)
            found = replace(found, seconds=max(done))
        if found.seconds < SHORTEST_VIDEO:
            raise ToolFailed(NOT_A_VIDEO.format(name=path.name))
        return found

    def lead(self, path: Path, start: float) -> float | None:
        """How many seconds before this moment the last whole picture is. Only there can a copy begin. None: unknown."""
        args = ["-ss", f"{start:.3f}", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-frames:v", "1"]
        told = self.run([*args, "-avoid_negative_ts", "disabled", "-f", "framecrc", "-"], path.parent, LOOK_SECONDS).out
        base, first = TIME_BASE.search(told), FIRST_PACKET.search(told)
        return max(-int(first[1]) * int(base[1]) / int(base[2]), 0.0) if base and first else None

    def make_video(self, args: list[str], codec: Codec, folder: Path, hear: Callable[[float], None]) -> None:
        """With the graphics chip if it can, which leaves the processor to the owner, and otherwise without it."""
        if Ffmpeg._has_chip is None:
            trial = self.run([*TRIAL, *codec.chip, "-f", "null", "-"], folder, LOOK_SECONDS)
            Ffmpeg._has_chip = trial.code == 0
            log.event("video", chip=Ffmpeg._has_chip)
        if Ffmpeg._has_chip:
            try:
                self.make([*args, *codec.chip, codec.result], folder, hear)
                return
            except MakeFailed as failed:
                if failed.is_final:
                    raise
                Ffmpeg._has_chip = False
        self.make([*args, *codec.plain, codec.result], folder, hear)

    def make(self, args: list[str], folder: Path, hear: Callable[[float], None] | None = None) -> None:
        """hear is told again and again how many seconds of the result are done. Raises MakeFailed."""

        def read(text: str) -> None:
            if hear and (done := re.findall(r"out_time_us=(\d+)", text)):
                hear(int(done[-1]) / 1e6)

        args = ["-nostats", "-progress", "pipe:1", "-stats_period", "0.5", *args]
        result = self.run(args, folder, LONGEST_SECONDS, read)
        if result.timed_out:
            raise ToolFailed(TOO_LONG)
        if result.code:
            raise MakeFailed(result.err)

    def run(
        self, args: list[str], folder: Path, seconds: float, hear: Callable[[str], None] | None = None
    ) -> ChildResult:
        return run_child(
            [str(find()), "-hide_banner", "-nostdin", "-y", *args],
            folder,
            # Its fonts and drivers are the real ones of this PC, also in a dry run.
            child_environment(self._paths, dry_run=False),
            seconds,
            self._token,
            leaves_nothing=True,
            memory=MEMORY,
            hear=hear,
            gives_way=True,
        )


@dataclass(frozen=True)
class Codec:
    """How the result is written: with the graphics chip, and without it. result: the name of the file."""

    chip: list[str]
    plain: list[str]
    result: str


class MakeFailed(Exception):
    """ffmpeg has given up. The text is all that it has written."""

    @property
    def is_final(self) -> bool:
        """Whether another way wouldn't work any better."""
        return "No space left on device" in str(self)

    def told(self) -> str:
        """In one sentence for the owner."""
        text = str(self)
        if self.is_final:
            return FULL
        lines = [line.strip() for line in text.splitlines() if re.search(r"error|invalid|failed|unable", line, re.I)]
        return FAILED.format(why=re.sub(r"\[[^\]]*@ [^\]]*\] ?", "", lines[-1])[:200] if lines else "ffmpeg gave up.")


def find() -> Path:
    """The ffmpeg that the package imageio-ffmpeg brings with it."""
    package = importlib.util.find_spec(PACKAGE)
    places = package.submodule_search_locations if package else []
    found = next((exe for place in places or [] for exe in Path(place).glob("binaries/ffmpeg*.exe")), None)
    if found is None:
        raise ToolFailed(MISSING)
    return found


def read_about(path: Path, told: str) -> Media:
    """From what ffmpeg writes about a file. Titles and comments in the file are further in, so they don't count."""
    length = DURATION.search(told)
    seconds = int(length[1]) * 3600 + int(length[2]) * 60 + float(length[3]) if length else 0.0
    streams = list(STREAM.finditer(told))
    sounds = [CODEC.match(one[2])[0] for one in streams if one[1] == "Audio" and CODEC.match(one[2])]
    has_sound = any(one[1] == "Audio" for one in streams)
    for place, one in enumerate(streams):
        size = SIZE.search(one[2])
        # The cover of a song is a picture too.
        if one[1] != "Video" or not size or "attached pic" in one[2]:
            continue
        width, height = int(size[1]), int(size[2])
        if dots := SHAPE_OF_DOTS.search(one[2]):
            width = round(width * int(dots[1]) / max(int(dots[2]), 1))
        until = streams[place + 1].start() if place + 1 < len(streams) else len(told)
        turned = TURNED.search(told, one.end(), until)
        if turned and round(float(turned[1])) % 180:
            width, height = height, width
        rate = RATE.search(one[2])
        frames = float(rate[1]) * (1000 if rate[2] else 1) if rate else USUAL_RATE
        frames = frames if 1 <= frames <= HIGHEST_RATE else min(max(frames, 1.0), HIGHEST_RATE)
        codecs = (one[2].split()[0].rstrip(","), *sounds[:1])
        return Media(path, seconds, width, height, frames, has_sound, any(kind in one[2] for kind in HDR), codecs)
    return Media(path, seconds, has_sound=has_sound, codecs=tuple(sounds[:1]))
