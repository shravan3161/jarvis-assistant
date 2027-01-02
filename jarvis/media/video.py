"""Changing a video: from what is wanted to what ffmpeg is told, all of it in one go."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from jarvis.media.captions import subtitles

if TYPE_CHECKING:
    from jarvis.media.captions import Caption
    from jarvis.media.ffmpeg import Media

SHAPES = {"9:16": 9 / 16, "1:1": 1.0, "4:5": 4 / 5, "16:9": 16 / 9}
TURNS = {"right": "transpose=1", "left": "transpose=2", "upside_down": "hflip,vflip", "mirror": "hflip"}
LOOKS = {
    "black_and_white": "hue=s=0",
    "brighter": "eq=brightness=0.09:contrast=1.06",
    "darker": "eq=brightness=-0.10",
    "more_contrast": "eq=contrast=1.3",
    "more_colour": "eq=saturation=1.45",
}
# The longer side of the picture
SIDES = {"1080p": 1920, "720p": 1280, "480p": 854}
SMALLEST_SIDE = 16
SOUND_RATE = 48000

# What WhatsApp takes as a video, with some room to spare
WHATSAPP_BYTES = 15_000_000
WHATSAPP_SOUND = 96_000
MOST_BITS, LEAST_BITS = 3_500_000, 120_000
# Fewer bits for a second need a smaller picture.
SIDES_BY_BITS = ((1_600_000, 1280), (700_000, 960), (300_000, 640), (0, 480))

GIF_RATE, GIF_SIDE = 12, 480
FADE_SECONDS = 1.0
# Under what is said in the video, music has to be quieter.
MUSIC_UNDER, MUSIC_ALONE = 25, 100
MUSIC_FADE = 2.0
SUBTITLES = "text.ass"
# What can go into the new file as it is, and then plays everywhere that the original did
COPIED_PICTURES, COPIED_SOUNDS = ("h264", "hevc"), ("aac", "mp3")
# A copy can only begin with a whole picture, and that may be a little before the moment that was asked for.
MOST_LEAD, LEAD_SHARE = 3.0, 0.1
# From high dynamic range, which phones film in, to what every screen shows. Without it the colours would be pale.
TO_USUAL_COLOURS = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)


@dataclass(frozen=True)
class Part:
    """A piece of a file, in the time of that file."""

    media: Media
    start: float
    end: float

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Wishes:
    """What is to be done with the parts, one after the other. All of it can go together."""

    make: str = "video"
    speed: float = 1.0
    volume: int = 100
    music: Media | None = None
    music_volume: int = 0
    turn: str = "no"
    shape: str = "same"
    is_whole: bool = False
    size: str = "same"
    looks: tuple[str, ...] = ()
    texts: tuple[Caption, ...] = ()
    fade: str = "no"


@dataclass(frozen=True)
class Recipe:
    """What ffmpeg gets, without the codec and the name of the result, and the files that it needs beside it."""

    inputs: list[str]
    graph: str
    maps: list[str]
    seconds: float
    width: int
    height: int
    rate: float
    # Bits for a second of the picture, or 0 for as many as good quality needs
    bits: int = 0
    files: dict[str, str] = field(default_factory=dict)


def is_plain_cut(parts: list[Part], wishes: Wishes) -> bool:
    """Whether one piece of one video is all that is wanted, and it can be copied without writing it anew."""
    if len(parts) != 1 or wishes != Wishes() or not parts[0].media.has_picture:
        return False
    picture, *sound = parts[0].media.codecs or ("",)
    return picture in COPIED_PICTURES and all(one in COPIED_SOUNDS for one in sound)


def is_near_enough(lead: float, part: Part) -> bool:
    return lead <= min(MOST_LEAD, part.seconds * LEAD_SHARE)


def copying(part: Part) -> list[str]:
    """What ffmpeg is told for a copy. Everything is moved to begin at 0. Otherwise the file would only note where to
    begin, and Windows' own player doesn't heed that: it shows what was cut off."""
    tag = ["-tag:v", "hvc1"] if part.media.codecs[0] == "hevc" else []
    return [
        "-ss", f"{part.start:.3f}", "-t", f"{part.seconds:.3f}", "-i", str(part.media.path),
        "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", *tag,
        "-avoid_negative_ts", "make_zero", "-movflags", "+faststart",
    ]


def plan(parts: list[Part], wishes: Wishes) -> Recipe:
    """All parts get the size and the speed of the first one, so that they can follow each other."""
    has_picture = parts[0].media.has_picture and wishes.make != "mp3"
    seconds = sum(part.seconds for part in parts) / wishes.speed
    inputs: list[str] = []
    for part in parts:
        inputs += ["-ss", f"{part.start:.3f}", "-t", f"{part.seconds:.3f}", "-i", str(part.media.path)]
    steps: list[str] = []
    files: dict[str, str] = {}
    width = height = bits = 0
    rate = parts[0].media.rate
    if has_picture:
        width, height = _even(parts[0].media.width), _even(parts[0].media.height)
        for place, part in enumerate(parts):
            steps.append(f"[{place}:v:0]{_same_picture(part, width, height, rate)}[v{place}]")
        chain, width, height, bits = _picture(wishes, width, height, seconds)
        if wishes.speed != 1:
            chain.append(f"setpts=PTS/{wishes.speed:g},fps={rate:g}")
        if wishes.texts:
            files[SUBTITLES] = subtitles(wishes.texts, width, height)
            chain.append(f"subtitles={SUBTITLES}")
        chain += _fades("fade", wishes.fade, seconds)
        if wishes.make == "gif":
            colours = "[g1]palettegen=stats_mode=diff[p];[g2][p]paletteuse=dither=bayer"
            chain.append(f"fps={GIF_RATE},split[g1][g2];{colours}")
        else:
            chain.append("format=yuv420p")
    is_silent = wishes.make in ("gif", "picture") or not (
        wishes.music or (wishes.volume and any(part.media.has_sound for part in parts))
    )
    has_own_sound = not is_silent and wishes.volume > 0 and any(part.media.has_sound for part in parts)
    if has_own_sound:
        steps += [_same_sound(place, part) for place, part in enumerate(parts)]
    joined = "".join(
        (f"[v{place}]" if has_picture else "") + (f"[a{place}]" if has_own_sound else "") for place in range(len(parts))
    )
    ends = ("[v]" if has_picture else "") + ("[a]" if has_own_sound else "")
    if joined:
        steps.append(f"{joined}concat=n={len(parts)}:v={int(has_picture)}:a={int(has_own_sound)}{ends}")
    if has_picture:
        steps.append(f"[v]{','.join(chain)}[picture]")
    if not is_silent:
        if wishes.music:
            inputs += ["-stream_loop", "-1", "-i", str(wishes.music.path)]
        steps += _sound(wishes, has_own_sound, len(parts), seconds)
    maps = [*(["-map", "[picture]"] if has_picture else []), *([] if is_silent else ["-map", "[sound]"])]
    return Recipe(inputs, ";".join(steps), maps, seconds, width, height, rate, bits, files)


def _same_picture(part: Part, width: int, height: int, rate: float) -> str:
    media = part.media
    chain = [TO_USUAL_COLOURS] if media.is_hdr else []
    if (_even(media.width), _even(media.height)) != (width, height):
        chain.append(f"scale={width}:{height}:force_original_aspect_ratio=decrease")
        chain.append(f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2")
    else:
        chain.append(f"scale={width}:{height}")
    return ",".join([*chain, "setsar=1", f"fps={rate:g}", "format=yuv420p", "setpts=PTS-STARTPTS"])


def _picture(wishes: Wishes, width: int, height: int, seconds: float) -> tuple[list[str], int, int, int]:
    """The steps for turning, shape, size and colours, and what the picture is like after them."""
    chain: list[str] = []
    if wishes.turn != "no":
        chain.append(TURNS[wishes.turn])
        if wishes.turn in ("right", "left"):
            width, height = height, width
    if wishes.shape != "same":
        cut, width, height = _in_shape(width, height, SHAPES[wishes.shape], wishes.is_whole)
        chain.append(f"{cut},setsar=1")
    bits, longest = 0, max(width, height)
    if wishes.make == "gif":
        longest = GIF_SIDE
    elif wishes.size == "whatsapp":
        room = WHATSAPP_BYTES * 8 / max(seconds, 1.0) - WHATSAPP_SOUND
        bits = int(min(max(room, LEAST_BITS), MOST_BITS))
        longest = next(side for least, side in SIDES_BY_BITS if bits >= least)
    elif wishes.size in SIDES:
        longest = SIDES[wishes.size]
    if longest < max(width, height):
        share = longest / max(width, height)
        width, height = _even(width * share), _even(height * share)
        chain.append(f"scale={width}:{height}:flags=lanczos,setsar=1")
    chain += [LOOKS[look] for look in wishes.looks]
    return chain, width, height, bits


def _in_shape(width: int, height: int, ratio: float, is_whole: bool) -> tuple[str, int, int]:
    """Cuts off what is too much at the sides, or fills up what is missing with the picture itself, out of focus."""
    if is_whole:
        new_width, new_height = max(width, _even(height * ratio)), max(height, _even(width / ratio))
        # Of a wide picture only the height grows, and of a high one only the width.
        new_width, new_height = (width, new_height) if width / height > ratio else (new_width, height)
        size = f"{new_width}:{new_height}"
        return (
            f"split[back][front];[back]scale={size}:force_original_aspect_ratio=increase,crop={size},"
            f"scale={_even(new_width / 8)}:{_even(new_height / 8)},gblur=sigma=4,scale={size}[blurred];"
            "[blurred][front]overlay=(W-w)/2:(H-h)/2",
            new_width,
            new_height,
        )
    new_width, new_height = (
        (_even(height * ratio), height) if width / height > ratio else (width, _even(width / ratio))
    )
    return f"crop={new_width}:{new_height}", new_width, new_height


def _same_sound(place: int, part: Part) -> str:
    """As long as its picture, also when the sound of the file ends earlier or there is none."""
    if not part.media.has_sound:
        return f"anullsrc=r={SOUND_RATE}:cl=stereo,atrim=0:{part.seconds:.3f}[a{place}]"
    return (
        f"[{place}:a:0]aresample={SOUND_RATE}:async=1:first_pts=0,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"apad,atrim=0:{part.seconds:.3f},asetpts=PTS-STARTPTS[a{place}]"
    )


def _sound(wishes: Wishes, has_own: bool, music_place: int, seconds: float) -> list[str]:
    steps, own = [], ""
    if has_own:
        chain = [*_tempo(wishes.speed), *([f"volume={wishes.volume / 100:g}"] if wishes.volume != 100 else [])]
        own = "[own]" if wishes.music else "[mixed]"
        steps.append(f"[a]{','.join(chain) or 'anull'}{own}")
    if wishes.music:
        loud = wishes.music_volume or (MUSIC_UNDER if has_own else MUSIC_ALONE)
        out = max(seconds - MUSIC_FADE, 0.0)
        steps.append(
            f"[{music_place}:a:0]aresample={SOUND_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atrim=0:{seconds:.3f},asetpts=PTS-STARTPTS,volume={loud / 100:g},afade=t=out:st={out:.3f}:d={MUSIC_FADE}"
            f"{'[music]' if has_own else '[mixed]'}"
        )
        if has_own:
            steps.append("[own][music]amix=inputs=2:duration=first:normalize=0[mixed]")
    steps.append(f"[mixed]{','.join([*_fades('afade', wishes.fade, seconds), 'alimiter=limit=0.95:level=0'])}[sound]")
    return steps


def _tempo(speed: float) -> list[str]:
    """One step changes the speed by no more than half or a hundred times."""
    if speed == 1:
        return []
    steps = max(math.ceil(math.log(1 / speed, 2)), 1) if speed < 1 else 1
    return [f"atempo={speed ** (1 / steps):.6g}"] * steps


def _fades(kind: str, fade: str, seconds: float) -> list[str]:
    long = min(FADE_SECONDS, seconds / 2)
    fades = [f"{kind}=t=in:st=0:d={long:.3f}"] if fade in ("in", "both") else []
    return [*fades, f"{kind}=t=out:st={seconds - long:.3f}:d={long:.3f}"] if fade in ("out", "both") else fades


def _even(side: float) -> int:
    """Videos have sides that can be halved."""
    return max(round(side / 2) * 2, SMALLEST_SIDE)
