import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.appeals import (
    NO_APPEALS,
    NOTHING_TO_APPEAL,
    Appeal,
    word_appeal_reply,
    word_appeal_waiting,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tools import ANSWER_APPEAL, APPEAL_SPEC
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited
from orbit.protocol import Settings, TaskSpec, TurnEndReason
from orbit.tracing import AttributeKey, NoSpan, SpanEventName, use_span
from tests.agent_fakes import RUN_PLACE, Call, Script, SeenLine, build_desk, steps_chat
from tests.waiting import eventually

TEST = "spec/bug-regression/test_parse.py"
APPEALING = {"test": TEST, "kind": "behaviour", "reason": "The plan drops the rule."}
OPENED = Appeal("A1", "1", TEST, "behaviour", "The plan drops the rule.")
BUSY = "Orbit is already verifying your work; wait for that reply."


class OpenHook:
    """Opens appeals with the next of ``answers``, once :attr:`gate`, if set, opens; ``heard``
    lists the task ids and arguments it got."""

    def __init__(self, *answers: Appeal | ArgumentsRefused) -> None:
        self.answers = list(answers)
        self.heard: list[tuple[str, Mapping[str, Any]]] = []
        self.gate: asyncio.Event | None = None

    async def __call__(
        self, task_id: str, arguments: Mapping[str, Any]
    ) -> Appeal | ArgumentsRefused:
        self.heard.append((task_id, arguments))
        if self.gate is not None:
            await self.gate.wait()
        return self.answers.pop(0)


async def offer(task_id: str) -> bool:
    return True


async def withhold(task_id: str) -> bool:
    return False


async def run_coder(
    script: Script,
    hook: OpenHook | None = None,
    appealable: Callable[[str], Awaitable[bool]] = offer,
) -> tuple[Outcome, AgentDesk, TaskBoard]:
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="Fix the crash."))
    desk, _ = build_desk(ignore_awaited, script)
    desk.appeal_spec = hook
    desk.appealable = appealable
    run = AgentRun(task_id, Tasks(board, ignore_awaited), None, desk)
    outcome = await asyncio.wait_for(run.run(NotTaken(), ".", place=RUN_PLACE), 5)
    return outcome, desk, board


def appealing(replies: list[Reply], times: int = 1) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        for _ in range(times):
            replies.append(await call(APPEAL_SPEC, **APPEALING))
        return "completed"

    return script


async def test_an_accepted_appeal_ends_the_run_pending_with_its_reason_and_id() -> None:
    replies: list[Reply] = []
    hook = OpenHook(OPENED)

    outcome, _, _ = await run_coder(appealing(replies, 2), hook)

    assert replies[0] == Reply(word_appeal_reply(OPENED))
    assert replies[1].is_error and "answer to its appeal" in replies[1].text
    assert hook.heard == [("1", APPEALING)]
    assert (outcome.status, outcome.reason, outcome.appeal) == (
        "pending",
        word_appeal_waiting("A1"),
        "A1",
    )


async def test_a_refused_appeal_is_returned_and_the_coder_keeps_working() -> None:
    replies: list[Reply] = []
    hook = OpenHook(ArgumentsRefused("No."), OPENED)

    outcome, _, _ = await run_coder(appealing(replies, 2), hook)

    assert replies == [Reply("No.", is_error=True), Reply(word_appeal_reply(OPENED))]
    assert outcome.appeal == "A1"


async def test_an_appeal_with_orbit_taking_none_is_refused() -> None:
    replies: list[Reply] = []

    outcome, _, _ = await run_coder(appealing(replies))

    assert replies == [Reply(NO_APPEALS, is_error=True)]
    assert outcome.appeal is None


async def test_an_appeal_not_offered_the_task_is_refused_without_the_hook() -> None:
    replies: list[Reply] = []
    hook = OpenHook(OPENED)

    outcome, _, _ = await run_coder(appealing(replies), hook, withhold)

    assert replies == [Reply(NOTHING_TO_APPEAL, is_error=True)]
    assert hook.heard == []
    assert outcome.appeal is None


async def test_a_second_appeal_while_the_first_opens_is_refused() -> None:
    replies: list[Reply] = []
    hook = OpenHook(OPENED)
    hook.gate = asyncio.Event()

    async def appeals_twice(call: Call) -> TurnEndReason:
        await call("get_task")
        first = asyncio.ensure_future(call(APPEAL_SPEC, **APPEALING))
        await eventually(lambda: bool(hook.heard))
        replies.append(await call(APPEAL_SPEC, **APPEALING))
        assert hook.gate is not None
        hook.gate.set()
        replies.append(await first)
        return "completed"

    outcome, _, _ = await run_coder(appeals_twice, hook)

    assert replies == [Reply(BUSY, is_error=True), Reply(word_appeal_reply(OPENED))]
    assert outcome.appeal == "A1"


async def test_a_cancelled_appeal_leaves_the_coder_working() -> None:
    replies: list[Reply] = []
    hook = OpenHook(OPENED, OPENED)
    hook.gate = asyncio.Event()

    async def cancels_then_appeals(call: Call) -> TurnEndReason:
        await call("get_task")
        first = asyncio.ensure_future(call(APPEAL_SPEC, **APPEALING))
        await eventually(lambda: bool(hook.heard))
        first.cancel()
        with suppress(asyncio.CancelledError):
            await first
        assert hook.gate is not None
        hook.gate.set()
        replies.append(await call(APPEAL_SPEC, **APPEALING))
        return "completed"

    outcome, _, _ = await run_coder(cancels_then_appeals, hook)

    assert replies == [Reply(word_appeal_reply(OPENED))]
    assert outcome.appeal == "A1"


async def test_a_planner_answering_with_orbit_taking_no_appeals_is_refused() -> None:
    replies: list[Reply] = []

    async def answers(call: Call) -> TurnEndReason:
        replies.append(await call(ANSWER_APPEAL, appeal="A1", verdict="keep", note="Right."))
        return "completed"

    chat, _, _ = steps_chat(answers)
    async for _ in chat.run_turn("turn", "Answer it.", Settings(), SeenLine()):
        pass

    assert replies == [Reply(NO_APPEALS, is_error=True)]


@dataclass(frozen=True, eq=False)
class EventSpan(NoSpan):
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def event(self, name: str, attributes: Mapping[str, Any] | None = None) -> None:
        self.events.append((name, dict(attributes or {})))


async def test_an_accepted_appeal_is_counted_on_the_task_span_with_its_kind_and_lens() -> None:
    replies: list[Reply] = []
    opened = replace(OPENED, kind="repair", lens="bugs-reviewer")
    span = EventSpan("task")

    with use_span(span):
        await run_coder(appealing(replies), OpenHook(opened))

    assert (
        SpanEventName.SPEC_APPEALED,
        {
            AttributeKey.APPEAL_ID: "A1",
            AttributeKey.APPEAL_KIND: "repair",
            AttributeKey.APPEAL_LENS: "bugs-reviewer",
        },
    ) in span.events
