"""Changing videos, sound and pictures: the times, what ffmpeg says about a file, and short clips that are really changed."""
from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bench import Bench, real_bench
from helpers import wait_until
from jarvis.cancel import Cancelled, CancelToken
from jarvis.errors import ToolFailed
from jarvis.ending import Ending
from jarvis.lines import VIDEO_FAILED, VIDEO_READY, VIDEO_STOPPED
from jarvis.media.captions import Caption, subtitles
from jarvis.media.ffmpeg import Ffmpeg, Media, find, read_about
from jarvis.media.studio import Studio
from jarvis.media.times import clock, seconds_of, spans_of, what_stays
from jarvis.tools import media

PHONE = """\
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'C:\\Users\\Ann\\Videos\\beach.mp4':
  Metadata:
    title           : Stream #0:0: Video: h264, yuv420p, 9999x9999, 10 fps
  Duration: 00:01:02.50, start: 0.000000, bitrate: 9123 kb/s
  Stream #0:0[0x1](eng): Video: hevc (Main 10) (hvc1 / 0x31637668), yuv420p10le(tv, bt2020nc/bt2020/arib-std-b67), 1920x1080, 9000 kb/s, 29.97 fps, 29.97 tbr, 600 tbn (default)
      Side data:
        displaymatrix: rotation of -90.00 degrees
  Stream #0:1[0x2](eng): Audio: aac (LC) (mp4a / 0x6134706D), 44100 Hz, stereo, fltp, 160 kb/s (default)
At least one output file must be specified
"""
SONG = """\
Input #0, mp3, from 'song.mp3':
  Duration: 00:03:20.04, start: 0.025057, bitrate: 192 kb/s
  Stream #0:0: Audio: mp3 (mp3float), 44100 Hz, stereo, fltp, 192 kb/s
  Stream #0:1: Video: mjpeg (Baseline), yuvj420p(pc, bt470bg/unknown/unknown), 500x500 [SAR 1:1 DAR 1:1], 90k tbr, 90k tbn (attached pic)
"""


# Times


@pytest.mark.parametrize(("text", "seconds"), [("12.5", 12.5), ("1:05", 65), ("1:02:05", 3725), ("1m 5s", 65), ("90 sec", 90), ("2 minutes", 120), ("0", 0)])
def test_times(text: str, seconds: float) -> None:
    assert seconds_of(text) == seconds


@pytest.mark.parametrize("text", ["", "soon", "1:2:3:4", "-5"])
def test_what_is_no_time(text: str) -> None:
    with pytest.raises(ToolFailed):
        seconds_of(text)


@pytest.mark.parametrize(("text", "spans"), [
    ("0:10-0:45", [(10, 45)]), ("10 - 20, 30-end", [(10, 20), (30, 60)]), ("first 30", [(0, 30)]), ("last 10", [(50, 60)]), ("0:50-", [(50, 60)]),
    ("-5", [(0, 5)]), ("55-99", [(55, 60)]), ("last 100", [(0, 60)]), ("5 to 8", [(5, 8)]), ("", []),
])
def test_parts(text: str, spans: list[tuple[float, float]]) -> None:
    assert spans_of(text, 60.0) == spans


def test_what_is_left() -> None:
    assert what_stays(60, "", "first 10") == [(10, 60)]
    assert what_stays(60, "", "0:10-0:20, 0:30-0:40") == [(0, 10), (20, 30), (40, 60)]
    assert what_stays(60, "0:05-0:25", "0:10-0:20") == [(5, 10), (20, 25)]
    for keep, remove in (("", "0-60"), ("70-80", ""), ("20-10", ""), ("5", "")):
        with pytest.raises(ToolFailed):
            what_stays(60, keep, remove)
    assert (clock(42.4), clock(725), clock(3725)) == ("0:42", "12:05", "1:02:05")


# What a file holds, and texts


def test_what_ffmpeg_says_about_a_file() -> None:
    found = read_about(Path("beach.mp4"), PHONE)
    assert found == Media(Path("beach.mp4"), 62.5, 1080, 1920, 29.97, True, True), "it is seen upright, and its title is no stream"
    song = read_about(Path("song.mp3"), SONG)
    assert not song.has_picture and song.has_sound and song.seconds == 200.04
    assert read_about(Path("x"), "x: Invalid data found when processing input") == Media(Path("x"))


def test_texts_can_give_no_orders() -> None:
    file = subtitles((Caption("a {\\an8}b\\N c\nनमस्ते", "top", "large", "yellow", 1.5, 62.25), Caption("whole")), 1080, 1920)
    first, second = [line for line in file.splitlines() if line.startswith("Dialogue")]
    assert first.endswith(",,a \\{\\\u2060an8\\}b\\\u2060N c\\Nनमस्ते") and ",0:00:01.50,0:01:02.25," in first
    assert ",0:00:00.00,9:00:00.00," in second and "&H0033DDFF" in file and "PlayResX: 1080" in file


# Real clips



@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Clips from ffmpeg's test sources: one with sound, one from a phone that was held upright, a high one, a song."""
    folder = tmp_path_factory.mktemp("clips")

    def run(*args: str) -> None:
        subprocess.run([str(find()), "-hide_banner", "-loglevel", "error", "-nostdin", *args], cwd=folder, check=True, creationflags=subprocess.CREATE_NO_WINDOW)

    fast = ("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac")
    run("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=6", "-f", "lavfi", "-i", "sine=frequency=440:duration=6", *fast, "-metadata", "location=+28.6+77.2/", "wide.mp4")
    run("-f", "lavfi", "-i", "color=red:size=320x180:rate=25:duration=2", *fast, "red.mp4")
    run("-display_rotation", "90", "-i", "red.mp4", "-c", "copy", "phone.mp4")
    run("-f", "lavfi", "-i", "sine=frequency=220:duration=3", "song.mp3")
    return folder


@pytest.fixture
def clips(made: Path, tmp_path: Path) -> Iterator[Bench]:
    bench = real_bench(tmp_path)
    bench.paths.videos.mkdir(parents=True, exist_ok=True)
    for clip in made.iterdir():
        (bench.paths.videos / clip.name).write_bytes(clip.read_bytes())
    yield bench


@pytest.fixture(autouse=True)
def only_media(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.tools.registry.MODULES", (media,))


def edited(bench: Bench, name: str, /, **args: Any) -> Media:
    """Changes a clip, and returns what the new file holds."""
    return Ffmpeg(bench.paths, CancelToken()).look(changed(bench, name, **args))


def changed(bench: Bench, name: str, /, **args: Any) -> Path:
    """Changes a clip. Returns the new file, which has been opened."""
    file = bench.paths.videos / name
    before, there = file.read_bytes(), set(bench.paths.videos.iterdir())
    result = bench.text("edit_video", file=str(file), **args)
    [new] = set(bench.paths.videos.iterdir()) - there
    assert str(new) in result and file.read_bytes() == before, "the original stays"
    assert bench.pc.calls[-1] == ("open_path", str(new)) and not bench.cards
    assert not list(bench.paths.work.iterdir())
    return new


def colour(bench: Bench, video: Media, at: float, across: float = 0.5, down: float = 0.5) -> tuple[int, ...]:
    """Of one place in the picture at that time."""
    from PIL import Image

    out = bench.paths.work / "frame.png"
    subprocess.run([str(find()), "-loglevel", "error", "-nostdin", "-y", "-ss", str(at), "-i", str(video.path), "-frames:v", "1", str(out)], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    with Image.open(out) as frame:
        found = frame.convert("RGB").getpixel((int(frame.width * across), int(frame.height * down)))
    out.unlink()
    return found


def test_cutting(clips: Bench) -> None:
    video = edited(clips, "wide.mp4", remove="first 2")
    assert video.path.name == "wide (edited).mp4" and abs(video.seconds - 4) < 0.15 and (video.width, video.height, video.has_sound) == (640, 360, True)
    assert b"+28.6+77.2" not in video.path.read_bytes(), "where it was filmed stays private"
    again = edited(clips, "wide (edited).mp4", keep="0:01-0:02, last 1")
    assert again.path.name == "wide (edited 2).mp4" and abs(again.seconds - 2) < 0.15


@pytest.fixture
def often(clips: Bench) -> Path:
    """Red for two seconds, then blue, with a whole picture every half a second."""
    file = clips.paths.videos / "often.mp4"
    subprocess.run([str(find()), "-loglevel", "error", "-nostdin", "-f", "lavfi", "-i", "color=red:size=320x180:rate=25:duration=2", "-f", "lavfi", "-i", "color=blue:size=320x180:rate=25:duration=8",
                    "-f", "lavfi", "-i", "sine=duration=10", "-filter_complex", "[0][1]concat=n=2[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-g", "12", "-c:a", "aac",
                    "-metadata", "location=+28.6+77.2/", "-metadata:s:v", "handler_name=SECRET", str(file)], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return file


@pytest.fixture
def anew(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Notes when a video is written anew."""
    done, real = [], media._make
    monkeypatch.setattr(media, "_make", lambda *args: (done.append("anew"), real(*args))[1])
    return done


def test_a_plain_cut_is_copied(clips: Bench, often: Path, anew: list[str]) -> None:
    video = edited(clips, "often.mp4", remove="first 2.2")
    assert not anew and video.has_sound and video.codecs == ("h264", "aac") and 7.7 < video.seconds < 8.4
    assert colour(clips, video, 0)[2] > 200, "what was cut off isn't there any more"
    data = video.path.read_bytes()
    assert b"+28.6" not in data and b"SECRET" not in data
    assert abs(edited(clips, "often.mp4", keep="first 5").seconds - 5) < 0.15 and not anew


@pytest.mark.parametrize("args", [{"exact": True}, {"speed": 2}, {"size": "480p"}, {"volume": 50}, {"fade": "in"}, {"shape": "1:1"}, {"turn": "left"}, {"looks": ["darker"]}, {"remove": "4-5"}, {"backwards": True}])
def test_all_else_is_written_anew(clips: Bench, often: Path, anew: list[str], args: dict[str, Any]) -> None:
    edited(clips, "often.mp4", **{"remove": "first 2.2"} | args)
    assert anew


def test_a_copy_that_goes_wrong_or_begins_too_early_is_written_anew(clips: Bench, often: Path, anew: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    assert abs(edited(clips, "wide.mp4", remove="first 2").seconds - 4) < 0.15 and len(anew) == 1, "its only whole picture is the first one"
    monkeypatch.setattr(media, "copying", lambda part: ["-i", "not there.mp4"])
    assert abs(edited(clips, "often.mp4", remove="first 2").seconds - 8) < 0.15 and len(anew) == 2


def test_the_owner_is_told_when_a_cut_begins_early(clips: Bench, often: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Ffmpeg, "lead", lambda self, path, start: 0.48)
    assert "begins 0.5 s before" in clips.text("edit_video", file=str(often), remove="first 2.48")


def test_all_at_once(clips: Bench) -> None:
    texts = [{"text": "जन्मदिन मुबारक हो", "place": "middle", "size": "large", "colour": "yellow", "start": "", "end": "1"}]
    video = edited(clips, "wide.mp4", keep="first 4", speed=2, shape="9:16", looks=["black_and_white"], texts=texts, fade="out", volume=150, music=str(clips.paths.videos / "song.mp3"))
    assert abs(video.seconds - 2) < 0.15 and (video.width, video.height) == (202, 360) and video.has_sound
    red, green, blue = colour(clips, video, 0.9, 0.1, 0.1)
    assert max(red, green, blue) - min(red, green, blue) < 25, "there is no colour outside the text"
    assert max(colour(clips, video, 1.95, 0.1, 0.1)) < 60, "it ends in black"
    steps = clips.events_of("step")
    assert steps[0]["status"] == "running" and steps[-1]["status"] == "done"


def test_joining_and_a_phone_that_was_held_upright(clips: Bench) -> None:
    video = edited(clips, "phone.mp4", join=[str(clips.paths.videos / "wide.mp4")])
    assert (video.width, video.height, video.has_sound) == (180, 320, True) and abs(video.seconds - 8) < 0.2
    red, green, blue = colour(clips, video, 1)
    assert red > 200 and green < 60 and blue < 60
    assert max(colour(clips, video, 5, 0.5, 0.05)) < 20, "the wide one stands between two bars"


def test_backwards(clips: Bench) -> None:
    video = edited(clips, "phone.mp4", join=[str(clips.paths.videos / "wide.mp4")], backwards=True)
    assert abs(video.seconds - 8) < 0.3 and colour(clips, video, 7.5)[0] > 200, "what was first comes last"


def test_music_in_the_place_of_the_sound_and_small_for_whatsapp(clips: Bench) -> None:
    video = edited(clips, "phone.mp4", volume=0, music=str(clips.paths.videos / "song.mp3"), size="whatsapp", turn="right")
    assert video.has_sound and (video.width, video.height) == (320, 180) and video.path.stat().st_size < 2_000_000
    assert not edited(clips, "wide.mp4", volume=0).has_sound


def test_sound_moving_picture_and_still(clips: Bench) -> None:
    from PIL import Image

    sound = edited(clips, "wide.mp4", make="mp3", keep="first 3")
    assert sound.path.suffix == ".mp3" and not sound.has_picture and abs(sound.seconds - 3) < 0.15
    assert edited(clips, "wide.mp4", make="gif", keep="1-2").path.suffix == ".gif"
    with Image.open(changed(clips, "wide.mp4", make="picture", keep="0:03")) as still:
        assert still.format == "JPEG" and still.size == (640, 360)
    song = edited(clips, "song.mp3", speed=1.5)
    assert song.path.name == "song (edited).mp3" and abs(song.seconds - 2) < 0.15
    assert abs(edited(clips, "song.mp3", join=[str(clips.paths.videos / "song.mp3")]).seconds - 6) < 0.15


def test_what_cannot_be_done(clips: Bench) -> None:
    videos = clips.paths.videos
    (videos / "text.mp4").write_text("no video")
    for args, words in [
        ({"file": "wide.mp4"}, "Nothing was asked"), ({"file": "red.mp4", "make": "mp3"}, "has no sound"), ({"file": "text.mp4", "speed": 2}, "damaged"),
        ({"file": "song.mp3", "shape": "1:1"}, "is a sound file"), ({"file": "wide.mp4", "keep": "20-30"}, "only 0:06 long"), ({"file": "wide.mp4", "speed": 50}, "speed can be"),
        ({"file": "none.mp4", "speed": 2}, "There is nothing at"), ({"file": "wide.mp4", "music": str(videos / "red.mp4")}, "no sound in it"),
        ({"file": "wide.mp4", "texts": [{"text": "late", "place": "top", "size": "small", "colour": "red", "start": "9", "end": ""}]}, "would never be seen"),
    ]:
        assert words in clips.failure("edit_video", **args | {"file": str(videos / args["file"])}), args
    assert not list(videos.glob("*edited*")) and not clips.pc.calls


def test_stop(clips: Bench) -> None:
    token, file = CancelToken(), clips.paths.videos / "wide.mp4"
    clips.services.emit = lambda event: token.cancel() if event["type"] == "step" else None
    clips.toolbox = type(clips.toolbox)(clips.services)
    assert clips.run("edit_video", token, file=str(file), speed=0.1).status == "stopped"
    assert not list(clips.paths.videos.glob("*edited*"))


# Pictures


def test_pictures(clips: Bench) -> None:
    from PIL import Image

    folder = clips.paths.pictures
    folder.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[0x112] = 6     # held upright
    Image.new("RGB", (400, 200), "blue").save(folder / "sea.jpg", exif=exif)
    text = {"text": "शुभ दीपावली", "place": "middle", "size": "large", "colour": "yellow"}
    result = clips.text("edit_picture", file=str(folder / "sea.jpg"), shape="1:1", texts=[text], make="png")
    with Image.open(folder / "sea (edited).png") as picture:
        assert picture.size == (200, 200) and "200 x 200" in result
        yellow = sum(1 for red, green, blue in picture.convert("RGB").getdata() if red > 200 and green > 180 and blue < 120)
    assert yellow > 300
    clips.text("edit_picture", file=str(folder / "sea.jpg"), area="0,0,100,50", turn="right", longest_side=100, looks=["black_and_white", "brighter", "sharper"])
    with Image.open(folder / "sea (edited).jpg") as picture:
        assert picture.size == (100, 100)
        red, green, blue = picture.getpixel((50, 50))
        assert abs(red - blue) < 6 and abs(red - green) < 6
    assert "four numbers" in clips.failure("edit_picture", file=str(folder / "sea.jpg"), area="50,0,20,100")
    assert "Nothing was asked" in clips.failure("edit_picture", file=str(folder / "sea.jpg"))
    (folder / "bad.jpg").write_bytes(b"no picture")
    assert "damaged" in clips.failure("edit_picture", file=str(folder / "bad.jpg"), turn="left")


# A long one, beside the conversation


def test_a_long_one_goes_on_by_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.media.studio.PATIENCE", 0.05)
    told: list[Ending] = []
    studio, go_on = Studio(told.append), threading.Event()

    def slow(token: CancelToken) -> str:
        assert go_on.wait(5)
        return "ready"

    owners = CancelToken()
    assert studio.make(slow, owners) is None and not told
    owners.cancel()     # the owner has gone on to something else
    go_on.set()
    wait_until(lambda: told, 5)
    assert [(end.how, end.line) for end in told] == [("done", VIDEO_READY)] and not studio.stop()


def test_one_that_goes_wrong_or_is_stopped_beside_the_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.media.studio.PATIENCE", 0.05)
    told: list[Ending] = []
    studio, stopped = Studio(told.append), threading.Event()

    def broken(token: CancelToken) -> str:
        time.sleep(0.2)
        raise ToolFailed("The disk is full.")

    def endless(token: CancelToken) -> str:
        token.on_cancel(stopped.set)
        token.wait(5)
        token.check()
        return ""

    assert studio.make(broken, CancelToken()) is None
    wait_until(lambda: told, 5)
    assert [(end.how, end.line, end.why) for end in told] == [("failed", VIDEO_FAILED, "The disk is full.")]
    assert studio.make(endless, CancelToken()) is None and studio.stop() and stopped.wait(5)
    time.sleep(0.2)
    assert len(told) == 1, "the reply says that it is stopped"
    stopped.clear()
    assert studio.make(endless, CancelToken()) is None and studio.stop(tells=True) and stopped.wait(5)
    wait_until(lambda: len(told) == 2, 5)
    assert (told[1].how, told[1].line) == ("stopped", VIDEO_STOPPED)


def test_a_stop_ends_one_that_is_waited_for() -> None:
    studio, token, seen = Studio(), CancelToken(), []

    def work(own: CancelToken) -> str:
        token.cancel()
        seen.append(own.is_set)
        own.check()
        return ""

    with pytest.raises(Cancelled):
        studio.make(work, token)
    assert seen == [True]
