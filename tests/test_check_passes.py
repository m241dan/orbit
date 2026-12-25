import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.trees import ListedPaths
from orbit.agent.domain.verification import (
    NO_CHECKS_NEEDED,
    FixTarget,
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
    word_kill,
    word_pass_reply,
    word_step_reply,
)
from orbit.protocol import Event, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    RUN_PLACE,
    Call,
    FakeWriteTree,
    Script,
    Steps,
    build_desk,
    local_step_images,
)
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

QUICK = VerificationStep("Quick", ("quick",))
UNIT = VerificationStep("Unit", ("unit",), paths=("src/**",))
WEB = VerificationStep("Web", ("web",), paths=("web/**",))
CHECKS = (QUICK, UNIT, WEB)
ROOT = "/work"
QUIET = 0.5
WRITTEN_TREES = [f"tree-{n}" for n in range(1, 21)]


class ChangedSince:
    """Reports ``paths`` as those changed between any two trees, recording in ``compared`` each
    pair of trees it's asked about."""

    def __init__(self, paths: ListedPaths) -> None:
        self.paths = paths
        self.compared: list[tuple[str, str]] = []

    async def __call__(self, root: str, before: str, after: str) -> ListedPaths:
        self.compared.append((before, after))
        return self.paths


class Answers:
    """What a pass's calls replied, the steps run by the time each reply came, and the pairs of
    trees whose changes were asked for."""

    def __init__(self) -> None:
        self.replies: list[tuple[str, bool]] = []
        self.runs: list[list[str]] = []
        self.compared: list[tuple[str, str]] = []


def passes(steps: Steps, answers: Answers, *arguments: dict[str, Any]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        for given in arguments:
            reply = await call("run_check", **given)
            answers.replies.append((reply.text, reply.is_error))
            answers.runs.append(list(steps.runs))
        return "completed"

    return script


def side_by_side(
    steps: Steps, answers: Answers, held: dict[str, Any], alongside: dict[str, Any]
) -> Script:
    """Send a check with ``held`` while ``steps`` hold their runs, then one with ``alongside``,
    recording the steps run before and after the hold is lifted."""
    gate = asyncio.Event()
    steps.gate = gate

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        first = asyncio.ensure_future(call("run_check", **held))
        await eventually(lambda: steps.runs)
        second = asyncio.ensure_future(call("run_check", **alongside))
        await quiet_within(QUIET)
        answers.runs.append(list(steps.runs))
        gate.set()
        replies = await asyncio.wait_for(asyncio.gather(first, second), 5)
        answers.replies.extend((reply.text, reply.is_error) for reply in replies)
        answers.runs.append(list(steps.runs))
        return "completed"

    return script


@dataclass(frozen=True)
class Setup:
    checks: tuple[VerificationStep, ...] = CHECKS
    limits: Limits = field(default_factory=Limits)
    fixing: FixTarget | None = None


DEFAULT_SETUP = Setup()


async def run_passes(
    steps: Steps, changed: ListedPaths, *arguments: dict[str, Any], setup: Setup = DEFAULT_SETUP
) -> Answers:
    answers = Answers()
    await run_script(steps, changed, passes(steps, answers, *arguments), answers, setup)
    return answers


async def run_script(
    steps: Steps, changed: ListedPaths, script: Script, answers: Answers, setup: Setup
) -> None:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    tasks = Tasks(TaskBoard(), publish)
    trees = FakeWriteTree(*WRITTEN_TREES)
    changed_since = ChangedSince(changed)
    answers.compared = changed_since.compared
    verification = Verification(steps, trees, changed_paths=changed_since)
    verifier = Verifier(verification, lambda: setup.checks, tasks, publish)
    verifier.images = local_step_images()
    desk, _ = build_desk(publish, script, task_checks=setup.checks, limits=setup.limits)
    first = tasks.board.add(TaskSpec(prompt="Do it."))
    task_id = (
        first if setup.fixing is None else tasks.board.add(TaskSpec(prompt="Fix."), fixes=first)
    )
    agent_run = AgentRun(task_id, tasks, verifier, desk, fixing=setup.fixing)
    await asyncio.wait_for(agent_run.run("before", ROOT, place=RUN_PLACE), 5)


def passed(*names: str) -> str:
    return "\n\n".join(f"{name}: passed (all good)" for name in names)


async def test_a_check_with_no_step_runs_the_steps_the_changes_call_for_in_order() -> None:
    steps = Steps(*[True] * 9)
    answers = await run_passes(steps, ["src/a.py"], {})
    assert answers.runs == [["Quick", "Unit"]]
    assert answers.replies == [(passed("Quick", "Unit"), False)]


async def test_a_check_with_an_empty_step_runs_a_pass_too() -> None:
    steps = Steps(*[True] * 9)
    answers = await run_passes(steps, ["src/a.py"], {"step": ""})
    assert answers.runs == [["Quick", "Unit"]]
    assert answers.replies == [(passed("Quick", "Unit"), False)]


async def test_a_pass_stops_at_the_first_failure_and_says_the_rest_were_not_run() -> None:
    steps = Steps(False, *[True] * 9)
    answers = await run_passes(steps, ["src/a.py"], {})
    assert answers.runs == [["Quick"]]
    assert answers.replies == [("Quick: failed\n\n1 test failed\n\nUnit: not run", False)]


async def test_a_pass_with_one_run_left_runs_every_step_then_none_is_left() -> None:
    steps = Steps(*[True] * 9)
    answers = await run_passes(
        steps, ["src/a.py"], {}, {}, setup=Setup(limits=Limits(max_checks=1))
    )
    assert answers.runs == [["Quick", "Unit"], ["Quick", "Unit"]]
    assert answers.replies == [
        (passed("Quick", "Unit"), False),
        ("You have used all 1 checks; call complete_task.", True),
    ]


async def test_a_pass_costs_one_run_whatever_it_runs() -> None:
    steps = Steps(*[True] * 9)
    answers = await run_passes(
        steps, ["src/a.py"], {}, {"step": "Quick"}, setup=Setup(limits=Limits(max_checks=2))
    )
    assert answers.runs == [["Quick", "Unit"], ["Quick", "Unit", "Quick"]]
    assert answers.replies[1] == ("Quick: passed (all good)", False)


async def test_a_fix_of_a_step_runs_it_in_a_pass_whatever_its_changes() -> None:
    steps = Steps(*[True] * 9)
    answers = await run_passes(
        steps, ["docs/x.md"], {}, setup=Setup(fixing=FixTarget("Unit", "start"))
    )
    assert answers.runs == [["Quick", "Unit"]]


async def test_a_pass_picks_by_the_changes_from_the_tasks_start_to_a_freshly_written_tree() -> None:
    answers = await run_passes(Steps(*[True] * 9), ["src/a.py"], {})
    first, *_ = answers.compared
    assert first == ("before", "tree-1")


async def test_a_pass_of_a_fix_picks_by_the_changes_from_its_chains_start_to_a_fresh_tree() -> None:
    answers = await run_passes(
        Steps(*[True] * 9), ["src/a.py"], {}, setup=Setup(fixing=FixTarget("Unit", "start"))
    )
    first, *_ = answers.compared
    assert first == ("start", "tree-1")


async def test_a_pass_holds_a_single_check_back_until_its_last_step_has_run() -> None:
    steps = Steps(*[True] * 9)
    answers = Answers()
    script = side_by_side(steps, answers, {}, {"step": "Quick"})
    await run_script(steps, ["src/a.py"], script, answers, DEFAULT_SETUP)
    assert answers.runs == [["Quick"], ["Quick", "Unit", "Quick"]]
    assert answers.replies == [
        (passed("Quick", "Unit"), False),
        ("Quick: passed (all good)", False),
    ]


async def test_a_single_check_holds_a_pass_back_until_it_has_run() -> None:
    steps = Steps(*[True] * 9)
    answers = Answers()
    script = side_by_side(steps, answers, {"step": "Quick"}, {})
    await run_script(steps, ["src/a.py"], script, answers, DEFAULT_SETUP)
    assert answers.runs == [["Quick"], ["Quick", "Quick", "Unit"]]
    assert answers.replies == [
        ("Quick: passed (all good)", False),
        (passed("Quick", "Unit"), False),
    ]


async def test_a_pass_no_step_is_chosen_for_says_none_is_needed_and_costs_a_run() -> None:
    steps = Steps(*[True] * 9)
    answers = await run_passes(
        steps, ["README.md"], {}, {}, setup=Setup((UNIT, WEB), Limits(max_checks=1))
    )
    assert answers.runs == [[], []]
    assert answers.replies == [
        (NO_CHECKS_NEEDED, False),
        ("You have used all 1 checks; call complete_task.", True),
    ]


async def test_a_pass_without_steps_configured_is_refused_as_a_single_check_is() -> None:
    answers = await run_passes(Steps(), ["src/a.py"], {}, setup=Setup(checks=()))
    [(text, is_error)] = answers.replies
    assert is_error and "No verification" in text


@pytest.mark.parametrize(
    ("outcomes", "reply"),
    [
        ((), "Quick: not run\n\nUnit: not run"),
        ((StepPassed("ok\n3 passed"),), "Quick: passed (3 passed)\n\nUnit: not run"),
        ((StepFailed("boom"),), "Quick: failed\n\nboom\n\nUnit: not run"),
        ((StepKilled(""),), f"{word_kill(QUICK)}\n\nUnit: not run"),
        ((StepPassed(""), StepPassed("done")), "Quick: passed\n\nUnit: passed (done)"),
    ],
)
def test_a_pass_reply_words_each_step_in_order(outcomes: Sequence[StepOutcome], reply: str) -> None:
    assert word_pass_reply((QUICK, UNIT), outcomes) == reply


@pytest.mark.parametrize(
    "outcome", [StepPassed("ok\n3 passed"), StepPassed(""), StepFailed("boom"), StepKilled("")]
)
async def test_a_single_step_check_and_a_pass_word_the_same_outcome_alike(
    outcome: StepOutcome,
) -> None:
    answers = await run_passes(
        Steps(*[outcome] * 9), ["src/a.py"], {"step": "Quick"}, {}, setup=Setup(checks=(QUICK,))
    )
    [(single, _), (whole, _)] = answers.replies
    assert single == whole == word_step_reply(QUICK, outcome)


def test_a_pass_reply_with_no_steps_says_none_is_needed() -> None:
    assert word_pass_reply((), ()) == NO_CHECKS_NEEDED
