import asyncio
from dataclasses import dataclass, replace

from orbit.agent.application.ports import ContainerPlace, Merge
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.coder_tree import word_recheck_unmade
from orbit.agent.domain.containers import PAIR_LABEL, BindMount, ContainerSpec
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.mounts import CONTRACT_TARGET
from orbit.agent.domain.pair_integration import (
    LANDING_CONFLICT,
    LANDING_HALTED,
    LANDING_HELD,
)
from orbit.agent.domain.tools import CHECK_PEER
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import (
    PAIR_INTEGRATION,
    AddTask,
    MergeHold,
    Notice,
    PairChanged,
    ReleaseHold,
    ResumeStorage,
    RunTasks,
    TaskMerged,
    TaskSpec,
)
from tests.agent_fakes import FakeStore, Script, board_of, publish
from tests.habitat_fakes import FakeBuildRuntime, FakeSpecCopies, PlacedSteps
from tests.habitat_hosts import LINT, state_of
from tests.merge_hold_helpers import FAILED, STRESS
from tests.pair_fakes import (
    ANSWER,
    QUESTION,
    WAIT,
    Pairing,
    Played,
    Serves,
    accept,
    answers,
    asks,
    make_talk,
    outcome_of,
    pairing,
)
from tests.pair_pods import (
    READY_URL,
    SERVICE,
    STEP,
    SideTree,
    answering,
    finishes,
    is_probe,
    no_wait,
    pod_side,
)
from tests.waiting import eventually


@dataclass
class Pods:
    runtime: FakeBuildRuntime
    steps: PlacedSteps
    landings: list[str]
    api_tree: SideTree
    client_tree: SideTree
    api_store: FakeStore
    client_store: FakeStore


HOLD = Hold("stress", "c4", "Stress tests", FAILED, 1)


async def paired_pods(
    api_scripts: list[Script],
    client_scripts: list[Script],
    *,
    ready: bool = True,
    steps: PlacedSteps | None = None,
    held: bool = False,
) -> tuple[Pods, Pairing]:
    runtime, landings = FakeBuildRuntime(), list[str]()
    steps = steps or PlacedSteps()
    runtime.answers = answering(ready=ready)
    api, client = (
        pod_side("api", runtime, steps, landings, sets=(STRESS,) if held else ()),
        pod_side("client", runtime, steps, landings),
    )
    api.store.holds = (HOLD,) if held else ()
    api.side.launcher.scripts = api_scripts
    client.side.launcher.scripts = client_scripts
    paired = await pairing(api=api.side, client=client.side, serves=Serves(sleep=no_wait))
    pods = Pods(runtime, steps, landings, api.tree, client.tree, api.store, client.store)
    return pods, paired


def pair_states(store: FakeStore) -> list[str]:
    states = [e.payload.state for e in store.logged if isinstance(e.payload, PairChanged)]
    return [
        state for number, state in enumerate(states) if number == 0 or states[number - 1] != state
    ]


def merged(store: FakeStore) -> list[str]:
    return [
        e.payload.task_id
        for e in store.logged
        if isinstance(e.payload, TaskMerged) and e.payload.result == "merged"
    ]


def fix_prompts(paired: Pairing, side: str) -> list[str]:
    host = paired.api.host if side == "api" else paired.client.host
    return [state.task.prompt for state in board_of(host).tasks if state.fixes is not None]


def spec_copies(host: WorkspaceHost) -> FakeSpecCopies:
    mounts = host.agents.mounts
    assert mounts is not None
    copies = mounts._spec_copies
    assert isinstance(copies, FakeSpecCopies)
    return copies


def mounts_own(spec: ContainerSpec, own: str, other: str, contract_dir: str) -> bool:
    sources = {bind.source: bind for bind in spec.binds}
    contract = sources[contract_dir]
    found = (
        sources[f"/work/{own}-copy-1"].mode,
        sources[f"/state/mirrors/{own}.git"].mode,
        (contract.target, contract.mode),
        [source for source in sources if other in source],
        spec.network,
    )
    return found == ("overlay", "read-only", (CONTRACT_TARGET, "read-only"), [], "none")


class PausedStep(PlacedSteps):
    """The integration step sets :attr:`reached` as it starts, then waits for :attr:`go`."""

    def __init__(self) -> None:
        super().__init__()
        self.reached = asyncio.Event()
        self.go = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.name == STEP:
            self.reached.set()
            await self.go.wait()
        return await super().__call__(step, root, place)


class FailingRecheck(PlacedSteps):
    """Lint fails once, the first time it runs after ``api``'s work landed, as a recheck after a
    rebase does."""

    def __init__(self) -> None:
        super().__init__()
        self.landings: list[str] = []
        self.failed = False

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.name == LINT.name and self.landings == ["api"] and not self.failed:
            self.failed = True
            return StepFailed("1 lint error")
        return await super().__call__(step, root, place)


def refused(store: FakeStore, notices: str) -> bool:
    told = [e.payload.message for e in store.logged if isinstance(e.payload, Notice)]
    return pair_states(store)[-2:] == ["landing", "working"] and any(notices in m for m in told)


async def landed(paired: Pairing) -> None:
    await eventually(lambda: paired.pair.state == "landed", timeout=WAIT)


async def logged_landed(store: FakeStore) -> None:
    """The pair lands before its sides' hosts write the change to their logs."""
    await eventually(lambda: pair_states(store)[-1:] == ["landed"], timeout=WAIT)


async def test_a_pair_passing_its_integration_pod_lands_the_provider_then_the_consumer() -> None:
    talk, api_played, client_played = make_talk(), Played([]), Played([])
    pods, paired = await paired_pods([asks(api_played, talk)], [answers(client_played, talk)])

    await accept(paired)
    await landed(paired)

    assert api_played.of(CHECK_PEER)[0].text.endswith(ANSWER)
    assert client_played.of(CHECK_PEER)[0].text.endswith(QUESTION)
    assert pods.landings == ["api", "client"]
    [(pod, containers)] = pods.runtime.pods.items()
    assert pods.runtime.pod_labels[pod] == {PAIR_LABEL: paired.pair.id}
    api_spec, client_spec = pods.runtime.specs_of(pod)
    [contract] = paired.store.contracts.values()
    contract_dir = f"/state/contracts/{contract.id}/1"
    assert mounts_own(api_spec, "api", "client", contract_dir)
    assert mounts_own(client_spec, "client", "api", contract_dir)
    [service, *probes] = pods.runtime.spawned
    assert (service.container_id, service.command, service.cwd) == (
        containers[0],
        SERVICE,
        "/work/api-copy-1",
    )
    assert [probe.command[-1] for probe in probes] == [READY_URL]
    [step] = [run for run in pods.steps.runs if run.name == STEP]
    assert step.root == "/work/client-copy-1"
    assert pods.runtime.stopped_pods == [pod]
    await logged_landed(pods.api_store)
    assert pair_states(pods.api_store) == [
        "draft",
        "working",
        "integrating",
        "ready",
        "landing",
        "landed",
    ]
    await paired.close()


async def test_a_failing_step_gives_both_sides_a_fix_and_lands_once_both_fixes_pass() -> None:
    talk = make_talk()
    pods, paired = await paired_pods(
        [asks(Played([]), talk), finishes("Fixed the API.")],
        [answers(Played([]), talk), finishes("Fixed the client.")],
    )
    pods.steps.outcomes[STEP] = StepFailed("1 failed: GET /items")

    await accept(paired)
    await eventually(lambda: fix_prompts(paired, "api") and fix_prompts(paired, "client"))

    [api_fix], [client_fix] = fix_prompts(paired, "api"), fix_prompts(paired, "client")
    failed = f"The integration check failed at {STEP}, run in client"
    assert api_fix.startswith(f"{failed} (the other side): 1 failed: GET /items")
    assert client_fix.startswith(f"{failed} (your side): 1 failed: GET /items")
    assert pods.landings == []
    await eventually(lambda: paired.pair.state == "working")
    assert pods.runtime.stopped_pods == ["pod-1"]

    pods.steps.outcomes.clear()
    await outcome_of(paired.api_connection, RunTasks())
    await outcome_of(paired.client_connection, RunTasks())
    await landed(paired)

    assert pods.landings == ["api", "client"]
    assert len(pods.runtime.pods) == 2
    assert pods.api_tree.replayed_aside and pods.client_tree.replayed_aside
    await paired.close()


async def test_a_service_never_ready_gives_both_sides_a_fix_naming_it() -> None:
    pods, paired = await paired_pods(
        [finishes("Served the items.")], [finishes("Listed the items.")], ready=False
    )

    await accept(paired)
    await eventually(lambda: fix_prompts(paired, "api") and fix_prompts(paired, "client"))

    [api_fix] = fix_prompts(paired, "api")
    assert api_fix.startswith(
        "The integration check failed at service uv run serve, run in api (your side): "
        f"It didn't answer {READY_URL} within 120 seconds."
    )
    assert len([each for each in pods.runtime.spawned if is_probe(each)]) == 120
    assert pods.landings == []
    await paired.close()


async def test_an_unpaired_task_lands_while_its_workspaces_paired_task_is_held() -> None:
    gate = asyncio.Event()
    pods, paired = await paired_pods(
        [finishes("Served the items."), finishes("Tidied the README.")],
        [finishes("Listed the items.", gate)],
    )

    await accept(paired)
    await eventually(lambda: bool(state_of(paired.api.host).merge_holds), timeout=WAIT)
    [hold] = state_of(paired.api.host).merge_holds
    assert hold == MergeHold(set=paired.pair.id, commit=hold.commit, reason=PAIR_INTEGRATION)
    await outcome_of(paired.api_connection, AddTask(task=TaskSpec(prompt="Tidy the README.")))
    await outcome_of(paired.api_connection, RunTasks())
    await eventually(
        lambda: pods.landings == ["api"] and len(merged(pods.api_store)) == 1, timeout=WAIT
    )

    [unpaired] = merged(pods.api_store)
    assert unpaired != paired.pair.provider.task_id
    assert paired.pair.state == "working"
    gate.set()
    await landed(paired)

    assert pods.landings == ["api", "api", "client"]
    assert merged(pods.api_store) == [unpaired, paired.pair.provider.task_id]
    assert not state_of(paired.api.host).merge_holds
    await paired.close()


async def test_the_consumers_check_runs_again_when_its_base_moved_after_the_provider_landed() -> (
    None
):
    pods, paired = await paired_pods([finishes("Served the items.")], [finishes("Listed them.")])
    pods.api_tree.moves = pods.client_tree

    await accept(paired)
    await landed(paired)

    assert pods.landings == ["api", "client"]
    assert len(pods.runtime.pods) == 2
    assert pods.client_tree.replayed_aside
    await logged_landed(pods.client_store)
    assert pair_states(pods.client_store)[-4:] == ["integrating", "ready", "landing", "landed"]
    await paired.close()


async def test_a_landing_refused_while_the_providers_merges_are_held_lands_once_released() -> None:
    pods, paired = await paired_pods(
        [finishes("Served the items.")], [finishes("Listed them.")], held=True
    )

    await accept(paired)
    await eventually(lambda: refused(pods.client_store, LANDING_HELD), timeout=WAIT)
    assert pods.landings == []
    await outcome_of(paired.api_connection, ReleaseHold())
    await landed(paired)

    assert pods.landings == ["api", "client"]
    assert fix_prompts(paired, "api") == fix_prompts(paired, "client") == []
    await paired.close()


async def test_a_landing_refused_while_the_providers_session_is_halted_lands_once_lifted() -> None:
    steps = PausedStep()
    pods, paired = await paired_pods(
        [finishes("Served the items.")], [finishes("Listed them.")], steps=steps
    )

    await accept(paired)
    await asyncio.wait_for(steps.reached.wait(), WAIT)
    pods.api_store.append_failure = "disk full"
    await publish(paired.api.host, Notice(message="n"))
    await eventually(lambda: paired.api.host.storage_halted)
    steps.go.set()
    await eventually(lambda: refused(pods.client_store, LANDING_HALTED), timeout=WAIT)
    assert pods.landings == []
    pods.api_store.append_failure = None
    await outcome_of(paired.api_connection, ResumeStorage())
    await landed(paired)

    assert pods.landings == ["api", "client"]
    assert fix_prompts(paired, "api") == fix_prompts(paired, "client") == []
    await paired.close()


async def test_a_consumer_failing_its_recheck_gets_a_fix_and_lands_alone_once_it_parks() -> None:
    steps = FailingRecheck()
    pods, paired = await paired_pods(
        [finishes("Served the items.")],
        [finishes("Listed them."), finishes("Fixed the lint.")],
        steps=steps,
    )
    steps.landings = pods.landings
    pods.client_tree.merges = [Merge("rebased")]

    await accept(paired)
    await eventually(lambda: fix_prompts(paired, "client"), timeout=WAIT)

    [fix] = fix_prompts(paired, "client")
    assert fix.startswith("The paired work didn't land: Lint failed after rebasing\n\n")
    assert fix_prompts(paired, "api") == []
    assert pods.landings == ["api"]
    await outcome_of(paired.client_connection, RunTasks())
    await landed(paired)

    assert pods.landings == ["api", "client"]
    assert merged(pods.api_store) == [paired.pair.provider.task_id]
    await paired.close()


async def test_a_consumer_landed_after_a_rebase_rechecks_against_a_copy_of_the_new_bases_spec() -> (
    None
):
    pods, paired = await paired_pods([finishes("Served the items.")], [finishes("Listed them.")])
    tree = pods.client_tree
    tree.merges = [Merge("rebased")]
    tree.rebased_bases = ["moved"]
    tree.tracked["moved"] = [*tree.tracked[tree.base], "spec/orbit.toml"]
    tree.files["moved", "spec/orbit.toml"] = "[bug-regression]\n"

    await accept(paired)
    await landed(paired)

    copy = BindMount("/state/checkouts/client/spec-copy-1", f"{tree.path}/spec", "read-only")
    rechecks = [spec for _, spec in pods.runtime.started if copy in spec.binds]
    assert len(rechecks) == 1
    assert pods.landings == ["api", "client"]
    await paired.close()


async def test_a_consumer_whose_recheck_copy_cant_be_made_stays_parked_and_lands_once_made() -> (
    None
):
    pods, paired = await paired_pods(
        [finishes("Served the items.")],
        [finishes("Listed them."), finishes("Retried the landing.")],
    )
    tree = pods.client_tree
    tree.merges = [Merge("rebased")]
    tree.rebased_bases = ["moved"]
    tree.tracked["moved"] = [*tree.tracked[tree.base], "spec/orbit.toml"]
    tree.files["moved", "spec/orbit.toml"] = "[bug-regression]\n"
    copies = spec_copies(paired.client.host)
    copies.failure = "disk full"

    await accept(paired)
    await eventually(lambda: fix_prompts(paired, "client"), timeout=WAIT)

    [fix] = fix_prompts(paired, "client")
    unmade = word_recheck_unmade("disk full", tree.branch)
    assert fix.startswith(f"The paired work didn't land: {unmade}\n\n")
    assert pods.landings == ["api"]
    copies.failure = None
    await outcome_of(paired.client_connection, RunTasks())
    await landed(paired)

    assert pods.landings == ["api", "client"]
    await paired.close()


async def test_a_consumer_landed_after_a_rebase_rechecks_with_its_pairs_latest_contract() -> None:
    pods, paired = await paired_pods([finishes("Served the items.")], [finishes("Listed them.")])
    tree = pods.client_tree
    tree.merges = [Merge("rebased")]
    tree.rebased_bases = ["moved"]
    tree.tracked["moved"] = [*tree.tracked[tree.base], "spec/orbit.toml"]
    tree.files["moved", "spec/orbit.toml"] = "[bug-regression]\n"
    [first] = paired.store.contracts.values()
    latest = replace(first, version=2, text="GET /items?page=1.")
    await paired.store.save_contract(latest)

    await accept(paired)
    await landed(paired)

    contract = BindMount(f"/state/contracts/{latest.id}/2", CONTRACT_TARGET, "read-only")
    copy = BindMount("/state/checkouts/client/spec-copy-1", f"{tree.path}/spec", "read-only")
    [recheck] = [spec for _, spec in pods.runtime.started if copy in spec.binds]
    assert contract in recheck.binds
    assert pods.landings == ["api", "client"]
    await paired.close()


async def test_a_consumer_conflicting_on_the_moved_base_gets_a_fix_that_runs_and_lands() -> None:
    pods, paired = await paired_pods(
        [finishes("Served the items.")],
        [finishes("Listed them."), finishes("Resolved the conflict.")],
    )
    pods.api_tree.moves = pods.client_tree
    pods.client_tree.replays = ["dropped"]
    pods.client_tree.restores = ["applied"]

    await accept(paired)
    await eventually(lambda: fix_prompts(paired, "client"), timeout=WAIT)

    [fix] = fix_prompts(paired, "client")
    assert fix.startswith(f"The paired work didn't land: {LANDING_CONFLICT}\n\n")
    assert pods.landings == ["api"]
    await outcome_of(paired.client_connection, RunTasks())
    await landed(paired)

    [fixed] = [state for state in board_of(paired.client.host).tasks if state.fixes is not None]
    assert fixed.status == "completed"
    assert len(pods.client_tree.restored_aside) == 1
    assert pods.landings == ["api", "client"]
    await paired.close()
