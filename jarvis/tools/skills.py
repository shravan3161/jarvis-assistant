"""Listing, running and building skills."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from jarvis.brain.tool import tool
from jarvis.errors import ToolFailed
from jarvis.lines import RUN_CHANGED_SKILL, RUN_SKILL
from jarvis.safety.approvals import Block, make_card
from jarvis.safety.files import SECRET
from jarvis.safety.levels import ALLOWED, Level, Ruling, strictest
from jarvis.safety.orders import is_named
from jarvis.safety.places import find_place
from jarvis.safety.untrusted import untrusted
from jarvis.skills.library import convert, list_inputs, show_values, spoken_name

if TYPE_CHECKING:
    from collections.abc import Iterable

    from jarvis.paths import Paths
    from jarvis.safety.approvals import Card
    from jarvis.skills.library import Skill
    from jarvis.tools.registry import Services

APPROVED = Ruling(Level.ASK, "You approved this skill, but not that it runs without asking.", "skill")
CHANGED = Ruling(Level.ASK, "The code of this skill has changed since you approved it.")
WHY_LOOK = {
    "elsewhere": "it isn't in your own folders",
    "home": "programs keep private data in it",
    "passwords": "its name suggests that it holds passwords",
}


class InputValue(TypedDict):
    name: str
    value: str


def tools(s: Services) -> list[Any]:
    @tool
    def list_skills() -> str:
        """List the saved skills, including any that were built during this conversation, with what they do and the inputs they need."""
        parts = [_describe(skill) for skill in s.library.all()] or ["No skills are saved yet."]
        damaged = s.library.damaged()
        if damaged:
            parts.append(f"Damaged, can't be used: {', '.join(damaged)}.")
        return "\n\n".join(parts)

    @tool
    def run_skill(name: str, inputs: list[InputValue]) -> str:
        """Run a saved skill. The owner may be asked first.

        Args:
            name: The skill's name.
            inputs: One entry for every input the skill has. Write each value as text: true or false for a boolean, digits for a number, the full path for a file or folder.
        """
        skill = s.library.get(name)
        if not skill:
            names = ", ".join(known.name for known in s.library.all()) or "none"
            raise ToolFailed(f"There is no skill called {name}. Saved skills: {names}.")
        given = {item["name"]: item["value"] for item in inputs}
        values = convert(skill.inputs, given)
        # The skill comes first: what its inputs lead to only matters for one that would run without asking.
        is_wanted = is_named(spoken_name(skill.name), s.said())
        ruling = strictest(_judge(skill, is_wanted), _judge_inputs(values.values(), s.paths))
        answer = s.require(ruling, lambda _: _card(skill, ruling, given))
        if ruling == CHANGED or answer == "always":
            s.library.approve(skill, always=answer == "always")
        s.has_acted.set()
        run = s.runner.run_skill(skill.code, values, s.token)
        source = f"skill {skill.name}"
        if run.ok:
            return f"The skill finished.\n{untrusted(source, run.text)}"
        its_log = f"\n{untrusted(source, f'[log]\n{run.log}')}" if run.log else ""
        raise ToolFailed(run.failure + its_log)

    @tool
    def build_skill(request: str) -> str:
        """Have the workshop build a new skill: a small program that is made for this job, tested, and kept for next time. Use it when no tool or saved skill can do what the owner wants.

        It takes a few minutes. The owner sees the plan and the code and is asked before anything runs. If they agree, the skill is tested, run once for this request, and saved. It can be used again straight away with run_skill.

        Args:
            request: Everything the workshop needs to know, because it can't see this conversation: what the owner wants, the exact folders, names and values, what a good result looks like, and the language the owner reads if that isn't English. It can't look anything up either: if the skill needs a web service, first find out with web_fetch how that one is used, and put the address and the names of its fields here.
        """
        # The builder asks by itself, before every run of something new.
        return s.builder.build(request, s.token, s.ask)

    return [list_skills, run_skill, build_skill]


def _judge(skill: Skill, is_wanted: bool = False) -> Ruling:
    """is_wanted: the owner has called it by its name."""
    if skill.hash() != skill.approved_hash:
        return CHANGED
    return ALLOWED if skill.always_allow or is_wanted else APPROVED


def _judge_inputs(values: Iterable[object], paths: Paths) -> Ruling:
    place = find_place(values, paths)
    if place is None:
        return ALLOWED
    if place.kind == "secret":
        return SECRET
    order = "" if place.kind == "passwords" else "skill"
    return Ruling(Level.ASK, f'"Always allow" doesn\'t cover {place.path}, because {WHY_LOOK[place.kind]}.', order)


def _describe(skill: Skill) -> str:
    lines = [f"{skill.name}: {skill.summary}", list_inputs(skill.inputs)]
    if _judge(skill) == CHANGED:
        lines.append("The code has changed since it was approved.")
    return "\n".join(lines)


def _card(skill: Skill, ruling: Ruling, given: dict[str, str]) -> Card:
    has_changed = ruling == CHANGED
    is_allowed = skill.always_allow and not has_changed
    rows = [
        *([("Why you're asked", ruling.reason)] if is_allowed else []),
        ("What it does", skill.summary),
        ("Planned files", skill.files),
        ("Planned network use", skill.network),
        ("Planned apps", skill.apps),
    ]
    if has_changed:
        rows.append(("Warning", CHANGED.reason))
    name = spoken_name(skill.name)
    question = (RUN_CHANGED_SKILL if has_changed else RUN_SKILL).filled(name=name)
    return make_card(
        tool="run_skill",
        level=ruling.level,
        title="This skill has changed. Run it anyway?" if has_changed else f"Run the skill {name}?",
        rows=rows,
        blocks=[
            Block("Inputs", "text", show_values(skill.inputs, given)),
            Block("Code (skill.py)", "code", skill.code.decode("utf-8", "replace")),
        ],
        yes="Yes, run it",
        remember="" if is_allowed or has_changed else "always",
        spoken=question.en,
        spoken_hindi=question.hi,
    )
