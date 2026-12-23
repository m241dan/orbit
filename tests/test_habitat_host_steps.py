"""Where a workspace host runs verification steps: a named set's steps
refused while the habitat was never proven, and, once it's proven while the host is open, a
task's verification and a named set each running their steps in containers from the proven
slice, mounting the mirror read-only, limited to the memory the habitats settings say and
labelled as runs of the host's orbit."""

import asyncio
from typing import Any

import pytest

from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.containers import STARTED_BY_LABEL, BindMount
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.protocol import TaskState
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from tests.agent_fakes import agent_exited, checking, claims_done, events_until, run, sets_of
from tests.habitat_fakes import CHECKOUTS, SLICE_ID, FakeBuildRuntime, PlacedSteps, StepRun
from tests.habitat_hosts import LINT, MIRROR, ON, TESTS, built, opening

MUTATION = VerificationStep("Mutation tests", ("mutmut", "run"), "slow")
SLOW = CheckSet("slow", (MUTATION,))
CHECKED = ("Lint", "Tests", "setup", "Mutation tests")
"""The steps a task's verification and then slow's run run: the task checks, then the set's
setup and its step."""
PROOFS = f"{CHECKOUTS}/w1/proof-"
"""Where the habitat builder's proofs run their steps."""


def opening_with_slow(runtime: FakeBuildRuntime, steps: PlacedSteps, **parts: Any) -> WorkspaceHost:
    """The workspace ``w1`` opening with habitats on, as :func:`opening` says, verifying tasks
    with Lint and Tests and queuing no fixes, with the named set slow, its tasks played by one
    agent claiming them done."""
    session, _, _ = opening(
        runtime,
        steps,
        scripts=(claims_done,),
        verification=checking((LINT, TESTS), steps, fallback_fixes=0),
        sets=(SLOW,),
        **parts,
    )
    return session


async def verify_task_and_set(session: WorkspaceHost) -> None:
    """Run a task on ``session``, verifying it, then its named set slow, to its end."""
    await run(session)
    sets = sets_of(session)
    assert sets is not None
    sets.run("slow", "slow")
    await events_until(session, agent_exited("set-slow"))


def checked_runs(steps: PlacedSteps) -> list[StepRun]:
    """The runs of the task checks and of slow's setup and step among ``steps``', leaving the
    proof's."""
    return [step_run for step_run in steps.runs if not step_run.root.startswith(PROOFS)]


def first_task(session: WorkspaceHost) -> TaskState:
    """The first task on ``session``'s board."""
    return session._board.tasks[0]


async def test_before_the_proof_a_sets_steps_fail_as_the_habitat_isnt_ready() -> None:
    steps = PlacedSteps()
    steps.gate = asyncio.Event()
    session = opening_with_slow(FakeBuildRuntime(), steps)
    sets = sets_of(session)
    assert sets is not None

    sets.run("slow", "slow")
    events = await events_until(session, agent_exited("set-slow"))
    steps.gate.set()
    await session.close()

    assert any(word_work_refusal(HABITAT_NOT_READY) in str(event) for event in events)
    assert checked_runs(steps) == []


async def test_once_proven_while_open_a_task_and_a_set_run_steps_from_the_slice() -> None:
    runtime = FakeBuildRuntime()
    steps = PlacedSteps()
    session = opening_with_slow(runtime, steps)
    await built(session)

    await verify_task_and_set(session)
    await session.close()

    runs = checked_runs(steps)
    started = dict(runtime.started)
    assert [step_run.name for step_run in runs] == list(CHECKED)
    assert first_task(session).status == "completed"
    for step_run in runs:
        assert isinstance(step_run.place, ContainerPlace)
        spec = started[step_run.place.container_id]
        assert spec.image == SLICE_ID
        assert BindMount(MIRROR, MIRROR, "read-only") in spec.binds


@pytest.mark.parametrize(
    ("memory_mb", "limit"),
    [(4096, convert_megabytes(4096)), (0, None), (2048, convert_megabytes(2048))],
)
async def test_a_tasks_verification_steps_have_the_habitats_memory_limit(
    memory_mb: int, limit: Memory | None
) -> None:
    runtime = FakeBuildRuntime()
    steps = PlacedSteps()
    habitats = ON.model_copy(update={"memory_mb": memory_mb})
    session = opening_with_slow(runtime, steps, habitats=habitats)
    await built(session)

    await run(session)
    await session.close()

    started = dict(runtime.started)
    runs = checked_runs(steps)
    places = [step_run.place for step_run in runs]
    assert [step_run.name for step_run in runs] == ["Lint", "Tests"]
    assert all(isinstance(place, ContainerPlace) for place in places)
    assert {
        started[place.container_id].memory for place in places if isinstance(place, ContainerPlace)
    } == {limit}


async def test_a_tasks_verification_containers_are_labelled_as_runs_of_the_hosts_orbit() -> None:
    runtime = FakeBuildRuntime()
    steps = PlacedSteps()
    session = opening_with_slow(runtime, steps, orbit_id="serve-1")
    await built(session)

    await run(session)
    await session.close()

    started = dict(runtime.started)
    places = [step_run.place for step_run in checked_runs(steps)]
    assert len(places) == 2
    assert {
        started[place.container_id].labels[STARTED_BY_LABEL]
        for place in places
        if isinstance(place, ContainerPlace)
    } == {"serve-1"}
