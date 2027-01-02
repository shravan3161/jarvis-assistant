"""The models Jarvis knows: what they cost, and what the owner is told about them.

From platform.claude.com, looked up on 25 December 2026.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jarvis.brain.mind import Model
from jarvis.settings import model_name

if TYPE_CHECKING:
    from anthropic.types import ModelInfo


@dataclass(frozen=True)
class Price:
    """Dollars per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write_5m: float
    cache_write_1h: float


@dataclass(frozen=True)
class Known:
    """shows_notes: it can say in between what it is doing. above: its price for a request of more than LARGE tokens."""

    price: Price
    shows_notes: bool = True
    about: str = ""
    above: Price | None = None


OPUS_5_6 = Price(4, 20, 0.20, 5, 8)
OPUS_5 = Price(5, 25, 0.50, 6.25, 10)
SONNET_5_6 = Price(2, 10, 0.10, 2.50, 4)

KNOWN = {
    "claude-fable-5-2": Known(
        Price(8, 40, 0.20, 10, 16), about="The most capable, slower, and about twice the price of Opus."
    ),
    "claude-opus-5-6": Known(
        OPUS_5_6, about="Strong at long and tricky tasks. Jarvis was built and tried with it."
    ),
    "claude-sonnet-5-6": Known(SONNET_5_6, about="Quicker, at half the price of Opus."),
    "claude-haiku-5-5": Known(
        Price(0.10, 0.50, 0.01, 0.125, 0.20),
        shows_notes=False,
        about="The quickest, and it costs next to nothing. For simple requests.",
        above=Price(0.50, 2.50, 0.05, 0.625, 1),
    ),
    "claude-fable-5-1": Known(Price(10, 50, 0.25, 12.50, 20)),
    "claude-fable-5": Known(Price(10, 50, 1, 12.50, 20)),
    "claude-opus-5-5": Known(OPUS_5_6),
    "claude-opus-5": Known(OPUS_5, shows_notes=False),
    "claude-opus-4-8": Known(OPUS_5, shows_notes=False),
    "claude-opus-4-7": Known(OPUS_5, shows_notes=False),
    "claude-opus-4-6": Known(OPUS_5, shows_notes=False),
    "claude-sonnet-5-5": Known(SONNET_5_6),
    "claude-sonnet-5": Known(Price(2, 10, 0.20, 2.50, 4), shows_notes=False),
    "claude-sonnet-4-6": Known(Price(3, 15, 0.30, 3.75, 6), shows_notes=False),
    "claude-haiku-4-5": Known(Price(1, 5, 0.10, 1.25, 2), shows_notes=False),
}
# What answers short questions and does simple commands with "Auto"
QUICK = "claude-haiku-5-5"
# What takes the steps in other apps, and with "Auto" also messages and reminders. It also sends messages there, so the cheapest one isn't good enough.
STEPS = "claude-sonnet-5-6"
UNKNOWN = Known(OPUS_5_6, about="New. Jarvis hasn't been tried with it yet, so test it first.")
LARGE = 100_000
WEB_SEARCH = 0.01

# Measured in Jarvis's own log on 25 December 2026: what it stores when a conversation begins, and what a simple request
# takes later, with its two calls.
BEGIN = {"cache_creation_input_tokens": 16_200}
SIMPLE = {"cache_read_input_tokens": 35_000, "cache_creation_input_tokens": 400, "output_tokens": 200}


def known(model: str) -> Known:
    return KNOWN.get(model, UNKNOWN)


def for_steps(chosen: str) -> str:
    """STEPS, unless the owner has chosen one that is as cheap or cheaper."""
    return STEPS if known(chosen).price.output > known(STEPS).price.output else chosen


def cost_of(model: str, usage: dict[str, Any]) -> float:
    """Dollars for one reply. Each model that took part in it has its own price."""
    parts = usage.get("iterations") or [usage | {"model": model}]
    searches = (usage.get("server_tool_use") or {}).get("web_search_requests") or 0
    return sum(_cost_of_part(part) for part in parts) + searches * WEB_SEARCH


def models_of(listed: Iterable[ModelInfo], always: Collection[str]) -> list[Model]:
    """The newest model of each line that can do what Jarvis needs, and those in always. The dearest comes first."""
    newest: dict[str, ModelInfo] = {}
    chosen: dict[str, ModelInfo] = {}
    for info in listed:
        if info.id in always:
            chosen[info.id] = info
        elif info.line and _is_enough(info):
            line = str(info.line)
            if line not in newest or info.created_at > newest[line].created_at:
                newest[line] = info
    # A model that is always in the list may be the newest of its line, and then no older one belongs beside it.
    for info in chosen.values():
        rival = newest.get(str(info.line))
        if rival and rival.created_at < info.created_at:
            del newest[str(info.line)]
    models = [_model(info.id, info.display_name) for info in [*newest.values(), *chosen.values()]]
    return sorted(models, key=lambda model: (model.begin is not None, -(model.begin or 0), model.name))


def standard_models() -> list[Model]:
    """The models to choose from as long as Claude hasn't been asked."""
    return [_model(name, model_name(name)) for name, one in KNOWN.items() if one.about]


def _model(name: str, shown: str) -> Model:
    one = KNOWN.get(name)
    shown = shown.removeprefix("Claude ")
    if not one:
        return Model(name, shown, UNKNOWN.about, None, None)
    return Model(name, shown, one.about, cost_of(name, BEGIN), cost_of(name, SIMPLE))


def _is_enough(info: ModelInfo) -> bool:
    can = info.capabilities
    if not can:
        return True
    shortens = can.context_management.compact_20260112
    return can.effort.supported and bool(shortens and shortens.supported)


def _cost_of_part(part: dict[str, Any]) -> float:
    one = known(part.get("model") or "")
    fresh, read = part.get("input_tokens") or 0, part.get("cache_read_input_tokens") or 0
    lifetimes = part.get("cache_creation")
    if lifetimes:
        written_5m = lifetimes.get("ephemeral_5m_input_tokens") or 0
        written_1h = lifetimes.get("ephemeral_1h_input_tokens") or 0
    else:
        written_5m, written_1h = 0, part.get("cache_creation_input_tokens") or 0
    is_large = fresh + read + written_5m + written_1h > LARGE
    price = one.above if one.above and is_large else one.price
    millionths = (
        fresh * price.input
        + (part.get("output_tokens") or 0) * price.output
        + read * price.cache_read
        + written_5m * price.cache_write_5m
        + written_1h * price.cache_write_1h
    )
    return millionths / 1_000_000
