"""Runs in habitats end to end: Orbit's backend in this process, with its state under the
scratch, and a runner of its own serving the test Podman, its gateway relaying
MCP to this process, run a stand-in ``claude`` (``tests/contained_claude.py``) in each turn's
container. These start user-namespaced containers, so they run only when asked for, as
``tests/real_podman.py`` says, and need the test Podman's containers to reach this process by
:data:`UPSTREAM_HOST`, which ``ORBIT_TEST_UPSTREAM_HOST`` names; they skip without it."""

import asyncio
import json
import os
import random
import subprocess
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager
from dataclasses import dataclass, field
from ipaddress import IPv4Network
from itertools import accumulate
from pathlib import Path
from typing import Any

import pytest

import tests.contained_claude
from orbit.agent import ControlPlane, SqliteStore, StorageSettings
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.ports import ContainerInfo
from orbit.agent.domain.containers import BuildSpec
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.runner_networks import (
    GatewaySettings,
    name_egress_network,
    name_run_network,
)
from orbit.agent.domain.turn_specs import TASK_LABEL
from orbit.agent.external.podman_runner import OutputStream, PodmanRunner, RunnerSettings
from orbit.agent.external.runner_client import RunnerClient
from orbit.cli.backend import Backend, UserConfig
from orbit.protocol import (
    CODER,
    NOT_CONFIGURED,
    PLANNER,
    AddTask,
    AddWorkspace,
    AgentContainer,
    AgentStarted,
    AssistantMessage,
    Attach,
    Catalog,
    Command,
    CommandAccepted,
    CommandRefused,
    Event,
    HabitatChanged,
    RunTasks,
    SendMessage,
    TaskMerged,
    TaskSpec,
    TurnFinished,
    TurnStarted,
    VerificationStarted,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from orbit.tui.view.agents import AgentRow, track_agents
from tests.connection_helpers import say
from tests.gateway_images import PYTHON, write_gateway_context
from tests.git_repo import commit_file, git, init_repo
from tests.plane_fakes import welcomed
from tests.real_podman import (
    TEST_LABEL,
    PodmanRun,
    build_env,
    find_upstream_host,
    needs_podman_userns,
    needs_upstream,
    remove_images,
)
from tests.runner_sockets import served
from tests.serving import serving
from tests.waiting import eventually_awaited

OWNER_ID = 0
"""The id the tests' own user has as the test Podman sees it, as in
``tests/test_podman_userns_real.py``."""

UPSTREAM_HOST = find_upstream_host(os.environ) or "orbit"
"""The name the test Podman's containers reach this process by: the development stack's
``orbit`` service, which ``podman-test`` shares the ``edge`` network with."""

BUILD_WAIT = 900
"""Seconds a habitat has, at most, to be built and proven, its base image pulled first."""

WAIT = 600
"""Seconds anything else the tests wait for has, at most, to happen."""

pytestmark = [
    pytest.mark.podman,
    pytest.mark.podman_userns,
    needs_podman_userns,
    needs_upstream,
    pytest.mark.timeout(BUILD_WAIT + 2 * WAIT),
]

CHECK_PAUSE = 5
"""Seconds the task check takes, so a test sees its container while it runs."""

FLAGS = Backend(None, None, None, review=True, usage=False, new=False, name=None)
"""The backend ``orbit serve`` would run: landed work reviewed."""

CONFIG = f"""\
[setup]
command = ["sh", "-c", "echo ready > made.txt"]

[[verification.steps]]
name = "Reads setup"
command = ["sh", "-c", "grep -q ready made.txt && sleep {CHECK_PAUSE}"]

[triggers.startup-check]
enabled = false
"""
"""The project config of the repository with a habitat: a setup, one task check reading what it
made, slow enough to be seen, and no check at startup, so the only checks run are the habitat's
proof and the task's."""

WROTE = tests.contained_claude.WROTE


@pytest.fixture(autouse=True)
def real_runner_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have orbit reach its runner through the real client, not the stand-in every other test
    gives the CLI."""
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", RunnerClient)


@dataclass
class Viewer:
    """A frontend's ``connection`` to the control plane, with every ``event`` it has read."""

    connection: SessionConnection
    events: list[Event] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._stream = self.connection.events()

    async def until(self, done: Callable[[Event], bool], wait: float = WAIT) -> Event:
        """The first event read, before or now, that's ``done``, read within ``wait`` seconds."""
        found = next((event for event in self.events if done(event)), None)
        async with asyncio.timeout(wait):
            while found is None:
                event = (await anext(self._stream)).payload
                self.events.append(event)
                found = event if done(event) else None
        return found

    async def answer(self, command_id: str, command: Command) -> Event:
        """The outcome of ``command``, sent as ``command_id``."""
        await say(self.connection, command_id, command)
        return await self.until(
            lambda event: (
                isinstance(event, CommandAccepted | CommandRefused)
                and event.command_id == command_id
            )
        )


@dataclass
class Leftovers:
    """What a test's runner, whose id is ``runner_id``, leaves to clean up: the ``images`` built
    and the ``workspaces`` served, whose habitats' images and run networks go too."""

    runner_id: str
    images: list[str] = field(default_factory=list)
    workspaces: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Rig:
    """Orbit's ``plane``, serving, the ``client`` of its runner, and what
    it leaves, ``leftovers``."""

    plane: ControlPlane
    client: RunnerClient
    leftovers: Leftovers


async def discard_output(stream: OutputStream, chunk: bytes) -> None:
    """Drop a chunk of a build's output."""


def write_tools_context(context: Path, hidden: Sequence[Path]) -> None:
    """Lay out in ``context`` the tools image whose ``claude`` is the stand-in, looking for
    ``hidden`` from inside its run's container."""
    context.mkdir()
    stand_in = Path(tests.contained_claude.__file__).read_text()
    (context / "claude").write_text("#!/usr/local/bin/python\n" + stand_in)
    (context / "claude").chmod(0o755)
    (context / "claude-probe.json").write_text(json.dumps([str(path) for path in hidden]))
    (context / "Dockerfile").write_text(
        "FROM scratch\nCOPY claude claude-probe.json /opt/orbit-tools/bin/\n"
    )


async def build_image(builder: PodmanRunner, context: Path, dockerfile: str, run_id: str) -> str:
    """The id of the image ``builder`` builds from ``dockerfile`` in ``context``."""
    spec = BuildSpec(str(context), dockerfile, None, {TEST_LABEL: run_id})
    return await builder.build(spec, discard_output)


def podman(run: PodmanRun, *arguments: str) -> None:
    """Run the test Podman with ``arguments``, ignoring how it ends, as for cleaning up."""
    subprocess.run(
        [*run.podman, *arguments], env=build_env(run.home), capture_output=True, timeout=120
    )


async def clean_up(leftovers: Leftovers, run: PodmanRun, podman_runner: PodmanRunner) -> None:
    """Remove what ``podman_runner`` left: its containers, then its networks and the images
    built, each removed though an earlier removal fails."""
    runner_id = leftovers.runner_id
    networks = [name_run_network(runner_id, workspace) for workspace in leftovers.workspaces]
    try:
        await podman_runner.remove_leftovers()
    finally:
        for network in (*networks, name_egress_network(runner_id)):
            podman(run, "network", "rm", "--force", network)
        try:
            for workspace_id in leftovers.workspaces:
                leftovers.images += await podman_runner.remove_images(workspace_id, ())
        finally:
            remove_images(run, leftovers.images)


@asynccontextmanager
async def contained(run: PodmanRun, scratch: Path, hidden: Sequence[Path]) -> AsyncIterator[Rig]:
    """Orbit's control plane, its state and config under ``scratch``, its
    runner serving ``run`` with ``scratch`` as its one root, its runs' stand-in looking for
    ``hidden``; whatever it started and built is removed when the block ends."""
    write_tools_context(scratch / "tools", hidden)
    write_gateway_context(scratch / "gateway")
    runner_id = f"test{uuid.uuid4().hex[:12]}"
    builder = PodmanRunner(run.podman, runner_id, [str(scratch)])
    tools = await build_image(builder, scratch / "tools", "Dockerfile", run.run_id)
    gateway = await build_image(builder, scratch / "gateway", "Containerfile", run.run_id)
    pool = IPv4Network(f"10.{random.randrange(214, 250)}.0.0/16")
    settings = GatewaySettings(gateway, pool)
    podman_runner = PodmanRunner(
        run.podman, runner_id, [str(scratch)], RunnerSettings(OWNER_ID, settings)
    )
    socket_path = scratch / "r.sock"
    habitats = HabitatSettings(
        runner=f"unix://{socket_path}",
        tools_image=tools,
        bootstrap_image=PYTHON,
        mcp_listen="0.0.0.0",
        mcp_upstream_host=UPSTREAM_HOST,
    )
    (scratch / "config").mkdir()
    user = UserConfig(scratch / "config", StorageSettings(), habitats)
    client = RunnerClient(socket_path)
    leftovers = Leftovers(runner_id, [tools, gateway])
    async with AsyncExitStack() as cleanup:
        cleanup.push_async_callback(clean_up, leftovers, run, podman_runner)
        await cleanup.enter_async_context(served(socket_path, podman_runner))
        store = await SqliteStore.open(scratch / "state")
        cleanup.push_async_callback(store.close)
        stack = cleanup.enter_context(ExitStack())
        plane = serving(stack, store, scratch / "clones", FLAGS, user)
        cleanup.push_async_callback(plane.close)
        yield Rig(plane, client, leftovers)


async def view(rig: Rig, repository: Path) -> Viewer:
    """A frontend attached to the repository at ``repository``, added to ``rig``'s orbit."""
    viewer = Viewer(await welcomed(rig.plane))
    assert await viewer.answer("add", AddWorkspace(path=str(repository))) == CommandAccepted(
        command_id="add"
    )
    catalog = await viewer.until(lambda event: is_listed(event, repository))
    assert isinstance(catalog, Catalog)
    [entry] = [entry for entry in catalog.workspaces if entry.path == str(repository)]
    rig.leftovers.workspaces.append(entry.id)
    [session] = [session for session in entry.sessions if session.active]
    attach = Attach(workspace=entry.id, session=session.id)
    assert await viewer.answer("attach", attach) == CommandAccepted(command_id="attach")
    return viewer


def is_listed(event: Event, repository: Path) -> bool:
    """Whether ``event`` is a catalog listing the workspace at ``repository``."""
    return isinstance(event, Catalog) and any(
        entry.path == str(repository) for entry in event.workspaces
    )


def write_habitat_repository(root: Path) -> Path:
    """A repository at ``root`` with a Dockerfile from :data:`PYTHON`, a setup and one task
    check, ignoring what the setup makes."""
    init_repo(root)
    (root / ".orbit").mkdir()
    (root / ".orbit" / "config.toml").write_text(CONFIG)
    (root / ".gitignore").write_text("made.txt\n")
    (root / "Dockerfile").write_text(f"FROM {PYTHON}\n")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "Add the habitat")
    return root


def is_started(event: Event, role: str) -> bool:
    """Whether ``event`` starts an agent in ``role``."""
    return isinstance(event, AgentStarted) and event.role == role


def is_finished(event: Event, agent_id: str) -> bool:
    """Whether ``event`` ends a turn of agent ``agent_id``."""
    return isinstance(event, TurnFinished) and event.agent_id == agent_id


def read_probe(events: Sequence[Event], agent_id: str) -> dict[str, Any]:
    """What agent ``agent_id``'s stand-in saw from inside its container."""
    [text] = [
        event.text.removeprefix("probe: ")
        for event in events
        if isinstance(event, AssistantMessage)
        and event.agent_id == agent_id
        and event.text.startswith("probe: ")
    ]
    probe: dict[str, Any] = json.loads(text)
    return probe


def give_identity(directory: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give git a global identity, in a config file in ``directory``, as Orbit's user has one:
    the coder commits in a checkout of the mirror, which a repository's own identity doesn't
    reach, and :func:`~tests.real_podman.test_podman` gives the test a ``HOME`` without one."""
    config = directory / "gitconfig"
    config.write_text("[user]\n\tname = Orbit Test\n\temail = orbit-test@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))


def is_turn_start(event: Event, agent_id: str) -> bool:
    """Whether ``event`` starts a turn of agent ``agent_id``."""
    return isinstance(event, TurnStarted) and event.agent_id == agent_id


def find_shown(rows: tuple[AgentRow, ...], agent_id: str) -> AgentContainer | None:
    """The container the agents pane's ``rows`` show agent ``agent_id`` running in, if any."""
    return next((row.container for row in rows if row.agent_id == agent_id), None)


def find_container(events: Sequence[Event], agent_id: str) -> AgentContainer:
    """The container the agents pane shows agent ``agent_id`` running in, as its turn starts."""
    no_rows: tuple[AgentRow, ...] = ()
    panes = list(accumulate(events, track_agents, initial=no_rows))[1:]
    [container] = [
        find_shown(rows, agent_id)
        for event, rows in zip(events, panes, strict=True)
        if is_turn_start(event, agent_id)
    ]
    assert container is not None
    return container


def is_from(container: ContainerInfo, digest: str) -> bool:
    """Whether ``container`` was started from the image ``digest``."""
    image, wanted = (name.removeprefix("sha256:") for name in (container.image, digest))
    return image.startswith(wanted) or wanted.startswith(image)


async def find_verifying(client: RunnerClient, digest: str) -> ContainerInfo:
    """The container the runner started from the image ``digest`` for no turn, as a
    verification step's, once there's one."""
    found: list[ContainerInfo] = []

    async def started() -> bool:
        containers = await client.list_containers({})
        found[:] = [c for c in containers if is_from(c, digest) and TASK_LABEL not in c.labels]
        return bool(found)

    await eventually_awaited(started, timeout=CHECK_PAUSE * 6, poll=0.2)
    [verifying] = found
    return verifying


def assert_hidden(probe: dict[str, Any]) -> None:
    """Assert that ``probe``'s run saw none of the paths it looked for, and no ``orbit.db``."""
    assert probe["visible"] == []
    assert probe["databases"] == []


async def test_a_coders_task_runs_verifies_and_lands_from_containers_of_its_proven_habitat(
    test_podman: PodmanRun, scratch_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    give_identity(tmp_path, monkeypatch)
    repository = write_habitat_repository(scratch_dir / "repo")
    state, config = scratch_dir / "state", scratch_dir / "config"
    hidden = (state / "orbit.db", config, repository / ".git")
    async with contained(test_podman, scratch_dir, hidden) as rig:
        viewer = await view(rig, repository)

        proven = await viewer.until(
            lambda e: isinstance(e, HabitatChanged) and e.state in ("proven", "broken"), BUILD_WAIT
        )
        assert isinstance(proven, HabitatChanged)
        assert (proven.state, proven.failure) == ("proven", None)
        assert proven.digest is not None
        slice_digest = proven.digest

        task = AddTask(task=TaskSpec(prompt=f"Write {WROTE}."))
        assert await viewer.answer("task", task) == CommandAccepted(command_id="task")
        assert await viewer.answer("run", RunTasks()) == CommandAccepted(command_id="run")
        coder = await viewer.until(lambda e: is_started(e, CODER))
        assert isinstance(coder, AgentStarted)
        await viewer.until(
            lambda e: isinstance(e, VerificationStarted) and e.task_id == coder.task_id
        )
        verifying = await find_verifying(rig.client, slice_digest)
        await viewer.until(lambda e: is_finished(e, coder.agent_id))
        merged = await viewer.until(
            lambda e: isinstance(e, TaskMerged) and e.task_id == coder.task_id
        )
        reviewer = await viewer.until(lambda e: is_started(e, "fit-reviewer"))
        assert isinstance(reviewer, AgentStarted)
        await viewer.until(lambda e: is_finished(e, reviewer.agent_id))

        async def turn_gone() -> bool:
            return not await rig.client.list_containers({TASK_LABEL: coder.task_id})

        await eventually_awaited(turn_gone, timeout=60, poll=0.5)
        events = viewer.events

    container = find_container(events, coder.agent_id)
    probe = read_probe(events, coder.agent_id)
    reviewer_probe = read_probe(events, reviewer.agent_id)
    assert container.digest == slice_digest
    assert container.container_id.startswith(probe["host"])
    assert probe["uid"] == 1000
    assert_hidden(probe)
    assert_hidden(reviewer_probe)
    assert probe["writable"] is True
    assert reviewer_probe["writable"] is False
    assert verifying.id != container.container_id
    assert isinstance(merged, TaskMerged)
    assert merged.result in ("merged", "rebased")
    assert git(repository, "show", f"main:{WROTE}") == "written in the habitat"
    assert (Path(probe["cwd"]) / WROTE).stat().st_uid == os.getuid()


async def test_the_planner_of_a_repository_without_a_habitat_answers_and_a_coder_is_refused(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    repository = init_repo(scratch_dir / "plain")
    commit_file(repository, "README.md", "No habitat here.\n", "Start")
    state, config = scratch_dir / "state", scratch_dir / "config"
    hidden = (state / "orbit.db", config, repository / ".git")
    async with contained(test_podman, scratch_dir, hidden) as rig:
        viewer = await view(rig, repository)

        prompt = SendMessage(agent=PLANNER, text="Hello.")
        assert await viewer.answer("prompt", prompt) == CommandAccepted(command_id="prompt")
        planner = await viewer.until(lambda e: is_started(e, PLANNER))
        assert isinstance(planner, AgentStarted)
        finished = await viewer.until(lambda e: is_finished(e, planner.agent_id))
        container = find_container(viewer.events, planner.agent_id)
        rig.leftovers.images.append(container.digest)
        task = AddTask(task=TaskSpec(prompt=f"Write {WROTE}."))
        refusal = await viewer.answer("task", task)
        events = viewer.events

    assert isinstance(finished, TurnFinished)
    assert finished.reason == "completed"
    probe = read_probe(events, planner.agent_id)
    assert container.container_id.startswith(probe["host"])
    assert_hidden(probe)
    assert probe["writable"] is False
    assert refusal == CommandRefused(
        command_id="task", code=NOT_CONFIGURED, message=word_work_refusal(HABITAT_NOT_READY)
    )
