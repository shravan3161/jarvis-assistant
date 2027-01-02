"""Working in another app. How that is done is in jarvis\\hands."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from jarvis.brain.tool import tool
from jarvis.errors import ToolFailed

if TYPE_CHECKING:
    from jarvis.tools.registry import Services


def tools(s: Services) -> list[Any]:
    @tool
    def use_app(app: str, task: str) -> str:
        """Work in the window of another app, or on a web page in the owner's browser: read what is there, press buttons, choose from lists and fill in fields. Use it only when no other tool can do the job. The app or page has to be open already. The owner is asked once for each app or site that they haven't named, and again right before anything is deleted, installed or agreed to, and before anything is sent or saved on a site that they haven't said themselves. It can't sign in, pay, choose files, or use passwords and codes. In a browser it sees only the page, so it can't open a tab or type an address: use open_website for that.

        Args:
            app: The app's name, such as "Outlook", or part of the title of its window, such as "Inbox". Not for WhatsApp, which has tools of its own.
            task: Everything it needs, because it can't see this conversation: what to do, the exact names, texts and values, a message word for word as the owner said it, what to report back, and where to stop.
        """
        if s.worker is None:
            raise ToolFailed("Jarvis can't use other apps right now.")
        return s.worker.do(app, task, s)

    return [use_app]
