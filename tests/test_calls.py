"""call_number: which numbers get through, the card, and what is opened. The number rules are those of app/js/actions.js."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bench import Bench, real_bench
from jarvis.pc.base import PcProblem


@pytest.fixture
def real(tmp_path: Path) -> Bench:
    return real_bench(tmp_path)


@pytest.mark.parametrize("target, number", [
    ("112", "112"), ("+919876543210", "+919876543210"), ("+91 98765-43210", "+919876543210"), ("(022) 2345 6789", "02223456789"),
    ("0044 20 7946 0958", "+442079460958"), ("020.7946/0958", "02079460958"), ("98765\u201343210", "9876543210"), ("1" * 15, "1" * 15)])
def test_a_number_is_called(real: Bench, target: str, number: str) -> None:
    result = real.text("call_number", target=target)
    assert real.pc.calls == [("open_in_windows", f"tel:{number}")] and len(real.cards) == 1
    assert number in result and "can't tell whether the call has begun" in result


@pytest.mark.parametrize("target", [
    "*#06#", "*21*9876543210#", "#31#9876543210", "98765*43210", "9876543210#", "%2A%2306%23", "\uff0a21\uff03",     # codes
    "", "   ", "+", "12", "1" * 16, "Mum", "98765x43210", "++919876543210", "91+9876543210", "112;ext=5", "112,,5", "tel:112", "https://a.example",
    "\u0967\u0967\u0968"])                                                                                          # digits, but no ASCII ones
def test_anything_else_is_refused_without_a_card(real: Bench, target: str) -> None:
    assert "isn't a phone number" in real.failure("call_number", target=target)
    assert real.cards == [] and real.pc.calls == []


def test_the_card_shows_who_and_which_number(real: Bench) -> None:
    card = real.card("call_number", target="+91 98765-43210", name=" Mum\n")
    assert card and (card.title, card.yes, card.remember) == ("Call Mum?", "Yes, call", "")
    rows = dict(card.rows)
    assert (rows["Name"], rows["Number"]) == ("Mum", "+919876543210")
    unnamed = real.card("call_number", target="112")
    assert unnamed and unnamed.title == "Call 112?" and "Name" not in dict(unnamed.rows)


@pytest.mark.parametrize("answer, status", [("no", "declined"), ("yes", "done")])
def test_nothing_opens_before_a_yes(real: Bench, answer: str, status: str) -> None:
    """The owner is asked even if they have just asked for the call themselves."""
    real.owner_said, real.is_alone, real.answer = ["Call 112"], True, answer
    before: list[Any] = []
    real.while_open = lambda card: before.extend(real.pc.calls)
    assert real.run("call_number", target="112").status == status
    assert len(real.cards) == 1 and before == [] and bool(real.pc.calls) is (answer == "yes")


def test_without_an_app_for_calls(real: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuses(address: str) -> None:
        raise PcProblem("Windows couldn't open that.")

    monkeypatch.setattr(real.pc, "open_in_windows", refuses)
    assert "couldn't open an app for calls" in real.failure("call_number", target="112")


def test_the_label(real: Bench) -> None:
    assert real.toolbox.label("call_number", {"target": "112"}) == ("Calling a number", "112")
