"""Which requests a quicker and cheaper model can do as well, with "Auto".

"quick" is for greetings, short questions and simple commands such as "play" and "open". "steps" is for messages,
reminders and a few steps in an app, where a mistake would reach other people. All else is for the chosen model.

It works on the words alone, costs nothing and takes no time. When in doubt it says no: a small thing that the strong
model does costs a few cents, but a big thing that the small one does costs the owner a good answer.
"""

from __future__ import annotations

import re
from typing import Literal

Kind = Literal["", "quick", "steps"]

MOST_WORDS = 12
LONGEST_TEXT = 90
# Above so many tokens the small model would have to read so much anew that nothing is saved.
LARGEST_TALK = 60_000
# The model for the steps costs more, so for that one it is less.
LARGEST_FOR_STEPS = 40_000
# A command can have the words of a message in it.
LONGEST_COMMAND = 300

_GREETING = re.compile(
    r"(?:(?:hey|hi|hello|hiya|yo|good (?:morning|afternoon|evening|night)|thanks|thank you|thank you so much|thanks a lot"
    r"|how are you|how are you doing|how's it going|what's up|bye|goodbye|see you|namaste|namaskar|shukriya|dhanyavaad"
    r"|kaise ho|kaise hain|kaise hain aap|aap kaise hain|नमस्ते|नमस्कार|शुक्रिया|धन्यवाद|कैसे हो|आप कैसे हैं)"
    r"(?:[ ,]+(?:jarvis|sir|today|there|again))*[ ,.!?।]*)+",
    re.IGNORECASE,
)
_LOOKUP = re.compile(
    r"(?:(?:hey|hi|ok|okay|please|so|and|jarvis)[ ,]+)*"
    r"(?:(?:what|who|when|where)(?:'s| is| are| was| were)\b|what (?:time|day|date|year)\b|which (?:day|year|country|city)\b"
    r"|how (?:much|many|old|far|tall|long|big|high|deep|heavy) (?:is|are|was|were|do i|does|did)\b"
    r"|how (?:do you|to) (?:say|spell|pronounce)\b|(?:will|is) it (?:rain|snow|be |going to |raining|hot|cold|sunny|cloudy|windy)"
    r"|(?:define|spell|convert)\b|(?:do i need|should i take) an umbrella\b)"
    r"|.+ (?:kya|kaun|kab|kahan|kitna|kitni|kitne) (?:hai|hain|baja hai|baje hain)[ .!?]*$"
    r"|.+ (?:क्या|कौन|कब|कहाँ|कहां|कितना|कितनी|कितने) (?:है|हैं|बजे हैं|बजा है)[ .!?।]*$",
    re.IGNORECASE,
)
# What asks for work, for care, or for something that has to be looked at first
_WORK = re.compile(
    r"\b(?:make|build|create|write|draft|design|draw|edit|change|fix|debug|solve|prove|calculate|plan|book|send|text|message"
    r"|email|e-mail|mail|whatsapp|delete|move|rename|install|download|remind|remember|schedule|open|close|run|search my"
    r"|code|script|program|function|bug|error|python|javascript|sql|website|web site|site|page|app|skill|document|report"
    r"|essay|article|letter|invoice|presentation|powerpoint|slides?|excel|spreadsheet|word file|pdf|files?|folders?|photos?"
    r"|pictures?|videos?|screen|camera|clipboard|research|compare|comparison|difference|versus|vs|best|better|analy[sz]e"
    r"|review|summari[sz]e|summary|explain|detail|details|detailed|thorough|thoroughly|deep|step by step|strategy|why"
    r"|this|these|those|above|earlier|dose|dosage|medicine|tablets?|symptoms?|pregnant|legal|law|contract|tax|taxes|invest"
    r"|investment|loan|wrong|then|also|banao|bana|likho|bhejo|bhej)\b",
    re.IGNORECASE,
)


def is_small(text: str) -> bool:
    """Whether these words are only a greeting, or one short question with a short answer."""
    words = " ".join(text.replace("’", "'").split())
    if not words or "\n" in text.strip() or len(words) > LONGEST_TEXT or len(words.split()) > MOST_WORDS:
        return False
    if _GREETING.fullmatch(words):
        return True
    # Two questions in one are more than a short one.
    if len(re.findall(r"[?？.!।](?=\s|$)", words)) > 1 or re.search(r"https?:|[\\/{}<>=`]|\bwww\.", words):
        return False
    return bool(_LOOKUP.match(words)) and not _WORK.search(words)


_POLITE = r"(?:(?:hey|hi|hello|ok|okay|please|so|and|now|jarvis|can you|could you|will you|would you|just)[ ,]+)*"
# Whoever says one of these wants something made, found out or looked after. Then the chosen model does all of it.
_HEAVY = re.compile(
    r"\b(?:make|build|create|design|draw|edit|fix|debug|solve|prove|calculate|plan|code|script|program|function|bug"
    r"|website|web site|skill|document|report|essay|article|letter|invoice|presentation|powerpoint|ppt|slides?|excel"
    r"|spreadsheet|word file|pdf|files?|photos?|pictures?|images?|videos? (?:of|about)|attach\w*|research|compare|comparison"
    r"|analy[sz]e|analysis|review|summari[sz]e|summary|explain|strategy|step by step|e-?mails?|gmail|mails?|delete|remove"
    r"|uninstall|install|download|move|rename|pay|buy|book|order|transfer|sign in|log ?in|password|shut ?down|restart"
    r"|reboot|sleep|hibernate|pc|computer|laptop|powershell|python|every (?:day|week|month|hour|morning|evening)|everyone"
    r"|all (?:my|of)|banao|bana|hatao)\b|https?:|[\\{}<>=`]",
    re.IGNORECASE,
)
_MESSAGE = re.compile(r"\b(?:whats ?app|messages?|msg)\b|^(?:text|dm|reply to) \w", re.IGNORECASE)
_REMINDER = re.compile(r"(?:remind me|wake me|set (?:an? |the )?(?:reminder|alarm|timer))\b", re.IGNORECASE)
_PLAY = re.compile(r"(?:play|pause|resume|unpause|skip|next (?:song|track)|previous (?:song|track))\b", re.IGNORECASE)
_CONTROL = re.compile(
    r"(?:open|launch|close|switch to|mute|unmute|stop the (?:music|song)|volume|brightness"
    r"|(?:turn|increase|decrease|raise|lower|reduce|set)(?: (?:up|down))?(?: the)? (?:volume|brightness)"
    r"|turn (?:it|the (?:volume|brightness|music)) (?:up|down))\b",
    re.IGNORECASE,
)
# What comes behind it is more than one simple command.
_MORE = re.compile(
    r"\b(?:and|then|after that|search|find|type|click|press|fill|select|scroll|write|send|tell|read|check|look|go to)\b|[,;]",
    re.IGNORECASE,
)
_SPEAKS_TO_OTHERS = re.compile(r"\b(?:send|tell|write|post|share|reply)\b", re.IGNORECASE)


def kind_of(text: str) -> Kind:
    """Which model is good enough for this request. "": only the one that the owner has chosen."""
    if is_small(text):
        return "quick"
    words = " ".join(text.replace("’", "'").split())
    if not words or "\n" in text.strip() or len(words) > LONGEST_COMMAND or is_heavy(words):
        return ""
    command = re.sub(rf"^{_POLITE}", "", words, flags=re.IGNORECASE)
    if _MESSAGE.search(command) or _REMINDER.match(command):
        return "steps"
    if _PLAY.match(command):
        # "And" can be in the name of a song or a band.
        return "steps" if _SPEAKS_TO_OTHERS.search(command) else "quick"
    if _CONTROL.match(command):
        return "steps" if _MORE.search(command) else "quick"
    return ""


def is_heavy(text: str) -> bool:
    """Whether something in it asks for real work or for special care."""
    return bool(_HEAVY.search(text))
