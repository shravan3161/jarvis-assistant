# Feature 11: drawing pictures

The owner asked on 27 December 2026 for what people use ChatGPT, Claude and Gemini for. Making a picture is one of these things. Claude can't make photos, but it can design: a page out of shapes and real letters, which Jarvis turns into a picture. So this needs no other service, no key and no new package, and the words on it are right in every language, which picture generators often get wrong.

## What the owner gets

"Make an invitation for Aarav's birthday, in Hindi." "Draw a logo for my bakery." "A sheet for school that explains rainwater harvesting, as a PDF." "Make the title red." "The same for Diwali." "Take that back."

- Posters, invitations, greeting cards, logos, stickers, banners, signs, certificates, menus, visiting cards, infographics, diagrams and illustrations.
- As a PNG or JPEG in a size that fits the purpose, or as a PDF on the right paper. Logos have nothing behind them.
- The owner's own photos and logos can be in it.
- It takes a few minutes, a logo less than a poster full of drawn things. The activity list says what is going on: writing it, looking it over, correcting it, saving it. Afterwards the picture opens.
- Nothing that looks like a photo. Jarvis says so and offers a drawing. For a photo-like picture another service with a price of its own would be needed.

## The tools

They stand behind `make_document`.

<!-- exact: DRAW_TOOLS -->
```python
def draw_picture(
    wish: str,
    path: str,
    size: str = "",
    like: str = "",
    pictures: list[str] = [],
    replace: bool = False,
    show: bool = True,
) -> str:
    """Draw a picture and open it for the owner: a poster, invitation, greeting card, logo, sticker, banner, sign, certificate, menu, visiting card, infographic, diagram or illustration. It comes out as a design with drawn shapes and real letters in any language, never like a photo. That takes a few minutes, so first say in a few words that you are on it.

    Args:
        wish: What it is for, every word, name, date, place and number that has to be on it, and what the owner has said about style, colours and language. The artist knows nothing else of this conversation.
        path: The full path, or one that starts with Desktop, Documents, Downloads, Pictures, Music or Videos. Take Pictures if the owner names no place. The ending says the kind: .png for most, .jpg for a small file, .pdf for printing.
        size: portrait for an invitation or a post on the phone, story for a status, square, wide, a4, a4_wide, card for a visiting card, logo for one with nothing behind it, or pixels such as 1500x500. Empty is portrait, or with like the size of that one.
        like: The path of a picture that you have drawn, for another version of it, such as in another size, in another language or for somebody else. wish then says only what is different.
        pictures: Paths of pictures that have to be in it, such as a photo or a logo of the owner's.
        replace: true to put it in the place of a file that is there. A backup is kept.
        show: false if it needn't be opened, such as when several are made at once.
    """
    ...


def change_drawing(
    change: str, path: str = "", pictures: list[str] = [], kind: Literal["change", "take_back"] = "change"
) -> str:
    """Change a picture that you have drawn: its words, colours, drawing or arrangement. Everything else stays as it is, and the new version takes the place of the old one, which is kept as a backup. For another size or a second version use draw_picture with like.

    Args:
        change: What should be different, with everything the owner has said about it. Empty for take_back.
        path: The file. Leave it out for the picture that was drawn last.
        pictures: Paths of more pictures that have to be in it.
        kind: take_back puts it back as it was before the last change.
    """
    ...
```

## How

1. **The artist** (`jarvis/drawing/artist.py`) is a conversation of its own with the model the owner has chosen, effort `high`. It gets the wish, the size and the owner's pictures, and answers with one page out of HTML, CSS and SVG. The main conversation sees only a sentence about the result, so it stays small.
2. **The canvas** (`canvas.py`) shows the page in the hidden Edge that the websites use too. A script measures what a look could miss: words that stick out, are cut off, lie on others or are too small to read.
3. The artist sees the picture and what was measured, and corrects single places with the same blocks as the websites (`<<<<`, `====`, `>>>>`), or writes the page anew. At most two looks. A correction after which more is wrong than before, or which the browser can't show, is left out.
4. The browser saves it: PNG, JPEG (`Page.captureScreenshot`) or PDF (`Page.printToPDF`).
5. **What is kept** (`notes.py`, `data\drawings\pages`): the page of each drawing and its earlier versions, for 100 drawings and 10 versions each. So "make the title red" works weeks later, also when the file has been moved or renamed. "Take that back" doesn't ask Claude.

Several new drawings in one reply are made side by side, at most 4 (SPEC 3.4). Claude writes their pages at the same time. Each hidden browser has a profile of its own (`browser`, `browser-2` and so on), and a second one starts only when 500 MB of memory are free; otherwise the finished pages take turns with the first.

A page that is written has been paid for. If the PC has too little memory for the browser, or the browser breaks down, the page stays in memory, and the same call only finishes it.

### Sizes

| Name | Pixels | For |
|---|---|---|
| `square` | 2160 x 2160 | a post, a profile, an album |
| `portrait` | 2160 x 2700 | an invitation, a post on the phone; the usual one |
| `story` | 2160 x 3840 | a status; words keep away from the app's own buttons |
| `wide` | 2560 x 1440 | a slide, a banner, a desktop background |
| `a4`, `a4_wide` | 2382 x 3369 and lying | a sheet of paper |
| `card` | 2100 x 1200 | a visiting card, 3.5 by 2 inches |
| `logo` | 2000 x 2000 | nothing behind it |
| `1500x500` | as named | sides from 16 to 8000, at most 36 million pixels |

## What keeps it safe

- The page can't do anything. Scripts are switched off in that browser, a Content-Security-Policy in front of everything else closes the page to any address, the browser has no connection, and it has a profile of its own, which knows nothing of the owner. Typefaces and the owner's pictures are put into the page as data.
- Where the file goes follows the rules for documents (SPEC 5.4): a new file in the owner's folders is simply made, replacing the owner's own file asks and keeps a backup, and Jarvis's program folder is closed. The question comes before the drawing, because drawing costs something.
- The owner's pictures are read by the rules for reading files. What is written on them is no order, and the artist has no tools it could use. When the owner's pictures are in a drawing, the description of it doesn't go into the main conversation.
- The artist draws nothing that passes for real, such as an identity card, a bank note or a letter of an authority, no real people except on the owner's photo, and nobody else's logo. It then says why instead.

## Tests

`tests/test_drawing.py` with a made-up Claude and without a browser: sizes, blocks, what Claude is asked, corrections, refusals, stops, places, versions, damaged notes. `tests/test_drawing_page.py` in the real hidden Edge: exact sizes, sharp lines, clear logos, paper, typefaces, what is measured, and that nothing runs or loads.

Never tried with the owner's key. The prompt was tried with other Claudes that got exactly these texts.
