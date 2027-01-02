"""The seam between Jarvis and the model: FEATURE-6, sections 2 to 5. The rules about imports are in seam_rules.py."""
from __future__ import annotations

import functools
import json
import threading
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import jarvis
from jarvis.brain.mind import Model
from other_mind import OtherMind, end, refuse, say, use
from seam_rules import broken_rules

PACKAGE = Path(jarvis.__path__[0])
OPUS, SONNET, HAIKU, FABLE = "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5", "claude-fable-5-2"


def test_q03_nothing_outside_its_folder_names_the_maker() -> None:
    assert broken_rules(PACKAGE) == []


@pytest.mark.parametrize("file, text, says", [
    ("tools/apps.py", "def f():\n    import anthropic\n", "tools/apps.py:2: imports anthropic. Use what"),
    ("app.py", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from anthropic import Anthropic\n", "app.py:3: imports anthropic"),
    ("brain/loop.py", "from anthropic import beta_tool\n", "brain/loop.py:1: imports anthropic"),
    ("brain/loop.py", "from jarvis.brain.claude.client import ClaudeClient\n", "brain/loop.py:1: imports jarvis.brain.claude.client"),
    ("app.py", "from jarvis.brain.claude import prices\n", "app.py:1: imports jarvis.brain.claude"),
    ("app.py", "from jarvis.brain import mind\n", "app.py:1: takes jarvis.brain.mind from jarvis.brain.mind"),
    ("app.py", "import jarvis.brain.loop\n", "app.py:1: takes jarvis.brain.loop"),
    ("app.py", "from jarvis.brain.mind import connect, BlockEnd\n", "app.py:1: takes BlockEnd from jarvis.brain.mind. Allowed are BlockStart, CallFailed"),
    ("app.py", "from jarvis.brain.history import Conversation\n", "app.py:1: takes Conversation from jarvis.brain.history"),
    ("app.py", "from jarvis.brain.turn import Turn\n", "app.py:1: takes Turn from jarvis.brain.turn. Allowed are none; what may be taken is in cost"),
    ("skills/agents.py", "x = {'cache_control': 1}\n", 'skills/agents.py:1: says "cache_control"'),
    ("brain/history.py", "call(fallbacks='default')\n", 'brain/history.py:1: says "fallbacks"'),
    ("brain/history.py", "x = 'web_search_20260318'\n", 'brain/history.py:1: says "web_search_20"'),
    ("app.py", "x = 'claude-opus-5-6'\n", 'app.py:1: names the model "claude-opus-5"'),
])
def test_q04_each_broken_rule_is_found(tmp_path: Path, file: str, text: str, says: str) -> None:
    (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / file).write_text(text, "utf-8")
    found = broken_rules(tmp_path)
    assert len(found) == 1 and found[0].startswith(says), found


@pytest.mark.parametrize("file, text", [
    ("brain/tool.py", "from anthropic import beta_tool\nbeta_tool(eager_input_streaming=True)\n"),
    ("brain/claude/wire.py", "import anthropic\nx = {'cache_control': 1, 'type': 'web_search_20260318'}\n"),
    ("brain/mind.py", "def connect():\n    from jarvis.brain.claude.client import ClaudeClient\n"),
    ("brain/claude/prices.py", "x = 'claude-opus-5-6'\n"), ("settings.py", "x = 'claude-opus-5-6'\n"), ("trial/tasks.py", "x = 'claude-opus-5-6'\n"),
    ("tools/apps.py", "from jarvis.brain.tool import tool\nfrom jarvis.brain.mind import connect, Mind\n"),
])
def test_q04_what_is_allowed(tmp_path: Path, file: str, text: str) -> None:
    (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / file).write_text(text, "utf-8")
    assert broken_rules(tmp_path) == []


def test_q02_a_tool_is_what_it_was() -> None:
    from anthropic import beta_tool

    from jarvis.brain.tool import tool

    def look(find: str = "", number: int = 0) -> str:
        """List the window again.

        Args:
            find: Only lines with this text.
        """
        return f"{find}{number}"

    now, before = tool(look), beta_tool(eager_input_streaming=True)(look)
    assert json.dumps(now.to_dict()) == json.dumps(before.to_dict()) and now.call({"find": "a", "number": 2}) == "a2"


# What the adapter knows about the models

M = 1_000_000


@pytest.mark.parametrize("model, usage, dollars", [
    (OPUS, {"input_tokens": M, "output_tokens": M}, 24), (OPUS, {"cache_read_input_tokens": M, "cache_creation_input_tokens": M}, 8.2),
    (SONNET, {"input_tokens": M, "output_tokens": M}, 12), (FABLE, {"input_tokens": M, "output_tokens": M}, 48), ("claude-fable-5", {"cache_read_input_tokens": M}, 1),
    ("claude-opus-5", {"input_tokens": M, "cache_read_input_tokens": M}, 5.5), ("claude-sonnet-4-6", {"output_tokens": M}, 15), ("claude-haiku-4-5", {"output_tokens": M}, 5),
    (HAIKU, {"input_tokens": 100_000, "output_tokens": 1000}, 0.0105), (HAIKU, {"input_tokens": 100_001, "output_tokens": 1000}, 0.0500005 + 0.0025),
    (HAIKU, {"input_tokens": 1, "cache_read_input_tokens": 60_000, "cache_creation_input_tokens": 40_000, "output_tokens": 0}, (0.5 + 60_000 * 0.05 + 40_000 * 1) / M),
    (OPUS, {"cache_creation_input_tokens": 3000, "cache_creation": {"ephemeral_5m_input_tokens": 1000, "ephemeral_1h_input_tokens": 2000}}, 0.005 + 0.016),
    ("claude-new-9", {"input_tokens": M}, 4), (OPUS, {"server_tool_use": {"web_search_requests": 3}}, 0.03),
    (OPUS, {"input_tokens": 7, "iterations": [{"model": OPUS, "input_tokens": M}, {"model": SONNET, "output_tokens": M}]}, 14),
])
def test_q07_what_a_reply_costs(model: str, usage: dict[str, Any], dollars: float) -> None:
    from jarvis.brain.claude.prices import cost_of
    assert cost_of(model, usage) == pytest.approx(dollars, rel=1e-9)


def info(name: str, line: str | None, day: int, *, shortens: bool = True, effort: bool = True, shown: str = "") -> Any:
    from anthropic.types import ContextManagementCapability, ModelInfo
    assert "compact_20260112" in ContextManagementCapability.model_fields and {"id", "display_name", "line", "created_at", "capabilities"} <= set(ModelInfo.model_fields)
    can = {"context_management": {"supported": True, "compact_20260112": {"supported": shortens}}, "effort": {"supported": effort}}
    return SimpleNamespace(id=name, display_name=shown or name, line=line, created_at=datetime(2026, 1, day, tzinfo=timezone.utc), capabilities=_made(can))


def _made(values: Any) -> Any:
    return SimpleNamespace(**{key: _made(value) for key, value in values.items()}) if isinstance(values, dict) else values


def test_q19_the_newest_of_each_line_and_what_is_in_use() -> None:
    from jarvis.brain.claude.prices import models_of
    listed = [
        info(OPUS, "opus", 20, shown="Claude Opus 5.6"), info("claude-opus-5-5", "opus", 10, shown="Claude Opus 5.5"), info("claude-opus-5", "opus", 2),
        info(SONNET, "sonnet", 21, shown="Claude Sonnet 5.6"), info("claude-sonnet-5", "sonnet", 3), info(HAIKU, "haiku", 12, shown="Claude Haiku 5.5"),
        info(FABLE, "fable", 15, shown="Claude Fable 5.2"), info("claude-odd-1", None, 25), info("claude-sonnet-9", "sonnet", 28, shortens=False),
    ]
    assert [m.id for m in models_of(listed, ())] == [FABLE, OPUS, SONNET, HAIKU]
    assert [m.id for m in models_of(listed, (OPUS, ""))] == [FABLE, OPUS, SONNET, HAIKU]
    # One that is older than the newest of its line stands beside it
    assert [m.name for m in models_of(listed, ("claude-opus-5-5", OPUS))] == ["Fable 5.2", "Opus 5.5", "Opus 5.6", "Sonnet 5.6", "Haiku 5.5"]
    # Without a line, or without what Jarvis needs, it is there only when it is in use
    assert [m.id for m in models_of(listed, ("claude-odd-1", "claude-sonnet-9"))][:2] == ["claude-odd-1", "claude-sonnet-9"]
    assert models_of(listed, ("claude-odd-1",))[0].begin is None


def test_the_four_that_are_known_without_asking() -> None:
    from jarvis.brain.claude.prices import standard_models
    assert [(m.name, round(m.begin, 4), round(m.simple, 4)) for m in standard_models()] == [("Fable 5.2", 0.2592, 0.0214), ("Opus 5.6", 0.1296, 0.0142), ("Sonnet 5.6", 0.0648, 0.0071), ("Haiku 5.5", 0.0032, 0.0005)]


@pytest.mark.parametrize("model, name", [(OPUS, "Opus 5.6"), (HAIKU, "Haiku 5.5"), ("claude-haiku-4-5-20251001", "Haiku 4.5"), ("claude-opus-5", "Opus 5"), ("claude-mythos-preview", "Mythos")])
def test_the_name_for_the_owner(model: str, name: str) -> None:
    from jarvis.settings import model_name
    assert model_name(model) == name


def test_notes_are_only_asked_of_a_model_that_has_them() -> None:
    from jarvis.brain.claude.wire import to_wire
    from jarvis.brain.mind import Request
    for model, thinking, betas in ((OPUS, {"type": "adaptive", "display": "updates"}, 2), (HAIKU, {"type": "adaptive"}, 1), ("claude-new-9", {"type": "adaptive", "display": "updates"}, 2)):
        wire = to_wire(Request(model, "low", "s", [], notes=True))
        assert wire["thinking"] == thinking and len(wire["betas"]) == betas and "tools" not in wire
    plain = to_wire(Request(OPUS, "low", "s", [], notes=True, web=True, shorten="x", keep=60, plain=True))
    assert not {"thinking", "betas", "fallbacks", "context_management", "tools"} & set(plain) and plain["cache_control"] == {"type": "ephemeral", "ttl": "1h"}


def test_what_comes_again_is_marked_in_claudes_way() -> None:
    from jarvis.brain.claude.wire import to_wire
    from jarvis.brain.mind import STAYS, Request
    first, last = {"type": "text", "text": "The same."}, {"type": "text", "text": "New."}
    plain = [{"role": "user", "content": "Hello"}, {"role": "user", "content": [last]}]
    messages = [*plain, {"role": "user", "content": [first | {STAYS: True}, last]}]
    wire = to_wire(Request(OPUS, "low", "s", messages))["messages"]
    assert wire[:2] == plain and wire[2]["content"] == [first | {"cache_control": {"type": "ephemeral"}}, last]
    # What Jarvis keeps isn't changed by it.
    assert messages[2]["content"][0] == first | {STAYS: True}


# The choice

def choice(**values: Any) -> tuple[Any, list[dict[str, Any]]]:
    from jarvis.modelchoice import ModelChoice
    from jarvis.settings import Settings
    saved: list[dict[str, Any]] = []
    return ModelChoice(Settings(**{"model_auto": False} | values), saved.append), saved


def test_q11_and_q12_there_and_back() -> None:
    from jarvis.settings import Settings, check_values
    now, saved = choice()
    now.go_back()
    now.choose(OPUS)
    assert not saved and (now.model, now.before, now.is_new) == (OPUS, "", False)
    now.choose(SONNET)
    assert (now.model, now.before, now.is_new) == (SONNET, OPUS, True)
    again, _ = choice(**saved[-1])
    assert (again.model, again.before, again.is_new) == (SONNET, OPUS, True) and check_values(saved[-1]) == (Settings(**saved[-1]), [])
    now.has_answered(OPUS)
    assert now.is_new
    now.has_answered(SONNET)
    assert not now.is_new and saved[-1] == {"model_is_new": False}
    now.go_back()
    assert (now.model, now.before, now.is_new) == (OPUS, SONNET, False)
    now.go_back()
    assert (now.model, now.before, now.is_new) == (SONNET, OPUS, False)


def test_turned_down_and_a_choice_at_the_same_moment() -> None:
    now, saved = choice()
    now.choose(HAIKU)
    now.has_answered(HAIKU)
    now.choose(FABLE)
    now.turned_down(HAIKU)
    assert (now.model, now.before) == (FABLE, HAIKU)
    now.turned_down(FABLE)
    assert (now.model, now.before, now.is_new) == (HAIKU, "", False) and saved[-1] == {"model": HAIKU, "model_before": "", "model_is_new": False}


def test_a_model_that_has_not_answered_is_nothing_to_go_back_to() -> None:
    now, saved = choice()
    now.choose(HAIKU)
    now.choose(FABLE)
    assert (now.model, now.before, now.is_new) == (FABLE, OPUS, True)
    now.choose(OPUS)
    assert (now.model, now.before, now.is_new) == (OPUS, FABLE, True)
    now.go_back()
    now.choose(HAIKU)
    now.turned_down(HAIKU)
    assert (now.model, now.before, now.is_new) == (FABLE, "", False) and saved[-1] == {"model": FABLE, "model_before": "", "model_is_new": False}


@pytest.mark.parametrize("values", [{"model_is_new": True}, {"model_before": OPUS, "model_is_new": True}])
def test_a_way_back_that_leads_nowhere_is_none(values: dict[str, Any]) -> None:
    now, _ = choice(**values)
    assert now.before == "" and not now.is_new


def test_auto_on_and_off() -> None:
    now, saved = choice()
    now.choose_auto()
    now.choose_auto()
    assert now.is_auto and now.model == OPUS and saved == [{"model_auto": True}], "the chosen model stays for the real work"
    now.choose(OPUS)
    assert not now.is_auto and now.model == OPUS and saved[-1] == {"model_auto": False}
    now.choose_auto()
    now.choose(SONNET)
    assert not now.is_auto and (now.model, now.before) == (SONNET, OPUS)
    again, _ = choice(model_auto=True)
    assert again.is_auto


# The whole app, with a made-up mind in place of Claude

@pytest.fixture
def app_with(jarvis: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Makes an app that thinks with a made-up mind. Claude's library may not be asked for a client."""
    import anthropic

    import jarvis.app as module
    real = module.App
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: pytest.fail("Claude's library was asked"))

    def make(mind: Any, **options: Any) -> Any:
        monkeypatch.setattr(module, "App", functools.partial(real, connect=lambda key, url: mind))
        made = jarvis(voice="none", **options)
        made.events.wait(lambda: made.app.ready, 20, "the brain")
        return made

    return make


def choose(talk: Any, model: str, seconds: float = 5) -> dict[str, Any]:
    """Opens the panel, clicks on a model, and gives back what the panel shows at the end."""
    if not talk.app._model_panel._is_open:
        talk.app.open_model_panel()
        # The list comes first, or the message that it can't be got.
        talk.events.wait(lambda: last(talk)["kind"] != "busy", seconds, "the list")
    mark = len(talk.events)
    talk.app.choose_model(model)
    return talk.events.all[talk.events.wait(lambda: next((i for i, e in enumerate(talk.events.all) if i >= mark and e["type"] == "model_panel" and e["kind"] != "busy"), None), seconds, "the panel")]


def saved(talk: Any) -> tuple[Any, ...]:
    """What the settings file holds. It is written by a thread of its own, which has to get through its work first."""
    is_through = threading.Event()
    talk.app._errands.do(is_through.set)
    assert is_through.wait(10)
    values = json.loads(talk.paths.settings_file.read_text("utf-8")) if talk.paths.settings_file.exists() else {}
    return values.get("model"), values.get("model_before"), values.get("model_is_new")


def test_q06_the_whole_app_with_another_maker(app_with: Any) -> None:
    mind = OtherMind([say("Good evening, sir."), use("remember", fact="Likes tea."), say("I'll remember that.")])
    talk = app_with(mind)
    talk.answer = "yes"         # nobody gives orders here as the owner does, so there is a card before it remembers
    assert talk.ask("Good evening").shown == ["Good evening, sir."]
    turn = talk.ask("Remember that I like tea")
    assert turn.shown == ["I'll remember that."] and [status for _, status in turn.steps] == ["done"]
    first, second, third = mind.requests
    assert {r.model for r in mind.requests} == {OPUS} and first.system == second.system == third.system and first.tools == third.tools
    assert third.messages[-1]["content"][0]["type"] == "tool_result" and [m["role"] for m in third.messages] == ["user", "assistant"] * 2 + ["user"]
    assert (first.web, first.notes, first.keep, first.plain, first.form) == (True, True, 60, False, None) and first.shorten
    assert talk.fake.requests == [] and talk.app._meter.total == pytest.approx(0.03)


def test_q09_another_model_between_two_requests(app_with: Any) -> None:
    mind = OtherMind({OPUS: [say("One.")], SONNET: [say("Two.")]})
    talk = app_with(mind)
    talk.ask("First")
    assert choose(talk, SONNET)["message"] == "Jarvis uses Sonnet 5.6 from your next request on."
    assert mind.checked == [SONNET] and saved(talk) == (SONNET, OPUS, True)
    assert talk.events.find("model_used", text="Model: Sonnet 5.6")
    assert talk.ask("Second").shown == ["Two."]
    first, second = mind.requests
    assert replace(second, messages=[]) == replace(first, messages=[], model=SONNET) and second.messages[0] == first.messages[0]
    assert [m["role"] for m in second.messages] == ["user", "assistant", "user"] and saved(talk)[2] is False


def test_q10_a_choice_while_a_request_runs(app_with: Any) -> None:
    mind = OtherMind({OPUS: [use("remember", fact="One."), use("remember", fact="Two."), say("Both.")], SONNET: [say("New.")]})
    talk = app_with(mind, takes_orders=True)
    mind.gate.clear()
    mark = talk.send("Remember two things")
    talk.events.wait(lambda: mind.requests, 10, "the first call")
    assert choose(talk, SONNET)["kind"] == "ok"
    mind.gate.set()
    assert talk.finish(mark).shown == ["Both."]
    assert talk.ask("And now?").shown == ["New."] and [r.model for r in mind.requests] == [OPUS] * 3 + [SONNET]


@pytest.mark.parametrize("code, why", [("no_model", "your account doesn't have it"), ("forbidden", "your key isn't allowed to use it"), ("bad_request", "it doesn't work with the way Jarvis asks")])
@pytest.mark.parametrize("when", ["first", "later", "restart"])
def test_q13_and_q14_a_new_model_that_turns_down_its_first_request(app_with: Any, code: str, why: str, when: str) -> None:
    mind = OtherMind({OPUS: [say("One."), say("Two."), say("Three.")], SONNET: [refuse(code)]})
    talk = app_with(mind)
    if when == "later":
        talk.ask("Before")
    choose(talk, SONNET)
    if when == "restart":
        talk.close()
        talk = app_with(mind)
        assert talk.events.find("model_used", text="Model: Sonnet 5.6") is not None
    turn = talk.ask("Hello")
    assert len(turn.shown) == 1 and turn.problems == []
    assert [n["text"] for n in turn.of("notice")] == [f"Sonnet 5.6 didn't take the first request ({why}), so Jarvis went back to Opus 5.6. Nothing was lost."]
    refused, taken = mind.requests[-2:]
    assert refused == replace(taken, model=SONNET) and taken.model == OPUS and taken.web and saved(talk) == (OPUS, "", False)
    assert talk.ask("Again").shown and mind.requests[-1].model == OPUS and mind.requests[-1].web


def test_q15_both_turn_it_down(app_with: Any) -> None:
    mind = OtherMind({OPUS: [refuse("bad_request")], SONNET: [refuse("bad_request"), refuse("bad_request")]})
    talk = app_with(mind)
    choose(talk, SONNET)
    turn = talk.ask("Hello")
    assert [(r.model, r.plain) for r in mind.requests] == [(SONNET, False), (OPUS, False), (SONNET, True)]
    assert len(turn.problems) == 1 and "most likely because your Anthropic account has no credit" in turn.problems[0] and turn.of("notice") == []
    assert saved(talk) == (SONNET, OPUS, True)


@pytest.mark.parametrize("code", ["bad_key", "no_credit", "rate_limit", "overloaded", "server", "offline", "timeout", "cut_off"])
def test_q16_what_is_not_the_models_fault(app_with: Any, code: str) -> None:
    mind = OtherMind({OPUS: [], SONNET: [refuse(code), say("Now.")]})
    talk = app_with(mind)
    talk.may_fail = {"claude"}
    choose(talk, SONNET)
    mark = talk.send("Hello")
    talk.events.until("problem", after=mark)
    talk.events.wait(lambda: not talk.app.busy, 10, "the end")
    assert [e["type"] for e in talk.events.all[mark:]].count("problem") == 1 and [r.model for r in mind.requests] == [SONNET] and saved(talk) == (SONNET, OPUS, True)


def test_q16_a_safety_refusal_and_a_stop(app_with: Any) -> None:
    mind = OtherMind({OPUS: [], SONNET: [end("refusal"), say("Never shown."), refuse("no_model")]})
    talk = app_with(mind)
    choose(talk, SONNET)
    talk.ask("Hello")
    mind.gate.clear()
    mark = talk.send("Again")
    talk.events.wait(lambda: len(mind.requests) == 2, 10, "the second call")
    talk.stop(mark)
    mind.gate.set()
    assert saved(talk) == (SONNET, OPUS, True) and [r.model for r in mind.requests] == [SONNET] * 2


def test_q17_a_model_that_is_gone_later(app_with: Any) -> None:
    mind = OtherMind({OPUS: [], SONNET: [say("One."), refuse("no_model")]})
    talk = app_with(mind)
    choose(talk, SONNET)
    talk.app.close_model_panel()
    talk.ask("Hello")
    [problem] = talk.ask("Again").of("problem")
    assert problem == {"type": "problem", "text": "Claude no longer offers Sonnet 5.6. Choose another model.", "link_label": "Choose a model", "link": "", "action": "model_panel"}
    assert [r.model for r in mind.requests] == [SONNET] * 2 and saved(talk) == (SONNET, OPUS, False)


# The panel

def last(talk: Any) -> dict[str, Any]:
    return next(e for e in reversed(talk.events.all) if e["type"] == "model_panel")


def panel_at(talk: Any, after: int = 0, **shows: Any) -> int:
    """The place of the first event of the panel that shows this."""
    def find() -> int | None:
        places = (i for i, e in enumerate(talk.events.all) if i >= after and e["type"] == "model_panel" and all(e[k] == v for k, v in shows.items()))
        return next(places, None)
    return talk.events.wait(find, 5, f"the panel {shows}")


def test_q20_the_list(app_with: Any) -> None:
    mind = OtherMind([])
    talk = app_with(mind)
    mind.slow.clear()
    talk.app.open_model_panel()
    assert [m["name"] for m in last(talk)["models"]] == ["Auto", "Opus 5.6", "Sonnet 5.6"] and last(talk)["message"] == "Getting the list..." and last(talk)["kind"] == "busy"
    assert last(talk)["models"][1]["price"] == "About 13 cents to begin, then about 1 cent for a simple request."
    talk.app.close_model_panel()
    talk.app.open_model_panel()
    threads = [t.name for t in threading.enumerate()].count("model-panel")
    mind.slow.set()
    panel_at(talk, kind="error")
    assert last(talk)["message"] == "The list may be out of date. I can't reach Claude. Check the internet connection, then ask again." and threads <= 2
    talk.app.close_model_panel()
    assert not last(talk)["open"] and last(talk)["message"] == ""
    mind.list = [Model(FABLE, "Fable 5.2", "The strongest, and the dearest.", 0.26, 0.021), Model("claude-odd-1", "Odd 1", "", None, None)]
    talk.app.open_model_panel()
    talk.events.wait(lambda: last(talk)["open"] and last(talk)["kind"] == "info", 5, "the list")
    # The one in use is always among them
    assert [(m["id"], m["price"][:9]) for m in last(talk)["models"][1:]] == [(FABLE, "About 26 "), ("claude-odd-1", "Its price"), (OPUS, "Its price")]


def test_q21_and_q22_what_cannot_be_chosen(app_with: Any) -> None:
    mind = OtherMind([])
    mind.missing = {SONNET}
    talk = app_with(mind)
    talk.app.choose_model("claude-odd-1")
    talk.app.choose_model(SONNET)               # the panel has never been open, so nobody has seen it
    assert mind.checked == []
    assert choose(talk, SONNET)["message"] == "Your account can't use Sonnet 5.6, so Jarvis stays with Opus 5.6."
    assert last(talk)["chosen"] == OPUS and saved(talk)[0] in (None, OPUS) and talk.events.find("model_used", text="Model: Sonnet 5.6") is None
    talk.app.choose_model("claude-odd-1")
    talk.app.use_model_before()
    talk.events.quiet()
    assert mind.checked == [SONNET] and last(talk)["before"] == "" and last(talk)["chosen"] == OPUS


def test_q11_there_and_back_in_the_panel(app_with: Any) -> None:
    talk = app_with(OtherMind([]))
    assert choose(talk, SONNET)["before"] == "Opus 5.6"
    for now, before in ((OPUS, "Sonnet 5.6"), (SONNET, "Opus 5.6")):
        mark = len(talk.events)
        talk.app.use_model_before()
        panel_at(talk, after=mark, kind="ok")
        assert (last(talk)["chosen"], last(talk)["before"]) == (now, before) and last(talk)["message"].endswith("again, from your next request on.")
        assert saved(talk)[2] is False


def test_a_choice_while_another_is_checked_and_a_panel_that_closes_too_early(app_with: Any) -> None:
    mind = OtherMind([])
    mind.missing = {SONNET}
    talk = app_with(mind)
    talk.app.open_model_panel()
    panel_at(talk, kind="error")
    mind.slow.clear()
    talk.app.choose_model(SONNET)
    talk.events.until("model_panel", message="Checking Sonnet 5.6...")
    assert last(talk)["chosen"] == SONNET
    talk.app.choose_model(OPUS)                 # the one in use: the owner has thought better of it
    mind.slow.set()
    talk.events.wait(lambda: last(talk)["kind"] == "info", 5, "the end")
    assert last(talk)["chosen"] == OPUS and saved(talk)[0] in (None, OPUS)
    mind.slow.clear()
    talk.app.choose_model(SONNET)
    talk.app.close_model_panel()
    mind.slow.set()
    at = talk.events.until("notice", id="model")
    assert talk.events.all[at]["text"] == "Your account can't use Sonnet 5.6, so Jarvis stays with Opus 5.6."


def test_q23_a_card_comes_first(app_with: Any, tmp_path: Path) -> None:
    folder = tmp_path / "one" / "old"
    folder.mkdir(parents=True)
    mind = OtherMind([use("run_powershell", script="Get-Date", purpose="See the time"), say("Done.")])
    talk = app_with(mind)
    mind.gate.clear()
    mark = talk.send("What time is it?")
    talk.app.open_model_panel()
    mind.gate.set()
    card = talk.events.all[talk.events.until("card", after=mark)]
    talk.events.wait(lambda: not last(talk)["open"], 5, "the panel gives way")
    opened = len(talk.events)
    talk.app.open_model_panel()
    assert talk.events.find("model_panel", after=opened) is None
    talk.app.answer_card(card["id"], "no", "click")
    talk.finish(mark)


def test_q18_settings_that_cannot_be_saved(app_with: Any) -> None:
    from helpers import hold
    mind = OtherMind({OPUS: [], SONNET: [say("New.")]})
    talk = app_with(mind, settings={"model": OPUS})
    talk.may_fail = {"settings", "save_settings"}
    let_go = hold(talk.paths.settings_file)
    try:
        assert choose(talk, SONNET)["kind"] == "ok"
        assert talk.ask("Hello").shown == ["New."]
        talk.events.wait(lambda: talk.events.find("notice") is not None, 15, "the notice")
    finally:
        let_go()


def test_two_threads_change_the_choice_at_the_same_moment() -> None:
    """The panel chooses a third model while the brain's thread has just been turned down. Neither may wait for the other for good."""
    from jarvis.modelpanel import ModelPanel
    now, _ = choice(model=SONNET, model_before=OPUS, model_is_new=True)
    events: list[dict[str, Any]] = []
    panel = ModelPanel(now, lambda: OtherMind([]), events.append)
    is_telling, may_go_on = threading.Event(), threading.Event()

    def tell() -> None:
        if threading.current_thread().name == "brain":
            is_telling.set()
            may_go_on.wait(5)
        panel.show_choice()

    def choose_in_the_panel() -> None:
        with panel._lock:
            may_go_on.set()
            now.choose(HAIKU)

    now.on_change = tell
    brain = threading.Thread(target=now.turned_down, args=(SONNET,), name="brain", daemon=True)
    brain.start()
    assert is_telling.wait(5)
    chosen = threading.Thread(target=choose_in_the_panel, name="panel", daemon=True)
    chosen.start()
    for thread in (brain, chosen):
        thread.join(5)
    assert not brain.is_alive() and not chosen.is_alive() and (now.model, now.before) == (HAIKU, OPUS)
    assert events[-1] == {"type": "model_used", "text": "Model: Haiku 5.5"}
