"""Working in another app, without a window: L5 to L8 of docs/FEATURE-3-APPS.md, section 12."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hands_bench import (
    COST, Call, FakeHand, FakeWindow, HandsBench, Script, app_window, call, chat, control, fake_window, fill, finish, press, reply, said,
)
from jarvis.brain.mind import CallFailed, model_for_steps
from jarvis.cancel import CancelToken
from jarvis.hands.cards import PROBLEMS
from jarvis.hands.link import A_PART, CURSOR, EMPTY, UNKNOWN, Done, HandProblem, Helper, StepFailed, View
from jarvis.hands.view import write_down
from jarvis.safety.levels import Level
from jarvis.hands.worker import Worker
from jarvis.pc.base import AppEntry
from jarvis.tools import apps, spotify, use_app
from jarvis.tools.registry import ToolBox

NOT_RUN = "Not run, because an earlier step in the same reply didn't work."
UNSURE = "The last step may or may not have been done. Tell the owner, and don't repeat it before they have looked."
MESSAGE = "I'm ten minutes late"
SEND = press("=Send", "send", "=Asha")


@pytest.fixture
def hands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HandsBench:
    return HandsBench(tmp_path, monkeypatch)


def texts(script: Script) -> list[tuple[str, bool]]:
    return [(result["content"][0]["text"], result.get("is_error", False)) for result in script.results]


def sends(hand: FakeHand) -> None:
    """What a chat does when its button is pressed."""
    hand.here.add(control("text", hand.here.controls[hand.here.number("Type a message")].value))
    hand.here.change("Type a message", value="")


# ---------------------------------------------------------------------------------------------------------------------
# L5: the loop
# ---------------------------------------------------------------------------------------------------------------------

def test_l05_a_message_is_written_and_sent(hands: HandsBench) -> None:
    hands.hand.effects["Send"] = sends
    outcome = hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish("Sent to Asha.")])
    assert outcome.status == "done"
    assert hands.hand.steps == [("fill", "Type a message", MESSAGE), ("press", "Send")]
    assert said(outcome) == ('Finished in web.whatsapp.com after 2 steps.\n<untrusted source="web.whatsapp.com">\n'
                             'The owner agreed to: press "Send".\n\nThe report:\nSent to Asha.\n</untrusted>')
    first, filled, sent = hands.script.told
    assert first.startswith("Now: ") and "<task>\nDo it.\n</task>" in first and 'Page "WhatsApp" at web.whatsapp.com\n1 field' in first
    assert filled == f'Filled line 7.\n<untrusted source="web.whatsapp.com">\n~ 7 field "Type a message" = "{MESSAGE}"\n</untrusted>'
    assert sent == ('Pressed line 8.\n<untrusted source="web.whatsapp.com">\n~ 7 field "Type a message" = ""\n'
                    f'+ 10 text "{MESSAGE}"\n</untrusted>')
    assert hands.hand.is_ended and hands.meter.total == pytest.approx(3 * COST, abs=1e-12)


def test_l05_the_request(hands: HandsBench) -> None:
    hands.do([finish()])
    body = hands.script.requests[0]
    assert body["max_tokens"] == 16_000 and body["output_config"] == {"effort": "medium"}
    assert body["cache_control"] == {"type": "ephemeral"} == body["system"][0]["cache_control"]
    assert [tool["name"] for tool in body["tools"]] == ["look", "press", "choose", "fill", "key", "scroll", "wait", "finish"]
    assert all(tool["eager_input_streaming"] for tool in body["tools"]) and body["fallbacks"] == "default" and body["betas"]
    hands.is_plain = True
    hands.do([finish()])
    assert not {"fallbacks", "betas"} & set(hands.script.requests[0])


def test_l05_after_a_failed_call_the_rest_of_the_reply_is_not_run(hands: HandsBench) -> None:
    outcome = hands.do([press(99), press("=Play")], [press("=Play"), press("=Video call"), finish()])
    assert texts(hands.script)[0][0].startswith("Line 99 isn't there any more.") and texts(hands.script)[1] == (NOT_RUN, True)
    assert outcome.status == "declined" or hands.hand.steps[0] == ("press", "Play")
    steps = [event for event in hands.bench.events_of("step") if event["status"] in ("failed", "not_run")]
    assert [(step["label"], step["status"]) for step in steps][:2] == [("Pressing", "failed"), ("Pressing", "not_run")]


@pytest.mark.parametrize(("play", "text"), [
    (reply(stop="refusal", think=False), "A safety check stopped the work in web.whatsapp.com."),
    (reply(press("=Play"), stop="max_tokens"), "The work in web.whatsapp.com ended too early."),
    (reply(stop="tool_use", text="Hm."), "The work in web.whatsapp.com ended too early."),
])
def test_l05_other_endings(hands: HandsBench, play: Any, text: str) -> None:
    outcome = hands.do([press("=Play")], play)
    assert outcome.status == "failed" and said(outcome).startswith(f'{text}\n<untrusted source="web.whatsapp.com">')
    assert '- press "Play": done' in said(outcome) and len(hands.hand.steps) == 1


def test_l05_a_reply_without_a_call_ends_the_task_unfinished(hands: HandsBench) -> None:
    outcome = hands.do([press("=Play")], reply(stop="end_turn", text="Which Asha do you mean?"))
    assert outcome.status == "failed" and said(outcome).startswith("Not finished in web.whatsapp.com, after 1 step.\n")
    assert "Which Asha do you mean?" in said(outcome).partition("<untrusted")[2]


@pytest.mark.parametrize(("first", "is_too_early"), [
    (press("=Play"), True), (fill("=Type a message", "Hello"), True), (call("key", number="=Type a message", key="Tab", shows=[]), True),
    (call("look"), False), (call("scroll", number=0, to="down"), False),
])
def test_l05_done_counts_only_after_a_look_at_the_window(hands: HandsBench, first: Call, is_too_early: bool) -> None:
    """Claude wrote the report before the window had answered."""
    outcome = hands.do([first, finish("The first report.")], [finish("The second report.")])
    assert outcome.status == "done" and ("The second report." in said(outcome)) is is_too_early
    if is_too_early:
        assert texts(hands.script)[-1] == ("Not finished yet: look at what has changed first, then finish.", True)


def test_l05_what_is_not_done_needs_no_look(hands: HandsBench) -> None:
    outcome = hands.do([press("=Play"), finish("The rest is for the owner.", done=False)])
    assert outcome.status == "failed" and "The rest is for the owner." in said(outcome) and len(hands.script.requests) == 1


def test_l05_forty_replies(hands: HandsBench) -> None:
    outcome = hands.do([press("=Play")])
    assert len(hands.script.requests) == 40 == len(hands.hand.steps)
    assert outcome.status == "failed" and said(outcome).startswith("Stopped in web.whatsapp.com after 40 steps, before it was finished.")
    assert said(outcome).count('- press "Play": done') == 10
    assert hands.meter.total == pytest.approx(40 * COST, abs=1e-12)


@pytest.mark.parametrize(("seconds", "at_card", "replies"), [(70, 0, 5), (50, 0, 7), (70, 600, 5), (10, 600, 8)])
def test_l05_five_minutes_without_the_time_at_a_card(
    hands: HandsBench, monkeypatch: pytest.MonkeyPatch, seconds: int, at_card: int, replies: int
) -> None:
    """Claude takes this long for a reply. The fourth and every later step asks the owner, who takes that long."""
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr("jarvis.hands.owner.time", SimpleNamespace(monotonic=lambda: clock.now))

    def later(by: float) -> None:
        clock.now += by

    hands.bench.while_open = lambda card: later(at_card)
    hands.before_reply = lambda: later(seconds)
    asks = SEND if at_card else press("=Play")
    outcome = hands.do(*[[press("=Play")]] * 3, *[[asks]] * 4, [finish()])
    assert len(hands.script.requests) == replies
    if replies == 8:
        assert outcome.status == "done"
    else:
        assert said(outcome).startswith("Stopped in web.whatsapp.com after 5 minutes, before it was finished.")


@pytest.mark.parametrize(("wrong", "text"), [
    (call("press", number="x", does="open", shows=[]), "Invalid arguments for function press"),
    (call("press", number=9, does="explode", shows=[]), "Invalid arguments for function press"),
    (call("fly", number=9), "There is no tool called fly."),
    (press("=Chat list"), "Line 2 can't be used that way."),
    (fill("=Send", "x"), "Line 8 can't be used that way."),
    (call("key", number=9, key="Enter", shows=[]), "Line 9 can't be used that way."),
])
def test_l05_calls_that_are_wrong(hands: HandsBench, wrong: Call, text: str) -> None:
    hands.do([wrong], [finish()])
    assert texts(hands.script)[0][0].startswith(text) and texts(hands.script)[0][1]
    assert hands.hand.steps == []


def test_l05_problems_with_claude(hands: HandsBench) -> None:
    outcome = hands.do([press("=Play")], CallFailed(TimeoutError(), True, "timeout"))
    assert outcome.status == "failed" and said(outcome).startswith("Claude took too long to answer.")
    assert '- press "Play": done' in said(outcome)


def test_l05_a_fault_is_told_like_any_other_end(hands: HandsBench) -> None:
    def breaks(hand: FakeHand) -> None:
        raise LookupError("a fault")

    hands.hand.effects["Play"] = breaks
    outcome = hands.do([press("=Play")])
    assert outcome.status == "failed" and said(outcome).startswith("The work in web.whatsapp.com stopped because of a fault in Jarvis.")
    assert UNSURE in said(outcome) and outcome.has_acted


# ---------------------------------------------------------------------------------------------------------------------
# What nobody can know
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["ended", "silent"])
def test_when_the_helper_dies_or_hangs_during_a_step_nobody_says_done(hands: HandsBench, kind: str) -> None:
    def stops(hand: FakeHand) -> None:
        raise HandProblem(kind, is_sure=False)

    hands.hand.effects["Send"] = stops
    outcome = hands.do([fill("=Type a message", MESSAGE)], [SEND, press("=Play")])
    text = said(outcome)
    assert outcome.status == "failed" and outcome.has_acted
    assert text.startswith(PROBLEMS[kind].format(app="web.whatsapp.com") + f" {UNSURE}\n")
    assert '- press "Send": may or may not have been done' in text and '- fill in "Type a message": done' in text
    assert "done" not in text.partition('press "Send": ')[2].replace("may or may not have been done", "")
    assert 'The owner agreed to: press "Send" (may or may not have been done).' in text and len(hands.script.requests) == 2


class SlowProcess:
    """In place of the helper's. Each answer takes so many seconds."""

    def __init__(self, *seconds: float) -> None:
        self.seconds, self.is_ended = list(seconds), False

    def say(self, line: str) -> None:
        pass

    def hear(self, patience: float) -> str:
        return '["answer", []]' if self.seconds.pop(0) <= patience else ""

    def end(self) -> None:
        self.is_ended = True


@pytest.mark.parametrize(("seconds", "kind", "is_sure"), [((44, 19), "", True), ((46,), "not started", True), ((1, 21), "silent", False)])
def test_only_the_first_answer_of_the_helper_may_take_long(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seconds: tuple[float, ...], kind: str, is_sure: bool) -> None:
    """It has to start first, and on a busy PC that alone takes up to 18 seconds."""
    process = SlowProcess(*seconds)
    monkeypatch.setattr("jarvis.hands.link.Companion", lambda *args: process)
    helper = Helper(SimpleNamespace(program=tmp_path, python=tmp_path, data=tmp_path), {}, True, lambda: False)
    if not kind:
        assert [helper.windows() for _ in seconds] == [[], []] and not process.is_ended
        return
    with pytest.raises(HandProblem) as failed:
        for _ in seconds:
            helper.windows()
    assert (failed.value.kind, failed.value.is_sure, process.is_ended) == (kind, is_sure, True)


def test_a_helper_that_does_not_start_is_no_fault_of_the_app(hands: HandsBench, monkeypatch: pytest.MonkeyPatch) -> None:
    def windows() -> None:
        raise HandProblem("not started")

    monkeypatch.setattr(hands.hand, "windows", windows)
    outcome = hands.do([finish()])
    assert (outcome.status, outcome.has_acted) == ("failed", False)
    assert said(outcome) == (
        "Jarvis's part for other apps didn't start in time, probably because the PC is busy. Nothing was done. The owner can ask again in a moment.")


def test_when_the_helper_dies_right_after_a_step(hands: HandsBench) -> None:
    """The step has been taken, but nobody has seen what came of it."""
    def last_one(hand: FakeHand) -> None:
        hand.is_ended = True

    hands.hand.effects["Send"] = last_one
    text = said(hands.do([SEND]))
    assert UNSURE in text and '- press "Send": may or may not have been done' in text


def test_when_a_program_does_not_answer(hands: HandsBench) -> None:
    hands.hand.effects["Send"] = lambda hand: Done(is_sure=False)
    outcome = hands.do([SEND, press("=Play")], [finish("Unclear.", done=False)])
    (text, is_error), (rest, _) = texts(hands.script)
    assert is_error and rest == NOT_RUN and len(hands.hand.steps) == 1
    assert text == "Pressed line 8. But web.whatsapp.com hasn't answered yet. It may or may not have been done. Nothing has changed."
    assert '- press "Send": may or may not have been done' in said(outcome) and UNSURE in said(outcome)


def test_when_a_program_does_not_answer_and_claude_says_done(hands: HandsBench) -> None:
    hands.hand.effects["Send"] = lambda hand: Done(is_sure=False)
    outcome = hands.do([SEND], [finish("It is sent.")])
    assert outcome.status == "done" and 'The owner agreed to: press "Send" (may or may not have been done).' in said(outcome)


@pytest.mark.parametrize("kind", ["in use", "locked", "closed"])
def test_when_the_task_ends_before_the_step_nothing_was_done(hands: HandsBench, kind: str) -> None:
    def stops(hand: FakeHand) -> None:
        raise HandProblem(kind)

    hands.hand.effects["Send"] = stops
    text = said(hands.do([SEND]))
    assert '- press "Send": not done' in text and UNSURE not in text and "agreed to: nothing" in text


def test_a_step_that_was_begun_and_stopped_is_in_the_history(hands: HandsBench) -> None:
    token = CancelToken()
    hands.hand.effects["Play"] = lambda hand: token.cancel()
    outcome = hands.do([press("=Play")], token=token)
    assert outcome.status == "stopped" and outcome.has_acted and not outcome.nothing_done and hands.hand.is_ended


def test_a_stop_at_the_first_card_did_nothing(hands: HandsBench) -> None:
    hands.bench.answer = "no"
    outcome = hands.do([finish()])
    assert outcome.status == "declined" and not outcome.has_acted and hands.script.requests == []


# ---------------------------------------------------------------------------------------------------------------------
# What the owner has ordered in their own words
# ---------------------------------------------------------------------------------------------------------------------

def test_a_message_in_the_owners_words_goes_out_at_once(hands: HandsBench) -> None:
    """The app, the person and every word of it are theirs. So nobody asks them, and they needn't touch anything."""
    hands.bench.owner_said = [f"WhatsApp Asha that {MESSAGE}"]
    hands.hand.effects["Send"] = sends
    outcome = hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish("Sent to Asha.")])
    assert outcome.status == "done" and hands.cards == []
    assert hands.hand.steps == [("fill", "Type a message", MESSAGE), ("press", "Send")]
    assert 'The owner agreed to: press "Send".' in said(outcome)


@pytest.mark.parametrize(("words", "asks"), [
    (f"Send Asha on WhatsApp: {MESSAGE}", 0), (f"Asha ko WhatsApp par bhejo: {MESSAGE}", 0), (f"व्हाट्सऐप पर Asha को भेजो: {MESSAGE}", 0),
    # another person, other words, or no order to send anything
    (f"WhatsApp Ravi that {MESSAGE}", 1), ("WhatsApp Asha that I'm late", 1), ("WhatsApp Asha something nice", 1),
    (f"Did I tell Asha on WhatsApp that {MESSAGE}", 1), (f"Don't send Asha on WhatsApp {MESSAGE}", 1), ("Read what Asha wrote on WhatsApp", 1),
    # the app isn't named either
    (f"Tell Asha that {MESSAGE}", 1), ("Reply to that", 2), ("", 2),
])
def test_when_the_owner_is_asked(hands: HandsBench, words: str, asks: int) -> None:
    hands.bench.owner_said = [words] if words else []
    hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()])
    assert len(hands.cards) == asks and len(hands.hand.steps) == 2


def test_nobody_else_can_have_had_the_idea_to_use_the_app(hands: HandsBench) -> None:
    """Then its name isn't needed. Whatever is sent still is asked about, because the window's words are by others."""
    hands.bench.owner_said, hands.bench.services.is_alone = ["Tell my sister that I'm fine"], lambda: True
    hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()])
    assert [card.title for card in hands.cards] == ['Press "Send" in web.whatsapp.com?']


def test_naming_one_site_is_not_naming_the_next(hands: HandsBench) -> None:
    def leads_on(hand: FakeHand) -> None:
        hand.here.address = "https://elsewhere.example/"
        hand.here.rename("WhatsApp")

    hands.bench.owner_said, hands.bench.services.is_alone = ["Open the help page in WhatsApp"], lambda: True
    hands.hand.effects["Play"] = leads_on
    hands.do([press("=Play")], [finish()])
    assert [card.title for card in hands.cards] == ["Let Jarvis use elsewhere.example?"], "it calls itself WhatsApp, but it isn't"


def test_more_than_the_owner_said_goes_out(hands: HandsBench) -> None:
    """A second text, or a window that asks something by itself"""
    window = hands.hand.open_windows[0]
    hands.bench.owner_said = [f"Send Asha on WhatsApp: {MESSAGE}"]
    window.add(control("field", "Add a caption", "Something else"))
    hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()])
    assert len(hands.cards) == 1
    window.change("Add a caption", value="")
    hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()])
    assert len(hands.cards) == 1, "without it nobody is asked"
    window.add(control("dialog", "Send to everybody in your list?", depth=0))
    dialog = window.number("Send to everybody in your list?")
    window.add(control("button", "Send now", dialog=dialog))
    hands.do([press("=Send now", "send", "=Asha")], [finish()])
    assert len(hands.cards) == 2


@pytest.mark.parametrize("button", ["Delete chat", "Install", "Leave group"])
def test_what_cannot_be_undone_is_asked_about_all_the_same(hands: HandsBench, button: str) -> None:
    hands.hand.open_windows[0].add(control("button", button))
    hands.bench.owner_said = [f"Press {button} in WhatsApp for Asha"]
    hands.do([press(f"={button}", "open", "=Asha")], [finish()])
    assert len(hands.cards) == 1 and hands.hand.steps == [("press", button)]


@pytest.mark.parametrize(("button", "words", "asks"), [
    ("Proceed", "press Proceed in WhatsApp", 0), ("Proceed", "look how to proceed in WhatsApp", 1), ("Proceed", "should I press proceed in WhatsApp?", 1),
    ("Yes", "yes, press the green button in WhatsApp", 1), ("👍", "press the thumb in WhatsApp", 1),
])
def test_a_button_that_does_not_tell_what_it_does(hands: HandsBench, button: str, words: str, asks: int) -> None:
    window = hands.hand.open_windows[0]
    window.add(control("dialog", "This site wants to open another program.", depth=0))
    window.add(control("button", button, dialog=window.number("This site wants to open another program.")))
    hands.bench.owner_said = [words]
    hands.do([press(f"={button}", "open", "=Asha")], [finish()])
    assert len(hands.cards) == asks


# ---------------------------------------------------------------------------------------------------------------------
# L6: the first card
# ---------------------------------------------------------------------------------------------------------------------

def titles(hands: HandsBench) -> list[str]:
    return [card.title for card in hands.cards]


def test_l06_one_card_for_each_app_and_site(hands: HandsBench) -> None:
    notes = fake_window(app_window(2, "Notes", "notes"), control("field", "Text"), control("button", "New"))
    other = chat(3, "Chats", "desk")
    hands.hand.open_windows += [notes, other]
    assert hands.do([finish()], task="Read the last message.").status == "done"
    card = hands.cards[0]
    assert card.title == "Let Jarvis use web.whatsapp.com?" and card.level == Level.ASK and card.yes == "Yes, let Jarvis use it"
    assert (card.spoken, card.spoken_hindi) == ("I'd need to use WhatsApp for that. Shall I?", "इसके लिए WhatsApp में जाना होगा। जाऊँ?")
    assert dict(card.rows)["Window"] == "WhatsApp (https://web.whatsapp.com/)" and card.blocks[0].text == "Read the last message."
    hands.do([finish()])
    assert len(hands.cards) == 1
    hands.do([finish()], app="Notes")
    assert titles(hands)[1:] == ["Let Jarvis use Notes?"]
    hands.do([finish()], app="Desk")
    assert titles(hands)[2:] == ["Let Jarvis use Desk (web.whatsapp.com)?"]
    hands.start_again()
    hands.do([finish()])
    assert titles(hands)[3:] == ["Let Jarvis use web.whatsapp.com?"]


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_l06_a_page_that_leads_to_another_site(hands: HandsBench, answer: str) -> None:
    def leads_on(hand: FakeHand) -> None:
        hand.here.address = "https://elsewhere.example/?from=chat"
        hand.here.rename("Elsewhere")
        hand.here.add(control("text", "Only for those who agreed"))

    sent_before_the_answer: list[int] = []

    def look(card: Any) -> None:
        sent_before_the_answer.append(sum("Only for those" in text for text in hands.script.told))

    hands.bench.while_open = look
    hands.bench.answer = lambda card: "yes" if "whatsapp" in card.title else answer
    hands.hand.effects["Play"] = leads_on
    outcome = hands.do([press("=Play")], [finish()])
    assert titles(hands) == ["Let Jarvis use web.whatsapp.com?", "Let Jarvis use elsewhere.example?"]
    assert dict(hands.cards[1].rows)["Window"] == "Elsewhere (https://elsewhere.example/)" and sent_before_the_answer == [0, 0]
    if answer == "yes":
        assert outcome.status == "done" and "Only for those who agreed" in hands.script.told[1]
    else:
        assert outcome.status == "declined" and len(hands.script.requests) == 1
        assert said(outcome).startswith("The owner said no to a question about elsewhere.example. What was done before it stays")
        assert '- press "Play": done' in said(outcome) and outcome.has_acted


@pytest.mark.parametrize(("address", "reason"), [
    ("https://netbanking.hdfcbank.com/login", "Banks, payments and passwords are for the owner alone."),
    ("edge://settings/passwords", "Jarvis uses only web pages here, not the browser's own pages."),
])
def test_l06_a_page_that_leads_to_a_blocked_site(hands: HandsBench, address: str, reason: str) -> None:
    def leads_on(hand: FakeHand) -> None:
        hand.here.address = address
        hand.here.add(control("text", "Balance 12,000"))

    hands.hand.effects["Play"] = leads_on
    hands.do([press("=Play")], [press("=Send", "send", "=Asha")], [call("look")], [finish("Stuck.", done=False)])
    told = f"Jarvis can't go on here: {reason} Only finish is left."
    assert [text for text, _ in texts(hands.script)] == [f"Pressed line 9. {told}", told, told]
    assert len(hands.cards) == 1 and len(hands.hand.steps) == 1 and "Balance" not in str(hands.script.requests)


def test_l06_windows_that_jarvis_never_uses(hands: HandsBench) -> None:
    hands.hand.open_windows = [chat(1, "Internet Banking", address="https://netbanking.hdfcbank.com/")]
    outcome = hands.do([finish()], app="Edge")
    assert outcome.status == "blocked" and hands.cards == [] and hands.script.requests == []
    hands.hand.open_windows = [fake_window(app_window(1, "Terminal", "windowsterminal"), control("text", "x"), control("text", "y"))]
    outcome = hands.do([finish()], app="Terminal")
    assert outcome.status == "blocked" and hands.hand.readings == 1 and hands.cards == []


@pytest.mark.parametrize("wakes_up", [True, False])
def test_l06_the_window_of_a_store_app(hands: HandsBench, wakes_up: bool) -> None:
    frame = app_window(1, "Calculator", "applicationframehost", "Application Frame Host")
    hands.hand.open_windows = [fake_window(frame, control("button", "One"), control("button", "Two"))]
    if wakes_up:
        hands.hand.real[1] = app_window(1, "Calculator", "calculatorapp", "Calculator", path=r"C:\Store\CalculatorApp.exe")
    outcome = hands.do([finish()], app="Calculator")
    if wakes_up:
        assert outcome.status == "done" and titles(hands) == ["Let Jarvis use Calculator?"]
        assert hands.bench.approvals.allowed_for_session(r"use_app:C:\Store\CalculatorApp.exe")
    else:
        assert outcome.status == "failed" and hands.cards == [] and hands.hand.readings == 0
        assert said(outcome).startswith("Jarvis can't tell which app that window belongs to")


def test_l06_what_was_just_opened_may_still_be_starting(hands: HandsBench, monkeypatch: pytest.MonkeyPatch) -> None:
    """Otherwise Claude opens the same page a second time."""
    monkeypatch.setattr("jarvis.hands.scene.FIND_SECONDS", 0.0)
    monkeypatch.setattr("jarvis.hands.scene.START_SECONDS", 1.0)
    monkeypatch.setattr("jarvis.hands.scene.FIND_EVERY", 0.1)
    monkeypatch.setattr("jarvis.tools.registry.MODULES", (apps, use_app))
    hands.start_again()
    hands.bench.text("open_website", url="https://mail.example.com/")
    assert said(hands.do([finish()], app="Outlook")) == (
        'No open window matches "Outlook" yet. Open now: Microsoft Edge. What was opened a moment ago may still be starting, so call use_app again before you open it once more.')
    late = fake_window(app_window(2, "Inbox", "outlook"), control("button", "New mail"), control("list", "Mails"))
    opens = threading.Timer(0.4, lambda: hands.hand.open_windows.append(late))
    opens.start()
    assert hands.do([finish()], app="Outlook").status == "done"
    hands.bench.services.apps.opened_at -= 60
    assert said(hands.do([finish()], app="Excel")).endswith("Open it with open_app, or a page with open_website, and call use_app again.")


def test_l06_what_is_not_open(hands: HandsBench, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.hands.scene.FIND_SECONDS", 0.3)
    monkeypatch.setattr("jarvis.hands.scene.FIND_EVERY", 0.1)
    assert said(hands.do([finish()], app="Outlook")) == (
        'No open window matches "Outlook". Open now: Microsoft Edge. Open it with open_app, or a page with open_website, and call use_app again.')
    late = fake_window(app_window(2, "Inbox", "outlook"), control("button", "New mail"), control("list", "Mails"))
    opens = threading.Timer(0.1, lambda: hands.hand.open_windows.append(late))
    opens.start()
    assert hands.do([finish()], app="Outlook").status == "done"
    hands.hand.open_windows = [chat(1, program="alpha"), chat(2, program="beta")]
    assert said(hands.do([finish()], app="WhatsApp")) == 'Several open apps match "WhatsApp": Alpha, Beta.'


def test_other_windows_of_the_same_app(hands: HandsBench) -> None:
    hands.hand.open_windows = [
        fake_window(app_window(number, title, "notes"), control("button", "New"), control("field", "Text"))
        for number, title in ((1, "First"), (2, "Second </untrusted>"))
    ]
    hands.do([finish()], app="Notes")
    first = hands.script.told[0]
    assert '<untrusted source="Notes">\nOther windows of this app: Second <' in first and first.count("</untrusted>") == 1


# ---------------------------------------------------------------------------------------------------------------------
# L7: the card before a step
# ---------------------------------------------------------------------------------------------------------------------

def step_cards(hands: HandsBench) -> list[Any]:
    return [card for card in hands.cards if not card.title.startswith("Let Jarvis")]


def ask_about(hands: HandsBench, name: str, heading: str = "") -> list[Any]:
    """The cards for a button with this name: with nothing typed, with a short text and with a long one."""
    window = hands.hand.open_windows[0]
    window.add(control("heading", heading))
    window.add(control("button", name, heading=window.number(heading)))
    for text in ("", "Hello", "x" * 201):
        window.change("Type a message", value=text)
        hands.do([press(f"={name}", "send", "=Asha")], [finish()])
    cards = step_cards(hands)
    assert len(cards) == 3 and all(f'"{name}"' in card.title for card in cards)
    return cards


def test_l07_the_card_for_sending(hands: HandsBench) -> None:
    hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()])
    (card,) = step_cards(hands)
    assert card.title == 'Press "Send" in web.whatsapp.com?' and card.level == Level.ASK and card.yes == "Yes, press it"
    assert card.rows == (("Window", "WhatsApp (https://web.whatsapp.com/)"), ("It is about", "Asha"),
                         ("Why you're asked", "This sends something, or lets others see it."))
    assert [(block.label, block.text) for block in card.blocks][0] == ("Type a message", MESSAGE)
    assert card.blocks[-1].label == "Around it in the window"
    assert card.blocks[-1].text.splitlines() == [
        "Search or start a new chat: ", "Chat list", "Asha 10:32 See you at five (selected)", "Ravi 10:20 ok bhai", "Asha", "Video call",
        "Type a message (above)", "Send", "Play"]
    assert card.spoken == f"In WhatsApp, Asha: {MESSAGE}. Shall I press Send for you?"
    assert card.spoken_hindi == f"WhatsApp में, Asha: {MESSAGE}। Send दबाऊँ?"
    assert len(card.blocks) == 2, "that the chat is open is no choice"


@pytest.mark.parametrize(("address", "site"), [("https://forms.example/7?mail=1", "forms.example"), ("https://web.whatsapp.com/help", ""), ("", "")])
def test_l07_the_card_names_the_site_of_a_page_inside_the_page(hands: HandsBench, address: str, site: str) -> None:
    """The owner has agreed to the page around it, not to that one."""
    hands.hand.open_windows[0].add(control("field", "Email", "", CURSOR, address=address), control("button", "Submit it", address=address))
    hands.do([fill("=Email", "Hello", saves=True)], [press("=Submit it", "send", "=Asha")], [call("key", number=0, key="Enter", shows=["=Asha"])], [finish()])
    cards = step_cards(hands)
    assert [card.title.partition(" in web.whatsapp.com")[0] for card in cards] == ['Write this into "Email"', 'Press "Submit it"', "Press Enter in the page"]
    where = [("Window", "WhatsApp (https://web.whatsapp.com/)"), *([("In a part from", site)] if site else [])]
    assert all(list(card.rows[:len(where)]) == where and ("In a part from" in dict(card.rows)) == bool(site) for card in cards)
    assert ("on your screen" in cards[1].spoken) == bool(site), "whoever says yes without a look has to have heard where it goes"


@pytest.mark.parametrize(("button", "does", "reason"), [
    ("Send", "open", "This sends something, or lets others see it."),
    ("Delete for everyone", "open", "This deletes, clears or gives up something."),
    ("Install", "open", "This installs, updates or removes something."),
    ("Leave group", "open", "This signs in or out, agrees to something, or changes a setting for security, privacy or an account."),
    ("👍", "open", "Jarvis can't tell from the window what this does."),
    ("Next", "delete", "This deletes, clears or gives up something."),
    ("Save", "open", "This saves or changes something outside this PC."),
    ("Add", "save", "This saves or changes something outside this PC."),
])
def test_l07_a_card_for_each_result(hands: HandsBench, button: str, does: str, reason: str) -> None:
    hands.hand.here = hands.hand.open_windows[0]
    hands.hand.here.add(control("button", button, address=hands.hand.here.address))
    hands.do([press(f"={button}", does, "=Asha")], [finish()])
    (card,) = step_cards(hands)
    assert (card.level, dict(card.rows)["Why you're asked"]) == (Level.ASK, reason) and hands.hand.steps == [("press", button)]
    named = "the button" if button == "Leave group" else button
    # The chat that is selected goes with a delete, and nobody hears from "the button" what it does.
    begins = "The details are on your screen." if "delet" in reason or button == "Leave group" else "In WhatsApp, Asha."
    assert card.spoken == f"{begins} Shall I press {named} for you?" and card.spoken_hindi.endswith(" दबाऊँ?")


@pytest.mark.parametrize(("button", "does", "reason"), [
    ("Pay now", "open", "Paying, ordering and moving money are for the owner. Finish, and say what they have to press."),
    ("Send", "pay", "Paying, ordering and moving money are for the owner. Finish, and say what they have to press."),
    ("I'm not a robot", "open", "This checks that a person is there, so it is for the owner. Finish, and say so."),
])
def test_l07_what_is_refused(hands: HandsBench, button: str, does: str, reason: str) -> None:
    hands.hand.open_windows[0].add(control("button", button))
    hands.do([press(f"={button}", does, "=Asha")], [finish()])
    assert texts(hands.script) == [(f"Refused: {reason}", True)] and step_cards(hands) == [] and hands.hand.steps == []


@pytest.mark.parametrize(("app", "title", "name"), [
    ("whatsapp", "(3) WhatsApp", "WhatsApp"), ("chrome", "(3) WhatsApp", "whatsapp"), ("Whats App", "(3) WhatsApp", "whatsapp"),
])
def test_l07_the_spoken_name(hands: HandsBench, app: str, title: str, name: str) -> None:
    hands.hand.open_windows = [chat(1, title, "chrome")]
    outcome = hands.do([fill("=Type a message", "Hello!")], [SEND], [finish()], app=app)
    if app == "Whats App":
        assert outcome.status == "failed" or step_cards(hands)[0].spoken.startswith("In whatsapp, ")
        return
    assert step_cards(hands)[0].spoken == f"In {name}, Asha: Hello! Shall I press Send for you?"


@pytest.mark.parametrize("name", ["OK", "Go ahead", "Stop", "No, thanks", "नहीं", "रुको", "ठीक है", "Yes", "Don't save", "Leave group", "Cancel the order", "हाँ"])
def test_l07_jarvis_does_not_answer_its_own_question(hands: HandsBench, name: str) -> None:
    """The microphone may catch the end of it (check K3)."""
    from jarvis.voice.text import is_stop, yes_or_no

    cards = ask_about(hands, name, "Send your message?")
    is_sent = dict(cards[0].rows)["Why you're asked"].startswith("This sends")
    begins = {card.spoken.partition(".")[0] for card in cards}
    assert all(card.level == Level.ASK for card in cards) and (len(begins) == 3 if is_sent else begins == {"The details are on your screen"})
    for spoken in (line for card in cards for line in (card.spoken, card.spoken_hindi)):
        words = spoken.split()
        for heard in (" ".join(words[-count:]) for count in (1, 2, 3, len(words))):
            assert not is_stop(heard) and yes_or_no(heard) == "unclear", heard


@pytest.mark.parametrize(("shows", "spoken"), [
    (["=Asha"], "In WhatsApp, Asha: Hello! Shall I press Send for you?"),
    (["=Type a message", "=Asha"], "In WhatsApp, Asha: Hello! Shall I press Send for you?"),
    ([0, "=Asha"], "In WhatsApp, Asha: Hello! Shall I press Send for you?"),
    (["=Asha", "=Ravi"], "In WhatsApp, Asha, Ravi: Hello! Shall I press Send for you?"),
    ([0], "In WhatsApp, WhatsApp: Hello! Shall I press Send for you?"),
    (["=Type a message"], "Everything is filled in and on your screen. Shall I press Send for you?"),
    (["=4111 1111 1111 1111"], "Everything is filled in and on your screen. Shall I press Send for you?"),
])
def test_l07_whom_it_goes_to_is_read_out(hands: HandsBench, shows: list[Any], spoken: str) -> None:
    """Whoever says yes without a look at the screen has to have heard it, wherever it stands in shows."""
    window = hands.hand.open_windows[0]
    window.change("Type a message", value="Hello!")
    window.add(control("text", "Ravi"), control("text", "4111 1111 1111 1111"))
    shows = [window.number(each[1:]) if each else 0 for each in shows]
    hands.do([press("=Send", "send", *shows)], [finish()])
    assert step_cards(hands)[0].spoken == spoken


@pytest.mark.parametrize(("text", "more", "ends"), [
    ("x" * 201, {}, "Everything is filled in and on your screen. Shall I press Send for you?"),
    ("", {}, "In WhatsApp, Asha. Shall I press Send for you?"),
    ("Hello", {"Search or start a new chat": "Ash"}, "In WhatsApp, Asha: Hello. Shall I press Send for you?"),
])
def test_l07_what_is_read_out(hands: HandsBench, text: str, more: dict[str, str], ends: str) -> None:
    window = hands.hand.open_windows[0]
    for name, value in ({"Type a message": text} | more).items():
        window.change(name, value=value)
    hands.do([SEND], [finish()])
    assert step_cards(hands)[0].spoken == ends


def test_l07_a_dialog_on_the_card(hands: HandsBench) -> None:
    hands.hand.open_windows[0].add(control("dialog", "Delete 3 chats?", depth=0), control("text", "This can't be undone.", depth=1))
    dialog = hands.hand.open_windows[0].number("Delete 3 chats?")
    hands.hand.open_windows[0].change("This can't be undone.", dialog=dialog)
    hands.hand.open_windows[0].add(control("button", "OK", dialog=dialog))
    hands.do([press("=OK", "delete", "=Delete 3 chats?")], [finish()])
    (card,) = step_cards(hands)
    assert dict(card.rows)["The window asks"] == "Delete 3 chats?\nThis can't be undone." and card.level == Level.ASK


def form() -> FakeWindow:
    return fake_window(
        app_window(1, "Feedback", "msedge", "Microsoft Edge"),
        control("heading", "Your feedback"), control("tab", "Form", "", "selected"), control("entry", "Feedback", "", "selected"),
        control("field", "Name", "Asha"), control("box", "City", "Pune"), control("box", "Search in", "Everything"), control("box", "Street"),
        control("part", "How do you like it?"), control("option", "4", depth=2), control("option", "5", "", "selected", depth=2),
        control("tick box", "Send me a copy", "", "ticked", heading=1), control("tick box", "Tell others", "", "not ticked", heading=1),
        control("switch", "Anonymous", "", "ticked"), control("slider", "How likely", "8"), control("slider", "Song", "0:31 of 3:20"),
        control("button", "Your photo: beach.jpg"), control("button", "Your letter: No file chosen"), control("button", "Papers: 3 files"),
        *(control("text", f"Line {n}") for n in range(15)), control("button", "Submit"), address="https://forms.example/7",
    )


def test_l07_a_form_shows_all_that_is_sent(hands: HandsBench) -> None:
    """The brief of the owner: what is sent is on the card in full."""
    hands.hand.open_windows = [form()]
    hands.do([press("=Submit", "send", "=Your feedback")], [finish()], app="Edge")
    (card,) = step_cards(hands)
    assert [(block.label, block.text) for block in card.blocks[:-1]] == [
        ("Name", "Asha"),
        ("What is chosen", "City: Pune\nHow do you like it? 5 (selected)\nYour feedback: Send me a copy (ticked)\nAnonymous (ticked)\nHow likely: 8"
         "\nYour photo: beach.jpg\nPapers: 3 files"),
    ]
    assert card.spoken == "Everything is filled in and on your screen. Shall I press Submit for you?"
    assert hands.hand.steps == [("press", "Submit")]


@pytest.mark.parametrize(("name", "new", "is_same"), [
    ("City", {"value": "Delhi"}, False), ("5", {"states": ()}, False), ("Send me a copy", {"states": ("not ticked",)}, False),
    ("Anonymous", {"states": ("not ticked",)}, False), ("How likely", {"value": "9"}, True), ("Song", {"value": "0:35 of 3:20"}, True),
])
def test_l08_an_answer_that_changes_after_the_yes(hands: HandsBench, name: str, new: dict[str, Any], is_same: bool) -> None:
    """A slider can move by itself."""
    hands.hand.open_windows = [form()]
    hands.bench.while_open = lambda card: hands.hand.here.change(name, **new) if card.title.startswith("Press") else None
    hands.do([press("=Submit", "send", "=Your feedback")], [finish()], app="Edge")
    assert texts(hands.script)[0][0].startswith("Pressed" if is_same else "Not done: line") and bool(hands.hand.steps) is is_same


def turns_the_page(hand: FakeHand) -> None:
    there = control("heading", "Page 2"), control("field", "Comment"), control("button", "Submit all")
    last = max(hand.here.controls)
    hand.here.controls = {last + n: replace(one, number=last + n) for n, one in enumerate(there, start=1)}


def test_l07_a_form_with_two_pages(hands: HandsBench) -> None:
    """The last page sends them all. What was sent before belongs to no other card."""
    window = form()
    window.add(control("button", "Next"))
    hands.hand.open_windows = [window]
    hands.hand.effects |= {
        "Next": turns_the_page, "City": lambda hand: hand.here.change("City", value="Delhi"),
        "Tell others": lambda hand: hand.here.change("Tell others", states=("ticked",))}
    hands.do(
        [fill("=Name", "Asha Rao"), call("choose", number="=Search in", option="News", does="open", shows=[]), call("choose", number="=City", option="Delhi", does="change", shows=[])],
        [press("=Tell others", "change"), press("=Next")], [fill("=Comment", "Fine")], [press("=Submit all", "send", "=Page 2")],
        [press("=Submit all", "send", "=Page 2")], [finish()], app="Edge")
    first, second = step_cards(hands)
    assert [(block.label, block.text) for block in first.blocks[:-1]] == [
        ("Comment", "Fine"),
        ("Filled in before, and no longer in the window", "Name: Asha Rao\nCity: Delhi\nYour feedback: Tell others (ticked)")]
    assert first.spoken == "Everything is filled in and on your screen. Shall I press Submit all for you?"
    assert [block.label for block in second.blocks] == ["Comment", "Around it in the window"]


def test_l07_what_is_kept_at_once_leaves_the_rest_on_the_card(hands: HandsBench) -> None:
    """The site has that tick already, with a yes of its own. The name goes with the last page."""
    window = form()
    window.add(control("button", "Next"))
    hands.hand.open_windows = [window]
    hands.hand.effects["Next"] = turns_the_page
    hands.do(
        [fill("=Name", "Asha Rao"), press("=Tell others", "save", "=Your feedback")], [press("=Next")], [press("=Submit all", "send", "=Page 2")],
        [finish()], app="Edge")
    kept, sent = step_cards(hands)
    assert kept.title.startswith('Switch on "Tell others"')
    assert (sent.blocks[0].label, sent.blocks[0].text) == ("Filled in before, and no longer in the window", "Name: Asha Rao")


def test_l07_a_page_that_turns_by_itself(hands: HandsBench) -> None:
    """Then nobody has seen the answer in its place, so the card has the step."""
    hands.hand.open_windows = [form()]
    hands.hand.effects["4"] = turns_the_page
    hands.do([press("=4", "change")], [press("=Submit all", "send", "=Page 2")], [finish()], app="Edge")
    (card,) = step_cards(hands)
    assert (card.blocks[0].label, card.blocks[0].text) == ("Filled in before, and no longer in the window", 'press "4"')


def test_l07_a_dialog_for_sharing(hands: HandsBench) -> None:
    """Everybody who is chosen is on the card, and all of the dialog, because the name of a button can say who sees it."""
    window = hands.hand.open_windows[0]
    window.add(control("dialog", "New post", depth=0))
    inside = {"dialog": window.number("New post")}
    window.add(
        control("button", "Post to Anyone", **inside), control("field", "Say something", "Hello\nall", **inside),
        control("text", "Hello", depth=2, **inside), control("text", "all", depth=2, **inside), control("text", "Draft saved", **inside),
        control("text", "New post", **inside), control("text", "It can be seen for a day.", **inside),
        control("entry", "Meera", "", "selected", **inside), control("entry", "Ravi", **inside), control("button", "Bold", "", "selected", **inside),
        *(control("button", f"Tool {n}", **inside) for n in range(15)), control("button", "Post", **inside),
    )
    hands.do([press("=Post", "send", "=New post")], [finish()])
    (card,) = step_cards(hands)
    assert dict(card.rows)["The window asks"] == "New post\nIt can be seen for a day."
    assert [(block.label, block.text) for block in card.blocks[:-1]] == [
        ("Say something", "Hello\nall"), ("What is chosen", "Meera (selected)\nBold (selected)")]
    around = card.blocks[-1].text.splitlines()
    assert around[:4] == ["New post", "Post to Anyone", "Say something (above)", "Draft saved"] and around[-1] == "Post"
    assert hands.hand.steps == [("press", "Post")]


@pytest.mark.parametrize("is_mail", [True, False])
def test_l07_a_dialog_in_front_of_a_form(hands: HandsBench, is_mail: bool) -> None:
    """A mail in a dialog is a form of its own. A dialog that only asks is about the form behind it."""
    window = form()
    window.add(control("dialog", "New message" if is_mail else "Send this form?", depth=0))
    inside = {"dialog": window.number("New message" if is_mail else "Send this form?")}
    if is_mail:
        window.add(control("field", "Message", "Hello\n" + "all " * 50, **inside), control("box", "From", "Work", **inside))
    window.add(control("button", "Send", **inside))
    hands.hand.open_windows = [window]
    hands.do([press("=Send", "send", "=Message" if is_mail else "=Your feedback")], [finish()], app="Edge")
    (card,) = step_cards(hands)
    behind = ("City: Pune\nHow do you like it? 5 (selected)\nYour feedback: Send me a copy (ticked)\nAnonymous (ticked)\nHow likely: 8"
              "\nYour photo: beach.jpg\nPapers: 3 files")
    blocks = [(block.label, block.text) for block in card.blocks]
    if is_mail:
        assert blocks == [
            ("Message", "Hello\n" + "all " * 50), ("What is chosen", "From: Work"), ("Elsewhere in the window", f"Name: Asha\n{behind}"),
            ("Around it in the window", "New message\nMessage (above)\nFrom: Work\nSend")]
        assert len(dict(card.rows)["It is about"]) < 170, "all of it is further down"
    else:
        assert blocks == [("Name", "Asha"), ("What is chosen", behind), ("Around it in the window", "Send this form?\nSend")]


def test_l07_what_is_deleted_is_on_the_card(hands: HandsBench) -> None:
    """The button above a list is for the entries that are selected there."""
    window = hands.hand.open_windows[0]
    window.change("Ravi 10:20 ok bhai", states=("selected",))
    window.add(control("button", "Delete"))
    hands.do([press("=Delete", "delete", "=Asha 10:32 See you at five")], [finish()])
    (card,) = step_cards(hands)
    assert (card.blocks[0].label, card.blocks[0].text) == ("What is chosen", "Chat list: Ravi 10:20 ok bhai (selected)")


@pytest.mark.parametrize(("answer", "text"), [
    ("no", "The owner said no to a question about web.whatsapp.com."),
    ("stopped", "The owner pressed stop before answering a question about web.whatsapp.com."),
])
def test_the_owner_turns_a_step_down(hands: HandsBench, answer: str, text: str) -> None:
    token = CancelToken()

    def decide(card: Any) -> str:
        if card.title.startswith("Let Jarvis") or answer == "no":
            return "yes" if card.title.startswith("Let Jarvis") else "no"
        token.cancel()
        return "yes"

    hands.bench.answer = decide
    outcome = hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()], token=token)
    assert outcome.status == {"no": "declined", "stopped": "stopped"}[answer]
    assert hands.hand.steps == [("fill", "Type a message", MESSAGE)] and hands.hand.is_ended
    assert said(outcome).startswith(f"{text} What was done before it stays, such as text that was filled in.")
    assert '- fill in "Type a message": done\n- press "Send": the owner didn\'t agree' in said(outcome)
    assert outcome.has_acted


# ---------------------------------------------------------------------------------------------------------------------
# L8: what was agreed to is what happens
# ---------------------------------------------------------------------------------------------------------------------

Change = Callable[[Any], None]


@pytest.mark.parametrize(("change", "line"), [
    (lambda window: window.change("Type a message", value="Something else"), 7),
    (lambda window: window.change("Asha", name="Ravi"), 5),
    (lambda window: window.change("Send", name="Send to all"), 8),
    (lambda window: setattr(window, "address", "https://web.whatsapp.com/other"), 0),
])
def test_l08_a_change_between_the_card_and_the_yes(hands: HandsBench, change: Change, line: int) -> None:
    hands.bench.while_open = lambda card: change(hands.hand.here) if card.title.startswith("Press") else None
    hands.do([fill("=Type a message", MESSAGE)], [SEND, press("=Play")], [finish("Changed.", done=False)])
    (text, is_error), (rest, _) = texts(hands.script)[1:3]
    what = "the window has changed" if line == 0 else f"line {line} has changed"
    assert is_error and rest == NOT_RUN and hands.hand.steps == [("fill", "Type a message", MESSAGE)]
    assert text.startswith(f"Not done: {what}. Look again. The owner had agreed to what was there before.")


def test_l08_the_selection_counts_too(hands: HandsBench) -> None:
    def other_chat(card: Any) -> None:
        if card.title.startswith("Press"):
            hands.hand.here.change("Asha 10:32 See you at five", states=())

    hands.bench.while_open = other_chat
    hands.do([press("=Send", "send", "=Asha 10:32 See you at five")], [finish()])
    assert texts(hands.script)[0][0].startswith("Not done: line 3 has changed.") and hands.hand.steps == []


@pytest.mark.parametrize(("name", "change", "told"), [
    ("OK", lambda window: window.change("Blue", name="Delete 3 chats?"), "Not done: line 10 has changed. Look again."),
    ("OK", lambda window: window.change("Colours", name="Pay now"), "Not done: line 10 has changed. Look again."),
    ("Meera", lambda window: window.change("Colours", name="Share with"), "Not done: line 10 has changed. Look again."),
    ("Continue", lambda window: window.change("Your trip", name="Delete your account"), "Not done: line 14 has changed. Look again."),
    ("Continue", lambda window: window.rename("Delete your account"), "Not done: the window has changed. Look again."),
    ("Reply", lambda window: window.change("Type a message", value="Hello"), "Not done: line 7 has changed. Look again."),
    ("Play", lambda window: window.change("Type a message", value="Hello"), "Pressed line 9."),
    ("Play", lambda window: window.rename("The next song"), "Pressed line 9."),
])
def test_l08_what_a_ruling_rests_on_has_to_be_the_same(hands: HandsBench, name: str, change: Change, told: str) -> None:
    """Claude thinks for some seconds between reading and pressing."""
    window = hands.hand.open_windows[0]
    window.add(
        control("dialog", "Colours", depth=0), control("text", "Blue", dialog=10), control("button", "OK", dialog=10), control("entry", "Meera", dialog=10),
        control("heading", "Your trip"), control("button", "Continue", heading=14), control("button", "Reply", heading=14))
    hands.before_reply = lambda: change(window)
    hands.do([press(f"={name}")], [finish()])
    assert texts(hands.script)[0][0].startswith(told) and bool(hands.hand.steps) is told.startswith("Pressed")
    assert step_cards(hands) == []


def test_l08_the_heading_has_to_be_the_same_after_a_yes(hands: HandsBench) -> None:
    window = hands.hand.open_windows[0]
    window.add(control("heading", "Delete your chats"), control("button", "Continue", heading=10))
    hands.bench.while_open = lambda card: window.change("Delete your chats", name="Pay for more space") if card.title.startswith("Press") else None
    hands.do([press("=Continue", "delete", "=Asha")], [finish()])
    assert texts(hands.script)[0][0].startswith("Not done: line 10 has changed. Look again. The owner had agreed") and hands.hand.steps == []


@pytest.mark.parametrize(("shows", "is_enough"), [
    ([], False), (["=Ravi 10:20 ok bhai"], False), ([77], False), (["=Send"], False), (["=Asha"], True), ([0], True),
    (["=Asha 10:32 See you at five"], True), (["=Asha", "=Send"], True),
])
def test_l08_what_proves_whom_it_is_about(hands: HandsBench, shows: list[Any], is_enough: bool) -> None:
    hands.do([press("=Send", "send", *shows)], [finish()])
    assert (hands.hand.steps == [("press", "Send")]) is is_enough is bool(step_cards(hands))
    if not is_enough:
        assert texts(hands.script)[0] == (
            "Refused: Show in shows whom or what this is about, with lines that prove it, such as the name of the open chat.", True)


def test_l08_a_long_text_of_the_owner_is_not_replaced_without_a_question(hands: HandsBench) -> None:
    window = hands.hand.open_windows[0]
    window.change("Type a message", value="A draft of the owner's.\nIt has two lines.")
    hands.do([fill("=Type a message", MESSAGE)], [fill("=Type a message", "Another\ntext")], [fill("=Type a message", "Third")], [finish()])
    (card,) = step_cards(hands)
    assert card.title == 'Replace the text of "Type a message" in web.whatsapp.com?' and card.level == Level.ASK
    assert [(block.label, block.text) for block in card.blocks] == [
        ("The text that is there now", "A draft of the owner's.\nIt has two lines."), ("The new text", MESSAGE)]
    assert len(hands.hand.steps) == 3


def test_l08_a_field_that_cannot_be_read_is_not_replaced_without_a_question(hands: HandsBench) -> None:
    """Nobody knows what would be lost, and that stays so after Jarvis has typed something there."""
    hands.hand.open_windows[0].change("Type a message", value=UNKNOWN)
    hands.hand.effects["Type a message"] = lambda hand: None
    hands.do([fill("=Type a message", " PS", add=True)], [fill("=Type a message", MESSAGE)], [fill("=Type a message", "Third")], [finish()])
    assert [step[0] for step in hands.hand.steps] == ["fill"] * 3
    assert [card.blocks[0].text for card in step_cards(hands)] == [UNKNOWN] * 2


@pytest.mark.parametrize(("typed", "value", "told"), [
    (6, "", "doesn't say what it holds"), (None, UNKNOWN, "doesn't say what it holds"), (6, UNKNOWN, "doesn't say what it holds"),
    (None, "", "doesn't hold exactly this text"), (6, "Hello", "doesn't hold exactly this text"),
])
def test_l08_claude_does_not_type_a_text_twice_that_it_cannot_see(hands: HandsBench, typed: int | None, value: str, told: str) -> None:
    """An editor that keeps its text elsewhere says that it is empty. A second try would write the text there again."""

    def play(hand: Any) -> Done:
        hand.here.change("Type a message", value=value)
        return Done(typed=typed)

    hands.hand.effects["Type a message"] = play
    hands.do([fill("=Type a message", "Hello!")], [finish()])
    assert told in hands.script.told[1]
    assert ("Don't fill it in again" in hands.script.told[1]) == ("say what" in told)


def test_l07_a_text_that_cannot_be_read_is_not_read_out(hands: HandsBench) -> None:
    hands.hand.open_windows[0].change("Type a message", value=UNKNOWN)
    hands.do([SEND], [finish()])
    (card,) = step_cards(hands)
    assert card.spoken == "Everything is filled in and on your screen. Shall I press Send for you?"
    assert card.blocks[0].text == UNKNOWN


def test_l08_a_text_of_the_owner_stays_theirs_with_something_behind_it(hands: HandsBench) -> None:
    window = hands.hand.open_windows[0]
    window.change("Type a message", value="A draft of the owner's.\nIt has two lines.")
    hands.do([fill("=Type a message", " And more.", add=True)], [fill("=Type a message", "Another text")], [finish()])
    (card,) = step_cards(hands)
    assert card.title.startswith("Replace the text of") and card.blocks[0].text.endswith("It has two lines. And more.")


def test_l08_an_editor_that_tells_only_a_part_of_its_text_is_not_emptied(hands: HandsBench) -> None:
    hands.hand.open_windows[0].change("Type a message", value="line 1", states=(A_PART,))
    hands.hand.effects["Type a message"] = lambda hand: hand.here.change("Type a message", value="line 9")
    hands.do([fill("=Type a message", "x")], [fill("=Type a message", " x", add=True)], [press("=Send", "send", "=Asha")], [finish()])
    first, second, _ = texts(hands.script)
    assert first[0].startswith("Line 7 holds more text than it tells, and all of it would be replaced. Use add,")
    assert "this field doesn't say what it holds" in second[0] and '= "line 9" [there may be more]' in second[0]
    assert hands.hand.steps == [("fill", "Type a message", " x"), ("press", "Send")]
    (card,) = step_cards(hands)
    assert (card.blocks[0].label, card.blocks[0].text) == ("Type a message (there may be more)", "line 9")
    assert card.spoken == "Everything is filled in and on your screen. Shall I press Send for you?"


def test_what_is_added_to_an_editor_that_said_nothing(hands: HandsBench) -> None:
    """If it tells the text afterwards, that is all it holds."""
    hands.hand.open_windows[0].change("Type a message", value=UNKNOWN)
    hands.hand.effects["Type a message"] = lambda hand: hand.here.change("Type a message", value="x = 1")
    hands.do([fill("=Type a message", "x = 1", add=True)], [finish()])
    assert "Filled line 7." in texts(hands.script)[0][0] and "doesn't say" not in texts(hands.script)[0][0]


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_what_a_site_keeps_at_once_is_shown_before_it_is_typed(hands: HandsBench, answer: str) -> None:
    """There is no button for it that the owner could be asked about."""
    hands.hand.open_windows[0].change("Type a message", value="Milk")
    hands.bench.answer = lambda card: "yes" if card.title.startswith("Let Jarvis") else answer
    hands.do([fill("=Type a message", "\nEggs", add=True, saves=True)], [finish()])
    (card,) = step_cards(hands)
    assert (card.title, card.level, card.yes) == ('Add this to "Type a message" in web.whatsapp.com?', Level.ASK, "Yes, add it")
    assert dict(card.rows)["Why you're asked"] == "This saves or changes something outside this PC."
    assert [(block.label, block.text) for block in card.blocks] == [("The text that is there now", "Milk"), ("The new text", "\nEggs")]
    assert card.spoken == "The text for WhatsApp is on your screen. Shall I put it in?"
    assert hands.hand.steps == ([("fill", "Type a message", "\nEggs")] if answer == "yes" else [])


def test_l08_nothing_happens_while_a_card_is_open(tmp_path: Path) -> None:
    helper = Helper.__new__(Helper)
    helper._is_card_open = lambda: True
    for step in (lambda: helper.press(1, {}), lambda: helper.key(1, "Enter", {}), lambda: helper.scroll(0, "down")):
        with pytest.raises(StepFailed) as failed:
            step()
        assert failed.value.kind == "card open"


# ---------------------------------------------------------------------------------------------------------------------
# Filling in and keys
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("name", "text", "told"), [
    ("Password", "abc", "Refused: Passwords, codes,"),
    ("Type a message", "My card is 4111 1111 1111 1111", "Refused: Passwords, codes,"),
    ("Type a message", "one\x07two", "Refused: This text has a character in it that no field takes."),
    ("Search or start a new chat", "one\ntwo", "Line 1 takes one line, without line breaks."),
])
def test_texts_that_are_not_filled_in(hands: HandsBench, name: str, text: str, told: str) -> None:
    hands.hand.open_windows[0].add(control("field", "Password", is_password=True))
    hands.do([fill(f"={name}", text)], [finish()])
    assert texts(hands.script)[0][0].startswith(told) and texts(hands.script)[0][1] and hands.hand.steps == []


def test_a_code_in_boxes_is_private(hands: HandsBench) -> None:
    window = hands.hand.open_windows[0]
    window.add(*(control("field", f"Digit {n}", "7") for n in range(1, 5)), *(control("field", name, "2") for name in ("Adults", "Children", "Rooms", "Nights")))
    shown = write_down(View(window.window, "", window.address, tuple(window.controls.values())))
    assert shown.count(' = "(private)"') == 4 and shown.count(' = "2"') == 4
    window.change("Digit 4", value="")
    hands.do([fill("=Digit 4", "7")], [finish()])
    assert texts(hands.script)[0][0].startswith("Refused: Passwords, codes,") and hands.hand.steps == []


def test_l12_a_frame_with_nothing_in_it_before_it_is_in_view(hands: HandsBench) -> None:
    def show(hand: Any) -> None:
        hand.here.change("Help", states=())
        hand.here.add(control("button", "Call me"))

    hands.hand.open_windows[0].add(*(control("part", name, "", EMPTY, address=f"https://{site}/") for name, site in (("Help", "help.example"), ("Pay", "www.paypal.com"))))
    hands.hand.effects["Help"] = show
    search = call("look", find="Call me", number=0)
    hands.do([search], [call("scroll", number="=Help", to="down")], [search], [finish()])
    searched, scrolled, again = (told for told, _ in texts(hands.script))
    assert 'No line has "Call me" in it. It may be in one of these:\n' in searched and f'part "Help" [{EMPTY}]' in searched and "paypal" not in searched
    assert scrolled.startswith("Scrolled to another part.") and '+ 12 button "Call me"' in scrolled and EMPTY not in scrolled
    assert '12 button "Call me"' in again and "It may be" not in again


def test_a_path_that_jarvis_may_not_read(hands: HandsBench) -> None:
    hands.do([fill("=Type a message", str(hands.bench.paths.env_file))], [finish()])
    assert texts(hands.script)[0][0].startswith("Refused: ") and hands.hand.steps == []


def test_a_field_that_does_not_take_the_text(hands: HandsBench) -> None:
    hands.hand.effects["Type a message"] = lambda hand: None
    outcome = hands.do([fill("=Type a message", MESSAGE), SEND], [finish("No.", done=False)])
    (text, is_error), (rest, _) = texts(hands.script)
    assert is_error and rest == NOT_RUN and [step[0] for step in hands.hand.steps] == ["fill"]
    assert text == ("Filled line 7. But the field doesn't hold exactly this text now. Nothing has changed.\n"
                    '<untrusted source="web.whatsapp.com">\n7 field "Type a message" = ""\n</untrusted>')
    assert '- fill in "Type a message": done, but the field holds something else' in said(outcome)


def test_typing_that_was_interrupted(hands: HandsBench) -> None:
    def half(hand: FakeHand) -> Done:
        hand.here.change("Type a message", value=MESSAGE[:7])
        return Done(typed=7, hindrance="owner")

    hands.hand.effects["Type a message"] = half
    outcome = hands.do([fill("=Type a message", MESSAGE), SEND], [finish("Only half.", done=False)])
    (text, is_error), (rest, _) = texts(hands.script)
    assert is_error and rest == NOT_RUN
    assert text.startswith("Typed only 7 of 20 characters into line 7, because the owner used the keyboard or the mouse.\n")
    assert '- fill in "Type a message": done, but only 7 of 20 characters' in said(outcome)


@pytest.mark.parametrize(("number", "key", "asks"), [
    ("=Search or start a new chat", "Enter", False), ("=Type a message", "Enter", True), (0, "Enter", True), (0, "Page Down", False),
    ("=Type a message", "Tab", False),
])
def test_keys(hands: HandsBench, number: Any, key: str, asks: bool) -> None:
    hands.do([call("key", number=number, key=key, shows=["=Asha"])], [finish()])
    assert bool(step_cards(hands)) is asks and hands.hand.steps[0][0] == "key" and hands.hand.steps[0][2] == key


@pytest.mark.parametrize("has_number", [True, False])
@pytest.mark.parametrize(("name", "result"), [("Pay now", "refused"), ("Delete chat", "asked"), ("Next", "asked")])
def test_enter_is_judged_by_the_line_that_gets_it(hands: HandsBench, name: str, result: str, has_number: bool) -> None:
    """The key goes to this link. With number 0 it goes to whatever has the cursor."""
    hands.hand.open_windows[0].add(control("link", name, "", *([] if has_number else ["cursor here"]), can=("press", "type"), is_visible=False))
    hands.do([call("look", find=name, number=0)], [call("key", number=f"={name}" if has_number else 0, key="Enter", shows=["=Asha"])], [finish()])
    assert texts(hands.script)[1][0].startswith("Refused: Paying" if result == "refused" else "Pressed Enter.")
    reasons = {"Next": "This sends something, or lets others see it.", "Delete chat": "This deletes, clears or gives up something."}
    assert [dict(card.rows)["Why you're asked"] for card in step_cards(hands)] == ([reasons[name]] if result == "asked" else [])


def test_keys_that_would_change_something_without_a_look_at_the_rules(hands: HandsBench) -> None:
    hands.hand.open_windows[0].add(control("switch", "Bluetooth", "", "ticked", can=("press", "type")))
    hands.do([call("key", number="=Bluetooth", key="Down", shows=[])], [call("key", number="=Bluetooth", key="Tab", shows=[])], [finish()])
    assert [text for text, _ in texts(hands.script)][0] == "Refused: Use press or choose for this."
    assert hands.hand.steps == [("key", "Bluetooth", "Tab")]


# ---------------------------------------------------------------------------------------------------------------------
# Windows that come and go
# ---------------------------------------------------------------------------------------------------------------------

def test_a_window_that_opens_and_closes(hands: HandsBench) -> None:
    main = hands.hand.open_windows[0]
    second = chat(2, "Settings")
    second.add(control("button", "Close it"))

    def opens(hand: FakeHand) -> None:
        hand.here = second

    def closes(hand: FakeHand) -> None:
        hand.here = main

    hands.hand.effects |= {"Play": opens, "Close it": closes}
    hands.do([press("=Play")], [press("=Close it")], [finish()])
    first, back = [text for text, _ in texts(hands.script)]
    assert first.startswith('Pressed line 9. web.whatsapp.com has opened another window. The task goes on there.\n<untrusted')
    assert 'Page "Settings" at' in first
    assert back.startswith("Pressed line 10. That window has closed. The task goes on in this one.\n<untrusted")


def test_a_window_that_closes_for_good(hands: HandsBench) -> None:
    hands.hand.effects["Play"] = lambda hand: setattr(hand.here, "is_open", False)
    outcome = hands.do([press("=Play")], [press("=Send", "send", "=Asha")], [finish("It closed.")])
    assert [text for text, _ in texts(hands.script)] == [
        "Pressed line 9. The window has closed. Only finish is left.", "The window has closed. Only finish is left."]
    assert outcome.status == "done" and len(hands.hand.steps) == 1


def test_a_dialog_a_file_dialog_and_a_stranger(hands: HandsBench) -> None:
    hands.hand.effects["Play"] = lambda hand: hand.here.add(control("dialog", "Sure?", depth=0))
    hands.do([press("=Play")], [finish()])
    assert texts(hands.script)[0][0].startswith("Pressed line 9. A dialog has opened.\n<untrusted")
    hands.hand.effects["Play"] = lambda hand: setattr(hand, "intruder", "Updater")
    hands.do([press("=Play")], [finish()])
    assert texts(hands.script)[0][0].startswith("Pressed line 9. Updater has opened a window. This task stays in web.whatsapp.com.")
    hands.hand.effects["Play"] = lambda hand: setattr(hand, "chooses_file", True)
    hands.do([press("=Play")], [finish()])
    assert texts(hands.script)[0][0] == ("Pressed line 9. Jarvis can't go on here: Choosing a file is for the owner. Finish, and say which file "
                                         "it is. Only finish is left.")


# ---------------------------------------------------------------------------------------------------------------------
# What the owner sees
# ---------------------------------------------------------------------------------------------------------------------

def test_the_strip_and_the_activity_list(hands: HandsBench) -> None:
    hands.hand.effects["Send"] = sends
    hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()])
    strip = [(event["text"], event["window"], event["asks"]) for event in hands.bench.events_of("hands")]
    app = "Jarvis in web.whatsapp.com: "
    assert strip == [
        ("Jarvis needs your OK.", 1, True), (f"{app}looking", 1, False), (f'{app}filling in "Type a message"', 1, False),
        (f"{app}looking", 1, False), ("Jarvis needs your OK.", 1, True), (f"{app}looking", 1, False), (f'{app}pressing "Send"', 1, False),
        (f"{app}looking", 1, False), ("", 0, False)]
    steps = [(event["label"], event["detail"], event["status"]) for event in hands.bench.events_of("step")]
    assert steps == [
        ("Filling in", "Type a message", "running"), ("Filling in", "Type a message", "done"),
        ("Pressing", "Send", "running"), ("Pressing", "Send", "waiting"), ("Pressing", "Send", "running"), ("Pressing", "Send", "done")]


def test_what_is_logged(hands: HandsBench) -> None:
    hands.do([fill("=Type a message", MESSAGE)], [SEND], [finish()])
    logged = "".join(file.read_text(encoding="utf-8") for file in hands.bench.paths.logs.glob("*"))
    for private in (MESSAGE, "Asha", "whatsapp", "Type a message"):
        assert private.lower() not in logged.lower()


def test_the_clock_waits_for_the_owner() -> None:
    from jarvis.hands.owner import Stopwatch

    watch = Stopwatch()
    watch.pause()
    time.sleep(0.05)
    watch.pause()
    watch.go_on()
    watch.go_on()
    assert watch.seconds < 0.04


# ---------------------------------------------------------------------------------------------------------------------
# Being quick: waiting, the model for the steps, and a song without Claude
# ---------------------------------------------------------------------------------------------------------------------

def test_waiting_ends_when_something_has_changed(hands: HandsBench) -> None:
    timer = threading.Timer(0.6, lambda: hands.hand.here.add(control("text", "Loaded")))
    hands.before_reply = lambda: None if timer.is_alive() or timer.finished.is_set() else timer.start()
    started = time.monotonic()
    hands.do([call("wait", seconds=10)], [finish()])
    assert time.monotonic() - started < 4 and "Loaded" in texts(hands.script)[0][0]


def test_waiting_ends_when_the_time_is_up(hands: HandsBench) -> None:
    started = time.monotonic()
    hands.do([call("wait", seconds=1)], [finish()])
    assert 1 <= time.monotonic() - started < 3 and texts(hands.script)[0][0].startswith("Waited 1 s.")


def quick_worker(hands: HandsBench, chosen: str) -> None:
    worker = Worker(client=lambda: hands.script, plain=lambda: False, model=lambda: chosen, meter=hands.meter, start_hand=lambda: hands.hand, quicker=model_for_steps)
    hands.bench.services = replace(hands.bench.services, worker=worker)
    hands.bench.toolbox = ToolBox(hands.bench.services)


@pytest.mark.parametrize("chosen, used", [
    ("claude-opus-5-6", "claude-sonnet-5-6"), ("claude-fable-5-2", "claude-sonnet-5-6"), ("claude-sonnet-5-6", "claude-sonnet-5-6"), ("claude-haiku-5-5", "claude-haiku-5-5")])
def test_a_quicker_model_takes_the_steps(hands: HandsBench, chosen: str, used: str) -> None:
    quick_worker(hands, chosen)
    assert hands.do([call("look")], [finish()]).status == "done"
    assert {request["model"] for request in hands.script.requests} == {used}


def test_a_key_without_the_quicker_model_goes_on_with_the_chosen_one(hands: HandsBench) -> None:
    asked: list[str] = []

    class Picky(Script):
        def call(self, request: Any, token: CancelToken, on_item: Any = None) -> Any:
            asked.append(request.model)
            if request.model != "claude-opus-5-6":
                raise CallFailed(RuntimeError(), False, "no_model")
            return super().call(request, token, on_item)

    quick_worker(hands, "claude-opus-5-6")
    hands.script = Picky([[call("look")], [finish()]])
    assert hands.bench.run("use_app", app="WhatsApp", task="Do it.").status == "done"
    assert asked == ["claude-sonnet-5-6", "claude-opus-5-6", "claude-opus-5-6"]


@pytest.fixture
def music(hands: HandsBench, monkeypatch: pytest.MonkeyPatch) -> HandsBench:
    monkeypatch.setattr("jarvis.tools.registry.MODULES", (spotify,))
    monkeypatch.setattr(spotify, "RESULT_SECONDS", 0.6)
    monkeypatch.setattr(spotify, "STARTS_SECONDS", 0.3)
    hands.bench.pc.apps = [AppEntry("Spotify", "spotify")]
    now = {"on": False, "title": "", "artist": ""}
    window = fake_window(app_window(1, "Spotify Free", "spotify"), control("button", "Play"), control("button", "Play White Pony by Deftones"))
    hands.hand = FakeHand([window])
    hands.hand.effects["Play Knife Prty by Deftones"] = lambda hand: now.update(on=True, title="Knife Prty", artist="Deftones")
    hands.bench.services = replace(hands.bench.services, desk=SimpleNamespace(split_screen=None, split_screen_again=None, playing=lambda: dict(now)), said=lambda: ["Play Knife Prty by Deftones on Spotify"])
    hands.bench.toolbox = ToolBox(hands.bench.services)
    return hands


def test_a_song_is_played_without_claude(music: HandsBench) -> None:
    results = [control("button", "Play Knife Prty (Live) by Deftones"), control("button", "Play Knife Prty by Deftones")]
    threading.Timer(0.2, lambda: music.hand.open_windows[0].add(*results)).start()
    outcome = music.bench.run("play_on_spotify", song="Knife Prty", artist="Deftones")
    assert outcome.status == "done" and said(outcome).startswith("Spotify is playing it now.") and "Title: Knife Prty" in said(outcome)
    assert music.bench.pc.calls[0] == ("open_in_windows", "spotify:search:Knife%20Prty%20Deftones")
    assert music.hand.steps == [("press", "Play Knife Prty by Deftones")] and music.script.requests == [] and music.cards == []


def test_a_song_that_isnt_found_is_left_to_use_app(music: HandsBench) -> None:
    outcome = music.bench.run("play_on_spotify", song="Knife Prty", artist="Deftones")
    assert (outcome.status, said(outcome)) == ("failed", spotify.NOT_FOUND) and music.hand.steps == []


def test_what_really_plays_is_told(music: HandsBench) -> None:
    music.hand.open_windows[0].add(control("button", "Play Knife Prty by Deftones"))
    music.hand.effects.clear()
    assert said(music.bench.run("play_on_spotify", song="Knife Prty", artist="Deftones")) == spotify.UNSURE
    music.hand.open_windows[0].change("Play Knife Prty by Deftones", name="Pause Knife Prty by Deftones")
    music.hand.is_ended = False
    assert said(music.bench.run("play_on_spotify", song="Knife Prty", artist="Deftones")) == spotify.PLAYED_ALREADY


def test_the_button_in_the_row_of_a_song_is_pressed(music: HandsBench) -> None:
    row = control("entry", "Play Knife Prty by Deftones", depth=1, can=("press",))
    for name in ("Play Knife Prty by Deftones", "Play"):
        inside = control("button", name, depth=2)
        others = [replace(one, number=number) for number, one in enumerate((row, inside, control("button", "Play", depth=1)), 1)]
        assert spotify.button_for(others, "Knife Prty", "Deftones") == others[1]
    alone = [replace(row, number=1), replace(control("button", "Play", depth=1), number=2)]
    assert spotify.button_for(alone, "Knife Prty", "Deftones") == alone[0], "the button behind it belongs to something else"


@pytest.mark.parametrize("names, song, artist, place, is_sure", [
    (["Closer - The Chainsmokers", "Closer by The Chainsmokers, Halsey"], "Closer", "The Chainsmokers", 1, True),
    (["Closer by The Chainsmokers, Halsey", "Closer by Tegan"], "Closer", "", 0, True),
    (["Closer (Remix) by The Chainsmokers", "Closer (feat. Halsey) by The Chainsmokers"], "Closer", "The Chainsmokers ft. Halsey", 1, True),
    (["Closer to the Edge by Thirty Seconds to Mars", "Closer by Ne-Yo"], "Closer", "", 1, True),
    (["Kesariya (From \"Brahmastra\") by Pritam, Arijit Singh"], "Kesariya", "Arijit Singh", 0, True),
    (["Stand by Me by Ben E. King"], "Stand by Me", "Ben E. King", 0, True),
    (["Bye Bye by Mariah Carey"], "Bye Bye Bye", "", 0, False),
    (["Closer (Live) by The Chainsmokers"], "Closer", "The Chainsmokers", 0, False),
    (["Closer - The Chainsmokers, Shape of You"], "Closer", "The Chainsmokers", 0, False),
])
def test_the_song_that_was_meant_is_chosen(names: list[str], song: str, artist: str, place: int, is_sure: bool) -> None:
    """A playlist with the song in its name has fewer words than the song with all its artists, and begins with something else."""
    controls = [replace(control("button", f"Play {name}"), number=number) for number, name in enumerate(names, 1)]
    assert spotify.button_for(controls, song, artist) == controls[place]
    assert spotify.button_for(controls, song, artist, is_sure=True) == (controls[place] if is_sure else None)


def test_a_playlist_that_is_there_first_is_not_taken(music: HandsBench) -> None:
    window = music.hand.open_windows[0]
    window.add(control("button", "Play Knife Prty Deftones"))
    threading.Timer(0.2, lambda: window.add(control("button", "Play Knife Prty by Deftones"))).start()
    assert said(music.bench.run("play_on_spotify", song="Knife Prty", artist="Deftones")).startswith(spotify.PLAYS)
    assert music.hand.steps == [("press", "Play Knife Prty by Deftones")]


def test_windows_still_names_the_song_from_before(music: HandsBench, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spotify, "CHANGES_SECONDS", 0.5)
    before = {"on": True, "title": "Shape of You", "artist": "Ed Sheeran"}
    music.bench.services = replace(music.bench.services, desk=SimpleNamespace(split_screen=None, split_screen_again=None, playing=lambda: dict(before)))
    music.bench.toolbox = ToolBox(music.bench.services)
    music.hand.open_windows[0].add(control("button", "Play Knife Prty by Deftones"))
    told = said(music.bench.run("play_on_spotify", song="Knife Prty", artist="Deftones"))
    assert "still names what played before" in told and "Shape of You" in told


def test_the_window_is_not_read_again_after_play(music: HandsBench) -> None:
    music.hand.open_windows[0].add(control("button", "Play Knife Prty by Deftones"))
    assert music.bench.run("play_on_spotify", song="Knife Prty", artist="Deftones").status == "done"
    assert music.hand.readings == 1


def test_a_program_that_is_still_starting_gets_a_second_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """One reading can hang for as long as Windows lets it. The helper then says that it is still there, and tries again."""
    from jarvis.hands import automation, doing
    clock, signs, tries = [0.0], [], []
    monkeypatch.setattr(doing, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda seconds: None))
    monkeypatch.setattr(doing.desk, "is_open", lambda handle: True)

    def read_window(handle: int, with_all: bool) -> str:
        tries.append(handle)
        if len(tries) == 1:
            clock[0] += automation.ANSWER_MS / 1000
            problem = automation.ControlProblem.__new__(automation.ControlProblem)
            problem.kind = "silent"
            raise problem
        return "window"

    hands = doing.Hands.__new__(doing.Hands)
    hands._automation, hands.on_doing = SimpleNamespace(read_window=read_window), signs.append
    hands._in_parts = set()
    assert hands._read(1) == "window" and len(tries) == 2 and signs == [""]
