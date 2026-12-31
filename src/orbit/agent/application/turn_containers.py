from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, fields, replace
from typing import Protocol, assert_never

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.cleanups import enter_container
from orbit.agent.application.container_memory import HoldMemory
from orbit.agent.application.gateway_link import GatewayRoute
from orbit.agent.application.ports import (
    AgentLaunch,
    AgentLauncher,
    ContainerPlace,
    IdentityStates,
    LaunchPlan,
)
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.turn_memory import TurnMemoryLog, WatchedTurn, watch_turn_memory
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.memory import Memory, choose_turn_memory
from orbit.agent.domain.mounts import (
    AGENT_IDENTITY,
    ConversationKeeping,
    RunKey,
    choose_turn_binds,
    find_handed_folders,
)
from orbit.agent.domain.run_images import BootstrapRun, RefusedRun, choose_run_start
from orbit.agent.domain.run_proxy import build_turn_env
from orbit.agent.domain.turn_specs import TurnFacts, TurnSpecParts, build_turn_spec
from orbit.protocol import AgentContainer
from orbit.protocol.habitats import word_work_refusal


class TurnRefused(Exception):
    pass


class MemoryLineWatch(Protocol):
    """Told when a turn begins waiting in the memory line and when that wait ends, whether its
    memory was held or the wait was given up."""

    def begin_wait(self) -> None: ...

    def end_wait(self) -> None: ...


@dataclass(frozen=True)
class TurnContainers:
    identities: IdentityStates
    slices: BootstrapSlices
    bootstrap_image: str


@dataclass(frozen=True)
class ContainedTurn:
    launch: LaunchPlan
    place: RunPlace
    turn_id: str
    runtime: str
    record: HabitatRecord | None
    conversation: ConversationKeeping
    line: MemoryLineWatch


@dataclass(frozen=True)
class TurnSite:
    containers: TurnContainers
    run: RunSite
    launcher: AgentLauncher
    find_gateway: Callable[[], Awaitable[GatewayRoute]]
    hold_memory: HoldMemory
    turn_memory: TurnMemoryLog


@asynccontextmanager
async def enter_turn_container(
    turn: ContainedTurn, site: TurnSite
) -> AsyncIterator[tuple[AgentLaunch, AgentContainer]]:
    """``turn``'s launch running in a fresh container from ``site``, and that container, removed on
    the way out however the body ends, a failure to remove it recorded on the current span, and
    the memory the turn used recorded in ``site``'s turn memory just before; ``turn``'s line watch
    is told when the turn begins waiting for its memory, and when it holds it or stops waiting.

    Raises :class:`TurnRefused` before the repository's habitat is proven, for a role that needs
    one; as the bootstrap slice's build, the identity's state, the gateway or the container's start
    fail, it raises as they do, an :class:`IdentityStateFailed` from the identity's state, a kept
    conversation's folder or the run's before any container starts.
    """
    containers, run = site.containers, site.run
    image = await _choose_image(turn, containers)
    with run.held.hold(image):
        root = await containers.identities.prepare(AGENT_IDENTITY, turn.runtime)
        conversations = await _prepare_conversations(turn, containers.identities, run.orbit_id)
        route = await site.find_gateway()
        launch = replace(turn.launch, url=route.url)
        binds = choose_turn_binds(turn.place.binds, root, turn.runtime, conversations)
        agent = launch.agent
        facts = TurnFacts(
            launch.workspace_id, agent.task_id, agent.role, turn.turn_id, run.orbit_id
        )
        home_files = site.launcher.build_home_files(launch)
        env = build_turn_env(route.env, turn.runtime)
        memory = choose_turn_memory(launch.settings.workspace_level, run.memory)
        parts = TurnSpecParts(image, binds, home_files, facts, memory, env)
        spec = build_turn_spec(parts)
        async with (
            _hold_watched(site.hold_memory, memory, turn.line),
            enter_container(run, spec) as container_id,
            watch_turn_memory(
                WatchedTurn(launch.workspace_id, agent.role, memory, container_id, run.runtime),
                site.turn_memory,
            ),
        ):
            folders = find_handed_folders(turn.place.binds)
            place = ContainerPlace(container_id, turn.place.workdir, folders)
            container = AgentContainer(container_id=container_id, digest=image)
            yield place_launch(launch, place), container


@asynccontextmanager
async def _hold_watched(
    hold: HoldMemory, memory: Memory | None, line: MemoryLineWatch
) -> AsyncIterator[None]:
    line.begin_wait()
    try:
        async with hold(memory):
            line.end_wait()
            yield
    finally:
        line.end_wait()


def place_launch(plan: LaunchPlan, place: ContainerPlace) -> AgentLaunch:
    planned = {each.name: getattr(plan, each.name) for each in fields(LaunchPlan)}
    return AgentLaunch(**planned, place=place)


async def _prepare_conversations(
    turn: ContainedTurn, identities: IdentityStates, orbit_id: str
) -> str:
    workspace_id, agent = turn.launch.workspace_id, turn.launch.agent
    match turn.conversation:
        case "kept":
            return await identities.prepare_conversations(
                AGENT_IDENTITY, turn.runtime, workspace_id, agent.role
            )
        case "run":
            run = RunKey(orbit_id, workspace_id, agent.id)
            return await identities.prepare_run_conversation(AGENT_IDENTITY, turn.runtime, run)
        case _:
            assert_never(turn.conversation)


async def _choose_image(turn: ContainedTurn, containers: TurnContainers) -> str:
    start = choose_run_start(
        turn.launch.agent.role, turn.launch.settings.workspace_level, turn.record
    )
    if isinstance(start, RefusedRun):
        raise TurnRefused(word_work_refusal(start.reason))
    if isinstance(start, BootstrapRun):
        return await containers.slices.find_slice(containers.bootstrap_image)
    return start
