"""Each agent turn in a fresh container of its own while habitats are enabled: started from the
image its role's run starts from, as the mapped user, with its place's binds, its runtime's state
and its home files, on the workspace's run network, reaching orbit through the gateway and every
other host through its proxy, its runtime kept quiet; removed
once the turn ends, however it ends, so nothing it started outlives it."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.cleanups import clean_up
from orbit.agent.application.container_memory import HoldMemory, hold_nothing
from orbit.agent.application.gateway_link import GatewayRoute
from orbit.agent.application.held_images import HeldImages
from orbit.agent.application.ports import (
    AgentLaunch,
    AgentLauncher,
    ContainerPlace,
    HabitatRuntime,
    IdentityStates,
)
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.domain.containers import UNNAMED_ORBIT, ContainerSpec
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_MB
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.mounts import AGENT_HOME, AGENT_IDENTITY, choose_state_binds
from orbit.agent.domain.run_images import BootstrapRun, HabitatNotReady, choose_run_start
from orbit.agent.domain.run_proxy import build_turn_env
from orbit.agent.domain.turn_specs import TurnFacts, TurnSpecParts, build_turn_spec
from orbit.execution.cancelling import shielded
from orbit.protocol import AgentContainer
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal


class TurnRefused(Exception):
    """A turn can't start in a container, as the message says, such as before its repository's
    habitat is proven."""


@dataclass(frozen=True)
class TurnContainers:
    """What runs agents' turns in containers: ``runtime`` starts and removes them,
    ``identities`` keep each identity's runtime state they bind, ``slices`` add the agent
    slice onto ``bootstrap_image``, which runs start from before their habitat is proven,
    each turn's image is ``held`` from its choice until its container is removed, each
    container has at most ``memory_mb`` MB of memory when set, and is labelled as a run of the
    orbit ``orbit_id``."""

    runtime: HabitatRuntime
    identities: IdentityStates
    slices: BootstrapSlices
    bootstrap_image: str
    held: HeldImages = field(default_factory=HeldImages)
    memory_mb: int | None = DEFAULT_MEMORY_MB
    orbit_id: str = UNNAMED_ORBIT


@dataclass(frozen=True)
class ContainedTurn:
    """Turn ``turn_id`` of ``launch``'s agent, as launched on the host, to run in a container
    working in ``place``, on its role's ``runtime``, with the habitat ``record`` keeps now,
    ``None`` if none is detected yet."""

    launch: AgentLaunch
    place: RunPlace
    turn_id: str
    runtime: str
    record: HabitatRecord | None


@dataclass(frozen=True)
class TurnSite:
    """Where turns' containers come from: ``containers``, the ``launcher`` of the turn's
    runtime, which says its home files, ``find_gateway``, which gives the route contained runs
    reach orbit and every other host by, and ``hold_memory``, which holds each container's
    memory limit from before it starts until it's removed, holding nothing by default."""

    containers: TurnContainers
    launcher: AgentLauncher
    find_gateway: Callable[[], Awaitable[GatewayRoute]]
    hold_memory: HoldMemory = hold_nothing


@asynccontextmanager
async def enter_turn_container(
    turn: ContainedTurn, site: TurnSite
) -> AsyncIterator[tuple[AgentLaunch, AgentContainer]]:
    """``turn``'s launch running in a fresh container from ``site``, and that container,
    removed on the way out, however the body ends, a failure to remove it recorded on the span
    current: from the image its role's run starts from, mounting its place's binds and its
    runtime's state for :data:`AGENT_IDENTITY`, its home files those its launcher gives, its
    launch reaching orbit at the gateway's URL, in its place's workdir, its variables the
    gateway route's and those keeping its runtime quiet, as :func:`build_turn_env` says; its
    image held from its choice until the container is removed, as it's chosen before the awaits
    that start it; its memory limited as ``site``'s containers say, that limit held at
    ``site``'s gate, waiting for it first, from before the container starts until it's
    removed.

    Raises :class:`TurnRefused` before the repository's habitat is proven, for a role that
    needs one; as the bootstrap slice's build, the identity's state, the gateway or the
    container's start fail, it raises as they do.
    """
    containers = site.containers
    image = await _choose_image(turn, containers)
    with containers.held.hold(image):
        root = await containers.identities.prepare(AGENT_IDENTITY, turn.runtime)
        route = await site.find_gateway()
        launch = replace(turn.launch, url=route.url)
        binds = (*turn.place.binds, *choose_state_binds(root, turn.runtime, AGENT_HOME))
        agent = launch.agent
        facts = TurnFacts(
            launch.workspace_id, agent.task_id, agent.role, turn.turn_id, containers.orbit_id
        )
        home_files = site.launcher.build_home_files(launch)
        env = build_turn_env(route.env, turn.runtime)
        parts = TurnSpecParts(image, binds, home_files, facts, containers.memory_mb, env)
        spec = build_turn_spec(parts)
        runtime = containers.runtime
        async with site.hold_memory(containers.memory_mb):
            container_id = await _start(runtime, spec)
            try:
                place = ContainerPlace(container_id, turn.place.workdir)
                container = AgentContainer(container_id=container_id, digest=image)
                yield replace(launch, place=place), container
            finally:
                await clean_up(runtime.stop(container_id))


async def _choose_image(turn: ContainedTurn, containers: TurnContainers) -> str:
    """The image ``turn`` starts from, as :func:`choose_run_start` says, the bootstrap slice
    built if it's that. Raises :class:`TurnRefused` when the run is refused."""
    start = choose_run_start(turn.launch.agent.role, turn.record)
    if isinstance(start, HabitatNotReady):
        raise TurnRefused(word_work_refusal(HABITAT_NOT_READY))
    if isinstance(start, BootstrapRun):
        return await containers.slices.find_slice(containers.bootstrap_image)
    return start


async def _start(runtime: HabitatRuntime, spec: ContainerSpec) -> str:
    """The id of the container ``runtime`` starts from ``spec``; cancelled meanwhile, it waits
    for the start to end and removes the container started, so none is left behind."""
    starting = asyncio.ensure_future(runtime.start(spec))
    try:
        return (await shielded(starting)).container_id
    except asyncio.CancelledError:
        if not starting.cancelled() and starting.exception() is None:
            await clean_up(runtime.stop(starting.result().container_id))
        raise
