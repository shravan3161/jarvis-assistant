"""The workshop: plans, writes and tests a new skill, and asks the owner before anything new runs."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, NoReturn

from jarvis import log
from jarvis.errors import Declined, ToolFailed
from jarvis.lines import BUILD_SKILL, SAVE_SKILL
from jarvis.safety.approvals import Block, changed_lines, make_card
from jarvis.safety.levels import Level
from jarvis.safety.untrusted import untrusted
from jarvis.skills.checks import check_code, check_plan, check_tests
from jarvis.skills.library import convert, list_inputs, show_values, spoken_name

if TYPE_CHECKING:
    from jarvis.cancel import CancelToken
    from jarvis.events import Event
    from jarvis.safety.approvals import Answer, Approvals, Card
    from jarvis.skills.agents import Agents, Plan, Verdict
    from jarvis.skills.library import Library
    from jarvis.skills.runner import Runner, SkillRun, TestRun

PLAN_TRIES = 2
WRITING_TRIES = 3
ROUNDS = 4
EXTRA_ROUND = "Extra round"
CARD_MINUTES = 10
CONTEXT_LINES = 3
SECONDS_AT_REST = 10.0

ARCHITECT, CODER, TESTER, EXECUTOR = "Architect", "Coder", "Tester", "Executor"

RUNS_IT = (
    "If you say yes, Jarvis runs the tests. If they pass, it runs the skill once with the inputs below and saves it."
)
ONLY_SAVES_IT = (
    "If you say yes, Jarvis runs the tests. If they pass, it saves the skill but doesn't run it yet, because it doesn't "
    "know every input."
)
NEW_CODE = "This is new code. It can do anything you can do on this PC."
HAS_RUN = "The first version has run once and may have changed files."


class Builder:
    def __init__(
        self,
        *,
        agents: Agents,
        library: Library,
        runner: Runner,
        approvals: Approvals,
        emit: Callable[[Event], None],
    ) -> None:
        self.agents = agents
        self.library = library
        self.runner = runner
        self.approvals = approvals
        self.team = Team(emit)

    def build(self, request: str, token: CancelToken, ask: Callable[[Card], Answer] | None = None) -> str:
        """Builds a skill for a request and returns what the model is told. Raises ToolFailed, Declined or Cancelled.

        ask: shows a card and returns the answer, for a caller that wants to know how long the owner took."""
        self.team.start()
        try:
            return _Build(self, request, token, ask).run()
        finally:
            self.team.finish("Stopped" if token.is_set else "Gave up")


class _Build:
    """One skill on its way from the owner's words to the library."""

    def __init__(
        self, workshop: Builder, request: str, token: CancelToken, ask: Callable[[Card], Answer] | None = None
    ) -> None:
        self._agents = workshop.agents
        self._library = workshop.library
        self._runner = workshop.runner
        self._ask_owner = ask or (lambda card: workshop.approvals.ask(card, token))
        self._team = workshop.team
        self._request = request
        self._token = token
        self._plan: Plan
        self._code = ""
        self._tests = ""
        self._values: dict[str, str] = {}
        self._missing: list[str] = []
        self._shown: tuple[str, str] | None = None
        self._has_run = False

    def run(self) -> str:
        self._make_plan()
        self._team.show(CODER, "working", "Writing the code")
        self._use_code(self._agents.write_code(self._plan, self._token))
        self._team.show(TESTER, "working", "Writing the tests")
        self._use_tests(self._agents.write_tests(self._plan, self._code, "", self._token))
        self._choose_inputs()
        self._pass_tests()
        if self._missing:
            name = self._save()
            return (
                f"The skill {name} was built, tested and saved. It hasn't run yet, because these inputs are missing: "
                f"{', '.join(self._missing)}. Ask the owner for them, then call run_skill.\n{self._about_inputs()}"
            )
        run, verdict = self._try_out()
        if _wants_change(verdict):
            run, verdict = self._do_extra_round(verdict)
        name = self._save()
        if verdict.worked:
            start = f"The skill {name} was built, tested, run once and saved."
        else:
            start = f"The skill {name} was built, tested and saved, but its first run didn't do what was asked."
        returned = untrusted(f"skill {name}", run.text)
        return f"{start} {verdict.message}\n{self._about_inputs()}\n{returned}"

    def _make_plan(self) -> None:
        self._team.show(ARCHITECT, "working", "Planning")
        problem = ""
        for _ in range(PLAN_TRIES):
            plan = self._agents.plan(self._request, problem, self._token)
            if not plan.feasible:
                self._team.show(ARCHITECT, "failed", "Can't be built")
                raise ToolFailed(f"The workshop can't build this: {plan.reason}")
            problem = " ".join(check_plan(plan))
            if not problem:
                self._plan = replace(plan, name=self._library.free_name(plan.name))
                self._team.name_skill(spoken_name(self._plan.name))
                self._team.show(ARCHITECT, "done", "Plan ready")
                return
        self._team.show(ARCHITECT, "failed", "Can't be built")
        _give_up_on(ARCHITECT, PLAN_TRIES, problem)

    def _use_code(self, code: str) -> None:
        self._code = self._check(
            CODER,
            code,
            lambda text: check_code(text, self._plan.inputs),
            lambda text, problem: self._agents.fix_code(self._plan, text, problem, self._token),
        )
        self._team.show(CODER, "done", "Code ready")

    def _use_tests(self, tests: str) -> None:
        self._tests = self._check(
            TESTER,
            tests,
            check_tests,
            lambda text, problem: self._agents.write_tests(self._plan, self._code, problem, self._token),
        )
        self._team.show(TESTER, "done", "Tests written")

    def _check(
        self, role: str, text: str, find: Callable[[str], list[str]], put_right: Callable[[str, str], str]
    ) -> str:
        """Returns the text as soon as nothing is wrong with it. Until then its author gets it back."""
        for tries_left in reversed(range(WRITING_TRIES)):
            problem = " ".join(find(text))
            if not problem:
                return text
            if tries_left:
                text = put_right(text, problem)
        _give_up_on(role, WRITING_TRIES, problem)

    def _choose_inputs(self) -> None:
        """Takes the inputs from the request. What isn't there, or isn't usable, counts as missing."""
        self._team.show(EXECUTOR, "working", "Choosing the inputs")
        if self._plan.inputs:
            chosen = self._agents.choose_inputs(self._request, self._plan, self._token)
            for known in self._plan.inputs:
                value = chosen.values.get(known.name)
                try:
                    if value is None or known.name in chosen.missing:
                        raise ToolFailed("not given")
                    convert((known,), {known.name: value})
                    self._values[known.name] = value
                except ToolFailed:
                    self._missing.append(known.name)
        self._team.show(EXECUTOR, "done", "Ready to run")

    def _pass_tests(self) -> None:
        """Asks and tests, round after round, until the tests pass."""
        diagnosis = ""
        for number in range(1, ROUNDS + 1):
            self._ask(f"{number} of {ROUNDS}")
            result = self._run_tests()
            if result.passed:
                return
            if number == ROUNDS:
                break
            before = (self._code, self._tests)
            diagnosis = self._repair(result.output)
            if (self._code, self._tests) == before:
                break
        rounds = "1 round" if number == 1 else f"{number} rounds"
        raise ToolFailed(f"The skill wasn't saved. Its tests still fail after {rounds}. {diagnosis}".strip())

    def _repair(self, output: str) -> str:
        """Has the Tester find the fault and has it put right. Returns what the fault was."""
        self._team.show(TESTER, "working", "Finding the fault")
        found = self._agents.diagnose(self._plan, self._code, self._tests, output, self._token)
        if found.at_fault == "tests":
            self._use_tests(found.tests)
        else:
            self._team.show(TESTER, "done", "Tests written")
            self._team.show(CODER, "working", "Fixing the code")
            reason = found.instructions or found.diagnosis
            self._use_code(self._agents.fix_code(self._plan, self._code, reason, self._token))
        return found.diagnosis

    def _run_tests(self) -> TestRun:
        self._team.show(TESTER, "working", "Running the tests")
        result = self._runner.run_tests(self._code, self._tests, self._token)
        log.event("skill", step="tests", passed=result.passed)
        if result.passed:
            self._team.show(TESTER, "done", "Tests passed")
        else:
            self._team.show(TESTER, "failed", "Tests failed")
        return result

    def _try_out(self) -> tuple[SkillRun, Verdict]:
        """Runs the skill once with the inputs the owner has seen, and has the Executor judge the result."""
        self._team.show(EXECUTOR, "working", "Running the skill")
        self._has_run = True
        with self._saying_that_it_ran():
            inputs = convert(self._plan.inputs, self._values)
            run = self._runner.run_skill(self._code.encode(), inputs, self._token)
            log.event("skill", step="run", ok=run.ok)
            self._team.show(EXECUTOR, "working", "Checking the result")
            verdict = self._agents.judge(self._request, self._plan, self._values, run, self._token)
        if verdict.worked and not run.ok:
            # The Executor only reads about it. A run that broke off never worked.
            verdict = replace(verdict, worked=False, message=run.failure)
        if verdict.worked:
            self._team.show(EXECUTOR, "done", "It works")
        else:
            self._team.show(EXECUTOR, "failed", "It didn't work")
        return run, verdict

    def _do_extra_round(self, verdict: Verdict) -> tuple[SkillRun, Verdict]:
        with self._saying_that_it_ran():
            reason = verdict.change_needed
            self._team.show(CODER, "working", "Fixing the code")
            self._use_code(self._agents.fix_code(self._plan, self._code, reason, self._token))
            self._team.show(TESTER, "working", "Writing the tests")
            self._use_tests(self._agents.write_tests(self._plan, self._code, reason, self._token))
        self._ask(EXTRA_ROUND)
        if self._run_tests().passed:
            run, verdict = self._try_out()
            if not _wants_change(verdict):
                return run, verdict
        raise ToolFailed(
            "The skill wasn't saved. It ran, but didn't do what was asked, and one more round didn't put that right. "
            f"{verdict.message} What it did may still have changed files."
        )

    def _ask(self, round_name: str) -> None:
        """Shows both files and the inputs. A yes covers one run of the tests and one of the skill."""
        self._team.name_round(round_name)
        answer = self._ask_owner(self._card(round_name))
        if answer != "yes":
            raise Declined(answer, self._about_refusal(answer) if self._shown else "")
        self._token.check()
        self._shown = (self._code, self._tests)

    def _card(self, round_name: str) -> Card:
        plan = self._plan
        rows = [
            ("Skill", f"{spoken_name(plan.name)}: {plan.summary}"),
            ("Planned files", plan.files),
            ("Planned network use", plan.network),
            ("Planned apps", plan.apps),
            ("What happens", ONLY_SAVES_IT if self._missing else RUNS_IT),
            ("Warning", NEW_CODE),
            ("Round", round_name),
        ]
        if self._has_run:
            rows.append(("Already happened", HAS_RUN))
        blocks = [
            Block("Plan", "text", plan.approach),
            Block("Inputs for this run", "text", show_values(plan.inputs, self._values)),
            Block("Code (skill.py)", "code", self._code),
            Block("Tests (test_skill.py)", "code", self._tests),
        ]
        if self._shown:
            changes = []
            for name, old, new in zip(("skill.py", "test_skill.py"), self._shown, (self._code, self._tests)):
                if lines := changed_lines(old.splitlines(), new.splitlines(), CONTEXT_LINES):
                    changes += [name, *lines]
            blocks.insert(0, Block("What changed", "diff", "\n".join(changes)))
        question = SAVE_SKILL if self._missing else BUILD_SKILL
        return make_card(
            tool="build_skill",
            level=Level.ASK,
            title="The skill has changed. Run the new version?" if self._shown else "Build and run this new skill?",
            rows=rows,
            blocks=blocks,
            yes="Yes, test and save it" if self._missing else "Yes, test and run it",
            spoken=question.en,
            spoken_hindi=question.hi,
            minutes=CARD_MINUTES,
        )

    def _about_refusal(self, answer: str) -> str:
        """What the model is told when the owner turns down a later version. Something has run by then."""
        begin = {
            "no": "The owner said no to the next version of the skill, so it wasn't saved.",
            "timeout": (
                f"The owner didn't answer within {CARD_MINUTES} minutes, which counts as no. The skill wasn't saved."
            ),
            "stopped": "The owner pressed stop before answering. The skill wasn't saved.",
        }[answer]
        return f"{begin} Its tests have run{', and the first version has run once' if self._has_run else ''}."

    @contextmanager
    def _saying_that_it_ran(self) -> Iterator[None]:
        """A failure after the first run mustn't sound as if nothing had happened."""
        try:
            yield
        except ToolFailed as failed:
            raise ToolFailed(f"{failed} The skill wasn't saved. {HAS_RUN}") from failed

    def _about_inputs(self) -> str:
        return f"Inputs:\n{list_inputs(self._plan.inputs)}"

    def _save(self) -> str:
        skill = self._library.save(self._plan, self._code, self._tests)
        log.event("skill", step="saved")
        return skill.name


class Team:
    """What the window shows of the four agents."""

    def __init__(self, emit: Callable[[Event], None]) -> None:
        self._emit = emit
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._skill = self._round = ""
        self._agents = _all_idle()

    def start(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = None
            self._skill = self._round = ""
            self._agents = _all_idle()
        self._send()

    def name_skill(self, name: str) -> None:
        self._skill = name

    def name_round(self, name: str) -> None:
        self._round = name
        self._send()

    def show(self, name: str, state: str, note: str) -> None:
        self._agents[name] = (state, note)
        self._send()

    def finish(self, note: str) -> None:
        """Leaves everything as it is for a while. The note is for whoever was still at work."""
        for name, (state, _) in self._agents.items():
            if state == "working":
                self._agents[name] = ("failed", note)
        self._send()
        timer = threading.Timer(SECONDS_AT_REST, self._rest)
        timer.name, timer.daemon = "agents-rest", True
        with self._lock:
            self._timer = timer
        timer.start()

    def _rest(self) -> None:
        with self._lock:
            if self._timer is not threading.current_thread():
                return
            self._timer = None
            self._skill = self._round = ""
            self._agents = _all_idle()
        self._send()

    def _send(self) -> None:
        agents = [{"name": name, "state": state, "note": note} for name, (state, note) in self._agents.items()]
        self._emit({"type": "agents", "skill": self._skill, "round": self._round, "agents": agents})


def _all_idle() -> dict[str, tuple[str, str]]:
    return {name: ("idle", "") for name in (ARCHITECT, CODER, TESTER, EXECUTOR)}


def _wants_change(verdict: Verdict) -> bool:
    """When no change of the code would help, the skill is worth keeping: its tests have passed."""
    return not verdict.worked and bool(verdict.change_needed.strip())


def _give_up_on(role: str, tries: int, problem: str) -> NoReturn:
    raise ToolFailed(
        f"The skill wasn't built. The {role}'s work still has this problem after {tries} tries: {problem}"
    )
