"""Paired sides whose integration checks run in a fake runtime's pods: each side's coder works in
a tree that copies its work out under the side's own name and notes where it lands, its steps
and the pod's run through a step runner answering by name, and the commands spawned in the pod
answered as a test says, or held at their probes by a gate; coders that only finish; a sleep
that doesn't wait; and a workspace's mail whose chosen tasks are sides of a working pair."""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import (
    ASYNCIO_STREAM_LIMIT,
    Merge,
    Replay,
    Restore,
    RunningProcess,
)
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.workspace_pairs import WorkspacePairs
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import Pairing, find_first_fixed
from orbit.protocol import TurnEndReason
from tests.agent_fakes import Call, FakeHost, FakeStore, FakeTree, Script, checking
from tests.habitat_fakes import (
    Answer,
    Answers,
    FakeBuildRuntime,
    FakeCheckouts,
    FakeIdentityStates,
    PlacedSteps,
    Spawned,
)
from tests.habitat_hosts import LINT, ON
from tests.pair_fakes import Side, side

SERVICE = ("uv", "run", "serve")
"""The command of the service the proposed contract's provider starts."""

READY_URL = "http://localhost:8000/health"
"""The URL the proposed contract's service answers once it's ready."""

STEP = "step 1 (npm test)"
"""What the proposed contract's one integration step, run on the consumer's side, is called."""


class SideTree(FakeTree):
    """The coder's tree of the workspace ``workspace_id``, tracking a Dockerfile and a source
    file, whose copies are named for it, each merge it makes appended to ``landings`` and
    moving the base of the tree :attr:`moves`, if set, as another workspace's landing would;
    commits brought back from aside, replayed, count as one more commit of its own."""

    def __init__(self, workspace_id: str, landings: list[str]) -> None:
        super().__init__()
        self.workspace_id = workspace_id
        self.landings = landings
        self.moves: FakeTree | None = None
        self.path = f"/work/{workspace_id}-coder"
        self.tracked[self.base] = ["Dockerfile", "src/main.py"]

    async def copy(self, commit: str) -> str:
        self.copied.append(commit)
        return f"/work/{self.workspace_id}-copy-{len(self.copied)}"

    async def integrate(self) -> Merge:
        merge = await super().integrate()
        if merge.result == "merged":
            self.landings.append(self.workspace_id)
            if self.moves is not None:
                self.moves.base = "moved"
        return merge

    async def replay_aside(self, start: str, end: str) -> Replay:
        replay = await super().replay_aside(start, end)
        self.agent_commits += 1
        return replay

    async def restore_aside(self, start: str, end: str) -> Restore:
        restore = await super().restore_aside(start, end)
        self.agent_commits += int(restore == "replayed")
        return restore


@dataclass(frozen=True)
class PodSide:
    """A workspace served, ``side``, with the ``tree`` its coder works in and the ``store`` its
    sessions are kept in."""

    side: Side
    tree: SideTree
    store: FakeStore


def pod_side(
    workspace_id: str,
    runtime: FakeBuildRuntime,
    steps: PlacedSteps,
    landings: list[str],
    **options: Any,
) -> PodSide:
    """The workspace ``workspace_id`` running its turns, its steps and its pairs' pods through
    ``runtime``, its Lint check and integration steps through ``steps``, its merges noted in
    ``landings``, its contracts' files under ``/state/contracts``, with the other ``options``
    :func:`side` takes."""
    return pod_side_on(SideTree(workspace_id, landings), FakeStore(), runtime, steps, **options)


def pod_side_on(
    tree: SideTree, store: FakeStore, runtime: FakeBuildRuntime, steps: PlacedSteps, **options: Any
) -> PodSide:
    """The workspace ``tree`` is named for, its coder working in ``tree`` and its sessions kept
    in ``store``, served as :func:`pod_side` serves it, as a restart serves it again on the
    tree and store it had."""
    workspace_id = tree.workspace_id
    mirror = f"/state/mirrors/{workspace_id}.git"

    async def write_contract(contract: Contract) -> str:
        return f"/state/contracts/{contract.id}/{contract.version}"

    async def no_uploads() -> str | None:
        return None

    slices = BootstrapSlices(runtime, ON.tools_image, {})
    made = side(
        workspace_id,
        store=store,
        tree=tree,
        host=FakeHost(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), mirror),
        verification=checking((LINT,), steps),
        mounts=RunMounts(workspace_id, FakeCheckouts(), mirror, no_uploads, write_contract),
        gateway=GatewayLink(runtime, "orbit", workspace_id),
        containers=TurnContainers(FakeIdentityStates(), slices, ON.bootstrap_image),
        habitat_runtime=runtime,
        **options,
    )
    return PodSide(made, tree, store)


def answering(*, ready: bool = True) -> Answers:
    """Commands answered as a pod's are: a probe of a service's readiness exits 0, or 7 unless
    ``ready``, and anything else, a service, keeps running."""

    def answer(spawned: Spawned) -> Answer:
        if spawned.command[0] == "sh":
            return Answer(0 if ready else 7)
        return Answer(None)

    return answer


def is_probe(spawned: Spawned) -> bool:
    """Whether ``spawned`` asks whether a service is ready."""
    return spawned.command[0] == "sh"


class GatedProbes(FakeBuildRuntime):
    """A fake runtime answering commands as :func:`answering` does, each probe of a service's
    readiness, once spawned and recorded, held until :attr:`gate` is set, and each pod's
    removal, once noted in :attr:`stopping`, held while :attr:`stop_gate`, at first set, isn't."""

    def __init__(self) -> None:
        super().__init__()
        self.answers = answering()
        self.gate = asyncio.Event()
        self.stop_gate = asyncio.Event()
        self.stop_gate.set()
        self.stopping: list[str] = []

    async def stop_pod(self, pod_id: str) -> None:
        self.stopping.append(pod_id)
        await self.stop_gate.wait()
        await super().stop_pod(pod_id)

    @asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> AsyncIterator[RunningProcess]:
        async with super().spawn(container_id, command, cwd, env, limit) as process:
            if is_probe(self.spawned[-1]):
                await self.gate.wait()
            yield process


def finishes(summary: str, gate: asyncio.Event | None = None) -> Script:
    """A coder that fetches its task and, once ``gate`` is set, if given, claims it done with
    ``summary``."""

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        if gate is not None:
            await gate.wait()
        await call("complete_task", summary=summary)
        return "completed"

    return script


async def no_wait(duration: timedelta) -> None:
    """Wait out none of ``duration``, letting others run once."""
    await asyncio.sleep(0)


PARKED_PAIR = TaskPair(
    "p1", "w1", TaskRef("w1", "s1", "1"), TaskRef("w2", "s1", "9"), "k1", "working", 0, 0
)
"""A working pair of the task ``1`` of ``w1``, providing, and one of ``w2``."""

PARKED_CONTRACT = Contract("k1", "p1", 1, "GET /items.", {}, (), ())
"""The contract binding :data:`PARKED_PAIR`."""


class PairedMail(WorkspacePairs):
    """The mail of the workspace ``w1``, whose tasks ``paired``, and the fixes of them, as
    ``find_fixed`` gives the task each fixes, are sides of a working pair; each task it's told
    has its work parked is noted in :attr:`parked`."""

    def __init__(self, paired: set[str], find_fixed: Callable[[str], str | None]) -> None:
        super().__init__("w1", lambda: "s1", lambda: None, find_fixed)
        self.paired = paired
        self.fixed = find_fixed
        self.parked: list[str] = []

    async def find_pairing(self, task_id: str) -> Pairing | None:
        first = find_first_fixed(task_id, self.fixed)
        if first not in self.paired:
            return None
        task = TaskRef("w1", "s1", first)
        return Pairing(replace(PARKED_PAIR, provider=task), task, "provider", PARKED_CONTRACT)

    async def note_parked(self, pairing: Pairing) -> None:
        self.parked.append(pairing.task.task_id)
