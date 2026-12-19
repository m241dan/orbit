"""Reading the checks again in a session as a landing changes the project's config: task checks
it adds run at once as the startup check, which a change cancels and runs again over the new
steps; a set it adds runs when its trigger fires; and the hold of a set it removes is
released."""

import asyncio

from orbit.agent import VerificationStep, WorkspaceHost
from orbit.agent.application.ports import (
    Place,
)
from orbit.agent.application.startup_check import CANCELLED_NOTE
from orbit.agent.domain.checks import word_steps_changed
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, StepOutcome, StepPassed
from orbit.protocol import (
    AddTask,
    AgentStarted,
    RunTasks,
    StartupChecked,
    TaskSpec,
)
from tests.agent_fakes import (
    LINT,
    STEP,
    Steps,
    checking,
    claims_done,
    counted_on,
    send,
    session_for,
    start,
)
from tests.habitat_path import HOST_PATH
from tests.merge_hold_helpers import NO_REVIEW, SOAK, STRESS, Seen, SetSteps, parts_of, status
from tests.reload_fakes import ScriptedChecks, config_tree, configured
from tests.waiting import eventually

TESTS = VerificationStep("Tests", ("pytest",))
SNAPSHOT = "/work/review-"
"""Where the startup check runs: in a snapshot of the fake tree's base."""


def startup_checked(seen: Seen) -> list[StartupChecked]:
    """What the startup check came to, each time it finished."""
    return [event for event in seen.events if isinstance(event, StartupChecked)]


async def closed(session: WorkspaceHost, seen: Seen) -> None:
    """Stop gathering ``session``'s events, then close it."""
    seen.close()
    await session.close()


async def test_task_checks_a_landing_adds_run_at_once_as_the_startup_check() -> None:
    steps = Steps(True, True, True, True)
    read = ScriptedChecks(configured(LINT, TESTS, triggers=NO_REVIEW))
    session, _, _ = session_for(
        claims_done,
        claims_done,
        verification=checking((), steps),
        tree=config_tree("base"),
        read_checks=read,
        triggers=NO_REVIEW,
        check_at_startup=True,
        habitats=HOST_PATH,
    )
    seen = Seen(session)
    await start(session, "Set up the checks.")  # Lands unverified, as no step is configured.
    await eventually(lambda: bool(startup_checked(seen)))
    assert steps.roots == [f"{SNAPSHOT}HEAD"] * 2

    await send(session, AddTask(task=TaskSpec(prompt="Add a flag.")))
    await send(session, RunTasks())
    await eventually(lambda: status(session, "2")() == "completed")
    await closed(session, seen)

    assert startup_checked(seen) == [StartupChecked(passed=True)]
    assert steps.runs == ["Lint", "Tests", "Lint", "Tests"]
    assert word_steps_changed((LINT, TESTS)) in seen.notices()


class HeldAtStartup(Steps):
    """A step runner whose first run in the startup check's snapshot waits for good, and whose
    other runs pass."""

    def __init__(self) -> None:
        super().__init__()
        self.held = asyncio.Event()

    async def __call__(self, step: VerificationStep, root: str, place: Place) -> StepOutcome:
        first = root.startswith(SNAPSHOT) and not self.held.is_set()
        self.runs.append(step.name)
        if first:
            self.held.set()
            await asyncio.Event().wait()
        return StepPassed("all good")


async def test_a_startup_check_running_as_the_steps_change_runs_again_over_the_new_ones() -> None:
    steps = HeldAtStartup()
    session, _, _ = session_for(
        claims_done,
        verification=checking((STEP,), steps),
        tree=config_tree("base"),
        read_checks=ScriptedChecks(configured(LINT)),
        triggers=NO_REVIEW,
        check_at_startup=True,
        habitats=HOST_PATH,
    )
    seen = Seen(session)
    await asyncio.wait_for(steps.held.wait(), 5)

    await start(session, "Set up lint.")
    await eventually(lambda: bool(startup_checked(seen)))
    await closed(session, seen)

    assert steps.runs == ["Unit tests", "Unit tests", "Lint"]
    assert startup_checked(seen) == [StartupChecked(passed=True)]
    assert CANCELLED_NOTE in seen.notices()
    started = [e for e in seen.events if isinstance(e, AgentStarted) and e.role == "checker"]
    assert len(started) == 2


REPORTING_STRESS = CheckSet("stress", STRESS.steps)
"""The set stress, reporting its failures rather than holding merges."""

ON_LANDING = {**NO_REVIEW, "stress-on-landing": Trigger(on="task_landed", checks="stress")}
"""The triggers, with one running the set stress as each task lands."""


async def test_a_set_a_landing_adds_runs_when_its_trigger_fires() -> None:
    steps = SetSteps(stress=[True])
    read = ScriptedChecks(configured(LINT, sets=(REPORTING_STRESS,), triggers=ON_LANDING))
    session, _, _ = session_for(
        claims_done,
        verification=checking((LINT,), steps),
        tree=config_tree("base"),
        read_checks=read,
        triggers=NO_REVIEW,
    )
    seen = Seen(session)
    await start(session, "Add the stress tests.")
    await eventually(lambda: steps.runs == ["stress"])
    await closed(session, seen)

    assert [e.agent_id for e in seen.events if isinstance(e, AgentStarted)][-1] == "set-stress"
    assert seen.notices() == []


async def test_the_hold_of_a_set_a_landing_removes_is_released() -> None:
    steps = SetSteps(stress=[False])
    session, _, _ = session_for(
        claims_done,
        verification=checking((LINT,), steps),
        sets=(STRESS,),
        tree=config_tree("base"),
        read_checks=ScriptedChecks(configured(LINT)),
        triggers=NO_REVIEW,
    )
    seen = Seen(session)
    sets, holds = parts_of(session)
    await counted_on(session)  # The habitat is detected, so the set's steps run.
    sets.run("stress", "nightly")
    await eventually(lambda: holds.held)

    await start(session)
    await eventually(lambda: not holds.held)
    await closed(session, seen)

    assert seen.merged() == [("1", "c1")]


async def test_a_landing_changing_only_the_sets_runs_and_holds_the_new_ones_without_a_word() -> (
    None
):
    steps = SetSteps(stress=[False], soak=[False])
    session, _, _ = session_for(
        claims_done,
        verification=checking((LINT,), steps),
        sets=(STRESS,),
        tree=config_tree("base"),
        read_checks=ScriptedChecks(configured(LINT, sets=(SOAK,))),
        triggers=NO_REVIEW,
    )
    seen = Seen(session)
    sets, holds = parts_of(session)
    await counted_on(session)  # The habitat is detected, so the set's steps run.
    sets.run("stress", "nightly")
    await eventually(lambda: holds.held)

    await start(session)
    await eventually(lambda: not holds.held)
    sets.run("soak", "nightly")
    await eventually(lambda: holds.held)
    await closed(session, seen)

    assert steps.runs == ["stress", "soak"]
    assert [hold.name for hold in holds.holds if isinstance(hold, Hold)] == ["soak"]
    assert len(holds.holds) == 1
    assert session.agents is not None and session.agents.checks.sets == (SOAK,)
    assert [note for note in seen.notices() if not note.startswith("Merges held")] == []


async def test_without_a_startup_check_changed_task_checks_only_verify_the_next_task() -> None:
    steps = Steps(True, True)
    session, _, _ = session_for(
        claims_done,
        claims_done,
        verification=checking((STEP,), steps),
        tree=config_tree("base"),
        read_checks=ScriptedChecks(configured(LINT)),
        triggers=NO_REVIEW,
    )
    seen = Seen(session)
    await start(session, "Set up lint.", "Add a flag.")
    await eventually(lambda: status(session, "2")() == "completed")
    await closed(session, seen)

    assert steps.runs == ["Unit tests", "Lint"]
    assert startup_checked(seen) == []
    assert seen.notices() == [word_steps_changed((LINT,))]
