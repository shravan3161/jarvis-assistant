"""Changing videos, sound and pictures. How that is done is in jarvis\\media."""

from __future__ import annotations

import itertools
import re
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from jarvis import log
from jarvis.brain.tool import tool
from jarvis.errors import ToolFailed
from jarvis.media import EDITED
from jarvis.media.captions import Caption as Written
from jarvis.media.ffmpeg import Codec, Ffmpeg, MakeFailed
from jarvis.media.picture import KINDS, Changes, area_of, change
from jarvis.media.times import clock, seconds_of, what_stays
from jarvis.media.video import Part, Wishes, copying, is_near_enough, is_plain_cut, plan
from jarvis.pc.child import work_folder
from jarvis.safety.files import judge_make, judge_open, judge_read, resolve
from jarvis.safety.levels import ALLOWED, Level
from jarvis.tools.apps import open_path
from jarvis.tools.paths import check_again, explaining, must_be_file, must_exist, not_blocked, size_text

if TYPE_CHECKING:
    from collections.abc import Callable

    from jarvis.media.ffmpeg import Media
    from jarvis.media.video import Recipe
    from jarvis.tools.registry import Services

Turn = Literal["no", "right", "left", "upside_down", "mirror"]
Shape = Literal["same", "9:16", "1:1", "4:5", "16:9"]
Look = Literal["black_and_white", "brighter", "darker", "more_contrast", "more_colour"]
PictureLook = Literal[
    "black_and_white", "brighter", "darker", "more_contrast", "more_colour", "sharper", "blurred"
]


class Text(TypedDict):
    text: str
    place: Literal["top", "middle", "bottom"]
    size: Literal["small", "normal", "large"]
    colour: Literal["white", "black", "yellow", "red", "green", "blue", "pink", "orange"]
    start: str
    end: str


class PictureText(TypedDict):
    text: str
    place: Literal["top", "middle", "bottom"]
    size: Literal["small", "normal", "large"]
    colour: Literal["white", "black", "yellow", "red", "green", "blue", "pink", "orange"]


SLOWEST, FASTEST = 0.1, 20.0
LOUDEST = 400
LONGEST_GIF = 30.0
MOST_VIDEOS, MOST_TEXTS = 30, 40
# So much of a video is held in memory at once while it is turned round.
BACKWARDS_BYTES = 400_000_000
SHORTEST_PIECE, LONGEST_PIECE = 0.5, 10.0
# Of all the work on a video that is played backwards
TURNING_SHARE = 0.6
ENDINGS = {"video": ".mp4", "mp3": ".mp3", "gif": ".gif", "picture": ".jpg"}
MAKING = {
    "video": "Making the video", "mp3": "Making the sound file", "gif": "Making the moving picture",
    "picture": "Taking the still",
}
SHOWS_EVERY = 1.0

H264 = Codec(
    ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "21"],
    ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"],
    "result.mp4",
)
SOUND = ["-c:a", "aac", "-b:a", "160k"]
SMALL_SOUND = ["-c:a", "aac", "-b:a", "96k"]
# Nothing about where and with which phone it was filmed goes into the new file.
BARE = ["-map_metadata", "-1", "-map_chapters", "-1"]
# A copy takes the notes beside the picture and the sound along as well, if nobody says otherwise.
BARE_COPY = [*BARE, "-map_metadata:s", "-1"]
# A copy that is longer or shorter than it should be by more than this has gone wrong.
COPY_IS_OFF = 0.5
# Less than this nobody notices.
SEEN_LEAD = 0.2

NO_PICTURE = "{name} is a sound file. Only its length, speed and loudness can be changed, or music put under it."
NO_SOUND = "{name} has no sound, so there is none to take out."
NOT_MUSIC = "{name} has no sound in it."
NOT_FILM = "{name} has no picture, so it can't follow a video."
SPEED = f"The speed can be from {SLOWEST:g} to {FASTEST:g}."
TOO_MANY = "That is more than fits into one video at a time."
LONG_GIF = f"A moving picture can be {LONGEST_GIF:g} seconds long at most. Keep a shorter part, or make it faster."
NEVER_SEEN = 'The text "{text}" would never be seen: the new video is only {length} long. Its times are those of that.'
NOTHING_TO_DO = "Nothing was asked to be changed."
MADE = "Made {path} ({about}){opened}. The original is as it was."
BEGINS_EARLY = (
    " It was cut without loss, which can only begin at certain pictures, so it begins {lead:.1f} s before the moment that "
    "was asked for. Tell the owner so in a few words. If they want it to the very moment, call this again for the original with exact."
)
GOES_ON = (
    "This is a long one and still being made. It goes on by itself: the new file, with (edited) in its name, comes "
    "next to the original and opens when it is ready, and the owner is told then. Don't call this again for it. "
    "stop_video ends it."
)
STOPPED = "Stopped. No new file was made, and the original is as it was."
NOT_MAKING = "No video is being made."

numbers = itertools.count(1)


def tools(s: Services) -> list[Any]:
    @tool
    def edit_video(
        file: str,
        keep: str = "",
        remove: str = "",
        join: list[str] = [],
        speed: float = 1,
        backwards: bool = False,
        volume: int = 100,
        music: str = "",
        music_volume: int = 0,
        turn: Turn = "no",
        shape: Shape = "same",
        whole: bool = False,
        size: Literal["same", "whatsapp", "1080p", "720p", "480p"] = "same",
        looks: list[Look] = [],
        texts: list[Text] = [],
        fade: Literal["no", "in", "out", "both"] = "no",
        make: Literal["video", "mp3", "gif", "picture"] = "video",
        exact: bool = False,
    ) -> str:
        """Change a video or a sound file on this PC: cut, join, speed, sound, music, shape, text and more, all in one call. The original stays as it is. The result is a new file beside it, which opens by itself.

        Args:
            file: The full path. What somebody sent on WhatsApp has to be fetched with get_whatsapp_file first.
            keep: The part that stays, in the times of the original: "0:10-0:45", "first 30", "last 10", or several with commas. Empty is all of it.
            remove: The part to cut out, written the same way. "first 10" cuts off the first ten seconds.
            join: Paths of more videos that follow it, in this order.
            speed: 2 is twice as fast, 0.5 half as fast.
            backwards: true plays it from its end to its beginning.
            volume: How loud its own sound is, in percent. 0 mutes it.
            music: Path of a sound file to put under it. With volume 0 it replaces the sound.
            music_volume: In percent. 0 picks what fits.
            turn: Turns the picture to the right or left, or mirrors it.
            shape: Cuts the picture to this shape, such as 9:16 for a status or a reel.
            whole: With shape, cut nothing off, but fill up the edges.
            size: whatsapp makes the file small enough to send. The others limit the longer side.
            looks: Changes to the colours.
            texts: What is written on it, in any language. start and end are times of the finished video; empty is from its beginning and to its end.
            fade: In from black, out to black, or both, and the sound with it.
            make: mp3 is only the sound, gif a short moving picture, picture a still of the moment in keep.
            exact: A plain cut takes a second or two and can begin up to 3 seconds early. true makes it begin at the very moment, which takes much longer. Only when the owner asks for that.
        """
        wishes = Wishes(
            make=make,
            speed=speed,
            volume=min(max(volume, 0), LOUDEST),
            music_volume=min(max(music_volume, 0), LOUDEST),
            turn=turn,
            shape=shape,
            is_whole=whole,
            size=size,
            looks=tuple(dict.fromkeys(looks)),
            texts=tuple(_written(text) for text in texts if text["text"].strip()),
            fade=fade,
        )
        return _edit_video(s, file, keep, remove, join, music, backwards, wishes, exact)

    @tool
    def edit_picture(
        file: str,
        area: str = "",
        turn: Turn = "no",
        shape: Shape = "same",
        whole: bool = False,
        longest_side: int = 0,
        looks: list[PictureLook] = [],
        texts: list[PictureText] = [],
        make: Literal["same", "jpg", "png", "webp", "pdf"] = "same",
    ) -> str:
        """Change a picture on this PC: cut, turn, size, colours, text, or another kind of file, all in one call. The original stays as it is. The result is a new file beside it, which opens by itself. Look at the picture with read_file first if it matters what is where.

        Args:
            file: The full path.
            area: The part that stays, as left, top, right and bottom in percent, such as "0,0,50,100" for the left half.
            turn: Turns it to the right or left, or mirrors it.
            shape: Cuts it to this shape around its middle.
            whole: With shape, cut nothing off, but fill up the edges.
            longest_side: The new length of the longer side in pixels. 0 leaves the size.
            looks: Changes to the colours and the sharpness.
            texts: What is written on it, in any language.
            make: The kind of file.
        """
        changes = Changes(
            area=area_of(area) if area.strip() else None,
            turn=turn,
            shape=shape,
            is_whole=whole,
            longest=longest_side,
            looks=tuple(dict.fromkeys(looks)),
            texts=tuple(Written(**text) for text in texts if text["text"].strip()),
        )
        return _edit_picture(s, file, changes, make)

    @tool
    def stop_video() -> str:
        """Stop a long edit_video that is still going on beside the conversation."""
        return STOPPED if s.studio.stop() else NOT_MAKING

    return [edit_video, edit_picture, stop_video]


def _edit_picture(s: Services, file: str, changes: Changes, make: str) -> str:
    source = _to_read(s, file)
    if changes == Changes() and make == "same":
        raise ToolFailed(NOTHING_TO_DO)
    ending = source.suffix.lower() if make == "same" else f".{make}"
    if ending not in KINDS:
        ending = ".jpg"
    s.has_acted.set()
    with work_folder(s.paths) as folder:
        try:
            width, height = change(source, folder / f"result{ending}", changes, Ffmpeg(s.paths, s.token))
        except MakeFailed as failed:
            log.event("problem", where="picture", text=str(failed)[-600:])
            raise ToolFailed(failed.told()) from failed
        made = _put_beside(s, source, folder / f"result{ending}", ending, s.paths.pictures)
    s.made.append(made)
    about = f"{width} x {height}, {size_text(made.stat().st_size)}"
    return MADE.format(path=made, about=about, opened=" and opened it" if show(s, made) else "")


def _edit_video(
    s: Services,
    file: str,
    keep: str,
    remove: str,
    join: list[str],
    music: str,
    backwards: bool,
    wishes: Wishes,
    is_exact: bool,
) -> str:
    if not SLOWEST <= wishes.speed <= FASTEST:
        raise ToolFailed(SPEED)
    if len(join) >= MOST_VIDEOS or len(wishes.texts) > MOST_TEXTS:
        raise ToolFailed(TOO_MANY)
    ffmpeg = Ffmpeg(s.paths, s.token)
    first = ffmpeg.look(_to_read(s, file))
    others = [ffmpeg.look(_to_read(s, path)) for path in join]
    if music:
        wishes = replace(wishes, music=ffmpeg.look(_to_read(s, music)))
    if not first.has_picture:
        if _needs_picture(wishes) or any(other.has_picture for other in others):
            raise ToolFailed(NO_PICTURE.format(name=first.path.name))
        wishes = replace(wishes, make="mp3")
    if wishes.make == "picture" and re.fullmatch(r"[\d:.]+", keep.strip()):
        keep = f"{keep}-"
    parts = [Part(first, start, end) for start, end in what_stays(first.seconds, keep, remove)]
    parts += [Part(other, 0.0, other.seconds) for other in others]
    _check(first, others, wishes, sum(part.seconds for part in parts) / wishes.speed)
    if wishes.make == "picture":
        parts = [replace(parts[0], end=min(parts[0].start + 1.0, parts[0].end))]
    if parts == [Part(first, 0.0, first.seconds)] and not backwards and wishes == Wishes():
        raise ToolFailed(NOTHING_TO_DO)
    s.has_acted.set()
    can_copy = not (backwards or is_exact) and is_plain_cut(parts, wishes)
    made = s.studio.make(
        lambda token: _made(replace(s, token=token), parts, backwards, wishes, can_copy), s.token, s.made
    )
    if made is None:
        s.goes_on.set()
        return GOES_ON
    return made


def _made(s: Services, parts: list[Part], backwards: bool, wishes: Wishes, can_copy: bool) -> str:
    ffmpeg, original = Ffmpeg(s.paths, s.token), parts[0].media.path
    with work_folder(s.paths) as folder, _progress(s, MAKING[wishes.make], original.name) as shown:
        before = TURNING_SHARE if backwards else 0.0
        try:
            copied = _copied(ffmpeg, parts[0], folder) if can_copy else None
            if backwards:
                parts = _backwards(ffmpeg, parts, folder, lambda share: shown(share * before))
            recipe = plan(parts, wishes)
            for name, text in recipe.files.items():
                (folder / name).write_text(text, encoding="utf-8")
            seconds = max(recipe.seconds, 0.1)
            if copied:
                result, lead = copied
            else:
                result, lead = _make(
                    ffmpeg, recipe, wishes, folder, lambda done: shown(before + (1 - before) * done / seconds)
                ), 0.0
        except MakeFailed as failed:
            log.event("problem", where="video", text=str(failed)[-600:])
            raise ToolFailed(failed.told()) from failed
        s.token.check()
        made = _put_beside(s, original, result, ENDINGS[wishes.make], s.paths.videos)
    s.made.append(made)
    size = f"{recipe.width} x {recipe.height}" if recipe.width else ""
    length = clock(recipe.seconds + lead) if wishes.make != "picture" else ""
    about = ", ".join(filter(None, (length, size, size_text(made.stat().st_size))))
    told = MADE.format(path=made, about=about, opened=" and opened it" if show(s, made) else "")
    return told + (BEGINS_EARLY.format(lead=lead) if lead > SEEN_LEAD else "")


def _copied(ffmpeg: Ffmpeg, part: Part, folder: Path) -> tuple[Path, float] | None:
    """The piece as it is in the original, which takes a moment and loses nothing, and how much earlier it begins. None when that
    can't be done well. Then it has to be written anew."""
    result = folder / H264.result
    try:
        lead = ffmpeg.lead(part.media.path, part.start) if part.start else 0.0
        if lead is None or not is_near_enough(lead, part):
            log.event("video", way="anew", why="far" if lead is not None else "unknown")
            return None
        ffmpeg.make([*copying(part), *BARE_COPY, result.name], folder)
        found = ffmpeg.look(result)
    except MakeFailed as failed:
        if failed.is_final:
            raise
        log.event("video", way="anew", why="failed")
        return None
    except ToolFailed:
        log.event("video", way="anew", why="unreadable")
        return None
    is_whole = (found.has_picture, found.has_sound) == (True, part.media.has_sound)
    if not is_whole or abs(found.seconds - part.seconds - lead) > COPY_IS_OFF:
        log.event("video", way="anew", why="off")
        return None
    log.event("video", way="copy")
    return result, lead


def _check(first: Media, others: list[Media], wishes: Wishes, seconds: float) -> None:
    """seconds: how long the new one gets."""
    for other in others:
        if first.has_picture and not other.has_picture:
            raise ToolFailed(NOT_FILM.format(name=other.path.name))
    if wishes.make == "gif" and seconds > LONGEST_GIF:
        raise ToolFailed(LONG_GIF)
    for text in wishes.texts:
        if text.start >= seconds or (text.end and text.end <= text.start):
            raise ToolFailed(NEVER_SEEN.format(text=text.text, length=clock(seconds)))
    if wishes.music and not wishes.music.has_sound:
        raise ToolFailed(NOT_MUSIC.format(name=wishes.music.path.name))
    if wishes.make == "mp3" and not (first.has_sound or wishes.music or any(other.has_sound for other in others)):
        raise ToolFailed(NO_SOUND.format(name=first.path.name))


def _needs_picture(wishes: Wishes) -> bool:
    is_plain = (wishes.turn, wishes.shape, wishes.size, wishes.looks, wishes.texts) == ("no", "same", "same", (), ())
    return not is_plain or wishes.make in ("gif", "picture")


def _make(
    ffmpeg: Ffmpeg, recipe: Recipe, wishes: Wishes, folder: Path, hear: Callable[[float], None]
) -> Path:
    args = [*recipe.inputs, "-filter_complex", recipe.graph, *recipe.maps, *BARE]
    if wishes.make == "video":
        sound = SMALL_SOUND if wishes.size == "whatsapp" else SOUND
        codec = H264
        if recipe.bits:
            limits = ["-b:v", f"{recipe.bits}", "-maxrate", f"{recipe.bits}", "-bufsize", f"{recipe.bits * 2}"]
            codec = Codec([*H264.chip[:4], *limits], [*H264.plain[:4], *limits], H264.result)
        every = ["-g", str(round(recipe.rate * 2)), "-t", f"{recipe.seconds:.3f}", "-movflags", "+faststart"]
        ffmpeg.make_video([*args, *(sound if "[sound]" in recipe.maps else []), *every], codec, folder, hear)
        return folder / codec.result
    result = folder / f"result{ENDINGS[wishes.make]}"
    how = {"mp3": ["-c:a", "libmp3lame", "-q:a", "2"], "gif": [], "picture": ["-frames:v", "1", "-q:v", "2"]}
    ffmpeg.make([*args, *how[wishes.make], result.name], folder, hear)
    return result


def _backwards(ffmpeg: Ffmpeg, parts: list[Part], folder: Path, shown: Callable[[float], None]) -> list[Part]:
    """Turned round piece by piece, because a piece has to be in memory as a whole. The pieces are big, but nearly as
    good as the original, and go when the video is ready.
    """
    turned: list[Part] = []
    whole = sum(part.seconds for part in parts)
    for part in reversed(parts):
        media = part.media
        frame = media.width * media.height * 1.5 or 1.0
        seconds = min(max(BACKWARDS_BYTES / frame / (media.rate or 1), SHORTEST_PIECE), LONGEST_PIECE)
        pieces = max(round(part.seconds / seconds + 0.5), 1)
        for piece in reversed(range(pieces)):
            start = part.start + part.seconds * piece / pieces
            wishes = Wishes()
            recipe = plan([Part(media, start, start + part.seconds / pieces)], wishes)
            graph = recipe.graph.replace("[picture]", ",reverse[picture]").replace("[sound]", ",areverse[sound]")
            result = folder / f"back{len(turned)}.mkv"
            codec = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-c:a", "pcm_s16le"]
            ffmpeg.make([*recipe.inputs, "-filter_complex", graph, *recipe.maps, *BARE, *codec, result.name], folder)
            turned.append(Part(replace(media, path=result, is_hdr=False), 0.0, recipe.seconds))
            shown(sum(one.seconds for one in turned) / whole)
    return turned


def _to_read(s: Services, file: str) -> Path:
    """What is in the file stays on this PC, so nobody has to be asked, wherever it is."""
    target = resolve(file, s.paths)
    not_blocked(judge_read(target, s.paths))
    must_exist(target)
    must_be_file(target)
    check_again(s, {file: target})
    return target.path


def _written(text: Text) -> Written:
    start, end = (seconds_of(text[name]) if text[name].strip() else 0.0 for name in ("start", "end"))
    return Written(text["text"], text["place"], text["size"], text["colour"], start, end)


def _put_beside(s: Services, original: Path, result: Path, ending: str, otherwise: Path) -> Path:
    """Moves it next to the original, or into another folder if nothing new may come there."""
    name = EDITED.sub("", original.stem)
    folder = original.parent
    if judge_make(resolve(str(folder / f"{name}{ending}"), s.paths), s.paths) != ALLOWED:
        folder = otherwise
    for number in itertools.count(1):
        path = folder / f"{name} (edited{f' {number}' if number > 1 else ''}){ending}"
        if not path.exists():
            break
    with explaining(path):
        folder.mkdir(parents=True, exist_ok=True)
        shutil.move(result, path)
    return path


def show(s: Services, file: Path) -> bool:
    """Opens it for the owner with the program they use for such files."""
    if judge_open(resolve(str(file), s.paths), s.paths).level != Level.ALLOW:
        return False
    open_path(s, file)
    return True


@contextmanager
def _progress(s: Services, label: str, name: str) -> Iterator[Callable[[float], None]]:
    """A line in the activity list that says how far it is."""
    line = {"type": "step", "id": f"media-{next(numbers)}", "label": label}
    began, last, status = time.monotonic(), 0.0, "failed"

    def show_line(detail: str, status: str) -> None:
        s.emit(line | {"detail": detail, "status": status, "seconds": round(time.monotonic() - began, 1)})

    def hear(share: float) -> None:
        nonlocal last
        if time.monotonic() - last > SHOWS_EVERY:
            last = time.monotonic()
            show_line(f"{name}: {min(max(share, 0.0), 0.99):.0%}", "running")

    show_line(name, "running")
    try:
        yield hear
        status = "done"
    finally:
        if s.token.is_set:
            status = "stopped"
        show_line(name, status)
