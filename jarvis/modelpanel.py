"""The panel on which the owner chooses the model that thinks for Jarvis."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from jarvis.brain.mind import CallFailed, Model, model_for_steps, quick_model
from jarvis.brain.problems import TEXTS, problem_from
from jarvis.jobs import Job
from jarvis.modelchoice import AUTO
from jarvis.settings import model_name

if TYPE_CHECKING:
    from jarvis.brain.mind import Mind
    from jarvis.cancel import CancelToken
    from jarvis.events import Event
    from jarvis.modelchoice import ModelChoice

NOT_READY = "Jarvis is still getting ready. Try again in a moment."
GETTING_LIST = "Getting the list..."
MAY_BE_OLD = "The list may be out of date. {problem}"
CHECKING = "Checking {name}..."
CHOSEN = "Jarvis uses {name} from your next request on."
AUTO_CHOSEN = "From your next request on, {quick} and {steps} do what is small, and {main} does everything else."
BACK = "Jarvis uses {name} again, from your next request on."
REFUSED = "Your account can't use {name}, so Jarvis stays with {old}."
NOT_CHECKED = "Jarvis couldn't check {name}, so it stays with {old}. {problem}"
# Of these the account is the reason, and trying again doesn't help.
ACCOUNT = ("no_model", "forbidden")
AUTO_NAME = "Auto"
AUTO_ABOUT = "{quick} does short questions and simple commands, {steps} messages and reminders, {main} everything else."
AUTO_PRICE = "Small requests cost less, the others cost what {main} costs."
UNKNOWN_PRICE = "Its price is on Anthropic's price page."


class ModelPanel:
    """The page shows what the last event says, and gives the owner's clicks to the methods below."""

    def __init__(self, choice: ModelChoice, mind: Callable[[], Mind | None], emit: Callable[[Event], None]) -> None:
        self._choice = choice
        self._mind = mind
        self._emit = emit
        # Choosing a model leads back to show_choice().
        self._lock = threading.RLock()
        self._job: Job | None = None
        self._is_open = False
        self._message, self._kind = "", "info"
        self._rows: list[Model] = []
        # The model that is being checked.
        self._wanted = ""

    def open(self) -> None:
        mind = self._mind()
        if not mind:
            self._emit({"type": "hint", "text": NOT_READY})
            return
        was_open, self._is_open = self._is_open, True
        if was_open:
            self.show_choice()
            return
        self._rows = self._rows or mind.known_models()
        if self._wanted:
            self._show(CHECKING.format(name=_name_of(self._wanted)), "busy")
            return
        self._show(GETTING_LIST, "busy")
        self._start(self._get_list)

    def close(self) -> None:
        """A model that is still being checked is chosen all the same, because the owner has clicked on it."""
        with self._lock:
            if not self._is_open:
                return
            self._is_open = False
            self._message, self._kind = "", "info"
            self._emit(self._event())

    def stop(self) -> None:
        if self._job:
            self._job.token.cancel()

    def choose(self, model: str) -> None:
        """Only what the owner sees can be chosen."""
        if model not in [row["id"] for row in self._models()]:
            return
        if model == self._chosen():
            self._wanted = ""
            self._start(lambda token: self._show("", "info", token))
            return
        self._wanted = model
        self._show(CHECKING.format(name=_name_of(model)), "busy")
        self._start(lambda token: self._check(model, token))

    def go_back(self) -> None:
        self._wanted = ""
        self._start(self._go_back)

    def show_choice(self) -> None:
        """The model in use has changed, perhaps not here."""
        with self._lock:
            self._emit({"type": "model_used", "text": f"Model: {AUTO_NAME if self._chosen() == AUTO else model_name(self._choice.model)}"})
            self._show(self._message, self._kind)

    def _start(self, work: Callable[[CancelToken], None]) -> None:
        with self._lock:
            self._job = Job("model-panel", work, self._job, self._has_failed)
            self._job.start()

    # The jobs

    def _get_list(self, token: CancelToken) -> None:
        message, kind = "", "info"
        try:
            self._rows = self._mind().models(token, (self._choice.model, self._choice.before))
        except CallFailed as failed:
            message, kind = MAY_BE_OLD.format(problem=_text_of(failed, self._choice.model)), "error"
        self._show(message, kind, token)

    def _check(self, model: str, token: CancelToken) -> None:
        """For Auto it is the cheap model that has to be there."""
        name, old = _name_of(model), model_name(self._choice.model)
        asked = quick_model() if model == AUTO else model
        try:
            self._mind().check_model(asked, token)
        except CallFailed as failed:
            text = REFUSED if failed.code in ACCOUNT else NOT_CHECKED
            self._stay(text.format(name=name, old=old, problem=_text_of(failed, asked)), token)
            return
        with self._lock:
            token.check()
            self._wanted = ""
            if model == AUTO:
                self._choice.choose_auto()
            else:
                self._choice.choose(model)
        text = AUTO_CHOSEN.format(**self._names()) if model == AUTO else CHOSEN.format(name=name)
        self._show(text, "ok", token)

    def _go_back(self, token: CancelToken) -> None:
        self._choice.go_back()
        self._show(BACK.format(name=model_name(self._choice.model)), "ok", token)

    def _has_failed(self, token: CancelToken) -> None:
        self._stay(TEXTS["internal"], token)

    def _stay(self, message: str, token: CancelToken) -> None:
        """The model that was wanted can't be had. If the panel has been closed meanwhile, a notice says so."""
        if token.is_set:
            return
        was_wanted, self._wanted = self._wanted, ""
        if self._is_open:
            self._show(message, "error", token)
        elif was_wanted:
            self._emit({"type": "notice", "id": "model", "text": message, "action": "", "action_label": "", "link": ""})

    # What the page shows

    def _shown(self) -> list[Model]:
        """The rows. The model in use is always among them."""
        used = self._choice.model
        is_there = any(row.id == used for row in self._rows)
        return self._rows if is_there else [*self._rows, Model(used, model_name(used), "", None, None)]

    def _chosen(self) -> str:
        """Auto isn't in the list if the cheap model does everything anyway."""
        return AUTO if self._choice.is_auto and quick_model() != self._choice.model else self._choice.model

    def _names(self) -> dict[str, str]:
        main = self._choice.model
        return {"quick": model_name(quick_model()), "steps": model_name(model_for_steps(main)), "main": model_name(main)}

    def _models(self) -> list[dict[str, str]]:
        """The rows as the page gets them. Auto stands first, unless the cheap model does everything anyway."""
        rows = [{"id": row.id, "name": row.name, "about": row.about, "price": _price_of(row)} for row in self._shown()]
        if quick_model() == self._choice.model:
            return rows
        names = self._names()
        about, price = AUTO_ABOUT.format(**names), AUTO_PRICE.format(**names)
        return [{"id": AUTO, "name": AUTO_NAME, "about": about, "price": price}, *rows]

    def _show(self, message: str, kind: str, token: CancelToken | None = None) -> None:
        """token: of the job that wants to show this. After its end it has nothing to say any more."""
        with self._lock:
            if token and token.is_set or not self._is_open:
                return
            self._message, self._kind = message, kind
            self._emit(self._event())

    def _event(self) -> Event:
        before = self._choice.before
        return {
            "type": "model_panel",
            "open": self._is_open,
            "models": self._models(),
            "chosen": self._wanted or self._chosen(),
            "before": model_name(before) if before else "",
            "message": self._message,
            "kind": self._kind,
        }


def _name_of(model: str) -> str:
    return model_name(quick_model() if model == AUTO else model)


def _text_of(failed: CallFailed, model: str) -> str:
    return problem_from(failed, first_call=True, model=model).text


def _price_of(model: Model) -> str:
    if model.begin is None or model.simple is None:
        return UNKNOWN_PRICE
    text = f"{_in_words(model.begin)} to begin, then {_in_words(model.simple)} for a simple request."
    return text[0].upper() + text[1:]


def _in_words(dollars: float) -> str:
    cents = round(dollars * 100)
    if dollars < 0.01:
        return "less than a cent"
    return f"about {cents} {'cent' if cents == 1 else 'cents'}"
