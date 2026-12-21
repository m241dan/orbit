"""Reading the checks again in a session as a landing changes the project's config: task checks
it changes verify the next task; a set it adds runs when its trigger fires; and the hold of a set
it removes is released."""

from orbit.agent.api import VerificationStep, WorkspaceHost
from orbit.agent.domain.checks import word_steps_changed
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet
from orbit.protocol import (
    AgentStarted,
)
from tests.agent_fakes import (
    LINT,
    STEP,
    Steps,
    checking,
    claims_done,
    counted_on,
    session_for,
    start,
)
from tests.merge_hold_helpers import NO_REVIEW, SOAK, STRESS, Seen, SetSteps, parts_of, status
from tests.reload_fakes import ScriptedChecks, config_tree, configured
from tests.waiting import eventually

TESTS = VerificationStep("Tests", ("pytest",))


async def closed(session: WorkspaceHost, seen: Seen) -> None:
    """Stop gathering ``session``'s events, then close it."""
    seen.close()
    await session.close()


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


async def test_changed_task_checks_verify_the_next_task() -> None:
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
    assert seen.notices() == [word_steps_changed((LINT,))]
