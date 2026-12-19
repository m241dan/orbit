"""Paired tasks' landings across two workspaces one control plane serves: each side's verified
work parks, held with reason ``pair-integration``, until both have parked; the integration
check then runs in a pod of both sides' containers, starting the provider's service, waiting
for it to be ready, and running the consumer's step; a pass lands the provider, then the
consumer, its check run again if its base moved meanwhile; a failure gives both sides a fix and
lands neither; and an unpaired task lands while the pair is held."""

import asyncio
from dataclasses import dataclass

from orbit.agent.domain.containers import PAIR_LABEL, ContainerSpec
from orbit.agent.domain.mounts import CONTRACT_TARGET
from orbit.agent.domain.pair_integration import PAIR_INTEGRATION
from orbit.agent.domain.tools import CHECK_PEER
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import (
    AddTask,
    MergeHold,
    PairChanged,
    RunTasks,
    TaskMerged,
    TaskSpec,
)
from tests.agent_fakes import FakeStore, Script, board_of
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import state_of
from tests.pair_fakes import (
    ANSWER,
    QUESTION,
    WAIT,
    Pairing,
    Played,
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
    """Two sides, ``api`` providing and ``client`` consuming, whose pods ``runtime`` runs, their
    steps run by ``steps``, their merges noted in order in ``landings``, with their trees and
    stores."""

    runtime: FakeBuildRuntime
    steps: PlacedSteps
    landings: list[str]
    api_tree: SideTree
    client_tree: SideTree
    api_store: FakeStore
    client_store: FakeStore


async def paired_pods(
    api_scripts: list[Script], client_scripts: list[Script], *, ready: bool = True
) -> tuple[Pods, Pairing]:
    """``api`` and ``client`` paired by ``api``'s planner, their coders playing the scripts
    given, their pods' services answering ready unless not ``ready``, served by a plane that
    doesn't wait between asking."""
    runtime, steps, landings = FakeBuildRuntime(), PlacedSteps(), list[str]()
    runtime.answers = answering(ready=ready)
    api, client = (
        pod_side("api", runtime, steps, landings),
        pod_side("client", runtime, steps, landings),
    )
    api.side.launcher.scripts = api_scripts
    client.side.launcher.scripts = client_scripts
    paired = await pairing(api=api.side, client=client.side, sleep=no_wait)
    pods = Pods(runtime, steps, landings, api.tree, client.tree, api.store, client.store)
    return pods, paired


def pair_states(store: FakeStore) -> list[str]:
    """The states of the ``PairChanged`` events logged in ``store``, in order, each once in a
    row."""
    states = [e.payload.state for e in store.logged if isinstance(e.payload, PairChanged)]
    return [
        state for number, state in enumerate(states) if number == 0 or states[number - 1] != state
    ]


def merged(store: FakeStore) -> list[str]:
    """The ids of the tasks logged in ``store`` as merged, in order."""
    return [
        e.payload.task_id
        for e in store.logged
        if isinstance(e.payload, TaskMerged) and e.payload.result == "merged"
    ]


def fix_prompts(paired: Pairing, side: str) -> list[str]:
    """The prompts of the fixes on the board of ``side``, ``api`` or ``client``."""
    host = paired.api.host if side == "api" else paired.client.host
    return [state.task.prompt for state in board_of(host).tasks if state.fixes is not None]


def mounts_own(spec: ContainerSpec, own: str, other: str, contract_dir: str) -> bool:
    """Whether ``spec``, the container of the side ``own`` in a pod, on no network, mounts its
    own copy as an overlay, its own mirror and ``contract_dir`` read-only, the latter at the
    contract's target, and nothing of the side ``other``."""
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


async def landed(paired: Pairing) -> None:
    """Wait for ``paired``'s pair to land."""
    await eventually(lambda: paired.pair.state == "landed", timeout=WAIT)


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
    await eventually(lambda: pods.landings == ["api"], timeout=WAIT)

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
    assert pair_states(pods.client_store)[-4:] == ["integrating", "ready", "landing", "landed"]
    await paired.close()
