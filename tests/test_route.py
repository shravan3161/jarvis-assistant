"""What a cheap model may answer when the owner has chosen "Auto", and that everything else stays with the chosen one."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.brain.history import Conversation
from jarvis.brain.loop import _Request
from jarvis.brain.mind import model_for_steps, quick_model
from jarvis.brain.route import LARGEST_FOR_STEPS, LARGEST_TALK, is_small, kind_of
from jarvis.modelchoice import ModelChoice
from jarvis.settings import Settings, check_values

OPUS = Settings().model


@pytest.mark.parametrize("text", [
    "hi", "Hello Jarvis!", "good morning, sir", "Hey Jarvis, how are you?", "thanks", "What's the capital of Peru?", "what is SGI?", "Who is the CEO of Infosys?",
    "how old is Sachin Tendulkar?", "Will it rain tomorrow?", "What time is it in Tokyo?", "India ki rajdhani kya hai?", "convert 50 dollars to rupees", "भारत की राजधानी क्या है?"])
def test_small(text: str) -> None:
    assert is_small(text)


@pytest.mark.parametrize("text", [
    "", "yes", "go ahead", "make me a website", "what is wrong with this code?", "What's the best laptop under 60000?", "who is Rahul and send him a message", "write an email",
    "What is the difference between TCP and UDP?", "research scooters", "what's on my screen?", "What is SGI? And make slides about it.", "why is the sky blue?", "open chrome",
    "what is the right dose of paracetamol?", "what is x\nwhat is y", "what is https://a.example/", "what is " + "x" * 200, "explain relativity"])
def test_not_small(text: str) -> None:
    assert not is_small(text)


@pytest.mark.parametrize("text, kind", [
    ("play Blinding Lights by The Weeknd", "quick"), ("Play Simon and Garfunkel", "quick"), ("open Spotify", "quick"), ("hey Jarvis, can you open WhatsApp", "steps"), ("close chrome", "quick"),
    ("set the volume to 30", "quick"), ("turn up the volume", "quick"), ("pause", "quick"), ("What's the capital of Peru?", "quick"),
    ("Drop a whatsapp message on the group Interns", "steps"), ("text Priya that I'm late", "steps"), ("open notepad and type hello", "steps"), ("remind me at 5 to call mom", "steps"), ("play this and send it to Rahul", "steps"),
    ("open my resume and fix the dates", ""), ("open notepad and write an essay", ""), ("send a whatsapp message to everyone in my contacts", ""), ("message Priya a summary of this report", ""), ("open the installer and install it", ""),
    ("restart the pc", ""), ("write an email to Priya", ""), ("build me a website", ""), ("research scooters", ""), ("access it from app", ""), ("message Priya\nand Rahul", ""), ("", "")])
def test_kinds(text: str, kind: str) -> None:
    assert kind_of(text) == kind


def model_for(text: str, *, auto: bool = True, size: int = 0, asked: bool = False, works: bool = True, before: str = OPUS, main: str = OPUS, **request: Any) -> str:
    from jarvis.brain.loop import Brain
    brain = Brain.__new__(Brain)
    brain._choice, brain.main_model = ModelChoice(Settings(model=main, model_auto=auto), lambda changes: None), main
    brain.model = before
    brain._may_be_quick, brain._answers_a_question = works, asked
    return brain._model_for(SimpleNamespace(size=size), _Request(text, False, False, **request))


def test_which_model_answers() -> None:
    assert model_for("what is SGI?") == quick_model() != OPUS
    assert model_for("what is SGI?", auto=False) == OPUS, "without Auto nothing changes"
    assert model_for("build me a website") == OPUS
    assert model_for("what is SGI?", size=LARGEST_TALK + 1) == OPUS
    assert model_for("what is SGI?", asked=True) == OPUS, "it may be the answer to a question about a bigger task"
    assert model_for("what is SGI?", attached=[object()]) == model_for("what is SGI?", goes_on=True) == model_for("what is SGI?", planned=object()) == OPUS
    assert model_for("what is SGI?", works=False) == OPUS


def test_steps_go_to_the_model_for_them() -> None:
    steps = model_for_steps(OPUS)
    assert len({steps, quick_model(), OPUS}) == 3
    assert model_for("text Priya that I'm late") == steps and model_for("open Spotify") == quick_model()
    assert model_for("text Priya that I'm late", size=LARGEST_FOR_STEPS + 1) == model_for("text Priya that I'm late", auto=False) == OPUS
    assert model_for("text Priya that I'm late", main=steps, before=steps) == steps


def test_an_answer_stays_with_the_quicker_model_that_asked() -> None:
    steps = model_for_steps(OPUS)
    assert model_for("Wish them happy new year", asked=True, before=steps) == model_for("Blinding Lights", asked=True, before=quick_model()) == steps
    assert model_for("Wish them happy new year", asked=True) == OPUS
    assert model_for("attach the report", asked=True, before=steps) == OPUS


def test_the_quicker_models_think_less_but_never_more_than_the_owner_wants() -> None:
    talk = Conversation(model=OPUS, effort="high", system="", tools=[], plain=False)
    talk.use(quick_model(), "low")
    assert talk.to_request().effort == talk.ahead_for(quick_model(), "low").effort == "low"
    talk.use(OPUS)
    assert talk.to_request().effort == "high"
    low = Conversation(model=OPUS, effort="low", system="", tools=[], plain=False)
    low.use(model_for_steps(OPUS), "medium")
    assert low.to_request().effort == "low"


def test_auto_is_the_standard_and_a_choice_against_it_stays() -> None:
    assert check_values({"model": OPUS})[0].model_auto and not check_values({"model": OPUS, "model_auto": False})[0].model_auto
