"""What Jarvis says by itself, in English and in Hindi. What it can't do without in other languages is in tongues.py."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from jarvis.language import has_devanagari, language_of
from jarvis.tongues import TONGUES

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from jarvis.language import Language


@dataclass(frozen=True)
class Line:
    """others: by language, as far as there are any. Any other language gets the English."""

    en: str
    hi: str
    others: dict[str, str] = field(default_factory=dict, compare=False, repr=False)

    def said_in(self, language: Language) -> str:
        return self.hi if language == "hi" else self.others.get(language, self.en)

    def filled(self, **values: Line | str | int) -> Line:
        """With its gaps filled. Where a value is a line too, each language gets its own words."""
        return Line(
            self.en.format(**{name: value.en if isinstance(value, Line) else value for name, value in values.items()}),
            self.hi.format(**{name: value.hi if isinstance(value, Line) else value for name, value in values.items()}),
            {language: text.format(**{name: value.said_in(language) if isinstance(value, Line) else value
                                      for name, value in values.items()}) for language, text in self.others.items()},
        )


def _known(name: str, en: str, hi: str) -> Line:
    """One that stands in tongues.py too."""
    return Line(en, hi, {code: tongue.lines[name] for code, tongue in TONGUES.items() if tongue.lines})


# The Hindi never tells whether a man or a woman speaks.
NOT_HEARD = _known("not_heard", "Sorry, I didn't catch that.", "माफ़ कीजिए, ठीक से सुनाई नहीं दिया।")
PC_STAYS_ON = _known(
    "pc_stays_on",
    "I didn't catch that, so the PC stays on.",
    "ठीक से सुनाई नहीं दिया, इसलिए कंप्यूटर चालू रहेगा।",
)
YES_OR_NO = _known("yes_or_no", "Sorry, was that a yes or a no?", "माफ़ कीजिए, हाँ या ना? एक बार फिर बोलिए।")
ONLY_ENGLISH = Line("I only understand spoken English right now.", "अभी सिर्फ़ अंग्रेज़ी में बोली गई बात समझ आती है।")
ONE_MOMENT = _known("one_moment", "One moment.", "एक मिनट।")
# Said as soon as the owner has asked for something to be done: for what is done in a moment, and for real work
AT_ONCE = (
    Line("Right away, sir.", "जी सर, अभी।"),
    Line("At once, sir.", "जी सर, तुरंत।"),
    Line("On it, sir.", "अभी लीजिए, सर।"),
)
GLADLY = (
    Line("Of course, sir.", "ज़रूर, सर।"),
    Line("Certainly, sir.", "बिल्कुल, सर।"),
    Line("Very good, sir.", "जी सर।"),
)
DONE = _known("done", "Done.", "हो गया।")
VIDEO_READY = Line("Your video is ready.", "आपका वीडियो तैयार है।")
VIDEO_FAILED = Line("The video couldn't be made.", "वीडियो नहीं बन पाया।")
VIDEO_STOPPED = Line("No new video was made.", "नया वीडियो नहीं बना।")
STEP_LIMIT = _known(
    "step_limit",
    "I've taken {n} steps on this and it isn't finished. Shall I carry on?",
    "इस पर {n} कदम हो चुके हैं और काम अभी बाकी है। आगे बढ़ूँ?",
)
COUNTDOWN = {
    "shut_down": _known("shut_down", "Shutting down in thirty seconds.", "तीस सेकंड में कंप्यूटर शट डाउन हो जाएगा।"),
    "restart": _known("restart", "Restarting in thirty seconds.", "तीस सेकंड में कंप्यूटर रीस्टार्ट हो जाएगा।"),
    "sleep": _known("sleep", "Going to sleep in thirty seconds.", "तीस सेकंड में कंप्यूटर स्लीप में चला जाएगा।"),
}

REMINDER = _known("reminder", "A reminder: {text}{end}", "याद दिला दूँ: {text}{end}")
LATE_REMINDER = _known(
    "late_reminder",
    "While I was away you had a reminder for {when}: {text}{end}",
    "इस बीच {when} बजे का एक रिमाइंडर था: {text}{end}",
)
ENDS = (".", "!", "?", "…", "।", "॥")
# For the built-in voice, which can't read a Hindi text.
UNREAD_REMINDER = "You have a reminder. It's on the screen."
LATE_UNREAD_REMINDER = "While I was away you had a reminder. It's on the screen."
WEEKDAYS = "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार".split()
MONTHS = "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()

# What Jarvis says without being asked, see herald.py
GOOD_MORNING = Line("Good morning{sir}.", "सुप्रभात।")
TODAY_IS = Line("It's {day}.", "आज {day} है।")
WEATHER_NOW = Line(
    "In {city} it's {n} degrees now, {sky}, with a high of {high} today.",
    "{city} में अभी {n} डिग्री है, {sky}, और आज {high} डिग्री तक जाएगा।",
)
HINDI_SKIES = {
    "clear": "आसमान साफ़ है",
    "partly": "हल्के बादल हैं",
    "cloud": "बादल छाए हैं",
    "fog": "कोहरा है",
    "drizzle": "बूँदाबाँदी है",
    "rain": "बारिश है",
    "snow": "बर्फ़ गिर रही है",
    "storm": "आँधी-तूफ़ान है",
}
TAKE_UMBRELLA = Line(
    "Take an umbrella: the chance of rain is {n} percent.",
    "छाता ले लीजिए, बारिश की संभावना {n} प्रतिशत है।",
)
ONE_REMINDER = Line("You have one reminder today, at {time}{about}.", "आज एक रिमाइंडर है, {time} बजे{about}।")
MANY_REMINDERS = Line(
    "You have {n} reminders today, the first at {time}{about}.",
    "आज {n} रिमाइंडर हैं, पहला {time} बजे{about}।",
)
WHAT_IT_SAYS = ": {}"
# What has become of a planned job, see plans.py
PLAN_DONE = Line(
    "While you were away I did what you had planned for {when}{about}. It's all in the window.",
    "आपके पीछे मैंने {when} बजे का तय काम कर दिया है{about}। सब कुछ विंडो में है।",
)
PLAN_FAILED = Line(
    "What you had planned for {when} didn't work{about}. The window says why.",
    "{when} बजे का तय काम नहीं हो पाया{about}। वजह विंडो में है।",
)
PLAN_MISSED = Line(
    "You had planned something for {when}, but I couldn't begin in time{about}. If you still want it, just say so.",
    "{when} बजे के लिए एक काम तय था, पर मैं समय पर शुरू नहीं कर पाया{about}। अब भी चाहिए तो बस कह दीजिए।",
)
BATTERY_LOW = Line(
    "The battery is down to {n} percent. Please plug in the charger.",
    "बैटरी {n} प्रतिशत रह गई है। चार्जर लगा लीजिए।",
)
DISK_FULL = Line(
    "Drive {drive} is almost full, with {n} gigabytes left. If you like, I can look for what takes up the space.",
    "{drive} ड्राइव लगभग भर चुकी है, सिर्फ़ {n} जीबी जगह बची है। कहिए तो देख लूँ कि जगह किसने घेरी है।",
)

# The questions on cards. None may end like a yes, not even roughly: when the microphone catches Jarvis's own voice,
# it must never agree.
LOOK_FIRST = _known(
    "look_first",
    "There is something on the screen to check first. Shall I carry on?",
    "स्क्रीन पर एक चीज़ देख लीजिए। आगे बढ़ूँ?",
)
OPEN_WEBSITE = Line(
    "That web page needs your OK. Shall I open it?",
    "इस वेब पेज के लिए आपकी इजाज़त चाहिए। खोलूँ?",
)
OPEN_DRAFT = Line(
    "The draft is on your screen to check. Shall I open it?",
    "ड्राफ़्ट स्क्रीन पर है, देख लीजिए। खोलूँ?",
)
READ_OUTSIDE = Line(
    "That file is outside your own folders. Shall I read it?",
    "यह फ़ाइल आपके अपने फ़ोल्डरों से बाहर है। पढ़ूँ?",
)
READ_PASSWORDS = Line(
    "That file may hold passwords. Shall I read it?",
    "इस फ़ाइल में पासवर्ड हो सकते हैं। पढ़ूँ?",
)
CREATE_FILE = Line(
    "That file goes outside your own folders. Shall I create it?",
    "यह फ़ाइल आपके अपने फ़ोल्डरों से बाहर बनेगी। बनाऊँ?",
)
ADD_TO_FILE = Line(
    "That file is outside your own folders. Shall I add to it?",
    "यह फ़ाइल आपके अपने फ़ोल्डरों से बाहर है। इसमें जोड़ूँ?",
)
OPEN_PAGE = Line(
    "{name} is a web page from somewhere else. Shall I open it?",
    "{name} कहीं और से आया हुआ वेब पेज है। खोलूँ?",
)
OPEN_UNKNOWN = Line(
    "{name} could run a program. Shall I open it?",
    "{name} से कोई प्रोग्राम चल सकता है। खोलूँ?",
)
CREATE_SCRIPT = Line(
    "That file could be run as a program. Shall I write it?",
    "यह फ़ाइल प्रोग्राम की तरह चल सकती है। लिखूँ?",
)
CREATE_PAGE = Line("That's a file for a web page. Shall I create it?", "यह वेब पेज की फ़ाइल है। बनाऊँ?")
ADD_TO_PAGE = Line("That's a file for a web page. Shall I add to it?", "यह वेब पेज की फ़ाइल है। इसमें जोड़ूँ?")
REPLACE_FILE = Line(
    "That replaces a file you already have, and I'd keep a backup. Shall I?",
    "इससे आपकी मौजूदा फ़ाइल बदल जाएगी, और पुरानी की कॉपी रहेगी। बदलूँ?",
)
MOVE_ONE = Line(
    "I'd like to move 1 item to the {folder} folder. Shall I?",
    "1 चीज़ {folder} फ़ोल्डर में ले जानी है। ले जाऊँ?",
)
MOVE_SEVERAL = Line(
    "I'd like to move {n} items to the {folder} folder. Shall I?",
    "{n} चीज़ें {folder} फ़ोल्डर में ले जानी हैं। ले जाऊँ?",
)
MOVE_TO_FOLDERS = Line(
    "I'd like to move {n} items to {m} folders. Shall I?",
    "{n} चीज़ें {m} फ़ोल्डरों में ले जानी हैं। ले जाऊँ?",
)
RENAME_FILE = Line("I'd like to rename a file. Shall I?", "एक फ़ाइल का नाम बदलना है। बदलूँ?")
RENAME_FOLDER = Line("I'd like to rename a folder. Shall I?", "एक फ़ोल्डर का नाम बदलना है। बदलूँ?")
RENAME_SEVERAL = Line("I'd like to rename {n} items. Shall I?", "{n} चीज़ों के नाम बदलने हैं। बदलूँ?")
RENAME_KIND = Line(
    "That turns it into another kind of file. Shall I rename it?",
    "इससे फ़ाइल का प्रकार ही बदल जाएगा। नाम बदलूँ?",
)
DELETE_FOLDER = Line(
    "I'd like to move the folder {name}, with everything in it, to the Recycle Bin. Shall I?",
    "{name} फ़ोल्डर, और उसमें जो कुछ है, रीसायकल बिन में डालना है। डालूँ?",
)
DELETE_ONE = Line(
    "I'd like to move 1 item to the Recycle Bin. Shall I?",
    "1 चीज़ रीसायकल बिन में डालनी है। डालूँ?",
)
DELETE_SEVERAL = Line(
    "I'd like to move {n} items to the Recycle Bin. Shall I?",
    "{n} चीज़ें रीसायकल बिन में डालनी हैं। डालूँ?",
)
# {when} is one of the three lines below them.
POWER = {
    "shut_down": Line("That would shut the PC down {when}. Shall I?", "{when} बाद कंप्यूटर शट डाउन होगा। ठीक रहेगा?"),
    "restart": Line("That would restart the PC {when}. Shall I?", "{when} बाद कंप्यूटर रीस्टार्ट होगा। ठीक रहेगा?"),
    "sleep": Line("That would put the PC to sleep {when}. Shall I?", "{when} बाद कंप्यूटर स्लीप में जाएगा। ठीक रहेगा?"),
}
AFTER_COUNTDOWN = Line("after a thirty second countdown", "तीस सेकंड")
IN_ONE_MINUTE = Line("in 1 minute", "1 मिनट")
IN_MINUTES = Line("in {n} minutes", "{n} मिनट")
START_WITH_WINDOWS = Line(
    "I'd open by myself whenever you sign in to Windows. Shall I?",
    "क्या विंडोज़ में साइन इन करने पर यह ऐप हर बार अपने आप खुले?",
)
LOOK_AT_SCREEN = Line(
    "I'd need to look at your screen for that. Shall I?",
    "इसके लिए आपकी स्क्रीन देखनी होगी। देखूँ?",
)
LOOK_THROUGH_CAMERA = Line(
    "I'd need to look through the camera for that. Shall I?",
    "इसके लिए कैमरे से देखना होगा। देखूँ?",
)
READ_CLIPBOARD = Line(
    "I'd need to read what you last copied. Shall I?",
    "इसके लिए आपका कॉपी किया हुआ टेक्स्ट पढ़ना होगा। पढ़ूँ?",
)
COPY_TEXT = Line("I'd like to copy a text for you. Shall I?", "आपके लिए एक टेक्स्ट कॉपी करना है। करूँ?")
RUN_SKILL = Line("I'd like to run the {name} skill. Shall I?", "{name} नाम की स्किल चलानी है। चलाऊँ?")
RUN_CHANGED_SKILL = Line(
    "The {name} skill has changed since you approved it. Shall I run it all the same?",
    "{name} नाम की स्किल का कोड बदल चुका है। फिर भी चलाऊँ?",
)
BUILD_SKILL = Line(
    "A new skill for that is written, and it's on the screen. Shall I test it and run it?",
    "इसके लिए एक नई स्किल लिखी जा चुकी है, स्क्रीन पर देख लीजिए। जाँचकर चलाऊँ?",
)
SAVE_SKILL = Line(
    "A new skill for that is written, and it's on the screen. Shall I test it and save it?",
    "इसके लिए एक नई स्किल लिखी जा चुकी है, स्क्रीन पर देख लीजिए। जाँचकर रख लूँ?",
)
RUN_SCRIPT = Line(
    "I'd need to run a small script for that. Shall I?",
    "इसके लिए एक छोटी स्क्रिप्ट चलानी होगी। चलाऊँ?",
)
USE_APP = Line("I'd need to use {app} for that. Shall I?", "इसके लिए {app} में जाना होगा। जाऊँ?")
DELETE_TALKS = Line(
    "I'd like to move earlier conversations to the Recycle Bin. Shall I?",
    "पुरानी बातचीत रीसायकल बिन में डालनी है। डालूँ?",
)
PLAN_IT = Line("Shall I plan that? It's on the screen.", "यह स्क्रीन पर है। प्लान कर दूँ?")
REMEMBER_IT = Line(
    "There is something on the screen that I could remember for good. Shall I?",
    "स्क्रीन पर एक बात है जो हमेशा के लिए याद रखी जा सकती है। याद रखूँ?",
)
EMPTY_BIN = Line(
    "That deletes what is in the Recycle Bin for good. Shall I?",
    "इससे रीसायकल बिन की सब चीज़ें हमेशा के लिए मिट जाएँगी। मिटाऊँ?",
)

# In other languages all problems are the same one. The window says which.
TROUBLE = _known("trouble", "", "").others

# By code, for the first sentence of what brain/problems.py says.
PROBLEMS = {
    "spend_limit": "आपके Anthropic अकाउंट की खर्च की सीमा पूरी हो गई है।",
    "on_hold": "Anthropic ने आपका अकाउंट रोक दिया है।",
    "offline": "Claude से संपर्क नहीं हो पा रहा है।",
    "timeout": "Claude ने जवाब देने में बहुत देर लगा दी।",
    "bad_key": "Claude अब आपकी key स्वीकार नहीं कर रहा है।",
    "no_credit": "आपके Anthropic अकाउंट में जार्विस के लिए क्रेडिट नहीं है।",
    "forbidden": "आपके Anthropic अकाउंट को यह मॉडल इस्तेमाल करने की इजाज़त नहीं है।",
    "no_model": "Claude का यह मॉडल अब उपलब्ध नहीं है।",
    "too_big": "यह Claude के लिए एक बार में बहुत ज़्यादा था, इसलिए नई बातचीत शुरू की है।",
    "first_bad_request": "Claude ने यह सवाल नहीं लिया, शायद आपके Anthropic अकाउंट में अभी क्रेडिट नहीं है।",
    "bad_request": "Claude यह बातचीत आगे नहीं बढ़ा पाया, इसलिए नई शुरू की है।",
    "rate_limit": "आपके अकाउंट से Claude को बहुत ज़्यादा सवाल जा रहे हैं।",
    "overloaded": "Claude अभी बहुत व्यस्त है।",
    "server": "Claude की तरफ़ कुछ गड़बड़ हुई है।",
    "cut_off": "जवाब के बीच में Claude से कनेक्शन टूट गया।",
    "bad_reply": "Claude का जवाब पढ़ा नहीं जा सका।",
    "refused": "Claude की सुरक्षा जाँच ने वह जवाब रोक दिया, इसलिए उसे हटा दिया है।",
    "refused_again": "Claude की सुरक्षा जाँच यह बातचीत बार-बार रोक रही है, इसलिए नई शुरू की है।",
    "too_long": "जवाब बहुत लंबा हो गया और बीच में कट गया।",
    "context_full": "यह बातचीत बहुत लंबी हो गई थी, इसलिए नई शुरू की है।",
    "pause_limit": "वेब सर्च बहुत लंबी चली, इसलिए उसे रोक दिया है।",
    "ended_early": "जवाब पूरा होने से पहले ही रुक गया।",
    "internal": "जार्विस के अंदर कुछ गड़बड़ हो गई।",
}


def fixed_lines() -> list[Line]:
    """Those without gaps, which are always the same."""
    found: list[Line] = []
    for value in list(globals().values()):
        values = value.values() if isinstance(value, dict) else value if isinstance(value, tuple) else (value,)
        found += [line for line in values if isinstance(line, Line) and "{" not in line.en]
    return found


def say_line(line: Line, language: Language, say: Callable[..., None]) -> None:
    """Says it in one language. With any but English goes the English, for the built-in voice."""
    # voice/text.py needs this file too.
    from jarvis.voice.text import speakable

    if (text := line.said_in(language)) != line.en:
        say(speakable(text, language), speakable(line.en))
    else:
        say(speakable(line.en))


def reminder_line(text: str, when: Line | None = None) -> Line:
    """A reminder in both languages, with `when` only if it is late. The window shows the English one."""
    end = "" if text.endswith(ENDS) else Line("।" if has_devanagari(text) else ".", "।")
    return (LATE_REMINDER if when else REMINDER).filled(text=text, when=when or "", end=end)


def spoken_reminder(text: str, when: Line | None = None) -> Line:
    """The same for the voice. The built-in one only says that there is a reminder if it can't read the text."""
    line = reminder_line(text, when)
    if language_of(text) in ("en", None):
        return line
    return Line(LATE_UNREAD_REMINDER if when else UNREAD_REMINDER, line.hi, line.others)


def card_line(spoken: str, spoken_hindi: str) -> Line:
    """The question of a card. What exactly it asks is on the screen, and there are few lines in other languages."""
    return Line(spoken, spoken_hindi or spoken, LOOK_FIRST.others)


def other_lines() -> list[str]:
    """Those without gaps in all languages but English and Hindi. The voice gets them just as they are here."""
    return [unicodedata.normalize("NFC", text) for tongue in TONGUES.values() for text in tongue.lines.values() if "{" not in text]


def when_due(due: datetime, now: datetime) -> Line:
    """When a late reminder was due, no more exactly than needed."""
    time = f"{due:%H:%M}"
    days = (now.date() - due.date()).days
    if days == 0:
        return Line(time, time)
    if days == 1:
        return Line(f"yesterday at {time}", f"कल {time}")
    if days < 7:
        return Line(f"{due:%A} at {time}", f"{WEEKDAYS[due.weekday()]} {time}")
    return Line(f"{due.day} {due:%B} at {time}", f"{due.day} {MONTHS[due.month - 1]} {time}")
