"""Websites that Jarvis builds by itself, and changes when the owner says so."""

from __future__ import annotations

import re
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from jarvis.brain.tool import tool
from jarvis.errors import ToolFailed
from jarvis.safety.levels import ALLOWED
from jarvis.safety.untrusted import untrusted
from jarvis.tools.paths import shown

if TYPE_CHECKING:
    from jarvis.sites.service import Sites
    from jarvis.sites.shelf import Site
    from jarvis.tools.registry import Services

MOST_LISTED = 20
# In what the owner has said, this tells that a site is their own.
THEIRS = re.compile(
    r"\b(my|our|mine|ours|mera|meri|mere|hamara|hamari|hamare|humara|humari|humare|apna|apni|apne)\b|"
    r"मेरा|मेरी|मेरे|हमारा|हमारी|हमारे|अपना|अपनी|अपने",
    re.IGNORECASE,
)


def tools(s: Services) -> list[Any]:
    @tool
    def make_website(wish: str, like: str = "", is_theirs: bool = False) -> str:
        """Build a complete website that works, for whatever the owner wants one for: a shop, a food delivery service, a portfolio, an invitation, a small web app. It opens by itself and is seen growing; that takes two to five minutes beside the conversation. Begin at once: ask nothing, what is left open is decided well. The site is saved on this PC and isn't on the internet.

        Args:
            wish: What it is for and everything the owner has said about it, such as names, pages, functions, colours, city and the language of its texts.
            like: The address of the site it should be like, if they named one, such as "https://www.zomato.com" for Zomato. You look at that site yourself and measure it, so it gets the same arrangement, colours, sizes and functions, with a name, logo, texts and pictures of its own. Only its name if you don't know the address.
            is_theirs: true only if like is the owner's own website and they said so. Then everything on it is taken over, its name, logo, texts and pictures too.
        """
        sites = _sites(s)
        if is_theirs and not any(THEIRS.search(text) for text in s.said()):
            raise ToolFailed("The owner hasn't said that this site is theirs. Leave is_theirs out, or ask if it is.")
        s.require(ALLOWED, _no_card)
        s.has_acted.set()
        s.goes_on.set()
        if sites.make(s.viewer, wish, like.strip(), is_theirs):
            return (
                "It is being built, and a window that has just opened shows it growing. You say by yourself when it is "
                "ready, in two to five minutes. Now only say in one short sentence that you are on it."
            )
        return f"{sites.under_way or 'Another website is being worked on.'} The new one begins right after that."

    @tool
    def change_website(
        change: str, website: str = "", kind: Literal["change", "take_back", "stop"] = "change"
    ) -> str:
        """Change a website that you have built: colours, texts, language, pictures, functions, new pages. The owner sees the change within seconds or, for large ones, within a minute.

        Args:
            change: What should be different, with everything the owner has said about it. Empty for take_back and stop.
            website: Its name. Leave it out for the one that was worked on last.
            kind: take_back puts the site back as it was before the last change. stop ends the building or changing that is under way.
        """
        sites = _sites(s)
        s.require(ALLOWED, _no_card)
        if kind == "stop":
            return "Stopped. What was finished is still there." if sites.stop() else "Nothing was being built."
        site = _find(sites, website)
        if kind == "take_back":
            s.has_acted.set()
            if sites.take_back(s.viewer, site):
                return f"{site.title} is as it was before the last change."
            raise ToolFailed(f"There is no change of {site.title} to take back.")
        if not change.strip():
            raise ToolFailed("What should be different? Say it in change.")
        s.has_acted.set()
        s.goes_on.set()
        if sites.change(s.viewer, site, change):
            return (
                f"{site.title} is being changed, and the owner sees it. You say by yourself when it is done. Now only "
                "say in a few words that you are on it."
            )
        return f"{sites.under_way or 'Something else is being worked on.'} This change comes right after that."

    @tool
    def show_website(website: str = "") -> str:
        """Show a website that you have built to the owner again, and get the list of all of them with their folders.

        Args:
            website: Its name. Leave it out for the last one.
        """
        sites = _sites(s)
        all_sites = sites.shelf.sites()
        if not all_sites:
            raise ToolFailed(sites.under_way or "You haven't built a website yet.")
        site = _find(sites, website)
        s.require(ALLOWED, _no_card)
        sites.show(s.viewer, site)
        lines = [f"{one.title}: {shown(one.root, s.paths)}, changed {_when(one.changed)}" for one in all_sites]
        status = f"\n{sites.under_way}" if sites.under_way else ""
        listed = untrusted("names of folders", "\n".join(lines[:MOST_LISTED]))
        return f"The owner sees {site.title} now. index.html in its folder is the first page.{status}\n{listed}"

    return [make_website, change_website, show_website]


def _sites(s: Services) -> Sites:
    if s.sites is None:
        raise ToolFailed("Websites can't be built in this run.")
    return s.sites


def _find(sites: Sites, name: str) -> Site:
    site = sites.shelf.find(name)
    if site:
        return site
    there = ", ".join(one.title for one in sites.shelf.sites()[:MOST_LISTED])
    if not there:
        raise ToolFailed(sites.under_way or "There is no website yet. make_website builds one.")
    raise ToolFailed(f"There is no website called {name}. There are: {there}.")


def _no_card(level: Any) -> Any:
    raise AssertionError("Nothing here needs a card.")


def _when(seconds: float) -> str:
    days = int((time.time() - seconds) // 86_400)
    if days < 1:
        return "within the last day"
    return datetime.fromtimestamp(seconds).strftime("%d %B %Y")
