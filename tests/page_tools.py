"""The page of the window in a headless Edge: with a stand-in for pywebview that only takes notes, or joined to a running App."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import desk_data
from devtools import HeadlessEdge, Page
from jarvis.voicepanel import LANGUAGE_ROWS

METHODS = ("ready", "expect", "send_text", "stop", "stop_power", "answer_card", "set_mic", "set_voice", "new_conversation", "open_link", "open_key_page", "save_key",
           "open_voice_panel", "close_voice_panel", "use_built_in_voice", "open_voice_page", "save_voice_key", "choose_voice", "hear_voice", "choose_language", "desk",
           "talk", "open_model_panel", "close_model_panel", "choose_model", "use_model_before", "open_price_page",
           "open_talks", "close_talks", "find_talks", "delete_talk", "keep_talks", "open_talk", "attach", "detach", "copy",
           "open_settings", "close_settings", "open_key_panel", "close_key_panel", "connect_whatsapp", "set_effort", "set_wake_threshold", "set_briefing",
           "set_warnings", "set_startup", "forget_fact")
# The three of F1, and what is left on this PC, whose screen is too low for the usual window.
SIZES = {"normal": (1106, 700), "small": (766, 520), "large": (1700, 950), "here": (1106, 608)}
# The whole screen of most PCs, and the same with a title bar and the taskbar
SIZES |= {"screen": (1280, 720), "maximised": (1280, 650)}
BLUE, AMBER, RED = "#1E9BFF", "#FFB02E", "#FF5560"
STATES = {  # word, signal colour in the look "blue", speed of the rings, the bars around them
    "starting": ("STARTING", BLUE, 3, "dark"), "no_key": ("NO KEY", AMBER, 0, "dark"), "idle": ("STANDING BY", BLUE, 1, "dark"),
    "listening": ("LISTENING", BLUE, 3, "level"), "thinking": ("THINKING", BLUE, 12, "chase"), "speaking": ("SPEAKING", BLUE, 4, "level"),
    "approval": ("NEEDS YOUR OK", AMBER, 0, "full"), "error": ("PROBLEM", RED, 0, "dark")}
HINTS = {"starting": "Getting ready. You can type already.", "no_key": "Jarvis needs your Claude key first.", "idle": 'Say "Hey Jarvis", or type below.',
         "listening": "Anything else? No need to say my name.", "thinking": "Working on it.",
         "speaking": 'To interrupt, click the ring or say "Hey Jarvis".', "approval": "Say yes or no, or choose on the card.",
         "error": "See the message in the conversation."}
BRIDGE = """
(() => {
  window.taken = [];
  const api = {};
  for (const name of %s) {
    api[name] = (...given) => {
      window.taken.push({name, given: JSON.parse(JSON.stringify(given)), at: performance.now()});
      if (window.toPython) window.toPython(JSON.stringify([name, given]));
      return Promise.resolve(null);
    };
  }
  window.pywebview = {token: "test", platform: "edgechromium", api};
  window.dispatchEvent(new CustomEvent("pywebviewready"));
})()""" % json.dumps(METHODS)


def show(page: Page, folder: Path, look: str = "blue") -> None:
    """Loads the page as the window does. The bridge comes after it, as in pywebview."""
    from jarvis.ui.bridge import build_page
    file = folder / "page.html"
    file.write_text(build_page(look), encoding="utf-8")
    seen = len(page.events)
    page.call("Page.navigate", url=file.as_uri())
    page.wait_event("Page.loadEventFired", after=seen)
    page.run(BRIDGE)
    page.wait('document.body.dataset.ready === "1"')
    # The parts come in one after another. Only test_desk_page.py looks at that.
    page.run('document.getAnimations().filter(one => one.effect.getComputedTiming().endTime < Infinity).forEach(one => one.finish())')


def send(page: Page, *events: dict[str, Any]) -> None:
    page.run(f"jarvis.receive({json.dumps(events)})")
    if [e["state"] for e in events if e["type"] == "state"][-1:] == ["idle"]:
        # Shown only when it lasts (8.4). On battery the first picture of a new browser takes seconds.
        page.wait('document.body.dataset.state === "idle"', seconds=10)
    page.run("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(1))))")


def state(name: str, hint: str | None = None) -> dict[str, Any]:
    return {"type": "state", "state": name, "word": STATES[name][0], "hint": HINTS[name] if hint is None else hint}


def taken(page: Page, name: str) -> list[list[Any]]:
    """What the page asked Python for."""
    return [t["given"] for t in page.run("window.taken") if t["name"] == name]


def card(number: str = "c1", *, title: str = "Run this PowerShell script?", rows: list[list[str]] | None = None,
         blocks: list[dict[str, str]] | None = None, yes: str = "Yes, run it", remember: str = "", seconds: int = 120) -> dict[str, Any]:
    return {"type": "card", "id": number, "title": title,
            "rows": [["Purpose", "Lists the biggest files."]] if rows is None else rows,
            "blocks": [{"label": "Script", "kind": "code", "text": "Get-Date"}] if blocks is None else blocks, "yes": yes, "remember_label": remember,
            "seconds": seconds}


def conversation() -> list[dict[str, Any]]:
    """A window in the middle of its work: something in every part of it, and words that are too long for a line."""
    from fake_claude import MARKDOWN
    path = "C:\\Users\\Ann\\Documents\\" + "a-very-long-folder-name-without-any-space" * 3 + "\\holiday.jpg"
    return [
        {"type": "mic", "state": "on"}, {"type": "voice", "on": True}, {"type": "can_stop", "on": True},
        {"type": "status", "time": "14:32", "battery": "82%, charging", "cpu": "12%", "memory": "6.1 of 7.7 GB", "cost": "under $0.01"},
        {"type": "notice", "id": "no_mic", "text": "Jarvis can't hear you, because Windows doesn't let apps use the microphone. Open Settings, Privacy and "
                                                   "security, Microphone, and switch on access for desktop apps.", "action": "mic", "action_label": "Try again",
         "link": ""},
        {"type": "reminder", "id": "r1", "text": "Call the dentist about the appointment on Thursday."},
        {"type": "user", "text": "How much battery do I have, and what is using the memory?", "spoken": True, "time": "14:31"},
        {"type": "reply_open", "time": "14:31"}, {"type": "reply_note", "text": "I'll check the battery first."},
        {"type": "reply_text", "text": MARKDOWN}, {"type": "reply_break"}, {"type": "reply_text", "text": f"It is in {path}."},
        {"type": "sources", "items": [{"title": "Train times", "url": "https://trains.example/leeds", "host": "trains.example"},
                                      {"title": "A title that goes on for a very long time, because some pages have titles like that",
                                       "url": "https://www.station.example/map", "host": "www.station.example"}]},
        {"type": "reply_close", "note": ""},
        {"type": "user", "text": path, "spoken": False, "time": "14:32"}, {"type": "reply_open", "time": "14:32"},
        {"type": "reply_text", "text": "Working on it."}, {"type": "reply_close", "note": "Stopped"},
        {"type": "problem", "text": "Your Anthropic account has no credit for Jarvis. Add some on the billing page, then ask again. If you pay for Claude Max, Ultra or "
                                    "Team, you can claim monthly API credit on claude.ai, in the settings under Billing.", "link_label": "Open the billing page",
         "link": "https://platform.claude.com/settings/billing"},
        *[{"type": "step", "id": f"s{n}", "label": label, "detail": detail, "status": status, "seconds": 1.2} for n, (label, detail, status) in enumerate([
            ("Checking the PC", "", "done"), ("Finding files", "*.jpg in Pictures", "failed"), ("Reading the clipboard", "", "declined"),
            ("Building a skill", "rename holiday photos by the date on which they were taken", "stopped"), ("Moving files", path, "not_run"),
            ("Searching the web", "trains to Leeds", "running"), ("Looking at the screen", "", "waiting")])],
        {"type": "agents", "skill": "rename holiday photos", "round": 2, "agents": [
            {"name": "Architect", "state": "done", "note": "Plan ready"}, {"name": "Coder", "state": "working", "note": "Writing the code"},
            {"name": "Tester", "state": "failed", "note": "Tests failed"}, {"name": "Executor", "state": "idle", "note": ""}]},
        {"type": "countdown", "text": "Shutting down", "seconds": 30, "at": ""},
        {"type": "next", "text": f"And then tell me which of these files is the biggest one:\n{path}"},
        {"type": "hint", "text": "Answer the card first: type yes or no, or press Esc for no."},
    ]


SCENES = [*STATES, "empty", "countdown", "planned", "scrolled up", "building", "card", "short card", "key panel"]
# The desk around the conversation: with an ordinary PC in all scenes above except "empty", and here with extremes and with what opens over it.
DESK_SCENES = ["full", "bare", "large", "launcher", "folders", "timer", "day", "city", "programs", "links", "week", "topics", "looks"]


def scene(name: str) -> list[dict[str, Any]]:
    """What stands in the window for one picture. A build and a countdown have pictures of their own, because they don't go on at the same time."""
    if name == "empty":
        return []
    if name in DESK_SCENES:
        # Nothing of the conversation is as long here, because the scenes above have that.
        words = [{"type": "mic", "state": "on"}, {"type": "voice", "on": True}, {"type": "voice_used", "text": "Voice: Callum", "can_open": True},
                 {"type": "user", "text": "What is on my desk?", "spoken": True, "time": "14:31"}, {"type": "reply_open", "time": "14:31"},
                 {"type": "reply_text", "text": "Everything you need, sir."}, {"type": "reply_close", "note": ""}, state("idle")]
        return [*(desk_data.bare() if name == "bare" else desk_data.full() if name in ("full", "timer", "links") else desk_data.usual()), *words]
    left_out = {"agents", "countdown"} - {{"building": "agents", "planned": "countdown"}.get(name, name)}
    events = [e for e in conversation() if e["type"] not in left_out]
    if name == "planned":
        events = [e | {"text": "Going to sleep", "at": "21:10"} if e["type"] == "countdown" else e for e in events]
        events.append({"type": "reminder", "id": "r2", "text": "Water the plants."})
    return [*desk_data.usual(), *events, state(name if name in STATES else {"building": "thinking", "key panel": "no_key", "card": "approval", "short card": "approval"}.get(name, "idle"))]


# The voice panel, with the longest names and texts that can come (H21 of docs/FEATURE-1-ELEVENLABS.md).
SCRIPT = "<img src=x onerror=alert(1)>"
VOICE_NAMES = ["W" * 40, SCRIPT, "Alexander the Great of the Western Isles", "Donau-Dampfschifffahrts-Gesellschaftsrat", "i" * 40, "Dr. Ada M. W. Q. Lovelace-Montgomery III",
               "\u0906\u0930\u094d\u0925\u0930 " * 6 + "\u0905\u092c\u0915\u0921", "\u202eretne sdrawkcab si eman siht fo flah en"]
ABOUT = "male, south african, a deep and calm voice for long stories, may stop on 31 December"
A_VOICE = {"type": "voice_panel", "open": True, "has_key": True, "message": "", "kind": "info", "voices": [], "chosen": "",
           "language": "auto", "languages": LANGUAGE_ROWS}
VOICE_SCENES: dict[str, dict[str, Any] | None] = {
    "status line": None,
    "voice key": A_VOICE | {"has_key": False},
    "voice key refused": A_VOICE | {"has_key": False, "kind": "error", "message": "That key isn't allowed to read your voices. On the key page, allow text to speech, speech to text and "
                                                                                  "reading voices, then paste the key here again."},
    "eight voices": A_VOICE | {"voices": [{"id": f"v{n}", "name": name, "about": ABOUT} for n, name in enumerate(VOICE_NAMES)], "chosen": "v1", "kind": "error",
                               "message": "ElevenLabs doesn't let Jarvis use this voice. Choose another one. ElevenLabs says: " + "W" * 200},
    "no voices": A_VOICE | {"kind": "busy", "message": "Getting your voices..."},
}

# The panel of the models (5.4 of docs/FEATURE-6-MODEL.md): the four of 2.6, and the longest that can come.
FOUR_MODELS = [
    {"id": "claude-fable-5-2", "name": "Fable 5.2", "about": "The most capable, slower, and about twice the price of Opus.",
     "price": "About 26 cents to begin, then about 2 cents for a simple request."},
    {"id": "claude-opus-5-6", "name": "Opus 5.6", "about": "Strong at long and tricky tasks. Jarvis was built and tried with it.",
     "price": "About 13 cents to begin, then about 1 cent for a simple request."},
    {"id": "claude-sonnet-5-6", "name": "Sonnet 5.6", "about": "Quicker, at half the price of Opus.", "price": "About 6 cents to begin, then less than a cent for a simple request."},
    {"id": "claude-haiku-5-5", "name": "Haiku 5.5", "about": "The quickest, and it costs next to nothing. For simple requests.",
     "price": "Less than a cent to begin, then less than a cent for a simple request."},
]
A_MODEL = {"type": "model_panel", "open": True, "models": FOUR_MODELS, "chosen": "claude-opus-5-6", "before": "", "message": "", "kind": "info"}
LONG_MODEL = "claude-" + "W" * 40
VOICE_SCENES |= {
    "four models": A_MODEL | {"before": "Fable 5.2", "kind": "ok", "message": "Jarvis uses Opus 5.6 from your next request on."},
    "nine models": A_MODEL | {"models": [*FOUR_MODELS, *({"id": f"m{n}", "name": name, "about": "", "price": "Its price is on Anthropic's price page."}
                                                         for n, name in enumerate((LONG_MODEL, SCRIPT, "claude-odd-1", "Opus 5.5", "Fable 5")))],
                              "chosen": "m0", "before": LONG_MODEL, "kind": "error",
                              "message": f"Jarvis couldn't check {LONG_MODEL}, so it stays with {LONG_MODEL}. There is no internet connection."},
}


def prepare_voice(page: Page, name: str) -> None:
    """One of the scenes above, over a conversation and a status line that is as full as it can be."""
    send(page, *desk_data.usual(), *[e for e in conversation() if e["type"] not in ("agents", "countdown")], state("idle"),
         {"type": "status", "time": "14:32", "battery": "82%, charging", "cpu": "100%", "memory": "6.1 of 7.7 GB", "cost": "under $0.01"},
         {"type": "voice_used", "text": f"Voice: {VOICE_NAMES[0]}", "can_open": True})
    if event := VOICE_SCENES[name]:
        send(page, event)
    settle(page, 0.4)


def hold(page: Page, value: int, bands: list[int] | None = None, kind: str = "level") -> None:
    """A voice that goes on and on with the same sound, as the engine would send it: a new piece every 80 ms. 0 ends it."""
    event = {"type": kind, "value": value} | ({"bands": [bands, bands]} if bands else {})
    page.run("""event => { clearInterval(window.voice); if (event) { jarvis.receive([event]); window.voice = setInterval(() => jarvis.receive([event]), 80); } }""",
             event if value or bands else None)


# How strong the tones of a spoken vowel are, from the deepest to the sharpest
A_VOWEL = [38, 71, 88, 64, 52, 83, 97, 76, 48, 39, 58, 72, 61, 40, 28, 33, 45, 37, 22, 14, 9, 4]
KEY_PANEL = {"type": "key_panel", "open": True, "kind": "error",
             "message": "That isn't a whole Claude key. It starts with sk-ant- and is about 100 characters long. The key page shows a key only once, so if you can't "
                        "see yours any more, create a new one there and paste it here."}


def prepare(page: Page, name: str) -> None:
    """Brings the window into one of the scenes."""
    send(page, *scene(name))
    if name in ("listening", "speaking"):
        hold(page, 16 if name == "listening" else 9, A_VOWEL if name == "listening" else [round(tone * .6) for tone in A_VOWEL])
    if name == "scrolled up":
        page.run('document.getElementById("log").scrollTop = 40')
        settle(page)
        send(page, {"type": "reply_open", "time": "14:33"}, {"type": "reply_text", "text": "New words at the end."}, {"type": "reply_close", "note": ""})
    if name == "card":
        send(page, long_card())
    if name == "short card":
        send(page, card(title="Read what you last copied?", rows=[["What happens", "The copied text is sent to Anthropic."]], blocks=[],
                        yes="Yes, read it", remember="Yes, until Jarvis closes"))
    if name == "key panel":
        send(page, KEY_PANEL)
    opened = {"large": "#large", "launcher": "#menu", "folders": "#menu", "timer": "#clock", "day": "#days .today", "city": "#city", "programs": "#cpu", "links": "#links-edit",
              "week": "#sky", "topics": "#topic", "looks": "#colours"}
    if name in opened and page.run("place => document.querySelector(place).checkVisibility()", opened[name]):
        page.run("place => document.querySelector(place).click()", opened[name])
        after = {"launcher": desk_data.apps, "programs": desk_data.programs, "city": desk_data.cities}
        if name in after:
            send(page, after[name]())
        if name == "folders":
            page.run('document.querySelector("#launcher-tabs [data-tab=folders]").click()')
    settle(page, 0.4)


def long_card() -> dict[str, Any]:
    """The card of the workshop, with everything a card can hold."""
    code = "\n".join(["import shutil", "", "def run(folder: str) -> str:", "    # " + "a long line that has to wrap " * 12]
                     + [f"    step_{n} = folder + '{n}'" for n in range(60)] + ["    return 'done'"])
    return card(title="The skill has changed. Run the new version?", rows=[
        ["Skill", "rename holiday photos: Renames the photos in a folder by the date on which they were taken."],
        ["Planned files", "Renames the .jpg files in C:\\Users\\Ann\\Pictures\\" + "Holiday" * 12], ["Planned network use", "None"], ["Planned apps", "None"],
        ["What happens", "If you say yes, Jarvis runs the tests. If they pass, it runs the skill once with the inputs below and saves it."],
        ["Warning", "This is new code. It can do anything you can do on this PC."], ["Round", "2 of 4"]],
        blocks=[{"label": "What changed", "kind": "diff", "text": "skill.py\n import shutil\n-old = 1\n+new = 2\n…\n     return 'done'\n+\n+# the end"},
                {"label": "Plan", "kind": "text", "text": "Read the date from each photo and rename the file."},
                {"label": "Inputs for this run", "kind": "text", "text": "folder = C:\\Users\\Ann\\Pictures\\Holiday"},
                {"label": "Code (skill.py)", "kind": "code", "text": code}, {"label": "Tests (test_skill.py)", "kind": "code", "text": code}],
        yes="Yes, test and run it", seconds=600)


class LivePage:
    """The page and an App, joined by the real PageSender and PageApi before the app starts (2.5). Only pywebview itself is missing."""

    def __init__(self, page: Page, jarvis: Any, folder: Path) -> None:
        from jarvis.ui.bridge import PageApi, PageSender, make_post
        self.page, self.jarvis = page, jarvis
        self.sender = PageSender(self._run_js)
        self.api = PageApi(make_post(jarvis.app, self.sender))
        self.scripts: list[str] = []
        self._using, self._closed = threading.Lock(), False
        page.call("Runtime.addBinding", name="toPython")
        page.on_binding = self._from_page
        jarvis.app.bus.subscribe(self.sender.push)
        jarvis.app.start()
        show(page, folder)

    def _run_js(self, script: str) -> Any:
        with self._using:
            if self._closed:
                return None
            self.scripts.append(script)
            return self.page.run(script)

    def _from_page(self, payload: str) -> None:
        name, given = json.loads(payload)
        threading.Thread(target=getattr(self.api, name), args=given, daemon=True).start()

    def close(self) -> None:
        """Afterwards nobody uses the page any more, so it can go. The app may still be in the middle of something."""
        self.sender.stop()
        with self._using:
            self._closed = True


def settle(page: Page, seconds: float = 0.12) -> None:
    """For things the page draws a moment later, such as a stretch that is drawn at most ten times a second."""
    time.sleep(seconds)
    page.run("new Promise(done => requestAnimationFrame(() => done(1)))")


def new_page(edge: HeadlessEdge, size: str = "normal") -> Page:
    return edge.open(*SIZES[size])
