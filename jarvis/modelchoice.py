"""Which model thinks for Jarvis, which one did before, and the way back.

With "Auto", which is the standard, the chosen model keeps all real work, and quicker ones do what is small (brain/route.py).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from jarvis import log

if TYPE_CHECKING:
    from jarvis.settings import Settings

# Stands in the list of models like one of them.
AUTO = "auto"


class ModelChoice:
    """before: the model to go back to, or "" if there is none. is_new: the present one hasn't answered yet.

    is_auto: quicker models may do what is small.

    Whoever needs the model asks here when they need it. Can be used from any thread.
    """

    def __init__(self, settings: Settings, save: Callable[[dict[str, Any]], None]) -> None:
        self.model = settings.model
        self.before = settings.model_before if settings.model_before != settings.model else ""
        self.is_new = settings.model_is_new and bool(self.before)
        self.is_auto = settings.model_auto
        # Called without the lock, because it leads to the panel, which has a lock of its own and calls choose() with it.
        self.on_change: Callable[[], None] = lambda: None
        self._save = save
        self._lock = threading.Lock()

    def choose(self, model: str) -> None:
        with self._lock:
            was_auto = self._set_auto(False)
            if model == self.model and not was_auto:
                return
            if model != self.model:
                self._choose(model)
        self.on_change()

    def choose_auto(self) -> None:
        """The chosen model stays the one for everything that isn't small."""
        with self._lock:
            if not self._set_auto(True):
                return
        self.on_change()

    def _choose(self, model: str) -> None:
        # A model that hasn't answered yet is nothing to go back to.
        is_untried = self.is_new and model != self.before
        self._change(model, before=self.before if is_untried else self.model, is_new=True, why="chosen")

    def go_back(self) -> None:
        """Swaps the two, so that it can be done again the other way round."""
        with self._lock:
            if not self.before:
                return
            self._set_auto(False)
            self._change(self.before, before=self.model, is_new=False, why="back")
        self.on_change()

    def has_answered(self, model: str) -> None:
        with self._lock:
            if self.is_new and model == self.model:
                self.is_new = False
                self._save({"model_is_new": False})

    def turned_down(self, model: str) -> None:
        """This new model doesn't work, so the one before it is back, unless the owner has chosen yet another."""
        with self._lock:
            if not self.before or model != self.model:
                return
            self._change(self.before, before="", is_new=False, why="turned_down")
        self.on_change()

    def _set_auto(self, on: bool) -> bool:
        """Whether that is a change."""
        if on == self.is_auto:
            return False
        self.is_auto = on
        log.event("model", now=self.model, auto=on)
        self._save({"model_auto": on})
        return True

    def _change(self, model: str, *, before: str, is_new: bool, why: str) -> None:
        self.model, self.before, self.is_new = model, before, is_new
        log.event("model", now=model, before=before, why=why)
        self._save({"model": model, "model_before": before, "model_is_new": is_new})
