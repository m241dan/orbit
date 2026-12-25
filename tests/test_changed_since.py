import asyncio

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree, WrittenTree
from orbit.agent.domain.verification import (
    CHANGED_SINCE_VARIABLE,
    FixTarget,
    StepKilled,
    StepOutcome,
    VerificationStep,
    choose_changed_since,
)
from orbit.protocol import Event, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    RUN_PLACE,
    WORKSPACE,
    Call,
    FakeWriteTree,
    Script,
    Steps,
    build_desk,
)
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime

NARROWED = VerificationStep("Tests", ("pytest",), narrows=True)
WHOLE = VerificationStep("Tests", ("pytest",))
ROOT = "/work"


@pytest.mark.parametrize(
    ("step", "start", "now", "expected"),
    [
        (NARROWED, "a", "b", "a"),
        (NARROWED, "a", "a", None),
        (NARROWED, NotTaken(), "b", None),
        (NARROWED, GitFailed(), "b", None),
        (NARROWED, "a", NotTaken(), None),
        (NARROWED, "a", GitFailed(), None),
        (WHOLE, "a", "b", None),
    ],
)
def test_a_step_is_told_its_start_only_when_it_narrows_and_the_tree_changed_from_it(
    step: VerificationStep, start: Tree, now: Tree, expected: str | None
) -> None:
    assert choose_changed_since(step, start, now) == expected


def asks_for(step: str | None) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("run_check") if step is None else await call("run_check", step=step)
        return "completed"

    return script


async def checks_and_claims(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=NARROWED.name)
    await call("complete_task", summary="done")
    return "completed"


class Lane:
    """A verifier of a board's tasks checking with ``step``, run by ``steps`` in containers of
    :attr:`runtime`, the working tree written as ``now`` every time."""

    def __init__(self, step: VerificationStep, now: WrittenTree, steps: Steps) -> None:
        self.published: list[Event] = []
        self.runtime = LocalRuntime()
        self.tasks = Tasks(TaskBoard(), self.publish)
        verification = Verification(steps, FakeWriteTree(*[now] * 9))
        self.verifier = Verifier(verification, lambda: (step,), self.tasks, self.publish)
        record = prove_habitat(WORKSPACE, None, ("Dockerfile",))
        site = ContainerSite(
            RunSite(self.runtime, addresses=RunAddresses()),
            WORKSPACE,
            LOCAL_MIRROR,
            lambda: record,
            FakeCheckouts(),
        )
        self.verifier.images = StepImages(site)

    async def publish(self, event: Event) -> None:
        self.published.append(event)

    async def run(
        self, script: Script, start: Tree, fixing: FixTarget | None = None, fix: bool = False
    ) -> None:
        board = self.tasks.board
        fixes = board.add(TaskSpec(prompt="Do it.")) if fix else None
        task_id = board.add(TaskSpec(prompt="Fix it." if fix else "Do it."), fixes=fixes)
        desk, _ = build_desk(self.publish, script, task_checks=(NARROWED,))
        agent_run = AgentRun(task_id, self.tasks, self.verifier, desk, fixing)
        await asyncio.wait_for(agent_run.run(start, ROOT, place=RUN_PLACE), 5)

    @property
    def changed_since(self) -> list[str | None]:
        return [spec.env.get(CHANGED_SINCE_VARIABLE) for _, spec in self.runtime.started]


def passes(count: int = 9) -> Steps:
    return Steps(*[True] * count)


async def test_a_named_check_of_a_narrowing_step_after_a_change_gets_the_tasks_start() -> None:
    lane = Lane(NARROWED, "now", passes())
    await lane.run(asks_for(NARROWED.name), "start")
    assert lane.changed_since == ["start", None]


async def test_a_named_check_of_a_narrowing_step_before_any_change_runs_it_whole() -> None:
    lane = Lane(NARROWED, "start", passes())
    await lane.run(asks_for(NARROWED.name), "start")
    assert lane.changed_since == [None]


async def test_a_named_check_of_a_step_that_does_not_narrow_runs_it_whole() -> None:
    lane = Lane(WHOLE, "now", passes())
    await lane.run(asks_for(WHOLE.name), "start")
    assert lane.changed_since == [None, None]


async def test_a_named_check_in_a_fix_gets_the_start_of_its_chain() -> None:
    lane = Lane(NARROWED, "now", passes())
    await lane.run(asks_for(NARROWED.name), "fix-start", FixTarget("Tests", "chain-start"), True)
    assert lane.changed_since == ["chain-start", None]


async def test_a_named_check_in_a_fix_with_no_known_target_runs_it_whole() -> None:
    lane = Lane(NARROWED, "now", passes())
    await lane.run(asks_for(NARROWED.name), "fix-start", fix=True)
    assert lane.changed_since == [None, None]


async def test_a_check_run_with_no_step_runs_a_narrowing_step_whole() -> None:
    lane = Lane(NARROWED, "now", passes())
    await lane.run(asks_for(None), "start")
    assert lane.changed_since == [None, None]


async def test_verification_after_complete_task_runs_a_narrowing_step_whole() -> None:
    lane = Lane(NARROWED, "now", passes())
    await lane.run(checks_and_claims, "start")
    assert lane.changed_since == ["start", None]


async def test_a_narrowing_step_the_system_killed_keeps_its_start_when_it_runs_again() -> None:
    killed: StepOutcome = StepKilled("Killed")
    lane = Lane(NARROWED, "now", Steps(killed, True, True))
    await lane.run(asks_for(NARROWED.name), "start")
    assert lane.changed_since == ["start", "start", None]
