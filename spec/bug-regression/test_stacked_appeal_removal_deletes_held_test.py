import asyncio
from datetime import UTC, datetime

from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.sessions import SavedWaiting, SessionRecord
from orbit.agent.domain.tools import ANSWER_APPEAL, APPEAL_SPEC
from orbit.protocol import AddTask, RunTasks, TaskSpec, TaskState, TurnEndReason
from tests.agent_fakes import (
    Call,
    FakeStore,
    FakeTree,
    Script,
    send,
    session_for,
    work_lane_of,
)
from tests.merge_hold_helpers import FAILED, STRESS
from tests.waiting import eventually

HELD_TEST = "spec/bug-regression/test_held_only.py"
HELD_TEXT = "def test_held_only():\n    assert parse('') == 3\n"
REMOVE_NOTE = "The plan makes parse('') raise now."


def appeals(appealed: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = await call(
            APPEAL_SPEC, test=HELD_TEST, kind="behaviour", reason="The plan changes it."
        )
        appealed.append(reply.text)
        return "completed"

    return script


def completes() -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("complete_task", summary="Fixed")
        return "completed"

    return script


def answers(answered: list[str], gate: asyncio.Event) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await gate.wait()
        reply = await call(ANSWER_APPEAL, appeal="A1", verdict="remove", note=REMOVE_NOTE)
        answered.append(reply.text)
        return "completed"

    return script


WHEN = datetime(2026, 1, 1, tzinfo=UTC)
EARLIER = TaskState(id="1", task=TaskSpec(prompt="Add parse."), status="completed")


def store_with_held_work() -> FakeStore:
    store = FakeStore()
    store.saved.append(
        SessionRecord(
            id="saved",
            name="earlier work",
            created=WHEN,
            last_active=WHEN,
            tasks=(EARLIER,),
            last_task=1,
            waiting=(SavedWaiting(state=EARLIER, count=1, subjects=("Subject of c1",)),),
        )
    )
    store.holds = (Hold("stress", "base", "Stress tests", FAILED, 1),)
    return store


def stacked_tree() -> FakeTree:
    tree = FakeTree()
    tree.agent_commits = 1
    held = "c1"
    tree.tracked = {tree.base: ["spec/orbit.toml"], held: ["spec/orbit.toml", HELD_TEST]}
    tree.files = {
        (tree.base, "spec/orbit.toml"): "",
        (held, "spec/orbit.toml"): "",
        (held, HELD_TEST): HELD_TEXT,
    }
    return tree


async def test_a_removal_agreed_after_the_run_ends_deletes_a_test_only_held_work_holds() -> None:
    tree = stacked_tree()
    appealed, answered, gate = list[str](), list[str](), asyncio.Event()
    session, _, launcher = session_for(
        appeals(appealed), completes(), tree=tree, store=store_with_held_work(), sets=(STRESS,)
    )
    launcher.planner_turns = [answers(answered, gate)]
    await session.open_latest()
    await send(session, AddTask(task=TaskSpec(prompt="Fix the crash.")))
    await send(session, RunTasks())
    await eventually(lambda: len(appealed) == 1)
    lane = work_lane_of(session)
    assert lane is not None
    await eventually(lambda: lane.find_work_start("2") is None)

    gate.set()
    await eventually(lambda: len(answered) == 1)

    [appeal] = [each for each in lane.appeals.appeals if each.id == "A1"]
    await session.close()
    assert appeal.agreed == {HELD_TEST: None}
