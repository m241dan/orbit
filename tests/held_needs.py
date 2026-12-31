import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from orbit.agent.application.ports import ContainerPlace, Reply, TreeFailed
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, FakeTree, Script, send
from tests.habitat_fakes import PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import builder_tasks, built
from tests.held_calls import LengthSleep
from tests.recipe_hosts import CODEC, COPY, NEW_HABITAT, NEW_SLICE, PROTOC, Rig, make_rig
from tests.waiting import eventually

PROTOC_NEED = {"needs": ["protoc"], "reason": "It compiles .proto files."}


type Step = Callable[[Call, Coder], Awaitable[None]]


@dataclass
class Coder:
    """A coder asking for protoc with a ``needs_habitat`` call, doing what :attr:`meanwhile`
    does while the call is held, then what :attr:`then` does once it's answered, before
    completing its task; every reply is kept in :attr:`replies`, :attr:`asked` is set as its
    first call is made, and that call goes on in :attr:`asking` even if the coder is stopped."""

    then: Step | None = None
    meanwhile: Step | None = None
    replies: list[Reply] = field(default_factory=list)
    asked: asyncio.Event = field(default_factory=asyncio.Event)
    prompts: list[str] = field(default_factory=list)
    asking: asyncio.Future[Reply] | None = None

    async def play(self, call: Call) -> TurnEndReason:
        self.prompts.append((await call("get_task")).text)
        asking = self.asking = asyncio.ensure_future(call("needs_habitat", **PROTOC_NEED))
        self.asked.set()
        if self.meanwhile is not None:
            await self.meanwhile(call, self)
        self.replies.append(await asyncio.shield(asking))
        if self.then is not None:
            await self.then(call, self)
        await call("complete_task", summary="Add the codec")
        return "completed"


async def runs_protoc(call: Call, coder: Coder) -> None:
    coder.replies.append(await call("run_command", command="protoc --version"))


def proposes_once(rig: list[Rig], gate: asyncio.Event | None = None, **proposal: Any) -> Script:
    """A forge smith proposing a Dockerfile adding protoc once ``gate``, if any, opens."""

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        if gate is not None:
            await gate.wait()
        made = rig[0]
        made.runtime.habitat_id, made.runtime.slice_id = NEW_HABITAT, NEW_SLICE
        made.checkouts.copy_changes[COPY] = {"Dockerfile": PROTOC}
        arguments = {"dockerfile_path": "Dockerfile", "notes": "Adds protoc.", **proposal}
        made.builder_replies.append((await call("propose_habitat", **arguments)).text)
        return "completed"

    return script


async def start_asking(
    coder: Coder, *scripts: Script, made: list[Rig] | None = None, **options: Any
) -> Rig:
    """A host whose coder plays ``coder`` and whose later agents play ``scripts``, its limit on
    a need's wait never passing unless ``options`` give a sleep, returned once the coder asked."""
    rigs: list[Rig] = [] if made is None else made
    options.setdefault("sleep", LengthSleep())
    rig = make_rig((coder.play, *scripts), rigs, **options)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await asyncio.wait_for(coder.asked.wait(), 10)
    return rig


async def until_ended(rig: Rig, task_id: str = "1") -> None:
    await eventually(lambda: rig.session._board.get(task_id).status not in UNSETTLED_STATUSES)


async def until_builders_ended(rig: Rig, count: int = 1) -> None:
    def have_ended() -> bool:
        states = builder_tasks(rig.session)
        return len(states) >= count and all(
            state.status not in UNSETTLED_STATUSES for state in states[:count]
        )

    await eventually(have_ended)


class UnwritableWork(WrittenCheckouts):
    """Checkouts that won't take files written into the coder's checkout."""

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        if path == FakeTree.path:
            raise TreeFailed("disk full")
        await super().write_files(path, files)


class HeldCommands(PlacedSteps):
    """Placed steps holding each command run in the coder's checkout until :attr:`opened` is
    set, with :attr:`holding` set once one is held."""

    def __init__(self) -> None:
        super().__init__()
        self.holding = asyncio.Event()
        self.opened = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if (step.name, root) == ("command", FakeTree.path):
            self.holding.set()
            await self.opened.wait()
        return await super().__call__(step, root, place)
