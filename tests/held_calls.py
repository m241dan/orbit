import asyncio
from collections import defaultdict
from datetime import timedelta

from orbit.agent.application.ports import ContainerPlace, Reply
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep
from orbit.protocol import TurnEndReason
from tests.agent_fakes import Call
from tests.waiting import eventually


class GatedSteps:
    """A step runner logging each step's start and end by its program, ``sh`` for a command,
    waiting first for the gate :attr:`gates` holds for that program, if any, and answering with
    :attr:`outcomes`' outcome for it, or a pass; :attr:`began` is set per program as it
    starts."""

    def __init__(self) -> None:
        self.log: list[str] = []
        self.gates: dict[str, asyncio.Event] = {}
        self.outcomes: dict[str, StepOutcome] = {}
        self.began: defaultdict[str, asyncio.Event] = defaultdict(asyncio.Event)

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        program = step.command[0]
        self.log.append(f"start {program}")
        self.began[program].set()
        gate = self.gates.get(program)
        if gate is not None:
            await gate.wait()
        self.log.append(f"end {program}")
        return self.outcomes.get(program, StepPassed("ok"))


class LengthSleep:
    """A sleep noting each length it's asked for in :attr:`asked`, and ending once the gate
    :attr:`gates` holds for that length opens; a length without one never ends."""

    def __init__(self, *opened: timedelta) -> None:
        self.asked: list[timedelta] = []
        self.gates: defaultdict[timedelta, asyncio.Event] = defaultdict(asyncio.Event)
        for length in opened:
            self.gates[length].set()

    async def __call__(self, duration: timedelta) -> None:
        self.asked.append(duration)
        await self.gates[duration].wait()


class HeldCalls:
    """A coder making each call it's told to through :attr:`calls` and keeping its reply's
    future in :attr:`replies`, until :attr:`done` is set, when it completes its task."""

    def __init__(self) -> None:
        self.calls: asyncio.Queue[tuple[str, dict[str, object]]] = asyncio.Queue()
        self.replies: list[asyncio.Future[Reply]] = []
        self.done = asyncio.Event()
        self.ready = asyncio.Event()

    async def play(self, call: Call) -> TurnEndReason:
        await call("get_task")
        self.ready.set()
        while not self.done.is_set():
            tool, arguments = await self.calls.get()
            self.replies.append(asyncio.ensure_future(call(tool, **arguments)))
        await call("complete_task", summary="Add a flag")
        return "completed"

    async def ask(self, tool: str, **arguments: object) -> asyncio.Future[Reply]:
        count = len(self.replies)
        await self.calls.put((tool, arguments))
        await eventually(lambda: len(self.replies) > count, poll=0)
        return self.replies[-1]
