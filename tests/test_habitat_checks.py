"""An agent run's checks with habitats on: its verification's steps and its agent's
``run_check``\\s each run in a fresh container from the slice digest the run started with, its
checkout an overlay and the mirror read-only, recorded for check reuse as that digest, its
container's memory limit held at the gate on containers' limits; refused while the habitat was
never proven; and on the host, as before, with habitats off."""

import asyncio
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from orbit.agent import Verification, VerificationStep
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.check_slots import CheckSeat, CheckSlots
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import ContainerSite, StepImages, find_no_env
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import ContainerPlace, HostPlace, Reply
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.set_runs import SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import NO_CLAIM, Claim, Failure, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import Reuse
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.memory import NO_MEMORY, MemoryWait, convert_megabytes
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.step_images import NOT_READY_MESSAGE, DigestSteps
from orbit.agent.domain.verification import CheckSet, FixTarget, Killed, StepFailed
from orbit.protocol import GIT_FAILED, AgentExited, ErrorOccurred, Event, TaskSpec, TurnEndReason
from tests.agent_fakes import FakeHost, FakeTree, agents_for
from tests.claim_fakes import Call, FakeLiveProcesses, FedLauncher, Feed, Watch, completion, started
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps, StepRun
from tests.waiting import eventually

MIRROR = "/state/mirrors/w1.git"
CHECKOUT = "/state/checkouts/w1/coder"
LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TESTS = VerificationStep(name="Tests", command=("pytest",))
CHECKS = (LINT, TESTS)
PROXIED = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "NO_PROXY": "orbit-gateway-r1"}
FRESH = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
"""A habitat never built."""


def proven_on(digest: str) -> HabitatRecord:
    """The habitat, proven on the slice ``digest``."""
    return replace(FRESH, state="proven", slice_digest=digest)


@dataclass
class Habitat:
    """The habitat's ``record`` as its detection holds it now."""

    record: HabitatRecord | None


Script = Callable[[Call, Feed, Habitat], Coroutine[Any, Any, None]]
"""Plays the agent between its ``get_task`` and its ``complete_task``, changing the habitat."""


@dataclass
class Checked:
    """What came of a run: the containers ``runtime`` started and stopped, the ``steps`` run, and
    the ``replies`` the agent got, its ``run_check``\\s' and its ``complete_task``'s."""

    runtime: FakeBuildRuntime
    steps: PlacedSteps
    replies: list[Reply] = field(default_factory=list)

    def specs(self) -> list[ContainerSpec]:
        """The specs of the containers started, in order."""
        return [spec for _, spec in self.runtime.started]


async def ignore(event: Event) -> None:
    return None


async def edits_nothing(root: str) -> object:
    """The tree's fingerprint, which no one changes."""
    return "tree"


class FromDigest(Verifier):
    """A verifier that verifies a claim from the slice ``digest``, whatever the run started with,
    as though the habitat's digest changed between the agent's checks and its verification."""

    digest = "sha256:b"

    async def check(
        self,
        task_id: str,
        before: object,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> Failure | Killed | MissingTool | None:
        reuse = None if claim.reuse is None else Reuse(claim.reuse.window, f"digest:{self.digest}")
        moved = Claim(claim.request, reuse, DigestSteps(self.digest))
        return await super().check(task_id, before, root, moved, fixing)


async def check(
    script: Script,
    record: HabitatRecord | None = None,
    *,
    habitats: bool = True,
    verifier: type[Verifier] = Verifier,
) -> Checked:
    """Have a coder's agent play ``script`` in its checkout, then claim its task done, with
    habitats on, the habitat as ``record`` says, by default proven on ``sha256:a``, or off."""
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
    agents, _ = agents_for(
        host=host,
        task_checks=CHECKS,
        launchers={CLAUDE: FedLauncher(host, plays, watch)},
        live_processes=FakeLiveProcesses(),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verification = Verification(checked.steps, edits_nothing)
    checker = verifier(verification, lambda: CHECKS, tasks, ignore, FakeTree())
    if habitats:
        site = ContainerSite(
            RunSite(checked.runtime), "w1", MIRROR, lambda: habitat.record, FakeCheckouts()
        )
        checker.images = StepImages(site)
    run = watch.run = AgentRun(task_id, tasks, checker, AgentDesk(agents, ignore))
    await asyncio.wait_for(run.run("base", CHECKOUT), 10)
    return checked


async def claims_at_once(call: Call, feed: Feed, habitat: Habitat) -> None:
    """Claims the task done without running a check."""


async def runs_lint(call: Call, feed: Feed, habitat: Habitat) -> None:
    """Runs Lint as the agent, the stream reporting the call's start."""
    feed(started("check-0", "run_check", step=LINT.name))
    await call("run_check", step=LINT.name)


async def runs_lint_then_the_habitat_moves(call: Call, feed: Feed, habitat: Habitat) -> None:
    """Runs Lint, then has the habitat proven on another digest."""
    await runs_lint(call, feed, habitat)
    habitat.record = proven_on("sha256:b")


def overlay_from(digest: str) -> tuple[str, str, tuple[BindMount, ...]]:
    """A step container from ``digest``, running mapped, with the checkout as an overlay and
    the mirror read-only."""
    return digest, "mapped", (BindMount(CHECKOUT, CHECKOUT, "overlay"), mirror_bind())


def mirror_bind() -> BindMount:
    """The mirror, bound read-only beside a step container's checkout."""
    return BindMount(MIRROR, MIRROR, "read-only")


def described(spec: ContainerSpec) -> tuple[str, str, tuple[BindMount, ...]]:
    """``spec``'s image, identity and binds."""
    return spec.image, spec.identity, spec.binds


async def test_a_task_verified_with_two_steps_runs_each_in_a_fresh_container() -> None:
    checked = await check(claims_at_once)

    assert [described(spec) for spec in checked.specs()] == [overlay_from("sha256:a")] * 2
    assert checked.steps.runs == [
        StepRun("Lint", CHECKOUT, ContainerPlace("container-1", CHECKOUT)),
        StepRun("Tests", CHECKOUT, ContainerPlace("container-2", CHECKOUT)),
    ]
    assert checked.runtime.stopped == ["container-1", "container-2"]


async def test_step_containers_have_4096_mb_unless_their_site_says_otherwise() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    verifier = Verifier(Verification(steps), lambda: CHECKS, Tasks(board, ignore), ignore)
    record = proven_on("sha256:a")
    for memory in (convert_megabytes(4096), None):
        run_site = RunSite(runtime, memory=memory)
        site = ContainerSite(run_site, "w1", MIRROR, lambda: record, FakeCheckouts())
        verifier.images = StepImages(site)
        assert await verifier.check(task_id, None, CHECKOUT) is None

    assert [spec.memory for _, spec in runtime.started] == [
        convert_megabytes(4096),
        convert_megabytes(4096),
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
    assert NOT_READY_MESSAGE in run_check.text
    assert NOT_READY_MESSAGE in claim.text
    assert (checked.steps.runs, checked.runtime.started) == ([], [])


async def test_with_habitats_off_steps_run_on_the_host() -> None:
    checked = await check(runs_lint, habitats=False)

    assert checked.steps.runs == [
        StepRun("Lint", CHECKOUT, HostPlace()),
        StepRun("Tests", CHECKOUT, HostPlace()),
    ]
    assert checked.runtime.started == []


async def test_a_verification_no_run_asked_for_runs_from_the_habitats_digest_now() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    habitat = Habitat(proven_on("sha256:a"))
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    verifier = Verifier(Verification(steps), lambda: CHECKS, Tasks(board, ignore), ignore)
    verifier.images = StepImages(
        ContainerSite(RunSite(runtime), "w1", MIRROR, lambda: habitat.record, FakeCheckouts())
    )
    habitat.record = proven_on("sha256:b")

    assert await verifier.check(task_id, None, CHECKOUT) is None  # As a recheck after a rebase.
    assert [described(spec) for _, spec in runtime.started] == [overlay_from("sha256:b")] * 2


SET_CHECKOUT = "/state/checkouts/w1/set-slow"
"""The checkout a run of the set ``slow`` makes from the mirror."""


@dataclass
class SetRun:
    """A run of the set ``slow``, with ``CHECKS``, set up with ``uv sync``, started through
    ``runtime`` from ``sha256:a``, its steps run by ``steps``, in checkouts ``checkouts`` makes
    from the mirror, as the base ``tree`` names, its containers given the variables
    ``find_env`` gives, the ``events`` it publishes recorded."""

    runtime: FakeBuildRuntime = field(default_factory=FakeBuildRuntime)
    steps: PlacedSteps = field(default_factory=PlacedSteps)
    checkouts: FakeCheckouts = field(default_factory=FakeCheckouts)
    tree: FakeTree = field(default_factory=FakeTree)
    find_env: Callable[[], Coroutine[Any, Any, Mapping[str, str]]] = find_no_env
    events: list[Event] = field(default_factory=list)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    def start(self) -> SetRuns:
        """The set's runs, its run started."""
        self.tree.setup = Setup(command=("uv", "sync"))
        record = proven_on("sha256:a")
        site = ContainerSite(
            RunSite(self.runtime),
            "w1",
            MIRROR,
            lambda: record,
            self.checkouts,
            find_env=self.find_env,
        )
        set_site = SetSite(
            self.tree, self.steps, self.publish, lambda: False, images=StepImages(site)
        )
        runs = SetRuns((CheckSet("slow", CHECKS),), set_site, SetTracing())
        runs.run("slow", "slow")
        return runs


async def test_a_named_set_runs_from_the_digest_in_a_mirror_checkout_of_the_base() -> None:
    run = SetRun()
    runs = run.start()
    await eventually(lambda: run.checkouts.dropped)
    await runs.close()

    # Never in a snapshot of the user's repository, whose git the container can't reach.
    assert run.tree.snapshots == []
    assert run.checkouts.made == [(SET_CHECKOUT, "base")]
    assert run.checkouts.dropped == [SET_CHECKOUT]
    assert [step.name for step in run.steps.runs] == ["setup", "Lint", "Tests"]
    assert [(spec.image, spec.binds) for _, spec in run.runtime.started] == [
        ("sha256:a", (BindMount(SET_CHECKOUT, SET_CHECKOUT, mode), mirror_bind()))
        for mode in ("writable", "overlay", "overlay")
    ]


@dataclass
class CountedEnv:
    """Finds ``PROXIED`` as a run's variables, counting each time it's ``asked``."""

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

    # The leftover is gone before the fresh checkout is made at its path and the steps run in it.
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
    assert runs.failures["slow"][1] == "lint failed"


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


async def test_a_verification_step_waits_for_its_containers_memory_and_runs_once_its_free() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    limit = convert_megabytes(4096)
    runtime.memory_capacity = limit
    memory = ContainerMemory(runtime.find_capacity)
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    verifier = Verifier(Verification(steps), lambda: (LINT,), Tasks(board, ignore), ignore)
    record = proven_on("sha256:a")
    verifier.images = StepImages(
        ContainerSite(RunSite(runtime), "w1", MIRROR, lambda: record, FakeCheckouts())
    )
    slots = CheckSlots()
    verifier.seat = CheckSeat(
        lambda: slots, "w1", lambda: "s", containers=lambda: memory, limit=limit
    )
    other = memory.hold("w2", "s", "t9", limit)
    await other.__aenter__()

    checking = asyncio.create_task(verifier.check(task_id, None, CHECKOUT))
    await eventually(lambda: memory.find_waits("w1", "s") != ())

    assert memory.find_waits("w1", "s") == (MemoryWait(task_id, NO_MEMORY, limit),)
    assert runtime.started == []
    await other.__aexit__(None, None, None)
    assert await asyncio.wait_for(checking, 5) is None
    assert [run.name for run in steps.runs] == ["Lint"]
