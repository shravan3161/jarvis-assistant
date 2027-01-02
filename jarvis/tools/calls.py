"""Calling a phone number with the app that Windows uses for calls."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from jarvis.brain.tool import tool
from jarvis.errors import ToolFailed
from jarvis.pc.base import PcProblem
from jarvis.safety.approvals import make_card
from jarvis.safety.levels import Level, Ruling

if TYPE_CHECKING:
    from jarvis.tools.registry import Services

# Without an order, so the owner is asked every time.
CALLS = Ruling(Level.ASK, "A call reaches another person and can cost money.")
WHAT_HAPPENS = "Windows opens its app for calls with this number. Some apps start the call at once."
NO_CALLS = "Windows couldn't open an app for calls. The owner may have to set one up first, such as Phone Link."


def tidy_number(text: str) -> str:
    """The same rules as tidyNumber in app/js/actions.js. Codes with * and # can change how a phone works, so only real
    numbers get through."""
    number = re.sub(r"^00", "+", re.sub(r"[\s().\-/\u2010-\u2015]", "", text))
    if not re.fullmatch(r"\+?[0-9]{3,15}", number):
        raise ToolFailed(f'"{text}" isn\'t a phone number. Nothing was opened.')
    return number


def tools(s: Services) -> list[Any]:
    @tool
    def call_number(target: str, name: str = "") -> str:
        """Call a phone number with the app that Windows uses for calls, such as Phone Link or Teams. The owner is asked first. It only opens that app with the number, and can't tell whether a call began.

        Args:
            target: The phone number, with its country code if it is known. Never a name, and never a code with * or #.
            name: Who the number belongs to, if it is known.
        """
        number, who = tidy_number(target), " ".join(name.split())
        s.require(
            CALLS,
            lambda level: make_card(
                tool="call_number",
                level=level,
                title=f"Call {who or number}?",
                rows=[
                    *([("Name", who)] if who else []),
                    ("Number", number),
                    ("Why you're asked", CALLS.reason),
                    ("What happens", WHAT_HAPPENS),
                ],
                yes="Yes, call",
            ),
        )
        try:
            s.pc.open_in_windows(f"tel:{number}")
        except PcProblem as problem:
            raise ToolFailed(NO_CALLS) from problem
        whom = f"{who}, {number}" if who else number
        return (
            f"Asked Windows to open its app for calls with {whom}. Jarvis can't tell whether the call has begun. "
            "The owner may have to press the call button there."
        )

    return [call_number]
