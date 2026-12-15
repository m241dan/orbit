"""Each agent turn in a fresh container of its own while habitats are enabled: from the image its
role's run starts from, as the mapped user, with its checkout, the mirror, its runtime's state and
its home files, on the workspace's run network, reaching orbit through the gateway, and removed
once the turn ends, however it ends, its memory limit held at the gate on containers' limits
meanwhile, a turn waiting there while the limits held leave too little."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.lane_runner import run_in_role_workspace
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import (
    ContainerPlace,
    MakeUploads,
    StartedContainer,
)
from orbit.agent.application.role_workspace import enter_snapshot_place, place_for
from orbit.agent.application.run_mounts import RunMounts, RunPlace
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.containers import (
    STARTED_BY_LABEL,
    UNNAMED_ORBIT,
    BindMount,
    ContainerSpec,
    RunNetwork,
    label_run,
    name_orbit,
)
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.mounts import (
    AGENT_HOME,
    AGENT_IDENTITY,
    NO_CHECKOUT_WORKDIR,
    UPLOADS_TARGET,
    choose_state_binds,
)
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL, TURN_LABEL
from orbit.agent.domain.uploads import AttachedPath
from orbit.agent.external.file_uploads import make_uploads
from orbit.protocol import (
    PLANNER,
    REVIEWER,
    AgentContainer,
    Event,
    Settings,
    TaskSpec,
    TurnEndReason,
    TurnStarted,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from orbit.tracing import SpanEventName, use_span
from tests.agent_fakes import (
    ROLES,
    Call,
    FakeTree,
    PortedHost,
    ScriptedLauncher,
    agents_for,
    chats,
    claims_done,
)
from tests.habitat_fakes import (
    CHECKOUTS,
    GATEWAY_URL,
    HOMES,
    SLICE_ID,
    EventSpan,
    FakeBuildRuntime,
    FakeCheckouts,
    FakeIdentityStates,
)
from tests.scanner_fakes import FakeContainerScanner
from tests.waiting import eventually

WORKSPACE = "ws1"
MIRROR = "/state/mirrors/ws1.git"
BOOTSTRAP_IMAGE = "localhost/orbit-bootstrap:latest"
TOOLS_IMAGE = "localhost/orbit-tools:latest"
DIGEST = "sha256:proven"
NONE = start_habitat(WORKSPACE, HabitatOrigin("repository", "Dockerfile", None), ())
"""A habitat never built."""
PROVEN = replace(NONE, state="proven", slice_digest=DIGEST)
CODER_BIND = BindMount(FakeTree.path, FakeTree.path, "writable")
MIRROR_BIND = BindMount(MIRROR, MIRROR, "read-only")


class GatedStartRuntime(FakeBuildRuntime):
    """A build runtime whose starts wait for :attr:`gate`, :attr:`starting` set once one does."""

    def __init__(self, start_failure: str | None = None) -> None:
        super().__init__(start_failure=start_failure)
        self.gate = asyncio.Event()
        self.starting = asyncio.Event()

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        self.starting.set()
        await self.gate.wait()
        return await super().start(spec)


class UnstoppableRuntime(FakeBuildRuntime):
    """A build runtime whose stops fail with :data:`STOP_FAILURE`, recording in
    :attr:`asked_to_stop` each container it was asked to stop."""

    def __init__(self) -> None:
        super().__init__(stop_failure=STOP_FAILURE)
        self.asked_to_stop: list[str] = []

    async def stop(self, container_id: str) -> None:
        self.asked_to_stop.append(container_id)
        await super().stop(container_id)


STOP_FAILURE = "podman stop timed out"
"""What a stop of :class:`UnstoppableRuntime`'s fails with."""


async def no_uploads() -> str | None:
    """No uploads folder."""
    return None


@dataclass
class Contained:
    """A desk running turns in containers of ``runtime``, its agents played by ``launcher``,
    their checkouts made by ``checkouts``, their states kept by ``identities``, and what it
    published, ``events``."""

    desk: AgentDesk
    runtime: FakeBuildRuntime
    launcher: ScriptedLauncher
    checkouts: FakeCheckouts
    identities: FakeIdentityStates
    tree: FakeTree
    events: list[Event]

    @property
    def specs(self) -> list[ContainerSpec]:
        """The specs of the containers started, in order."""
        return [spec for _, spec in self.runtime.started]


def make_contained(
    *scripts: Callable[[Call], Awaitable[TurnEndReason]],
    record: HabitatRecord | None = PROVEN,
    runtime: FakeBuildRuntime | None = None,
    uploads: MakeUploads = no_uploads,
    roles: Mapping[str, Role] = ROLES,
) -> Contained:
    """A desk whose agents play ``scripts``, running each turn in a container of ``runtime``,
    a new :class:`FakeBuildRuntime` unless given, with the habitat ``record``, its mounts finding
    the uploads folder with ``uploads``, and its ``roles``, :data:`ROLES` unless given."""
    built = runtime or FakeBuildRuntime()
    checkouts = FakeCheckouts()
    identities = FakeIdentityStates()
    slices = BootstrapSlices(built, TOOLS_IMAGE, {})
    tree = FakeTree()
    agents, launcher = agents_for(
        *scripts,
        host=PortedHost(),
        tree=tree,
        roles=roles,
        mounts=RunMounts(WORKSPACE, checkouts, MIRROR, uploads),
        gateway=GatewayLink(built, "orbit", WORKSPACE),
        containers=TurnContainers(built, identities, slices, BOOTSTRAP_IMAGE),
    )
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    desk = AgentDesk(agents, publish, workspace_id=WORKSPACE)
    desk.habitat_record = lambda: record
    return Contained(desk, built, launcher, checkouts, identities, tree, events)


def queue(contained: Contained, role: str | None = None) -> tuple[Tasks, str]:
    """The tasks of ``contained``'s session, holding a task in ``role``, the coder's unless
    given, and its id."""
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    spec = TaskSpec(prompt="Add a flag.") if role is None else TaskSpec(prompt="Look.", role=role)
    return tasks, tasks.board.add(spec)


async def test_a_coder_turn_runs_in_a_container_of_the_proven_slice() -> None:
    contained = make_contained(claims_done)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    [spec] = contained.specs
    assert (spec.image, spec.identity, spec.network) == (DIGEST, "mapped", RunNetwork(WORKSPACE))
    assert spec.binds == (CODER_BIND, MIRROR_BIND, *choose_state_binds(HOMES, CLAUDE, AGENT_HOME))
    assert spec.labels[TASK_LABEL] == task_id
    assert (spec.labels[ROLE_LABEL], spec.labels[TURN_LABEL]) == ("coder", "agent-1")
    assert spec.home_files == {".fake/settings.json": f'{{"url": "{GATEWAY_URL}"}}\n'}
    assert contained.identities.prepared == [(AGENT_IDENTITY, CLAUDE)]


async def test_a_coder_turns_container_has_4096_mb_unless_its_containers_say_otherwise() -> None:
    contained = make_contained(claims_done, claims_done)
    containers = contained.desk.agents.containers
    assert containers is not None
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    contained.desk.agents = replace(
        contained.desk.agents, containers=replace(containers, memory_mb=None)
    )
    await run_in_role_workspace(task_id, tasks, contained.desk)

    assert [spec.memory_mb for spec in contained.specs] == [4096, None]


async def test_a_coder_turn_reaches_orbit_through_the_gateway_from_its_container() -> None:
    contained = make_contained(claims_done)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    [launch] = contained.launcher.launches
    assert launch.place == ContainerPlace("container-1", FakeTree.path)
    assert (launch.url, launch.cwd) == (GATEWAY_URL, FakeTree.path)
    assert contained.runtime.gateways == [GatewayTarget("orbit", 8123, WORKSPACE)]


async def test_a_claude_turns_container_goes_through_the_proxy_kept_quiet() -> None:
    contained = make_contained(claims_done)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    [spec] = contained.specs
    proxy = "http://orbit-gateway-fake:3128"
    assert dict(spec.env) == {
        "HTTPS_PROXY": proxy,
        "HTTP_PROXY": proxy,
        "NO_PROXY": "orbit-gateway-fake",
        "https_proxy": proxy,
        "http_proxy": proxy,
        "no_proxy": "orbit-gateway-fake",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
        "HOME": AGENT_HOME,
    }
    assert spec.network == RunNetwork(WORKSPACE)


async def test_a_coder_turns_container_is_removed_once_it_ends() -> None:
    contained = make_contained(claims_done)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    assert contained.runtime.stopped == ["container-1"]


async def test_a_coder_turns_start_names_its_container() -> None:
    contained = make_contained(claims_done)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    [started] = [event for event in contained.events if isinstance(event, TurnStarted)]
    assert started.container == AgentContainer(container_id="container-1", digest=DIGEST)


async def test_a_running_agent_shows_its_container_while_its_turn_runs() -> None:
    seen: list[AgentContainer | None] = []
    contained = make_contained()

    async def looks(call: Call) -> TurnEndReason:
        seen.extend(agent.container for agent in contained.desk.running)
        return await claims_done(call)

    contained.launcher.scripts.append(looks)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    assert seen == [AgentContainer(container_id="container-1", digest=DIGEST)]
    assert contained.desk.running == ()


async def test_a_turn_holds_its_slice_while_it_runs_and_releases_it_after() -> None:
    held: list[frozenset[str]] = []
    contained = make_contained()
    containers = contained.desk.agents.containers
    assert containers is not None

    async def looks(call: Call) -> TurnEndReason:
        held.append(containers.held.held)
        return await claims_done(call)

    contained.launcher.scripts.append(looks)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    assert held == [{DIGEST}]
    assert containers.held.held == frozenset()


async def test_a_coder_turn_has_check_reuse_scan_its_container() -> None:
    scanner = FakeContainerScanner(*[frozenset()] * 4)
    contained = make_contained(claims_done)
    agents = replace(contained.desk.agents, container_scanner=scanner)
    desk = AgentDesk(agents, contained.desk.publish, workspace_id=WORKSPACE)
    desk.habitat_record = lambda: PROVEN
    tasks = Tasks(TaskBoard(), desk.publish)
    task_id = tasks.board.add(TaskSpec(prompt="Add a flag."))
    await run_in_role_workspace(task_id, tasks, desk)
    assert scanner.containers == ["container-1"]


async def test_a_turn_whose_container_wont_stop_keeps_its_outcome() -> None:
    runtime = UnstoppableRuntime()
    contained = make_contained(claims_done, runtime=runtime)
    tasks, task_id = queue(contained)
    with use_span(EventSpan("task")) as span:
        outcome = await run_in_role_workspace(task_id, tasks, contained.desk)
    assert outcome.status == "completed"
    assert runtime.asked_to_stop == ["container-1"]
    assert span.events == [(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": STOP_FAILURE})]


async def test_a_failing_turns_container_is_removed() -> None:
    async def crashes(call: Call) -> TurnEndReason:
        await call("get_task")
        raise RuntimeError("The agent crashed.")

    contained = make_contained(crashes)
    tasks, task_id = queue(contained)
    outcome = await run_in_role_workspace(task_id, tasks, contained.desk)
    assert outcome.status == "error"
    assert contained.runtime.stopped == ["container-1"]


async def test_a_cancelled_turns_container_is_removed() -> None:
    fetched = asyncio.Event()

    async def works_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    contained = make_contained(works_forever)
    tasks, task_id = queue(contained)
    running = asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
    await asyncio.wait_for(fetched.wait(), 5)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert contained.runtime.stopped == ["container-1"]


async def test_a_review_cancelled_mid_turn_leaves_no_run_container() -> None:
    fetched = asyncio.Event()

    async def reviews_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    contained = make_contained()
    contained.launcher.reviewers.append(reviews_forever)
    tasks, task_id = queue(contained, REVIEWER)
    running = asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
    await asyncio.wait_for(fetched.wait(), 5)
    run_labels = label_run(UNNAMED_ORBIT)
    assert [info.id for info in await contained.runtime.list_containers(run_labels)] == [
        "container-1"
    ]
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert await contained.runtime.list_containers(run_labels) == []


async def test_a_chats_live_turn_container_outlives_a_serve_starting_on_the_same_runner() -> None:
    fetched = asyncio.Event()

    async def works_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    chat = make_contained(works_forever)
    agents = chat.desk.agents
    assert agents.containers is not None
    chat_containers = replace(agents.containers, orbit_id=name_orbit("chat", "/state"))
    chat.desk.agents = replace(agents, containers=chat_containers)
    tasks, task_id = queue(chat)
    running = asyncio.create_task(run_in_role_workspace(task_id, tasks, chat.desk))
    await asyncio.wait_for(fetched.wait(), 5)
    serve_id = name_orbit("serve", "/other-state")
    parts = PlaneParts(prune_containers=chat.runtime.prune, orbit_id=serve_id)

    await ControlPlane([], parts=parts).start()

    assert chat.runtime.prunes == [label_run(serve_id)]
    assert chat.runtime.running == ["container-1"]
    [spec] = chat.specs
    assert spec.labels[STARTED_BY_LABEL] == name_orbit("chat", "/state")
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running


async def test_a_cancelled_turn_whose_container_wont_stop_is_still_cancelled() -> None:
    fetched = asyncio.Event()

    async def works_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    runtime = UnstoppableRuntime()
    contained = make_contained(works_forever, runtime=runtime)
    tasks, task_id = queue(contained)
    running = asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
    await asyncio.wait_for(fetched.wait(), 5)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert runtime.asked_to_stop == ["container-1"]


@pytest.mark.parametrize(("failure", "started"), [(None, ["container-1"]), ("refused", [])])
async def test_a_turn_cancelled_as_its_container_starts_leaves_none_running(
    failure: str | None, started: list[str]
) -> None:
    runtime = GatedStartRuntime(failure)
    contained = make_contained(claims_done, runtime=runtime)
    tasks, task_id = queue(contained)
    running = asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
    await asyncio.wait_for(runtime.starting.wait(), 5)
    running.cancel()
    await asyncio.sleep(0)
    runtime.gate.set()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert (runtime.stopped, runtime.running) == (started, [])


async def test_a_reviewers_checkout_is_bound_read_only() -> None:
    contained = make_contained()
    contained.launcher.reviewers.append(claims_done)
    tasks, task_id = queue(contained, REVIEWER)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    [spec] = contained.specs
    snapshot = f"{CHECKOUTS}/{WORKSPACE}/snapshot-1"
    assert spec.binds[:2] == (BindMount(snapshot, snapshot, "read-only"), MIRROR_BIND)


async def test_a_reviewer_of_commits_reviews_a_read_only_checkout_of_the_last() -> None:
    contained = make_contained()
    async with enter_snapshot_place(contained.desk, contained.tree, "c3") as place:
        snapshot = f"{CHECKOUTS}/{WORKSPACE}/snapshot-1"
        assert (place.root, place.binds[0]) == (
            snapshot,
            BindMount(snapshot, snapshot, "read-only"),
        )
    assert contained.checkouts.made == [(snapshot, "c3")]
    assert contained.checkouts.dropped == [snapshot]


async def test_a_coder_before_a_proven_habitat_is_refused_and_starts_nothing() -> None:
    contained = make_contained(claims_done, record=NONE)
    tasks, task_id = queue(contained)
    outcome = await run_in_role_workspace(task_id, tasks, contained.desk)
    assert (outcome.status, outcome.detail) == ("error", word_work_refusal(HABITAT_NOT_READY))
    assert contained.runtime.started == []


async def test_two_runs_of_a_task_run_in_two_containers_on_the_same_coder_checkout() -> None:
    contained = make_contained(claims_done, claims_done)
    tasks, task_id = queue(contained)
    for _ in range(2):
        await run_in_role_workspace(task_id, tasks, contained.desk)
    assert [name for name, _ in contained.runtime.started] == ["container-1", "container-2"]
    assert [spec.binds[0] for spec in contained.specs] == [CODER_BIND, CODER_BIND]
    assert contained.runtime.stopped == ["container-1", "container-2"]


async def run_again(task_id: str, tasks: Tasks, desk: AgentDesk) -> Outcome:
    """How task ``task_id`` of ``tasks``' rerun through a new agent of ``desk``'s ended, in the
    coder's checkout kept as its last run left it, as a coder's next turn runs."""
    run = AgentRun(task_id, tasks, None, desk).run
    async with place_for("worktree", desk, keep=True) as place:
        return await run(None, place.root, place=place)


async def test_a_coders_second_turn_runs_in_a_new_container_on_the_checkout_its_first_left() -> (
    None
):
    contained = make_contained(claims_done, claims_done)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    await run_again(task_id, tasks, contained.desk)
    assert [name for name, _ in contained.runtime.started] == ["container-1", "container-2"]
    assert [spec.binds[0] for spec in contained.specs] == [CODER_BIND, CODER_BIND]
    assert contained.tree.prepared == [False, True]
    assert contained.runtime.running == []


def plan_with(contained: Contained, turns: int) -> PlannerChat:
    """The planner's chat on ``contained``'s desk, playing ``turns`` turns."""
    contained.launcher.planner_turns = [chats] * turns
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    return PlannerChat(contained.desk, tasks, lambda: ())


async def test_the_planner_of_an_unbuilt_habitat_runs_in_the_bootstrap_slice_with_uploads(
    tmp_path: Path,
) -> None:
    contained = make_contained(record=NONE, uploads=lambda: make_uploads(str(tmp_path)))
    chat = plan_with(contained, 1)
    assert await chat.answer("Plan it.", Settings()) == "completed"
    [spec] = contained.specs
    assert spec.image == SLICE_ID
    assert [asked.habitat_image for asked in contained.runtime.slices] == [BOOTSTRAP_IMAGE]
    uploads = str(tmp_path / ".orbit" / "uploads")
    assert BindMount(uploads, UPLOADS_TARGET, "read-only") in spec.binds
    assert contained.runtime.stopped == ["container-1"]


async def test_a_planner_turns_start_names_its_container_while_it_runs() -> None:
    contained = make_contained()
    chat = plan_with(contained, 1)
    seen: list[AgentContainer | None] = []

    async def looks(call: Call) -> TurnEndReason:
        seen.extend(agent.container for agent in contained.desk.running)
        return "completed"

    contained.launcher.planner_turns = [looks]
    assert await chat.answer("Plan it.", Settings()) == "completed"
    [started] = [event for event in contained.events if isinstance(event, TurnStarted)]
    container = AgentContainer(container_id="container-1", digest=DIGEST)
    assert started.container == container
    assert seen == [container]
    assert all(agent.container is None for agent in contained.desk.running)


async def test_two_planner_turns_run_in_two_containers_of_one_checkout() -> None:
    contained = make_contained()
    chat = plan_with(contained, 2)
    for text in ("Hello.", "Plan it."):
        assert await chat.answer(text, Settings()) == "completed"
    checkout = f"{CHECKOUTS}/{WORKSPACE}/checkout-1"
    assert [spec.binds[0].source for spec in contained.specs] == [checkout, checkout]
    assert contained.runtime.stopped == ["container-1", "container-2"]
    assert [launch.place for launch in contained.launcher.launches] == [
        ContainerPlace("container-1", checkout),
        ContainerPlace("container-2", checkout),
    ]
    assert contained.desk.agents.roles[PLANNER].workspace == "checkout"


async def test_a_planner_working_in_none_writes_in_its_workroom_bound_at_work(
    tmp_path: Path,
) -> None:
    planner = ROLES[PLANNER].model_copy(update={"workspace": "none"})
    contained = make_contained(
        uploads=lambda: make_uploads(str(tmp_path)), roles={**ROLES, PLANNER: planner}
    )
    chat = plan_with(contained, 1)
    assert await chat.answer("Plan it.", Settings()) == "completed"
    [spec] = contained.specs
    uploads = str(tmp_path / ".orbit" / "uploads")
    assert spec.binds[:2] == (
        BindMount("/state/checkouts/ws1/workroom-1", NO_CHECKOUT_WORKDIR, "writable"),
        BindMount(uploads, UPLOADS_TARGET, "read-only"),
    )
    assert contained.launcher.launches[-1].place == ContainerPlace(
        "container-1", NO_CHECKOUT_WORKDIR
    )


async def test_a_planner_turn_names_its_files_where_its_container_reads_them(
    tmp_path: Path,
) -> None:
    contained = make_contained(uploads=lambda: make_uploads(str(tmp_path)))
    chat = plan_with(contained, 1)
    spec = tmp_path / ".orbit" / "uploads" / "2026-12-14-spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("# Spec")
    attached = (AttachedPath(".orbit/uploads/2026-12-14-spec.md", "text"),)
    await chat.answer("Plan from it.", Settings(), attached=attached)
    prompt = contained.launcher.launches[-1].prompt
    assert f"{UPLOADS_TARGET}/2026-12-14-spec.md" in prompt.splitlines()[0]


def test_a_desk_with_containers_runs_a_turn_with_a_place_contained() -> None:
    place = RunPlace(FakeTree.path, FakeTree.path, ())
    assert make_contained().desk.is_turn_contained(place)


def test_a_desk_with_containers_runs_a_turn_without_a_place_on_the_host() -> None:
    assert not make_contained().desk.is_turn_contained(None)


def test_a_desk_without_containers_runs_a_turn_with_a_place_on_the_host() -> None:
    agents, _ = agents_for()
    place = RunPlace(FakeTree.path, FakeTree.path, ())
    assert not AgentDesk(agents, make_contained().desk.publish).is_turn_contained(place)


async def test_a_planner_turn_told_the_uploads_target_is_turn_contained(tmp_path: Path) -> None:
    contained = make_contained(uploads=lambda: make_uploads(str(tmp_path)))
    chat = plan_with(contained, 1)
    await chat.answer("Plan from it.", Settings(), attached=(AttachedPath("x.md", "text"),))
    launch = contained.launcher.launches[-1]
    assert UPLOADS_TARGET in launch.prompt.splitlines()[0]
    assert launch.place == ContainerPlace("container-1", f"{CHECKOUTS}/{WORKSPACE}/checkout-1")


async def test_a_desk_given_no_habitat_record_refuses_a_coder_as_before_detection() -> None:
    contained = make_contained(claims_done)
    desk = AgentDesk(contained.desk.agents, contained.desk.publish, workspace_id=WORKSPACE)
    tasks = Tasks(TaskBoard(), desk.publish)
    task_id = tasks.board.add(TaskSpec(prompt="Add a flag."))
    outcome = await run_in_role_workspace(task_id, tasks, desk)
    assert outcome.detail == word_work_refusal(HABITAT_NOT_READY)
    assert contained.runtime.started == []


class HeldTurns:
    """Agents' turns that each wait for the gate they add to :attr:`gates`, in the order they
    start, before claiming their task done."""

    def __init__(self) -> None:
        self.gates: list[asyncio.Event] = []

    async def play(self, call: Call) -> TurnEndReason:
        gate = asyncio.Event()
        self.gates.append(gate)
        await gate.wait()
        return await claims_done(call)


def gated_memory(contained: Contained, capacity: int = 8192) -> ContainerMemory:
    """The gate on ``contained``'s containers' limits, its runtime giving ``capacity`` MB."""
    contained.runtime.memory_capacity = capacity
    memory = ContainerMemory(contained.runtime.find_capacity)
    contained.desk.container_memory = lambda: memory
    return memory


async def test_a_third_turn_waits_for_memory_until_the_first_container_is_removed() -> None:
    held = HeldTurns()
    contained = make_contained(held.play, held.play, held.play)
    memory = gated_memory(contained)
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    task_ids = [tasks.board.add(TaskSpec(prompt=f"Task {number}.")) for number in range(3)]
    runs = [
        asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
        for task_id in task_ids
    ]
    await eventually(lambda: len(held.gates) == 2 and memory.find_waits(WORKSPACE, "") != ())
    [wait] = memory.find_waits(WORKSPACE, "")

    assert wait.free == 0
    assert wait.needed == convert_megabytes(4096)
    assert len(contained.runtime.started) == 2
    held.gates[0].set()
    await eventually(lambda: len(held.gates) == 3)
    assert contained.runtime.stopped == ["container-1"]
    assert memory.find_waits(WORKSPACE, "") == ()
    for gate in held.gates:
        gate.set()
    await asyncio.wait_for(asyncio.gather(*runs), 5)
    assert len(contained.runtime.stopped) == 3


async def test_a_turn_without_a_memory_limit_never_waits_for_memory() -> None:
    held = HeldTurns()
    contained = make_contained(held.play, held.play, held.play)
    containers = contained.desk.agents.containers
    assert containers is not None
    contained.desk.agents = replace(
        contained.desk.agents, containers=replace(containers, memory_mb=None)
    )
    memory = gated_memory(contained, capacity=1024)
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    task_ids = [tasks.board.add(TaskSpec(prompt=f"Task {number}.")) for number in range(3)]
    runs = [
        asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
        for task_id in task_ids
    ]
    await eventually(lambda: len(held.gates) == 3)

    assert memory.find_waits(WORKSPACE, "") == ()
    for gate in held.gates:
        gate.set()
    await asyncio.wait_for(asyncio.gather(*runs), 5)
