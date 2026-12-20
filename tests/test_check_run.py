"""The check run of the sets' runs: its start and exit as a checker, its exit reason when
cancelled, broken by git or finished, its steps' progress, and its setup and steps run in one
hold of a check slot."""

import asyncio

import pytest

from orbit.agent.application.check_run import CheckRun, CheckRunSite, CheckWording
from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.ports import (
    ContainerPlace,
    RunStep,
    StepRunner,
    TreeFailed,
)
from orbit.agent.application.verifier import Failure
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.verification import Killed, StepOutcome, VerificationStep
from orbit.protocol import (
    GIT_FAILED,
    AgentExited,
    AgentStarted,
    ErrorOccurred,
    Event,
    Notice,
    RunningAgent,
    StepStatus,
)
from tests.agent_fakes import Steps
from tests.waiting import eventually

LINT = VerificationStep("Lint", ("ruff",))
TESTS = VerificationStep("Tests", ("pytest",))
SETUP = Setup(command=("uv", "sync"))
WORDING = CheckWording("Check cancelled.", "The check")

Found = Failure | Killed | None


PLACE = ContainerPlace("c1", "/work")
"""The container the run's steps are played in."""


def placed(steps: StepRunner) -> RunStep:
    """``steps``, each played in :data:`PLACE`."""

    async def run(step: VerificationStep, root: str) -> StepOutcome:
        return await steps(step, root, PLACE)

    return run


class Run:
    """A check run of ``LINT`` and ``TESTS`` as agent ``check``, its steps played by ``steps``
    in :data:`PLACE`,
    holding a slot of ``slots``, recording what it publishes, the statuses it shows and what it
    reports."""

    def __init__(self, steps: StepRunner, slots: CheckSlots | None = None) -> None:
        self.events: list[Event] = []
        self.shown: list[tuple[StepStatus, ...]] = []
        self.reported: list[Found] = []
        self.slots = slots or CheckSlots()
        seat = CheckSeat(lambda: self.slots, "ws", lambda: BACKGROUND)
        site = CheckRunSite(lambda: placed(steps), self.publish, seat)
        self.run = CheckRun("check", (LINT, TESTS), site, self.show)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def show(self) -> None:
        self.shown.append(tuple(step.status for step in self.run.progress.steps))

    async def report(self, found: Found) -> None:
        self.reported.append(found)

    async def verify(self, setup: Setup | None = None) -> None:
        """Run the check at ``/work``, set up with ``setup``, if given."""

        async def check() -> Found:
            return await self.run.verify("/work", setup)

        await self.run.run(check, self.report, WORDING)

    def exit_reason(self) -> str:
        [exited] = [event for event in self.events if isinstance(event, AgentExited)]
        return exited.reason


async def test_a_run_that_checks_finishes_after_reporting_what_it_found() -> None:
    steps = Steps(True, False)
    run = Run(steps)

    await run.verify()

    assert steps.runs == ["Lint", "Tests"]
    assert [found[0] for found in run.reported if isinstance(found, tuple)] == [TESTS]
    assert run.events[0] == AgentStarted(agent_id="check", role="checker", task_id="startup")
    assert run.events[-1] == AgentExited(agent_id="check", reason="finished")
    assert run.shown == [
        ("pending", "pending"),
        ("running", "pending"),
        ("passed", "pending"),
        ("passed", "running"),
        ("passed", "failed"),
    ]


async def test_a_run_shows_as_a_checker_only_while_it_runs() -> None:
    steps = Steps(True, True)
    gate = asyncio.Event()
    steps.gate = gate
    run = Run(steps)
    assert run.run.agent is None

    task = asyncio.create_task(run.verify())
    await eventually(lambda: steps.runs)
    assert run.run.agent == RunningAgent(agent_id="check", role="checker", task_id="startup")

    gate.set()
    await task
    assert run.run.agent is None


async def test_a_run_cancelled_is_killed_with_its_running_step_cancelled_and_a_notice() -> None:
    steps = Steps(True, True)
    steps.gate = asyncio.Event()
    run = Run(steps)
    task = asyncio.create_task(run.verify())
    await eventually(lambda: steps.runs)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert run.shown[-1] == ("cancelled", "pending")
    assert Notice(message="Check cancelled.") in run.events
    assert run.events[-1] == AgentExited(agent_id="check", reason="killed")
    assert run.reported == []


async def test_a_run_git_breaks_crashes_with_a_git_error_reporting_nothing() -> None:
    run = Run(Steps())

    async def check() -> Found:
        raise TreeFailed("no base")

    await run.run.run(check, run.report, WORDING)

    message = "The check couldn't run: no base"
    assert ErrorOccurred(code=GIT_FAILED, message=message) in run.events
    assert run.exit_reason() == "crashed"
    assert run.reported == []


async def test_a_run_whose_setup_fails_runs_none_of_its_steps() -> None:
    steps = Steps(False)
    run = Run(steps)

    await run.verify(SETUP)

    assert steps.runs == ["setup"]
    [found] = run.reported
    assert isinstance(found, tuple)
    assert found[0].name == "setup"
    assert run.exit_reason() == "finished"


async def test_a_run_holds_one_check_slot_from_its_setup_to_its_last_step() -> None:
    slots = CheckSlots(1)
    steps = Steps(True, True, True)
    waiting: list[asyncio.Task[bool]] = []
    taken: list[tuple[int, bool]] = []

    async def watch(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        if not waiting:  # Another run asks for the slot as the setup runs.
            waiting.append(asyncio.create_task(slots.acquire("other", "s")))
            await eventually(lambda: slots.waiting == 1)
        taken.append((slots.taken, waiting[0].done()))
        return await steps(step, root, place)

    run = Run(watch, slots)
    await run.verify(SETUP)

    # The other run never got in between the setup and the steps.
    assert steps.runs == ["setup", "Lint", "Tests"]
    assert taken == [(1, False)] * 3
    assert await waiting[0]
    slots.release()
    assert slots.taken == 0
