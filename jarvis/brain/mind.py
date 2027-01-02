"""The seam between Jarvis and the model: what Jarvis asks of a model, and what it gets back.

The blocks, the reasons for an end and the token counts have the form that Claude uses. Everything that only one maker
knows, such as how a request is written, how its errors read and what it costs, is in the folder of that maker.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from jarvis.cancel import CancelToken


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class BlockStart:
    block: dict[str, Any]


@dataclass(frozen=True)
class BlockEnd:
    block: dict[str, Any]


Item = TextDelta | BlockStart | BlockEnd
# Stands on a block of a message when everything up to it comes again in other requests, word for word.
STAYS = "stays"


@dataclass(frozen=True)
class Reply:
    content: list[dict[str, Any]]
    stop_reason: str | None
    model: str
    usage: dict[str, Any]
    container: str | None
    dollars: float = 0.0


class CallFailed(Exception):
    """A call that ended without a reply.

    error is what was raised. opened: the model had begun to answer. code: which problem it is, one of those in
    problems.py. A request that was turned down is always "bad_request" here.
    """

    def __init__(self, error: BaseException, opened: bool, code: str) -> None:
        super().__init__(type(error).__name__)
        self.error = error
        self.opened = opened
        self.code = code


@dataclass(frozen=True)
class Request:
    """What Jarvis wants from a model.

    web: it may search and read the web by itself. notes: it says in between what it is doing. shorten: how to shorten
    a conversation that has become long, or "" if it never may. keep: for how many minutes it is worth keeping the
    beginning ready, because the next request begins the same way. form: a JSON schema that the answer has to fit.
    plain: nothing that an account may lack. container: what the last reply gave, handed back as it came.
    """

    model: str
    effort: str
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    most_tokens: int = 64_000
    web: bool = False
    notes: bool = False
    shorten: str = ""
    keep: int = 0
    form: dict[str, Any] | None = None
    plain: bool = False
    container: str | None = None


@dataclass(frozen=True)
class Model:
    """A model to choose from. begin and simple are dollars, for the first request of a conversation and for a simple
    one later; None means that nobody knows."""

    id: str
    name: str
    about: str
    begin: float | None
    simple: float | None


class Mind(Protocol):
    """A model behind a key. All of these raise CallFailed, and Cancelled when the token says so."""

    def call(self, request: Request, token: CancelToken, on_item: Callable[[Item], None] | None = None) -> Reply:
        """Sends a request and returns the whole reply. on_item gets the parts as they come, on this thread."""

    def prepare(self, request: Request, token: CancelToken) -> Reply:
        """Has the model read what stands in front of the messages, so that the next request which begins the same way is
        answered sooner. The reply is empty, but it has a price."""

    def check_model(self, model: str, token: CancelToken) -> None:
        """Asks about a model, which shows whether the key works, and leaves a connection open. That is free."""

    def models(self, token: CancelToken, always: Collection[str] = ()) -> list[Model]:
        """The models to choose from: the newest of each line, and those in always. That is free."""

    def known_models(self) -> list[Model]:
        """Those to choose from as long as nobody has asked for the list."""

    def close(self) -> None: ...


# These are the only places that say whose model it is.


def connect(key: str, base_url: str) -> Mind:
    from jarvis.brain.claude.client import ClaudeClient

    return ClaudeClient(key, base_url)


def quick_model() -> str:
    """The cheapest model that is good enough for a short question or a simple command."""
    from jarvis.brain.claude import prices

    return prices.QUICK


def model_for_steps(chosen: str) -> str:
    """The model for the many small steps in other apps and for messages, when the owner has chosen this one for everything."""
    from jarvis.brain.claude import prices

    return prices.for_steps(chosen)


def cost_of(model: str, usage: dict[str, Any]) -> float:
    """Dollars for one call with these token counts. They have the names of those in Reply.usage."""
    from jarvis.brain.claude import prices

    return prices.cost_of(model, usage)
