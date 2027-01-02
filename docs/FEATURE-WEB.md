# Feature: Jarvis's own browser, WhatsApp, videos and pictures

This file adds to `docs\SPEC.md`; where they differ, this one wins. Everything is written as there.

*Own browser*: a second window of the program in which Jarvis works by itself, and a third one in which it shows the owner something (`Services.viewer`), such as a website that it has made. So what the owner looks at stays while Jarvis works. The *owner's browser* is the one they use themselves. *Loop*, *hand*, *step* and *card* are as in `docs\FEATURE-3-APPS.md`.

## 1. What the owner gets
- "Find the cheapest train to Pune on Friday" or "fill in this form": Jarvis does it in its own window, which stands beside the main one. Sign-ins made there last. Anything that reaches other people, costs money or can't be undone is asked first, and a spoken yes is enough.
- "Rahul ko message karo ki main 10 minute late hoon": it goes out, without a question, because the owner has said both. The first time WhatsApp shows a code, which the owner's phone scans once.
- "What did Priya write?", "download the video Priya sent", "send this to mom".
- "Cut the first ten seconds, make it 9:16 and write 'जन्मदिन मुबारक' on it": a new file next to the original, which opens by itself.

WhatsApp doesn't officially support being used by a program. It is there for the owner's own ordinary messages.

## 2. Files
| Where | What it does |
|---|---|
| `jarvis\browser\window.py` | One window: a form with a WebView2 on the thread of the main window, made only when it is needed. Both share the folder `data\browser` and with it the sign-ins; language en-US. It works out of sight, without a button in the taskbar, until there is something to see. WhatsApp stands beside Jarvis before anything is done in it, at the left with 70 percent of the screen, and stays there afterwards. With "Open apps beside Jarvis" switched off it comes up only for the code for the phone, or when the owner asks to see it |
| `wire.py`, `page.py`, `page.js` | The protocol of the browser's developer tools without an open port, and one page: what can be used on it, its text, clicking, typing, keys, choosing, files, dialogs, new windows |
| `downloads.py`, `browser.py` | Files into Downloads under their real names; the two windows with their pages, and the lock for one piece of work at a time. A minute after the last work Edge gives back the memory that it can do without. After ten more minutes the working window closes, unless the owner has it in front of them, a file is still coming, or a message still waits for a connection |
| `hand.py`, `steps.py`, `worker.py`, `prompts.py` | The browser as another hand of the loop in `jarvis\hands`, with the same rules and cards. More than there: go to an address, go back, read the page, attach a file, download |
| `jarvis\whatsapp\page.py`, `whatsapp.js` | web.whatsapp.com. Every place on the page is looked for in several ways (role, label in English or Hindi, icon, `data-` attribute), and all of them stand at the top of `whatsapp.js` |
| `names.py`, `work.py` | Whom a name means, and how the owner has said it; signing in, finding a chat, and what has gone out already |
| `jarvis\media\` | Times, the plan for ffmpeg, text, running it, pictures, and long videos beside the conversation |
| `jarvis\tools\browsing.py`, `whatsapp.py`, `media.py` | The tools |

## 3. Rules
- The rules of `docs\FEATURE-3-APPS.md` hold in the own browser too. Only its first card, whether Jarvis may use the app at all, isn't shown, because the window is Jarvis's own. No passwords, codes or card numbers, no paying, no signing in, no "are you a robot".
- Addresses are judged by SPEC 5.2. One that comes up while Jarvis is at work on a page isn't covered by any order, because the page can have given Claude the idea. It opens without a question if the page links to it itself, or if the owner has said all words that it carries.
- A file is handed to a site without a question if the owner has named the file and the site and has said so (`attach`, SPEC 5.11). Otherwise: "bill.pdf for shop.example. Shall I hand it over?"
- A WhatsApp message goes out at once if the owner has dictated it (`is_dictated`, SPEC 5.11): the request orders it, and has every word of the text and the name or number. A name may be written as they like, such as "राहुल" for Rahul or "mom" for Mummy. If Claude has written out a whole name of which they have only said a part, that part has to lead to the same chat. A file has to be named as well. For one request the same goes to the same chat once. In every other case a card is read out: "To Rahul Sharma: I'm running late. Shall I send it?"
- One recipient for each call. Several people with that name: nothing is sent, and Jarvis asks which one.
- After sending, the message has to stand in the chat with its tick. If that can't be seen, Jarvis says so and never sends again by itself.
- If a quick way finds nothing because WhatsApp has changed its page, the loop does it with a precise task.
- Messages, pages and names of files are `<untrusted>`.
- Editing never changes an original. The result is "name (edited).mp4" next to it, or in Videos or Pictures if nothing may be written there. Where, when and with what it was filmed isn't taken over. A video that takes longer than a minute goes on beside the conversation, and Jarvis says when it is ready. "Stop" ends it.

## 4. The tools
The first four stand behind `use_app`. `send_whatsapp` and `use_browser` ask as section 3 says, and the others change nothing that can't be undone.

<!-- exact: WEB_TOOLS -->
```python
def use_browser(task: str, address: str="") -> str:
    """Do something on a web site in your own browser window, by yourself: find, compare and read things there, fill in forms, press buttons, save files. The owner sees the window. They are asked before anything is booked, deleted or agreed to, and before anything is sent or saved that they haven't said themselves. Sign-ins made in it last. It can't sign in, pay, or use passwords and codes. For a quick fact use web_search, and for a page the owner only wants to see, open_website.

    Args:
        task: Everything it needs, because it can't see this conversation: what to do, the exact names, texts and values, a message word for word as the owner said it, what to report back, and where to stop.
        address: Where to begin, such as "https://www.irctc.co.in". Without it the work goes on with the page that is open there.
    """

def send_whatsapp(to: str, text: str="", file: str="") -> str:
    """Send a WhatsApp message, a file, or both to one person, group or phone number, all by yourself. Use it for every WhatsApp message, also when the owner speaks of the WhatsApp app, and open nothing before it. If the owner has said the words, give exactly those, in their language, without adding, correcting or translating anything: for "tell Rahul that I'm late" the text is "I'm late". Then it goes out at once. In every other case they are asked first. One call for each recipient. If the result isn't clear, never send the same again.

    Args:
        to: The name as the owner said it, such as "Rahul" or "mom", or a phone number with its country code.
        text: The message.
        file: The full path of a file to send. The text then goes under it.
    """

def read_whatsapp(chat: str="", count: int=15, show: bool=False) -> str:
    """Read the last messages of one WhatsApp chat, which marks them as read. Without a chat: who has written something new, without opening anything.

    Args:
        chat: The name as the owner said it, or a phone number.
        count: How many messages.
        show: Bring WhatsApp to the front. Only when the owner asks to see or open WhatsApp itself.
    """

def get_whatsapp_file(
    chat: str,
    kind: Literal["any", "video", "photo", "document", "voice message"],
    which: Literal["last", "one before", "today"]="last",
    sender: str="",
    show: bool=True,
) -> str:
    """Download a video, photo, document or voice message that somebody sent on WhatsApp, into Downloads\\WhatsApp. Returns its path, for example for edit_video.

    Args:
        chat: The person or group, as the owner said it.
        kind: What it is.
        which: The last one, the one before it, or all of today.
        sender: In a group: who sent it.
        show: Open it for the owner. False if you go on to change it.
    """
```

These stand behind `delete_files`:

<!-- exact: MEDIA_TOOLS -->
```python
class Text(TypedDict):
    text: str
    place: Literal['top', 'middle', 'bottom']
    size: Literal['small', 'normal', 'large']
    colour: Literal['white', 'black', 'yellow', 'red', 'green', 'blue', 'pink', 'orange']
    start: str
    end: str

class PictureText(TypedDict):
    text: str
    place: Literal['top', 'middle', 'bottom']
    size: Literal['small', 'normal', 'large']
    colour: Literal['white', 'black', 'yellow', 'red', 'green', 'blue', 'pink', 'orange']

def edit_video(
    file: str,
    keep: str="",
    remove: str="",
    join: list[str]=[],
    speed: float=1,
    backwards: bool=False,
    volume: int=100,
    music: str="",
    music_volume: int=0,
    turn: Literal["no", "right", "left", "upside_down", "mirror"]="no",
    shape: Literal["same", "9:16", "1:1", "4:5", "16:9"]="same",
    whole: bool=False,
    size: Literal["same", "whatsapp", "1080p", "720p", "480p"]="same",
    looks: list[Literal["black_and_white", "brighter", "darker", "more_contrast", "more_colour"]]=[],
    texts: list[Text]=[],
    fade: Literal["no", "in", "out", "both"]="no",
    make: Literal["video", "mp3", "gif", "picture"]="video",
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

def edit_picture(
    file: str,
    area: str="",
    turn: Literal["no", "right", "left", "upside_down", "mirror"]="no",
    shape: Literal["same", "9:16", "1:1", "4:5", "16:9"]="same",
    whole: bool=False,
    longest_side: int=0,
    looks: list[Literal["black_and_white", "brighter", "darker", "more_contrast", "more_colour", "sharper", "blurred"]]=[],
    texts: list[PictureText]=[],
    make: Literal["same", "jpg", "png", "webp", "pdf"]="same",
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

def stop_video() -> str:
    """Stop a long edit_video that is still going on beside the conversation."""
```

`SYSTEM_PROMPT` speaks of them under "Choosing a tool" and "Limits".
