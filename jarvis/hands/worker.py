"""Claude at work in one window of another app, with its own prompt and tools, until the task is done or can't go on.

This is a conversation of its own. The main one learns only what comes out of it.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from jarvis import log
from jarvis.brain.history import is_blank, replayable, tool_calls, visible_text
from jarvis.brain.mind import CallFailed, Request
from jarvis.brain.problems import problem_from
from jarvis.cancel import Cancelled
from jarvis.errors import Blocked, Declined, ToolFailed
from jarvis.hands.cards import PROBLEMS
from jarvis.hands.link import HandProblem
from jarvis.hands.prompts import HANDS_PROMPT
from jarvis.hands.steps import Steps
from jarvis.safety.approvals import MINUTES

if TYPE_CHECKING:
    from collections.abc import Callable

    from jarvis.brain.cost import Meter
    from jarvis.brain.mind import Mind, Reply
    from jarvis.hands.link import Hand
    from jarvis.tools.registry import Services

MOST_TOKENS = 16_000
EFFORT = "medium"
# One step follows the other within minutes.
KEEP_MINUTES = 5
MOST_REPLIES = 40
LONGEST_MINUTES = 5
# The key can't use the quicker model. Then the owner's own one does the work.
NOT_FOR_THIS_KEY = {"no_model", "forbidden"}

FINISHED = "Finished in {app} after {steps}."
NOT_FINISHED = "Not finished in {app}, after {steps}."
AT_LIMIT = "Stopped in {app} after {limit}, before it was finished."
REFUSED = "A safety check stopped the work in {app}."
ENDED_EARLY = "The work in {app} ended too early."
CANT_GO_ON = "Claude couldn't go on with the work in {app}."
FAULT = "The work in {app} stopped because of a fault in Jarvis. The details are in its log."
NOT_RUN = "Not run, because an earlier step in the same reply didn't work."
TURNED_DOWN = {
    "no": "The owner said no to a question about {app}.",
    "timeout": "The owner didn't answer a question about {app} within {minutes} minutes, which counts as no.",
    "stopped": "The owner pressed stop before answering a question about {app}.",
}
STAYS = (
    "What was done before it stays, such as text that was filled in. "
    "Leave it, and don't try the same thing another way."
)


class _NoSuchModel(Exception):
    """The quicker model isn't there for this key."""


class Worker:
    prompt = HANDS_PROMPT
    # In the log
    name = "use_app"

    def __init__(
        self,
        *,
        client: Callable[[], Mind],
        plain: Callable[[], bool],
        model: Callable[[], str],
        meter: Meter,
        start_hand: Callable[[], Hand],
        quicker: Callable[[str], str] | None = None,
    ) -> None:
        """quicker: gives the model for the steps, for the one that the owner has chosen."""
        self._client = client
        self._plain = plain
        self._model = model
        self._meter = meter
        self._start_hand = start_hand
        self._quicker = quicker

    def do(self, app: str, task: str, services: Services, work: Callable[[Steps], str] | None = None) -> str:
        """Returns what the main conversation is told. Raises ToolFailed, Blocked, Declined or Cancelled.

        work: takes the steps itself, for a task that needs no Claude. The rules and the owner's say are the same.
        """
        token = services.token
        token.check()
        try:
            hand = self._hand(services)
        except HandProblem as problem:
            raise ToolFailed(PROBLEMS[problem.kind].format(app=app)) from problem
        unregister = token.on_cancel(hand.end)
        steps = self._steps(hand, services, app, task)
        try:
            return work(steps) if work else self._work(steps, services)
        except HandProblem as problem:
            # Stop has ended the helper, and then this is no problem.
            token.check()
            log.event("hands", problem=problem.kind, steps=steps.count)
            raise ToolFailed(_told(steps, PROBLEMS[problem.kind])) from problem
        except Declined as declined:
            if not steps.count:
                # Nothing has been done yet, and the usual sentence says so.
                raise
            told = _told(steps, f"{TURNED_DOWN[declined.answer]} {STAYS}")
            raise Declined(declined.answer, told) from None
        except (Blocked, Cancelled, ToolFailed):
            raise
        except Exception as fault:
            log.error(self.name)
            raise ToolFailed(_told(steps, FAULT)) from fault
        finally:
            unregister()
            steps.leave()
            hand.end()

    def _hand(self, services: Services) -> Hand:
        return self._start_hand()

    def _steps(self, hand: Hand, services: Services, app: str, task: str) -> Steps:
        return Steps(hand, services, app, task)

    def _work(self, steps: Steps, services: Services) -> str:
        messages = [_message("user", [{"type": "text", "text": steps.start()}])]
        request, own_model = self._request(steps.schemas), self._model()
        for _ in range(MOST_REPLIES):
            if steps.seconds > LONGEST_MINUTES * 60:
                raise ToolFailed(_told(steps, AT_LIMIT, limit=f"{LONGEST_MINUTES} minutes"))
            steps.end_turn()
            request = replace(request, messages=list(messages))
            try:
                reply = self._ask(request, steps, services)
            except _NoSuchModel:
                self._quicker = None
                request = replace(request, model=own_model)
                reply = self._ask(request, steps, services)
            content = [block for block in replayable(reply.content) if not is_blank(block)]
            calls = tool_calls(content)
            if reply.stop_reason == "end_turn":
                return _finish(steps, False, visible_text(content))
            if reply.stop_reason != "tool_use" or not calls:
                raise ToolFailed(_told(steps, REFUSED if reply.stop_reason == "refusal" else ENDED_EARLY))
            results = _run(calls, steps)
            if steps.ending:
                return _finish(steps, *steps.ending)
            messages += [_message("assistant", content), _message("user", results)]
        raise ToolFailed(_told(steps, AT_LIMIT, limit=_counted(steps.count)))

    def _request(self, tools: list[dict[str, Any]]) -> Request:
        return Request(
            model=self._quicker(self._model()) if self._quicker else self._model(),
            effort=EFFORT,
            system=self.prompt,
            messages=[],
            tools=tools,
            most_tokens=MOST_TOKENS,
            keep=KEEP_MINUTES,
            plain=self._plain(),
        )

    def _ask(self, request: Request, steps: Steps, services: Services) -> Reply:
        try:
            reply = self._client().call(request, services.token)
        except CallFailed as failed:
            if self._quicker and failed.code in NOT_FOR_THIS_KEY and request.model != self._model():
                raise _NoSuchModel from failed
            found = problem_from(failed, first_call=False, model=request.model)
            # Some texts say that the conversation starts afresh. That would be the main one, which goes on.
            text = CANT_GO_ON if found.new_conversation else found.text
            raise ToolFailed(_told(steps, text)) from failed
        self._meter.add(reply)
        return reply


def _run(calls: list[dict[str, Any]], steps: Steps) -> list[dict[str, Any]]:
    """Runs the calls of a reply in order. Claude chose the later ones in the belief that the earlier ones work."""
    results = []
    works = True
    for call in calls:
        if works:
            text, works = steps.run(call)
            is_error = not works
        else:
            steps.skip(call)
            text, is_error = NOT_RUN, True
        if steps.ending:
            break
        result = {"type": "tool_result", "tool_use_id": call["id"], "content": [{"type": "text", "text": text}]}
        results.append(result | ({"is_error": True} if is_error else {}))
    return results


def _finish(steps: Steps, done: bool, report: str) -> str:
    if not done:
        raise ToolFailed(_told(steps, NOT_FINISHED, report))
    head = FINISHED.format(app=steps.app, steps=_counted(steps.count))
    return steps.account.told(steps.app, head, report, with_steps=False)


def _told(steps: Steps, head: str, report: str = "", limit: str = "") -> str:
    head = head.format(app=steps.app, steps=_counted(steps.count), limit=limit, minutes=MINUTES)
    # Before the first step there is nothing to give an account of.
    return steps.account.told(steps.app, head, report) if steps.count or report else head


def _message(role: str, content: list[dict[str, Any]]) -> dict[str, Any]:
    return {"role": role, "content": content}


def _counted(steps: int) -> str:
    return "1 step" if steps == 1 else f"{steps} steps"
