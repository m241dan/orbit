import asyncio
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.check_slots import CheckSeat, CheckSlots
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import ContainerSite, StepImages, find_no_env
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import ContainerPlace, Reply
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import (
    NO_CLAIM,
    Claim,
    StepContext,
    Verification,
    Verifier,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import Reuse
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.memory import NO_MEMORY, MemorySizes, MemoryWait, convert_megabytes
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.step_images import DigestSteps
from orbit.agent.domain.trees import NotTaken, Tree
from orbit.agent.domain.verification import (
    CheckSet,
    FixTarget,
    Killed,
    StepFailed,
    StepFailure,
    VerificationStep,
)
from orbit.execution import ignore_awaited
from orbit.protocol import GIT_FAILED, AgentExited, ErrorOccurred, Event, TaskSpec, TurnEndReason
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from tests.agent_fakes import FakeHost, FakeTree, build_desk, quiet_set_site, trace_as
from tests.claim_fakes import Call, FakeLiveProcesses, FedLauncher, Feed, Watch, completion, started
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps, StepRun
from tests.memory_fakes import TODAYS_GATE, as_pod
from tests.waiting import eventually

MIRROR = "/state/mirrors/w1.git"
CHECKOUT = "/state/checkouts/w1/coder"
LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TESTS = VerificationStep(name="Tests", command=("pytest",))
CHECKS = (LINT, TESTS)
PROXIED = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "NO_PROXY": "orbit-gateway-r1"}
FRESH = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())


def proven_on(digest: str) -> HabitatRecord:
    return replace(FRESH, state="proven", slice_digest=digest)


@dataclass
class Habitat:
    record: HabitatRecord | None


Script = Callable[[Call, Feed, Habitat], Coroutine[Any, Any, None]]


@dataclass
class Checked:
    runtime: FakeBuildRuntime
    steps: PlacedSteps
    replies: list[Reply] = field(default_factory=list)

    def specs(self) -> list[ContainerSpec]:
        return [spec for _, spec in self.runtime.started]


async def edits_nothing(root: str) -> str:
    return "tree"


class FromDigest(Verifier):
    digest = "sha256:b"

    async def check(
        self,
        task_id: str,
        before: Tree,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> StepFailure | Killed | MissingTool | None:
        reuse = (
            Reuse(claim.reuse.window, f"digest:{self.digest}")
            if isinstance(claim.reuse, Reuse)
            else claim.reuse
        )
        moved = Claim(StepContext(claim.context.request, DigestSteps(self.digest)), reuse)
        return await super().check(task_id, before, root, moved, fixing)


async def check(
    script: Script,
    record: HabitatRecord | None = None,
    *,
    verifier: type[Verifier] = Verifier,
) -> Checked:
    habitat = Habitat(proven_on("sha256:a") if record is None else record)
    checked = Checked(FakeBuildRuntime(), PlacedSteps())

    async def plays(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
        async def noted(tool: str, **arguments: Any) -> Reply:
            reply = await call(tool, **arguments)
            checked.replies.append(reply)
            return reply

        await call("get_task")
        await script(noted, feed, habitat)
        feed(completion())
        await noted("complete_task", summary="done")
        return "completed"

    watch = Watch()
    host = FakeHost()
    desk, _ = build_desk(
        ignore_awaited,
        host=host,
        task_checks=CHECKS,
        launchers={CLAUDE: FedLauncher(host, plays, watch)},
        container_scanner=lambda container_id: partial(FakeLiveProcesses(), container_id),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verification = Verification(checked.steps, edits_nothing)
    checker = verifier(verification, lambda: CHECKS, tasks, ignore_awaited, FakeTree())
    site = ContainerSite(
        RunSite(checked.runtime, addresses=RunAddresses()),
        "w1",
        MIRROR,
        lambda: habitat.record,
        FakeCheckouts(),
    )
    checker.images = StepImages(site)
    run = watch.run = AgentRun(task_id, tasks, checker, desk)
    await asyncio.wait_for(run.run("base", CHECKOUT, place=RunPlace(CHECKOUT, CHECKOUT, ())), 10)
    return checked


async def runs_lint(call: Call, feed: Feed, habitat: Habitat) -> None:
    feed(started("check-0", "run_check", step=LINT.name))
    await call("run_check", step=LINT.name)


async def runs_lint_then_the_habitat_moves(call: Call, feed: Feed, habitat: Habitat) -> None:
    await runs_lint(call, feed, habitat)
    habitat.record = proven_on("sha256:b")


def overlay_from(digest: str) -> tuple[str, str, tuple[BindMount, ...]]:
    return digest, "mapped", (BindMount(CHECKOUT, CHECKOUT, "overlay"), mirror_bind())


def mirror_bind() -> BindMount:
    return BindMount(MIRROR, MIRROR, "read-only")


def described(spec: ContainerSpec) -> tuple[str, str, tuple[BindMount, ...]]:
    return spec.image, spec.identity, spec.binds


async def test_a_task_verified_with_two_steps_runs_each_in_a_fresh_container() -> None:
    checked = await check(ignore_awaited)

    assert [described(spec) for spec in checked.specs()] == [overlay_from("sha256:a")] * 2
    assert checked.steps.runs == [
        StepRun("Lint", CHECKOUT, ContainerPlace("container-1", CHECKOUT)),
        StepRun("Tests", CHECKOUT, ContainerPlace("container-2", CHECKOUT)),
    ]
    assert checked.runtime.stopped == ["container-1", "container-2"]


async def test_step_containers_have_the_pods_memory_whatever_a_turns_sizes() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    verifier = Verifier(
        Verification(steps), lambda: CHECKS, Tasks(board, ignore_awaited), ignore_awaited
    )
    record = proven_on("sha256:a")
    for pod in (convert_megabytes(3000), None):
        sizes = MemorySizes(pod, convert_megabytes(1500), convert_megabytes(700))
        run_site = RunSite(runtime, memory=sizes, addresses=RunAddresses())
        site = ContainerSite(run_site, "w1", MIRROR, lambda: record, FakeCheckouts())
        verifier.images = StepImages(site)
        assert await verifier.check(task_id, NotTaken(), CHECKOUT) is None

    assert [spec.memory for _, spec in runtime.started] == [
        convert_megabytes(3000),
        convert_megabytes(3000),
        None,
        None,
    ]


async def test_a_run_check_runs_in_a_fresh_container_from_the_runs_digest() -> None:
    checked = await check(runs_lint)

    [first, *_] = checked.specs()
    assert described(first) == overlay_from("sha256:a")
    assert checked.steps.runs[0] == StepRun(
        "Lint", CHECKOUT, ContainerPlace("container-1", CHECKOUT)
    )
    assert checked.runtime.running == []


async def test_a_run_check_pass_from_the_runs_digest_is_reused_by_its_verification() -> None:
    checked = await check(runs_lint)

    assert [run.name for run in checked.steps.runs] == ["Lint", "Tests"]
    assert [described(spec) for spec in checked.specs()] == [overlay_from("sha256:a")] * 2


async def test_a_run_keeps_the_digest_it_started_with_as_the_habitat_moves() -> None:
    checked = await check(runs_lint_then_the_habitat_moves)

    assert [run.name for run in checked.steps.runs] == ["Lint", "Tests"]
    assert {spec.image for spec in checked.specs()} == {"sha256:a"}


async def test_a_run_check_pass_from_another_digest_is_not_reused() -> None:
    checked = await check(runs_lint, verifier=FromDigest)

    assert [run.name for run in checked.steps.runs] == ["Lint", "Lint", "Tests"]
    assert [spec.image for spec in checked.specs()] == ["sha256:a", "sha256:b", "sha256:b"]


async def test_checks_are_refused_while_the_habitat_was_never_proven() -> None:
    checked = await check(runs_lint, FRESH)

    run_check, claim = checked.replies
    assert word_work_refusal(HABITAT_NOT_READY) in run_check.text
    assert word_work_refusal(HABITAT_NOT_READY) in claim.text
    assert (checked.steps.runs, checked.runtime.started) == ([], [])


async def test_a_verification_no_run_asked_for_runs_from_the_habitats_digest_now() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    habitat = Habitat(proven_on("sha256:a"))
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    verifier = Verifier(
        Verification(steps), lambda: CHECKS, Tasks(board, ignore_awaited), ignore_awaited
    )
    verifier.images = StepImages(
        ContainerSite(
            RunSite(runtime, addresses=RunAddresses()),
            "w1",
            MIRROR,
            lambda: habitat.record,
            FakeCheckouts(),
        )
    )
    habitat.record = proven_on("sha256:b")

    assert await verifier.check(task_id, NotTaken(), CHECKOUT) is None
    assert [described(spec) for _, spec in runtime.started] == [overlay_from("sha256:b")] * 2


SET_CHECKOUT = "/state/checkouts/w1/set-slow"


@dataclass
class SetRun:
    runtime: FakeBuildRuntime = field(default_factory=FakeBuildRuntime)
    steps: PlacedSteps = field(default_factory=PlacedSteps)
    checkouts: FakeCheckouts = field(default_factory=FakeCheckouts)
    tree: FakeTree = field(default_factory=FakeTree)
    find_env: Callable[[], Coroutine[Any, Any, Mapping[str, str]]] = find_no_env
    events: list[Event] = field(default_factory=list)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    def start(self) -> SetRuns:
        self.tree.setup = Setup(command=("uv", "sync"))
        record = proven_on("sha256:a")
        site = ContainerSite(
            RunSite(self.runtime, addresses=RunAddresses()),
            "w1",
            MIRROR,
            lambda: record,
            self.checkouts,
            find_env=self.find_env,
        )
        set_site = quiet_set_site(self.tree, self.steps, self.publish, StepImages(site))
        runs = SetRuns((CheckSet("slow", CHECKS),), set_site, trace_as(SetTracing))
        runs.run("slow", "slow")
        return runs


async def test_a_named_set_runs_from_the_digest_in_a_mirror_checkout_of_the_base() -> None:
    run = SetRun()
    runs = run.start()
    await eventually(lambda: run.checkouts.dropped)
    await runs.close()

    assert run.checkouts.made == [(SET_CHECKOUT, "base")]
    assert run.checkouts.dropped == [SET_CHECKOUT]
    assert [step.name for step in run.steps.runs] == ["setup", "Lint", "Tests"]
    kept = BindMount(SET_CHECKOUT.replace("/set-", "/kept-"), KEPT_TARGET, "writable")
    assert [(spec.image, spec.binds) for _, spec in run.runtime.started] == [
        ("sha256:a", (BindMount(SET_CHECKOUT, SET_CHECKOUT, mode), mirror_bind(), kept))
        for mode in ("writable", "overlay", "overlay")
    ]


@dataclass
class CountedEnv:
    asked: int = 0

    async def find(self) -> Mapping[str, str]:
        self.asked += 1
        return PROXIED


async def test_a_named_sets_setup_and_checks_share_the_variables_found_once_for_the_run() -> None:
    env = CountedEnv()
    run = SetRun(find_env=env.find)
    runs = run.start()
    await eventually(lambda: run.checkouts.dropped)
    await runs.close()

    assert [step.name for step in run.steps.runs] == ["setup", "Lint", "Tests"]
    assert env.asked == 1
    assert [dict(spec.env) for _, spec in run.runtime.started] == [PROXIED] * 3


async def test_each_run_of_a_named_set_finds_its_variables_afresh() -> None:
    env = CountedEnv()
    run = SetRun(find_env=env.find)
    runs = run.start()
    await eventually(lambda: run.checkouts.dropped)
    runs.run("slow", "slow")
    await eventually(lambda: len(run.checkouts.dropped) == 2)
    await runs.close()

    assert env.asked == 2
    assert [dict(spec.env) for _, spec in run.runtime.started] == [PROXIED] * 6


async def test_a_named_sets_mirror_checkout_left_from_earlier_is_dropped_first() -> None:
    run = SetRun()
    run.checkouts.left["set-slow"] = SET_CHECKOUT
    run.steps.gate = asyncio.Event()
    runs = run.start()
    await eventually(lambda: run.steps.runs)

    assert run.checkouts.calls == [("drop", SET_CHECKOUT), ("make", SET_CHECKOUT)]
    run.steps.gate.set()
    await eventually(lambda: len(run.checkouts.dropped) == 2)
    await runs.close()

    assert run.checkouts.made == [(SET_CHECKOUT, "base")]
    assert run.checkouts.calls == [
        ("drop", SET_CHECKOUT),
        ("make", SET_CHECKOUT),
        ("drop", SET_CHECKOUT),
    ]
    assert {step.root for step in run.steps.runs} == {SET_CHECKOUT}


async def test_a_named_sets_mirror_checkout_that_cannot_be_made_is_reported_as_git_failing() -> (
    None
):
    run = SetRun(checkouts=FakeCheckouts(make_failure="git worktree add failed"))
    runs = run.start()
    await eventually(lambda: any(isinstance(event, AgentExited) for event in run.events))
    await runs.close()

    assert run.events[-2:] == [
        ErrorOccurred(code=GIT_FAILED, message="slow couldn't run: git worktree add failed"),
        AgentExited(agent_id="set-slow", reason="crashed"),
    ]
    assert (run.steps.runs, run.runtime.started, run.checkouts.dropped) == ([], [], [])


async def test_a_named_sets_mirror_checkout_is_dropped_after_a_failed_step() -> None:
    run = SetRun(steps=PlacedSteps({"Lint": StepFailed("lint failed")}))
    runs = run.start()
    await eventually(lambda: run.checkouts.dropped)
    await runs.close()

    assert [step.name for step in run.steps.runs] == ["setup", "Lint"]
    assert run.checkouts.dropped == [SET_CHECKOUT]
    assert runs.failures["slow"].reason == "lint failed"


async def test_a_named_sets_mirror_checkout_is_dropped_when_its_run_is_cancelled() -> None:
    run = SetRun()
    run.steps.gate = asyncio.Event()
    runs = run.start()
    await eventually(lambda: run.steps.runs)

    await runs.stop()

    assert run.checkouts.dropped == [SET_CHECKOUT]


async def test_a_named_sets_mirror_checkout_that_cannot_be_dropped_leaves_its_outcome() -> None:
    run = SetRun(checkouts=FakeCheckouts(drop_failure="busy"))
    runs = run.start()
    await eventually(lambda: run.checkouts.dropped)
    await runs.close()

    assert runs.failures == {}


class MemoryVerifier:
    """A verifier of workspace ``w1``'s task :attr:`task_id`, its checks' containers limited to
    :data:`MEMORY_LIMIT` on a runner with room for one, which another workspace's container
    fills until :meth:`free` is called."""

    def __init__(self) -> None:
        self.runtime, self.steps = FakeBuildRuntime(), PlacedSteps()
        self.runtime.memory_capacity = MEMORY_LIMIT
        self.memory = ContainerMemory(TODAYS_GATE, self.runtime.find_capacity)
        board = TaskBoard()
        self.task_id = board.add(TaskSpec(prompt="a"))
        self.verifier = Verifier(
            Verification(self.steps), lambda: (LINT,), Tasks(board, ignore_awaited), ignore_awaited
        )
        record = proven_on("sha256:a")
        self.verifier.images = StepImages(
            ContainerSite(
                RunSite(self.runtime, addresses=RunAddresses()),
                "w1",
                MIRROR,
                lambda: record,
                FakeCheckouts(),
            )
        )
        self.slots = CheckSlots(1)
        self.verifier.seat = CheckSeat(
            lambda: self.slots,
            "w1",
            lambda: "s",
            containers=lambda: self.memory,
            limit=MEMORY_LIMIT,
        )
        self.other = self.memory.hold("w2", "s", "t9", MEMORY_LIMIT, as_pod("ahead"))

    async def check_waiting(self) -> asyncio.Task[StepFailure | Killed | MissingTool | None]:
        await self.other.__aenter__()
        checking = asyncio.create_task(self.verifier.check(self.task_id, NotTaken(), CHECKOUT))
        await eventually(lambda: self.memory.find_waits("w1", "s") != ())
        return checking

    async def free(self) -> None:
        await self.other.__aexit__(None, None, None)


MEMORY_LIMIT = convert_megabytes(4096)


async def test_a_verification_step_waits_for_its_containers_memory_and_runs_once_its_free() -> None:
    checks = MemoryVerifier()

    checking = await checks.check_waiting()

    assert checks.memory.find_waits("w1", "s") == (
        MemoryWait(checks.task_id, NO_MEMORY, MEMORY_LIMIT),
    )
    assert checks.runtime.started == []
    assert checks.slots.taken == 0
    await checks.free()
    assert await asyncio.wait_for(checking, 5) is None
    assert [run.name for run in checks.steps.runs] == ["Lint"]


async def test_a_verification_cancelled_waiting_for_memory_holds_nothing_and_runs_nothing() -> None:
    checks = MemoryVerifier()
    checking = await checks.check_waiting()

    checking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await checking

    assert checks.memory.find_waits("w1", "s") == ()
    assert (checks.slots.taken, checks.slots.waiting) == (0, 0)
    assert checks.steps.runs == []
    await checks.free()
