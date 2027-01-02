import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.check_slots import CheckSeat, CheckSlots
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.lane_runner import run_in_role_workspace
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import (
    ContainerPlace,
    IdentityStates,
    MakeUploads,
    Reply,
)
from orbit.agent.application.role_workspace import enter_review_place, place_for
from orbit.agent.application.run_mounts import RunMounts, RunPlace
from orbit.agent.application.run_site import RunSite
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
from orbit.agent.domain.memory import (
    NO_MEMORY,
    MemoryGate,
    MemoryRank,
    MemorySizes,
    convert_megabytes,
)
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.agent.domain.mounts import (
    AGENT_HOME,
    AGENT_IDENTITY,
    NO_CHECKOUT_WORKDIR,
    UPLOADS_TARGET,
    RunKey,
    choose_conversation_binds,
    choose_state_binds,
    find_conversation_root,
    find_run_conversation_root,
)
from orbit.agent.domain.proving import ProofAttachment
from orbit.agent.domain.repairs import RepairRequest
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.runtimes import CLAUDE, KIRO
from orbit.agent.domain.tools import choose_prover_job
from orbit.agent.domain.trees import NotTaken
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL, TURN_LABEL
from orbit.agent.domain.uploads import AttachedPath
from orbit.agent.external.file_uploads import make_uploads
from orbit.agent.external.identity_homes import IdentityHomes
from orbit.protocol import (
    APPEAL_ORIGIN,
    ARBITER,
    PLANNER,
    PROVER,
    REVIEW_ORIGIN,
    REVIEWER,
    SCENARIO_WRITER,
    AgentContainer,
    AgentStarted,
    Event,
    Settings,
    TaskSpec,
    TurnEndReason,
    TurnStarted,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from orbit.protocol.models import WorkspaceLevel
from orbit.tracing import AttributeKey, SpanEventName, use_span
from tests.agent_fakes import (
    ROLES,
    ROOMY_HABITAT,
    START,
    Call,
    FakeHost,
    FakeTree,
    ScriptedLauncher,
    SeenLine,
    agents_for,
    chats,
    claims_done,
    find_no_uploads,
    serve_workspace,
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
    GatedStartRuntime,
)
from tests.memory_fakes import POD_ROOM_GATE, SHARED_GATE, RankedMemory, as_pod, as_turn
from tests.scanner_fakes import FakeContainerScanner
from tests.waiting import eventually

WORKSPACE = "ws1"
MIRROR = "/state/mirrors/ws1.git"
BOOTSTRAP_IMAGE = "localhost/orbit-bootstrap:latest"
TOOLS_IMAGE = "localhost/orbit-tools:latest"
DIGEST = "sha256:proven"
NONE = start_habitat(WORKSPACE, HabitatOrigin("repository", "Dockerfile", None), ())
PROVEN = replace(NONE, state="proven", slice_digest=DIGEST)
CODER_BIND = BindMount(FakeTree.path, FakeTree.path, "writable")
MIRROR_BIND = BindMount(MIRROR, MIRROR, "read-only")


class UnstoppableRuntime(FakeBuildRuntime):
    def __init__(self) -> None:
        super().__init__(stop_failure=STOP_FAILURE)
        self.asked_to_stop: list[str] = []

    async def stop(self, container_id: str) -> None:
        self.asked_to_stop.append(container_id)
        await super().stop(container_id)


STOP_FAILURE = "podman stop timed out"


@dataclass
class Contained:
    desk: AgentDesk
    runtime: FakeBuildRuntime
    launcher: ScriptedLauncher
    checkouts: FakeCheckouts
    identities: FakeIdentityStates
    tree: FakeTree
    events: list[Event]

    @property
    def specs(self) -> list[ContainerSpec]:
        return [spec for _, spec in self.runtime.started]


def make_contained(
    *scripts: Callable[[Call], Awaitable[TurnEndReason]],
    record: HabitatRecord | None = PROVEN,
    runtime: FakeBuildRuntime | None = None,
    uploads: MakeUploads = find_no_uploads,
    roles: Mapping[str, Role] = ROLES,
) -> Contained:
    built = runtime or FakeBuildRuntime()
    checkouts = FakeCheckouts()
    states = FakeIdentityStates()
    slices = BootstrapSlices(built, TOOLS_IMAGE, {})
    tree = FakeTree()
    played, launcher = agents_for(
        *scripts,
        host=FakeHost(),
        tree=tree,
        roles=roles,
        mounts=RunMounts(WORKSPACE, checkouts, MIRROR, uploads),
        gateway=GatewayLink(built, "orbit", WORKSPACE),
        containers=TurnContainers(states, slices, BOOTSTRAP_IMAGE),
    )
    agents = replace(
        played, launchers={role.runtime: played.launchers[CLAUDE] for role in roles.values()}
    )
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    desk = AgentDesk(agents, publish, workspace=serve_workspace(WORKSPACE))
    desk.habitat_record = lambda: record
    desk.run_site = RunSite(built, addresses=RunAddresses())
    return Contained(desk, built, launcher, checkouts, states, tree, events)


def rehouse(contained: Contained, identities: IdentityStates) -> AgentDesk:
    agents = contained.desk.agents
    assert agents.containers is not None
    containers = replace(agents.containers, identities=identities)
    desk = AgentDesk(
        replace(agents, containers=containers),
        contained.desk.publish,
        workspace=serve_workspace(WORKSPACE),
    )
    desk.habitat_record = contained.desk.habitat_record
    desk.run_site = contained.desk.run_site
    return desk


def queue(contained: Contained, role: str | None = None) -> tuple[Tasks, str]:
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    spec = (
        TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))
        if role is None
        else TaskSpec(prompt="Look.", role=role)
    )
    return tasks, tasks.board.add(spec)


def queue_at(contained: Contained, level: WorkspaceLevel) -> tuple[Tasks, str]:
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    spec = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level=level))
    return tasks, tasks.board.add(spec)


SIZES = MemorySizes(
    pod=convert_megabytes(3000), agent=convert_megabytes(1500), reader=convert_megabytes(700)
)

UNLIMITED_SIZES = MemorySizes(pod=None, agent=None, reader=None)


async def test_a_coder_turn_runs_in_a_container_of_the_proven_slice() -> None:
    contained = make_contained(claims_done)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    [spec] = contained.specs
    assert (spec.image, spec.identity, spec.network) == (DIGEST, "mapped", RunNetwork(WORKSPACE))
    logins = choose_state_binds(HOMES, CLAUDE, AGENT_HOME)
    assert spec.binds == (CODER_BIND, MIRROR_BIND, *logins, *bind_run("agent-1", CLAUDE))
    assert spec.labels[TASK_LABEL] == task_id
    assert (spec.labels[ROLE_LABEL], spec.labels[TURN_LABEL]) == ("coder", "agent-1")
    assert spec.home_files == {".fake/settings.json": f'{{"url": "{GATEWAY_URL}"}}\n'}
    assert contained.identities.prepared == [(AGENT_IDENTITY, CLAUDE)]
    assert contained.identities.conversations == []


@pytest.mark.parametrize(
    ("level", "megabytes"), [("none", 700), ("read", 700), ("write", 1500), ("shell", 3000)]
)
async def test_a_turns_container_and_its_memory_hold_have_its_workspace_levels_size(
    level: WorkspaceLevel, megabytes: int
) -> None:
    contained = make_contained(claims_done)
    run_site = contained.desk.run_site
    assert run_site is not None
    contained.desk.run_site = replace(run_site, memory=SIZES)
    memory = RankedMemory()
    contained.desk.container_memory = lambda: memory
    tasks, task_id = queue_at(contained, level)

    await run_in_role_workspace(task_id, tasks, contained.desk)

    [spec] = contained.specs
    [(_, _, held, _)] = memory.holds
    assert spec.memory == held == convert_megabytes(megabytes)


async def test_a_readers_turn_without_a_reader_size_has_no_limit_and_holds_nothing() -> None:
    contained = make_contained(claims_done)
    run_site = contained.desk.run_site
    assert run_site is not None
    contained.desk.run_site = replace(run_site, memory=replace(SIZES, reader=None))
    memory = RankedMemory()
    contained.desk.container_memory = lambda: memory
    tasks, task_id = queue_at(contained, "read")

    await run_in_role_workspace(task_id, tasks, contained.desk)

    [spec] = contained.specs
    [(_, _, held, _)] = memory.holds
    assert spec.memory is None and held is None


async def test_a_turns_container_has_its_levels_default_size_on_a_default_run_site() -> None:
    contained = make_contained(claims_done, claims_done)
    for level in ("read", "shell"):
        tasks, task_id = queue_at(contained, level)
        await run_in_role_workspace(task_id, tasks, contained.desk)

    assert [spec.memory for spec in contained.specs] == [
        convert_megabytes(512),
        convert_megabytes(4096),
    ]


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
        "NO_PROXY": "orbit-gateway-fake,localhost,127.0.0.1,::1",
        "https_proxy": proxy,
        "http_proxy": proxy,
        "no_proxy": "orbit-gateway-fake,localhost,127.0.0.1,::1",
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
    run_site = contained.desk.run_site
    assert run_site is not None

    async def looks(call: Call) -> TurnEndReason:
        held.append(run_site.held.held)
        return await claims_done(call)

    contained.launcher.scripts.append(looks)
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    assert held == [{DIGEST}]
    assert run_site.held.held == frozenset()


async def test_a_coder_turn_has_check_reuse_scan_its_container() -> None:
    scanner = FakeContainerScanner(*[frozenset()] * 4)
    contained = make_contained(claims_done)
    agents = replace(contained.desk.agents, container_scanner=scanner)
    desk = AgentDesk(agents, contained.desk.publish, workspace=serve_workspace(WORKSPACE))
    desk.habitat_record = lambda: PROVEN
    desk.run_site = contained.desk.run_site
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
    assert span.events == [
        (SpanEventName.HABITAT_CLEANUP_FAILED, {AttributeKey.ERROR_MESSAGE: STOP_FAILURE})
    ]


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
    run_site = chat.desk.run_site
    assert run_site is not None
    chat.desk.run_site = replace(run_site, orbit_id=name_orbit("chat", "/state"))
    tasks, task_id = queue(chat)
    running = asyncio.create_task(run_in_role_workspace(task_id, tasks, chat.desk))
    await asyncio.wait_for(fetched.wait(), 5)
    serve_id = name_orbit("serve", "/other-state")
    parts = PlaneParts(
        habitat=replace(ROOMY_HABITAT, prune_containers=chat.runtime.prune), orbit_id=serve_id
    )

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


async def test_a_task_in_a_checkout_role_during_a_hold_has_its_checkout_made_at_the_base() -> None:
    checkout_reviewer = ROLES[REVIEWER].model_copy(update={"workspace": "checkout"})
    contained = make_contained(roles={**ROLES, REVIEWER: checkout_reviewer})
    contained.launcher.reviewers.append(claims_done)
    await contained.tree.prepare(False)
    await contained.tree.commit("Add A.")
    contained.desk.held_pieces = lambda: (HeldPiece(1, ("Subject of c1",)),)
    contained.desk.waiting_tasks = lambda: ("3",)
    tasks, task_id = queue(contained, REVIEWER)

    await run_in_role_workspace(task_id, tasks, contained.desk)

    assert contained.checkouts.made == [(f"{CHECKOUTS}/{WORKSPACE}/checkout-1", FakeTree.base)]


async def test_in_a_proven_habitat_a_reviewer_starts_from_the_bootstrap_slice_a_coder_not() -> None:
    contained = make_contained(claims_done)
    contained.launcher.reviewers.append(claims_done)
    tasks, review_id = queue(contained, REVIEWER)
    await run_in_role_workspace(review_id, tasks, contained.desk)
    coding, coder_id = queue(contained)
    await run_in_role_workspace(coder_id, coding, contained.desk)
    assert [spec.image for spec in contained.specs] == [SLICE_ID, DIGEST]
    assert [asked.habitat_image for asked in contained.runtime.slices] == [BOOTSTRAP_IMAGE]


async def test_a_reviewer_of_commits_reviews_a_read_only_checkout_of_the_last() -> None:
    contained = make_contained()
    async with enter_review_place(contained.desk, "snapshot", "c3") as place:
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
    run = AgentRun(task_id, tasks, None, desk).run
    async with place_for("worktree", desk, keep=True) as place:
        return await run(NotTaken(), place.root, place=place)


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


async def test_a_planner_turns_start_names_its_bootstrap_container_while_it_runs() -> None:
    contained = make_contained()
    chat = plan_with(contained, 1)
    seen: list[AgentContainer | None] = []

    async def looks(call: Call) -> TurnEndReason:
        seen.extend(agent.container for agent in contained.desk.running)
        return "completed"

    contained.launcher.planner_turns = [looks]
    assert await chat.answer("Plan it.", Settings()) == "completed"
    [started] = [event for event in contained.events if isinstance(event, TurnStarted)]
    container = AgentContainer(container_id="container-1", digest=SLICE_ID)
    assert started.container == container
    assert seen == [container]
    assert all(agent.container is None for agent in contained.desk.running)


async def test_a_planners_second_turn_keeps_its_start_and_note() -> None:
    contained = make_contained()
    chat = plan_with(contained, 2)
    seen: list[tuple[str | None, datetime | None]] = []

    async def notes(call: Call) -> TurnEndReason:
        await call("report_progress", note="reading")
        return "completed"

    async def looks(call: Call) -> TurnEndReason:
        seen.extend((agent.note, agent.started_at) for agent in contained.desk.running)
        return "completed"

    contained.launcher.planner_turns = [notes, looks]
    for text in ("Hello.", "Plan it."):
        assert await chat.answer(text, Settings()) == "completed"
    [started] = [event for event in contained.events if isinstance(event, AgentStarted)]
    assert [agent.agent_id for agent in contained.desk.running] == [started.agent_id]
    assert seen == [("reading", START)]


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
        "container-1", NO_CHECKOUT_WORKDIR, (UPLOADS_TARGET,)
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


async def test_a_planner_turn_told_the_uploads_target_runs_in_its_container(tmp_path: Path) -> None:
    contained = make_contained(uploads=lambda: make_uploads(str(tmp_path)))
    chat = plan_with(contained, 1)
    await chat.answer("Plan from it.", Settings(), attached=(AttachedPath("x.md", "text"),))
    launch = contained.launcher.launches[-1]
    assert UPLOADS_TARGET in launch.prompt.splitlines()[0]
    checkout = f"{CHECKOUTS}/{WORKSPACE}/checkout-1"
    assert launch.place == ContainerPlace("container-1", checkout, (UPLOADS_TARGET,))


async def test_a_desk_given_no_habitat_record_refuses_a_coder_as_before_detection() -> None:
    contained = make_contained(claims_done)
    desk = AgentDesk(
        contained.desk.agents,
        contained.desk.publish,
        workspace=serve_workspace(WORKSPACE),
    )
    desk.run_site = contained.desk.run_site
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


def gated_memory(
    contained: Contained, capacity: int = 8192, gate: MemoryGate = SHARED_GATE
) -> ContainerMemory:
    contained.runtime.memory_capacity = convert_megabytes(capacity)
    memory = ContainerMemory(gate, contained.runtime.find_capacity)
    contained.desk.container_memory = lambda: memory
    return memory


async def test_a_third_turn_waits_for_memory_until_the_first_container_is_removed() -> None:
    held = HeldTurns()
    contained = make_contained(held.play, held.play, held.play)
    memory = gated_memory(contained)
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    task_ids = [
        tasks.board.add(
            TaskSpec(prompt=f"Task {number}.", settings=Settings(workspace_level="shell"))
        )
        for number in range(3)
    ]
    runs = [
        asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
        for task_id in task_ids
    ]
    await eventually(lambda: len(held.gates) == 2 and memory.find_waits(WORKSPACE, "") != ())
    [wait] = memory.find_waits(WORKSPACE, "")

    assert wait.free == NO_MEMORY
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
    run_site = contained.desk.run_site
    assert run_site is not None
    contained.desk.run_site = replace(run_site, memory=UNLIMITED_SIZES)
    memory = gated_memory(contained, capacity=1024)
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    task_ids = [
        tasks.board.add(
            TaskSpec(prompt=f"Task {number}.", settings=Settings(workspace_level="shell"))
        )
        for number in range(3)
    ]
    runs = [
        asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
        for task_id in task_ids
    ]
    await eventually(lambda: len(held.gates) == 3)

    assert memory.find_waits(WORKSPACE, "") == ()
    for gate in held.gates:
        gate.set()
    await asyncio.wait_for(asyncio.gather(*runs), 5)


@pytest.mark.parametrize(
    ("role", "rank"), [(SCENARIO_WRITER, "behind"), (ARBITER, "behind"), (None, "ahead")]
)
async def test_a_scenario_writers_and_arbiters_turn_waits_for_memory_behind_and_a_coders_ahead(
    role: str | None, rank: MemoryRank
) -> None:
    contained = make_contained(claims_done, roles=with_runtime(CLAUDE))
    memory = RankedMemory()
    contained.desk.container_memory = lambda: memory
    tasks, task_id = queue(contained, role)

    await run_in_role_workspace(task_id, tasks, contained.desk)

    assert memory.ranks == [rank]


EXPERIMENTER = "experimenter"


def with_runtime(runtime: str) -> dict[str, Role]:
    return {
        name: role.model_copy(update={"runtime": runtime, "enabled": True})
        for name, role in ROLES.items()
    }


def bind_conversations(role: str, runtime: str) -> tuple[BindMount, ...]:
    folder = find_conversation_root(HOMES, WORKSPACE, role, runtime)
    return choose_conversation_binds(folder, runtime, AGENT_HOME)


def bind_run(run_id: str, runtime: str) -> tuple[BindMount, ...]:
    folder = find_run_conversation_root(HOMES, RunKey(UNNAMED_ORBIT, WORKSPACE, run_id), runtime)
    return choose_conversation_binds(folder, runtime, AGENT_HOME)


@pytest.mark.parametrize("runtime", [CLAUDE, KIRO])
async def test_a_coder_turn_binds_its_login_and_its_runs_own_conversation_folder(
    runtime: str,
) -> None:
    contained = make_contained(claims_done, roles=with_runtime(runtime))
    tasks, task_id = queue(contained)
    await run_in_role_workspace(task_id, tasks, contained.desk)
    [spec] = contained.specs
    logins, conversation = (
        choose_state_binds(HOMES, runtime, AGENT_HOME),
        bind_run("agent-1", runtime),
    )
    assert logins and conversation
    assert spec.binds == (CODER_BIND, MIRROR_BIND, *logins, *conversation)
    assert contained.identities.conversations == []


def find_conversation_source(spec: ContainerSpec) -> Path:
    [source] = [Path(bind.source) for bind in spec.binds if bind.target.endswith("/projects")]
    return source


def make_reentering_script(
    contained: Contained, seen: list[bool]
) -> Callable[[Call], Awaitable[TurnEndReason]]:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        (find_conversation_source(contained.specs[0]) / "turn").write_text("said")
        launch = contained.desk.launched("agent-1")
        assert launch is not None
        place = RunPlace(FakeTree.path, FakeTree.path, (CODER_BIND, MIRROR_BIND))
        async with contained.desk.enter_container(launch, place, "agent-1-again", SeenLine()):
            seen.append((find_conversation_source(contained.specs[1]) / "turn").exists())
        return await claims_done(call)

    return script


async def test_a_second_container_of_one_run_binds_its_folder_with_its_files_still_there(
    tmp_path: Path,
) -> None:
    seen: list[bool] = []
    (tmp_path / "state").mkdir()
    made = make_contained()
    contained = replace(
        made, desk=rehouse(made, IdentityHomes(tmp_path / "state", tmp_path / "own"))
    )
    contained.launcher.scripts.append(make_reentering_script(contained, seen))
    tasks, task_id = queue(contained)

    outcome = await run_in_role_workspace(task_id, tasks, contained.desk)

    first, second = (find_conversation_source(spec) for spec in contained.specs)
    runs = tmp_path / "state" / "homes" / AGENT_IDENTITY / "runs"
    run = runs / UNNAMED_ORBIT / WORKSPACE / "agent-1"
    assert outcome.status == "completed"
    assert first == second == run / CLAUDE / "projects"
    assert seen == [True]
    assert not run.exists()


async def test_two_runs_at_once_bind_folders_apart() -> None:
    both_in = asyncio.Barrier(2)

    async def waits_for_the_other(call: Call) -> TurnEndReason:
        await call("get_task")
        await asyncio.wait_for(both_in.wait(), 5)
        return await claims_done(call)

    contained = make_contained(waits_for_the_other, waits_for_the_other)
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    task_ids = [tasks.board.add(TaskSpec(prompt=f"Add flag {n}.")) for n in (1, 2)]

    await asyncio.gather(
        *(run_in_role_workspace(task_id, tasks, contained.desk) for task_id in task_ids)
    )

    by_turn = {spec.labels[TURN_LABEL]: set(spec.binds) for spec in contained.specs}
    first, second = set(bind_run("agent-1", CLAUDE)), set(bind_run("agent-2", CLAUDE))
    assert first <= by_turn["agent-1"] and first.isdisjoint(by_turn["agent-2"])
    assert second <= by_turn["agent-2"] and second.isdisjoint(by_turn["agent-1"])


async def test_a_runs_conversation_folder_is_kept_and_removed_under_its_orbits_id() -> None:
    made = make_contained(claims_done)
    assert made.desk.run_site is not None
    made.desk.run_site = replace(made.desk.run_site, orbit_id="serve-1")
    tasks, task_id = queue(made)

    await run_in_role_workspace(task_id, tasks, made.desk)

    run = RunKey("serve-1", WORKSPACE, "agent-1")
    [spec] = made.specs
    assert set(
        choose_conversation_binds(
            find_run_conversation_root(HOMES, run, CLAUDE), CLAUDE, AGENT_HOME
        )
    ) <= set(spec.binds)
    assert made.identities.removed == [(AGENT_IDENTITY, run)]


class RemovalAfterContainers(FakeIdentityStates):
    """Identity states noting, as each run's folder is removed, which containers still run."""

    def __init__(self) -> None:
        super().__init__()
        self.runtime: FakeBuildRuntime | None = None
        self.running_at_removal: list[list[str]] = []

    async def remove_run_conversation(self, identity: str, run: RunKey) -> None:
        assert self.runtime is not None
        self.running_at_removal.append(list(self.runtime.running))
        await super().remove_run_conversation(identity, run)


def make_removing(script: Callable[[Call], Awaitable[TurnEndReason]]) -> Contained:
    made, states = make_contained(script), RemovalAfterContainers()
    states.runtime = made.runtime
    return replace(made, desk=rehouse(made, states), identities=states)


def assert_run_folder_removed(contained: Contained) -> None:
    states = contained.identities
    assert isinstance(states, RemovalAfterContainers)
    assert states.removed == [(AGENT_IDENTITY, RunKey(UNNAMED_ORBIT, WORKSPACE, "agent-1"))]
    assert states.running_at_removal == [[]]
    assert states.run_folders == set()


async def test_a_completed_runs_conversation_folder_is_removed_after_its_container() -> None:
    contained = make_removing(claims_done)
    tasks, task_id = queue(contained)
    outcome = await run_in_role_workspace(task_id, tasks, contained.desk)
    assert outcome.status == "completed"
    assert_run_folder_removed(contained)


async def test_a_failed_runs_conversation_folder_is_removed_after_its_container() -> None:
    async def crashes(call: Call) -> TurnEndReason:
        await call("get_task")
        raise RuntimeError("The agent crashed.")

    contained = make_removing(crashes)
    tasks, task_id = queue(contained)
    outcome = await run_in_role_workspace(task_id, tasks, contained.desk)
    assert outcome.status == "error"
    assert_run_folder_removed(contained)


async def test_a_runs_conversation_folder_is_removed_after_its_container_as_it_is_cancelled() -> (
    None
):
    fetched = asyncio.Event()

    async def works_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    contained = make_removing(works_forever)
    tasks, task_id = queue(contained)
    running = asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))
    await asyncio.wait_for(fetched.wait(), 5)
    assert contained.identities.run_folders == {
        find_run_conversation_root(HOMES, RunKey(UNNAMED_ORBIT, WORKSPACE, "agent-1"), CLAUDE)
    }
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert_run_folder_removed(contained)


async def test_a_run_whose_conversation_folder_cant_be_removed_keeps_its_outcome() -> None:
    contained = make_contained(claims_done)
    contained.identities.removal_failure = "Couldn't remove the folder"
    tasks, task_id = queue(contained)
    with use_span(EventSpan("task")) as span:
        outcome = await run_in_role_workspace(task_id, tasks, contained.desk)
    assert outcome.status == "completed"
    assert span.events == [
        (
            SpanEventName.HABITAT_CLEANUP_FAILED,
            {AttributeKey.ERROR_MESSAGE: "Couldn't remove the folder"},
        )
    ]


async def test_a_workspace_that_isnt_one_path_segment_fails_the_turn_before_any_container() -> None:
    contained = make_contained(claims_done)
    desk = AgentDesk(
        contained.desk.agents, contained.desk.publish, workspace=serve_workspace("a/b")
    )
    desk.habitat_record = lambda: PROVEN
    desk.run_site = contained.desk.run_site
    tasks = Tasks(TaskBoard(), desk.publish)
    task_id = tasks.board.add(TaskSpec(prompt="Add a flag."))
    outcome = await run_in_role_workspace(task_id, tasks, desk)
    assert (outcome.status, outcome.detail) == (
        "error",
        "'orbit', 'a/b' and 'agent-1' must each be one path segment",
    )
    assert contained.runtime.started == []
    assert contained.launcher.launches == []


@pytest.mark.parametrize("runtime", [CLAUDE, KIRO])
async def test_a_planners_turns_bind_its_login_and_its_own_conversation_folder(
    runtime: str,
) -> None:
    contained = make_contained(roles=with_runtime(runtime))
    chat = plan_with(contained, 2)
    for text in ("Hello.", "Plan it."):
        assert await chat.answer(text, Settings()) == "completed"
    conversations = bind_conversations(PLANNER, runtime)
    assert conversations
    tail = (*choose_state_binds(HOMES, runtime, AGENT_HOME), *conversations)
    assert [spec.binds[-len(tail) :] for spec in contained.specs] == [tail, tail]
    assert contained.identities.conversations == [(AGENT_IDENTITY, runtime, WORKSPACE, PLANNER)] * 2
    assert (contained.identities.run_folders, contained.identities.removed) == (set(), [])


async def test_an_experimenters_turn_binds_a_conversation_folder_apart_from_the_planners() -> None:
    contained = make_contained(roles=with_runtime(CLAUDE))
    contained.launcher.planner_turns = [chats, chats]
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    planner = PlannerChat(contained.desk, tasks, lambda: ())
    experimenter = PlannerChat(contained.desk, tasks, lambda: (), role=EXPERIMENTER)
    assert await planner.answer("Plan it.", Settings()) == "completed"
    assert await experimenter.answer("Try it.", Settings()) == "completed"
    planners, experimenters = (spec.binds for spec in contained.specs)
    assert set(bind_conversations(PLANNER, CLAUDE)) <= set(planners)
    assert set(bind_conversations(EXPERIMENTER, CLAUDE)) <= set(experimenters)
    assert set(bind_conversations(PLANNER, CLAUDE)).isdisjoint(experimenters)


async def test_a_conversation_folder_that_cant_be_made_fails_the_turn_before_any_container() -> (
    None
):
    contained = make_contained()
    contained.identities.conversation_failure = "Couldn't make the folder"
    chat = plan_with(contained, 1)
    assert await chat.answer("Plan it.", Settings()) != "completed"
    assert contained.runtime.started == []
    assert contained.launcher.launches == []


PROOF_FILE = "spec/bug-regression/test_parse.py"
ATTACHING = {"finding": "F2", "kind": "test", "files": [PROOF_FILE], "command": ["pytest"]}
REPAIRING = {"appeal": "A1", "files": [PROOF_FILE], "note": "Imported parse."}


class ProofSeat:
    """A proof's check seat on ``memory``, holding it for the prover task id each call names, as
    proof runs do; :attr:`askers` lists the ids that got through."""

    def __init__(self, memory: ContainerMemory) -> None:
        self.seat = CheckSeat(
            lambda: CheckSlots(1), WORKSPACE, lambda: "", lambda: memory, convert_megabytes(4096)
        )
        self.askers: list[str] = []

    async def hold(self, task_id: str) -> Reply:
        async with asyncio.timeout(5), self.seat.hold("ahead", task_id):
            self.askers.append(task_id)
        return Reply("Confirmed.")

    async def attach(self, task_id: str, attachment: ProofAttachment, copy_root: str) -> Reply:
        return await self.hold(task_id)

    async def repair(self, task_id: str, request: RepairRequest, copy_root: str) -> Reply:
        return await self.hold(task_id)


def calling_once(
    tool: str, arguments: Mapping[str, object]
) -> Callable[[Call], Awaitable[TurnEndReason]]:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await call(tool, **arguments)
        return "completed"

    return script


@pytest.mark.parametrize(
    ("origin", "tool", "arguments"),
    [(REVIEW_ORIGIN, "attach_proof", ATTACHING), (APPEAL_ORIGIN, "repair_proof", REPAIRING)],
    ids=["proof", "repair"],
)
async def test_a_provers_proof_runs_borrow_under_the_id_its_turn_container_holds_memory_under(
    origin: str, tool: str, arguments: Mapping[str, object]
) -> None:
    contained = make_contained(calling_once(tool, arguments))
    memory = gated_memory(contained, capacity=4096)
    proofs = ProofSeat(memory)
    contained.desk.attach_proof = proofs.attach
    contained.desk.repair_proof = proofs.repair
    tasks = Tasks(TaskBoard(), contained.desk.publish)
    task_id = tasks.board.add_first(TaskSpec(prompt="Prove it.", role=PROVER), origin)
    contained.desk.prover_job = lambda each: choose_prover_job(tasks.board.find(each))

    await asyncio.wait_for(run_in_role_workspace(task_id, tasks, contained.desk), 10)

    assert proofs.askers == [task_id]


class CheckingTurn:
    """A turn that holds its task's check seat once it has its task, as a check of its own does;
    :attr:`seat` and :attr:`task_id` are set before it runs."""

    def __init__(self) -> None:
        self.seat: ProofSeat | None = None
        self.task_id = ""

    async def play(self, call: Call) -> TurnEndReason:
        await call("get_task")
        assert self.seat is not None
        await self.seat.hold(self.task_id)
        return "completed"


@pytest.mark.parametrize(("level", "waits"), [("write", True), ("shell", False)])
async def test_on_the_pod_room_line_only_a_shell_turns_check_borrows_its_memory_at_once(
    level: WorkspaceLevel, waits: bool
) -> None:
    turn = CheckingTurn()
    contained = make_contained(turn.play)
    memory = gated_memory(contained, gate=POD_ROOM_GATE)
    other_pod = memory.hold("w2", "s", None, convert_megabytes(4096), as_pod("ahead"))
    await other_pod.__aenter__()
    seat = turn.seat = ProofSeat(memory)
    tasks, turn.task_id = queue_at(contained, level)
    run = asyncio.create_task(run_in_role_workspace(turn.task_id, tasks, contained.desk))

    await eventually(lambda: memory.find_waits(WORKSPACE, "") != () or seat.askers != [])
    assert (seat.askers == []) is waits
    await other_pod.__aexit__(None, None, None)
    await asyncio.wait_for(run, 10)
    assert seat.askers == [turn.task_id]


async def test_on_the_pod_room_line_a_turn_waits_as_an_agent_for_a_pods_room() -> None:
    contained = make_contained(claims_done)
    memory = gated_memory(contained, gate=POD_ROOM_GATE)
    other_turn = memory.hold("w2", "s", "t9", convert_megabytes(4096), as_turn("ahead"))
    await other_turn.__aenter__()
    tasks, task_id = queue_at(contained, "write")
    run = asyncio.create_task(run_in_role_workspace(task_id, tasks, contained.desk))

    await eventually(lambda: memory.find_waits(WORKSPACE, "") != ())
    assert contained.runtime.started == []
    await other_turn.__aexit__(None, None, None)
    await asyncio.wait_for(run, 10)
    assert len(contained.runtime.started) == 1
