"""The parts of the web app (folder `app`) that are made and not written: its icons and that of Windows, and the list of files in its service
worker. Run this file after every change in `app`: `python tests\\app_files.py`. test_app_files.py says if it was forgotten.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING

import jarvis

if TYPE_CHECKING:
    from PIL import Image

APP = Path(__file__).resolve().parents[1] / "app"
WORKER = APP / "sw.js"
# They are for people, for the web space, or are the worker itself.
NOT_KEPT = {"sw.js", "_headers", "READ ME.md", "fonts/OFL.txt"}
TEXT = {".js", ".css", ".html", ".webmanifest"}

# The glass orb that all icons are made from, the one of Windows too. It stands in the middle of its picture.
ORB = Path(__file__).with_name("pictures") / "orb.png"
ORB_RADIUS, GLOW_RADIUS = 308, 355
DARK = (9, 11, 16)
# Name, size, how much of it the orb takes, and whether there is a background up to the corners. Android cuts a maskable
# icon to any shape, but never into the inner four fifths. An iPhone rounds the corners itself and shows nothing through them.
ICONS = [("icon-192", 192, .8, True), ("icon-512", 512, .8, True), ("maskable-512", 512, .66, True), ("apple-touch-icon", 180, .8, True)]
WINDOWS_ICON = Path(jarvis.__file__).with_name("ui") / "jarvis.ico"
WINDOWS_SIZES = (16, 24, 32, 48, 64, 128, 256)
WINDOWS_SHARE = .92
# Nobody sees a difference this small between two colours, and the icons of the web app become half as large.
STEP = 4
# Up to this size the light in the glass needs help to be seen.
SMALL = 64


def files() -> list[str]:
    """What the service worker keeps on the device, as addresses below the folder of the app. The page itself is "./":
    Cloudflare leads from index.html to that."""
    names = (p.relative_to(APP).as_posix() for p in APP.rglob("*") if p.is_file())
    return sorted("./" if n == "index.html" else n for n in names if n not in NOT_KEPT)


def version(names: list[str]) -> str:
    """Changes with every change in any of the files."""
    sum_of_all = hashlib.sha256()
    for name in names:
        file = APP / (name if name != "./" else "index.html")
        content = file.read_bytes()
        if file.suffix in TEXT:
            content = content.replace(b"\r\n", b"\n")
        sum_of_all.update(f"{name}\n{len(content)}\n".encode() + content)
    return f"{jarvis.__version__}-{sum_of_all.hexdigest()[:8]}"


def stamped(worker: str) -> str:
    """The service worker with the version and the names of the files as they are now."""
    names = files()
    lines = "".join(f'  "{n}",\n' for n in names)
    worker = re.sub(r'(?m)^const VERSION = ".*";$', f'const VERSION = "{version(names)}";', worker)
    return re.sub(r"(?ms)^const FILES = \[.*?\];$", f"const FILES = [\n{lines}];", worker)


def draw(size: int, share: float, is_filled: bool) -> Image.Image:
    """share: how much of the width the orb takes. Without a background there is nothing around the glass."""
    from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

    with Image.open(ORB) as opened:
        orb = opened.convert("RGB")
    middle = orb.width / 2
    # Four times as fine, so that the edge becomes smooth.
    mask = Image.new("L", (orb.width * 4, orb.width * 4), 0)
    reach = (ORB_RADIUS + GLOW_RADIUS) / 2 if is_filled else ORB_RADIUS
    ImageDraw.Draw(mask).ellipse([(middle - reach) * 4] * 2 + [(middle + reach) * 4] * 2, fill=255)
    mask = mask.resize(orb.size, Image.Resampling.LANCZOS)
    if is_filled:
        # The glow goes over into the background.
        mask = mask.filter(ImageFilter.GaussianBlur((GLOW_RADIUS - ORB_RADIUS) / 4))
    half = ORB_RADIUS / share
    box = (middle - half, middle - half, middle + half, middle + half)
    # Each picture on its own, and colours weighted with the mask: otherwise the dark around it gets into the edge.
    wide = Image.new("RGB", (orb.width * 3, orb.width * 3), DARK)
    wide.paste(orb, (orb.width, orb.width), mask)
    wide_mask = Image.new("L", wide.size, 0)
    wide_mask.paste(mask, (orb.width, orb.width))
    box = tuple(side + orb.width for side in box)
    picture = wide.resize((size, size), Image.Resampling.LANCZOS, box)
    if is_filled:
        # The first filter takes away the noise of the picture, which is most of what a PNG would have to keep.
        smooth = picture.filter(ImageFilter.MedianFilter(3)) if size > WINDOWS_SIZES[-1] else picture
        steps = [min(255, max(0, dark + round((n - dark) / STEP) * STEP)) for dark in DARK for n in range(256)]
        return smooth.point(steps)
    if size <= SMALL:
        light = ImageEnhance.Brightness(picture).enhance(1.35)
        picture = ImageChops.lighter(light, picture).filter(ImageFilter.UnsharpMask(.6, 80, 0))
    picture.putalpha(wide_mask.resize((size, size), Image.Resampling.LANCZOS, box))
    return picture


def main() -> None:
    (APP / "icons").mkdir(exist_ok=True)
    for name, size, share, is_filled in ICONS:
        draw(size, share, is_filled).save(APP / "icons" / f"{name}.png", optimize=True)
    *smaller, largest = [draw(size, WINDOWS_SHARE, is_filled=False) for size in WINDOWS_SIZES]
    largest.save(WINDOWS_ICON, sizes=[(size, size) for size in WINDOWS_SIZES], append_images=smaller)
    WORKER.write_text(stamped(WORKER.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    print(re.findall(r'VERSION = "(.*)"', WORKER.read_text(encoding="utf-8"))[0], len(files()), "files")


if __name__ == "__main__":
    main()
