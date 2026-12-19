"""Verification steps start through the spawner, on the host: a task's checks, the startup
check's and a named set's, each with its command, place, root and environment."""

import asyncio
from functools import partial

from orbit.agent.application.ports import ContainerPlace, HostPlace
from orbit.agent.application.set_runs import SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.agent.external.checks import build_step_runner
from orbit.protocol import AgentExited, Event
from tests.agent_fakes import (
    LINT,
    STEP,
    FakeTree,
    agent_exited,
    checking,
    claims_done,
    events_until,
    run,
    session_for,
)
from tests.habitat_path import HOST_PATH
from tests.spawner_fakes import PassingSpawner, Spawn
from tests.waiting import eventually

STREAMS = (asyncio.subprocess.DEVNULL, asyncio.subprocess.PIPE, asyncio.subprocess.STDOUT)
"""A step's streams: no input, and stderr sent into piped stdout."""


def assert_started(spawns: list[Spawn], commands: list[tuple[str, ...]], root: str) -> None:
    """Assert ``spawns`` started ``commands`` in order, each on the host in ``root``, with
    colour turned off, no input, and stderr sent into piped stdout."""
    assert [spawn.command for spawn in spawns] == commands
    assert all(spawn.place == HostPlace() for spawn in spawns)
    assert all(spawn.options.cwd == root for spawn in spawns)
    assert all(spawn.options.env["NO_COLOR"] == "1" for spawn in spawns)
    assert [
        (spawn.options.stdin, spawn.options.stdout, spawn.options.stderr) for spawn in spawns
    ] == [STREAMS] * len(spawns)


async def test_a_tasks_checks_start_through_the_spawner_each_in_a_container_of_its_own() -> None:
    spawner = PassingSpawner()
    tree = FakeTree()
    verification = checking((LINT, STEP), build_step_runner(spawner))
    session, _, _ = session_for(
        partial(claims_done, summary="Add it"), verification=verification, tree=tree
    )

    await run(session)

    # In the habitat, a step gets only NO_COLOR beside its image's variables
    # (docs/verification/steps.md#in-the-habitat).
    assert [spawn.command for spawn in spawner.spawns] == [LINT.command, STEP.command]
    first, second = (spawn.place for spawn in spawner.spawns)
    assert isinstance(first, ContainerPlace) and isinstance(second, ContainerPlace)
    assert (first.cwd, second.cwd) == (tree.path, tree.path)
    assert first.container_id != second.container_id
    assert [spawn.options.env for spawn in spawner.spawns] == [{"NO_COLOR": "1"}] * 2


async def test_with_habitats_off_a_tasks_checks_start_through_the_spawner_on_the_host() -> None:
    spawner = PassingSpawner()
    tree = FakeTree()
    verification = checking((LINT, STEP), build_step_runner(spawner))
    session, _, _ = session_for(
        partial(claims_done, summary="Add it"),
        verification=verification,
        tree=tree,
        habitats=HOST_PATH,
    )

    await run(session)

    assert_started(spawner.spawns, [LINT.command, STEP.command], tree.path)


async def test_the_startup_checks_steps_start_through_the_spawner_in_its_snapshot() -> None:
    spawner = PassingSpawner()
    verification = checking((LINT, STEP), build_step_runner(spawner))
    session, _, _ = session_for(
        verification=verification, tree=FakeTree(), check_at_startup=True, habitats=HOST_PATH
    )

    await events_until(session, agent_exited("startup-check"))

    assert_started(spawner.spawns, [LINT.command, STEP.command], "/work/review-HEAD")


async def test_a_named_sets_steps_start_through_the_spawner_in_its_snapshot() -> None:
    spawner = PassingSpawner()
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    soak = VerificationStep("Soak", ("soak",), "slow")
    mutation = VerificationStep("Mutation tests", ("mutmut", "run"), "slow")
    site = SetSite(FakeTree(), build_step_runner(spawner), publish, lambda: False)
    runs = SetRuns((CheckSet("slow", (mutation, soak)),), site, SetTracing())

    runs.run("slow", "slow")
    await eventually(lambda: any(isinstance(event, AgentExited) for event in events))

    assert_started(spawner.spawns, [mutation.command, soak.command], "/work/review-base")
