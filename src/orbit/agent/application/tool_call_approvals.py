import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from orbit.agent.application.approvals import Approvals, Held, Timer
from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    UNKNOWN,
    DecideToolCall,
    Event,
    ToolCallDecided,
    ToolCallDecision,
    ToolCallHeld,
)

type Answer = asyncio.Future[ToolCallDecision]

_LOOP_TIMER = Timer()


@dataclass(frozen=True)
class ToolCall:
    agent_id: str
    role: str
    server: str
    tool: str
    arguments: Mapping[str, Any]


@dataclass(frozen=True)
class Ruling:
    decision: ToolCallDecision
    held: timedelta


def number_call(request: ToolCallHeld) -> int:
    return request.call


class ToolCallApprovals:
    """Each call still held after an hour with no frontend connected expires; until told otherwise,
    no frontend is connected."""

    def __init__(
        self,
        post: Callable[[Event], None],
        save: Callable[[], Awaitable[None]],
        timer: Timer = _LOOP_TIMER,
    ) -> None:
        self._post = post
        self._save = save
        self._clock = timer.clock
        self._approvals = Approvals[ToolCallHeld, Answer](post, self._expired, timer, number_call)
        self._last = 0

    @property
    def waiting(self) -> tuple[ToolCallHeld, ...]:
        return self._approvals.waiting

    @property
    def last(self) -> int:
        return self._last

    async def ask(self, call: ToolCall, noted: Callable[[Ruling], None]) -> ToolCallDecision:
        """How ``call``, held until it's settled, was settled, ``noted`` as it is. Cancelled while
        held, it's withdrawn, which is noted, and the cancellation goes on."""
        self._last += 1
        request = ToolCallHeld(
            call=self._last,
            agent_id=call.agent_id,
            role=call.role,
            server=call.server,
            tool=call.tool,
            arguments=dict(call.arguments),
        )
        answer: Answer = asyncio.get_running_loop().create_future()
        started = self._clock()
        self._approvals.hold(request, answer)
        decision: ToolCallDecision = "withdrawn"
        try:
            await self._save()
            decision = await answer
        finally:
            self._settle(request.call, "withdrawn")
            noted(Ruling(decision, timedelta(seconds=self._clock() - started)))
        return decision

    def decide(self, command: DecideToolCall) -> None:
        """Settle the call ``command`` decides on and publish that. Raises :class:`Refused` as
        ``unknown`` for a call that isn't held."""
        decision: ToolCallDecision = "allowed" if command.decision == "allow" else "declined"
        if not self._settle(command.call, decision):
            raise Refused(UNKNOWN, f"No tool call {command.call} is waiting for approval.")

    def decline_all(self) -> None:
        for held in self._approvals.take_where(lambda _: True):
            self._answer(held, "declined")

    def replace(self, last: int) -> None:
        self.decline_all()
        self._last = last

    def note_viewers(self, count: int) -> None:
        self._approvals.note_viewers(count)

    def pause(self) -> None:
        self._approvals.pause()

    def unpause(self) -> None:
        self._approvals.unpause()

    def _settle(self, number: int, decision: ToolCallDecision) -> bool:
        held = self._approvals.take(number)
        if held is not None:
            self._answer(held, decision)
        return held is not None

    def _answer(self, held: Held[ToolCallHeld, Answer], decision: ToolCallDecision) -> None:
        self._post(ToolCallDecided(call=held.request.call, decision=decision))
        if not held.work.done():
            held.work.set_result(decision)

    async def _expired(self, held: Held[ToolCallHeld, Answer]) -> None:
        self._answer(held, "expired")
