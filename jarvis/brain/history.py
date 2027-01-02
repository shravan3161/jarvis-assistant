"""The conversation as Claude gets it with every call.

Claude keeps nothing between calls, so each one carries the whole conversation. Its replies go back unchanged, and
nothing before the running request is ever altered: Claude checks both.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

from jarvis.brain.mind import Request
from jarvis.brain.prompts import COMPACTION_INSTRUCTIONS, context_block
from jarvis.safety.untrusted import MARK
from jarvis.settings import lower_effort

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from jarvis.brain.mind import Reply

Block = dict[str, Any]

# The owner may take their time between two requests.
KEEP_MINUTES = 60

# What another model may not get back when it has taken over a reply half-way.
BOUND_TO_A_MODEL = {"thinking", "redacted_thinking", "connector_text", "tool_use"}

LONGEST_PAST = 60_000
PAST_NOTE = (
    "<context>\n"
    "The owner has opened an earlier conversation again, from {when}, and goes on with it. Only what was said is left "
    "of it, not the results of tools. Files, apps and everything else may have changed since.\n"
    "</context>"
)
NOT_ANSWERED = "(This was left without an answer.)"

REMOVED = (
    "(Note from the app, not from the owner. An automated safety check stopped the reply to the owner's last message, "
    "and that message has been removed. This was not a tool or connection error. Assume the stop was right. Don't guess "
    "why it happened and don't try to bring the content back.)"
)


@dataclass(frozen=True)
class Action:
    """A tool call that changed something, or may have."""

    tool_use_id: str
    summary: str
    outcome: Literal["done", "stopped, may not have finished"]


class Conversation:
    def __init__(self, *, model: str, effort: str, system: str, tools: list[dict[str, Any]], plain: bool) -> None:
        self.messages: list[dict[str, Any]] = []
        self.container: str | None = None
        self._model = model
        self._effort = effort
        self._most_effort = ""
        self._system = system
        self._tools = tools
        self._plain = plain
        self._request_start = 0
        # Others may have had a say in it, even if no block shows that.
        self.is_mixed = False

    @property
    def is_alone(self) -> bool:
        """Whether nothing by others is in it yet: no page, no file, no picture, nothing out of another program."""
        blocks = (block for message in self.messages for block in message["content"])
        return not self.is_mixed and not any(map(_is_by_others, blocks))

    def use(self, model: str, most_effort: str = "") -> None:
        """Goes on with another model. Everything else in front of the next message stays as it is, to the letter.

        most_effort: it thinks no harder than that. For one model it has to be the same every time, because Claude keeps
        what it has read for each model and effort. "": as hard as the conversation began."""
        self._most_effort = most_effort
        if model != self._model:
            self._model = model
            self.container = None

    def recall(self, turns: Sequence[tuple[bool, str]], when: str) -> None:
        """Puts an earlier conversation in front of everything: who spoke, True for the owner, and what they said. Of a
        very long one only the end. What Jarvis said there may come from others, so the owner isn't alone any more."""
        kept, size = [], 0
        for is_owner, text in reversed(turns):
            size += len(text)
            if kept and size > LONGEST_PAST:
                break
            kept.append((is_owner, text[-LONGEST_PAST:]))
        kept.reverse()
        while kept and not kept[0][0]:
            del kept[0]
        if not kept:
            return
        self.is_mixed = True
        before = False
        for is_owner, text in kept:
            if is_owner:
                if before:
                    self._add("assistant", [_text(NOT_ANSWERED)])
                note = [] if self.messages else [_text(PAST_NOTE.format(when=when))]
                self._add("user", [*note, _text(text)])
            elif before:
                self._add("assistant", [_text(text)])
            else:
                self.messages[-1]["content"].append(_text(f"\n\n{text}"))
            before = is_owner
        if before:
            self._add("assistant", [_text(NOT_ANSWERED)])

    def start_request(
        self,
        text: str,
        spoken: bool,
        now: datetime,
        english_only: bool = False,
        notes: Sequence[str] = (),
        attached: Sequence[Block] = (),
    ) -> None:
        """notes: what the app has said and done by itself. attached: the files that the owner has sent along."""
        self._request_start = len(self.messages)
        self._add("user", [_text(context_block(spoken, now, english_only, notes)), *attached, _text(text)])

    def add_reply(self, reply: Reply) -> None:
        """Stores a reply. Blank text is left out, because Claude refuses to take it back."""
        content = [block for block in replayable(reply.content) if not is_blank(block)]
        if content:
            self._add("assistant", content)
        if reply.container:
            self.container = reply.container

    def add_results(self, results: list[dict[str, Any]]) -> None:
        self._add("user", results)

    def close_request(self, text: str, actions: list[Action]) -> None:
        """Ends a request that didn't end by itself, so that the last message is one of Jarvis's."""
        removed = self._cut_at_unfinished_server_tool()
        said = visible_text([block for message in removed for block in message["content"]])
        if said:
            text = f"{said}\n\n{text}"
        lost = {call["id"] for message in removed for call in tool_calls(message["content"])}
        done = [action for action in actions if action.tool_use_id in lost]
        if done:
            text += f" Already done for this request: {_describe(done)}"
        self._add("assistant", [_text(text)])

    def remove_request(self, actions: list[Action]) -> None:
        """Takes out a request that a safety check stopped, and leaves a note in its place."""
        del self.messages[self._request_start :]
        note = REMOVED
        if actions:
            note += f" (Already done before the stop: {_describe(actions)})"
        self._add("user", [_text(note)])
        self._add("assistant", [_text("Understood.")])

    def to_request(self) -> Request:
        return Request(
            model=self._model,
            effort=lower_effort(self._effort, self._most_effort),
            system=self._system,
            messages=list(self.messages),
            tools=self._tools,
            web=True,
            notes=True,
            shorten=COMPACTION_INSTRUCTIONS,
            keep=KEEP_MINUTES,
            plain=self._plain,
            container=self.container,
        )

    def ahead_for(self, model: str, most_effort: str = "") -> Request:
        """What the next request begins with, if this model gets it."""
        return replace(self.to_request(), model=model, effort=lower_effort(self._effort, most_effort))

    def without_extras(self) -> Conversation:
        """The same conversation in plain mode. This works only before the first reply, which is bound to the extras."""
        plain = Conversation(
            model=self._model, effort=self._effort, system=self._system, tools=self._tools, plain=True
        )
        plain._most_effort = self._most_effort
        plain.messages = list(self.messages)
        plain._request_start = self._request_start
        plain.is_mixed = self.is_mixed
        return plain

    def _add(self, role: str, content: list[Block]) -> None:
        self.messages.append({"role": role, "content": content})

    def _cut_at_unfinished_server_tool(self) -> list[dict[str, Any]]:
        """Removes everything from the first unfinished server tool on: only its own continuation may follow it.

        What is removed may hold the result of an earlier one, which is then unfinished too.
        """
        removed: list[dict[str, Any]] = []
        while (start := self._first_unfinished()) is not None:
            removed = self.messages[start:] + removed
            del self.messages[start:]
        return removed

    def _first_unfinished(self) -> int | None:
        for index in range(self._request_start, len(self.messages)):
            later = [block for message in self.messages[index:] for block in message["content"]]
            finished = _finished_ids(later)
            if any(is_open_server_tool(block, finished) for block in self.messages[index]["content"]):
                return index
        return None


def _is_by_others(block: Block) -> bool:
    # The first three come with a file that the owner has attached.
    if block["type"] in ("image", "document"):
        return True
    if block["type"] == "text":
        return MARK in block["text"]
    if block["type"] != "tool_result":
        # Of the tools that run at Anthropic, all bring something from the web.
        return block["type"].endswith("_tool_result")
    inner = block.get("content") or []
    parts = [{"type": "text", "text": inner}] if isinstance(inner, str) else inner
    return any(part["type"] != "text" or MARK in part["text"] for part in parts)


def replayable(content: list[Block]) -> list[Block]:
    """The blocks of a reply that may be sent back. Only a reply that changed models loses some."""
    changes = [index for index, block in enumerate(content) if block["type"] == "fallback"]
    if not changes:
        return content
    finished = _finished_ids(content)
    before, after = content[: changes[-1]], content[changes[-1] :]
    kept = [
        block for block in before if block["type"] not in BOUND_TO_A_MODEL and not is_open_server_tool(block, finished)
    ]
    return kept + after


def visible_text(content: list[Block]) -> str:
    """What the owner sees of a reply. Text on both sides of a tool call is kept apart by a blank line."""
    parts: list[str] = []
    joins = False
    for block in content:
        if block["type"] != "text":
            joins = False
        elif joins:
            parts[-1] += block["text"]
        else:
            parts.append(block["text"])
            joins = True
    return "\n\n".join(part.strip() for part in parts if part.strip())


def tool_calls(content: list[Block]) -> list[Block]:
    return [block for block in content if block["type"] == "tool_use"]


def is_open_server_tool(block: Block, finished: set[str]) -> bool:
    return block["type"] == "server_tool_use" and block["id"] not in finished


def _finished_ids(content: list[Block]) -> set[str]:
    return {block["tool_use_id"] for block in content if block["type"].endswith("_tool_result")}


def _text(text: str) -> Block:
    return {"type": "text", "text": text}


def is_blank(block: Block) -> bool:
    return block["type"] == "text" and not block["text"].strip()


def _describe(actions: list[Action]) -> str:
    return "; ".join(f"{action.summary}: {action.outcome}" for action in actions)
