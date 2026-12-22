"""A task naming a requirements record whose number another record took by the time it runs:
orbit moves the record to the next free number in it and in the tasks still to come."""

from collections.abc import Collection
from typing import Any

import pytest

from orbit.agent.domain.records import moved_note, planner_note
from orbit.protocol import PLANNER, AddTask, Event, Notice, RunTasks, TaskSpec, TurnEndReason
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    NO_TREE,
    ROLES,
    Call,
    FakeStore,
    FakeTree,
    ScriptedLauncher,
    board,
    chats,
    gives_up,
    plan,
    send,
    session_for,
    until_idle,
)

OLD, NEW = "docs/00024-feature-metrics.md", "docs/00025-feature-metrics.md"
NEW_ELSEWHERE = "docs/00030-feature-metrics.md"  # Where a move in an earlier run took it.
WRITE = TaskSpec(prompt=f"Write the metrics record\n\nCreate `{OLD}` with exactly this text.")
LATER = TaskSpec(prompt=f"Export metrics\n\nPlan: {OLD}")
TAKEN = ("00023-bugfix-pause.md", "00024-bugfix-review-loop.md", "index.md")


class Files:
    """The files in each directory, as scripted, recording the directories it's asked about."""

    def __init__(self, listings: dict[str, Collection[str]]) -> None:
        self.listings = listings
        self.asked: list[str] = []

    def __call__(self, path: str) -> Collection[str]:
        self.asked.append(path)
        return self.listings.get(path, ())


class Briefs:
    """An agent that records the brief it's given and gives up."""

    def __init__(self) -> None:
        self.briefs: list[str] = []

    async def __call__(self, call: Call) -> TurnEndReason:
        self.briefs.append((await call("get_task")).text)
        return await gives_up(call)


async def run(files: Files, *tasks: TaskSpec, **options: Any) -> tuple[Briefs, list[Event]]:
    """Run ``tasks`` with ``files`` listing the directories; the first task's agent's brief
    and every event until the work lane goes idle."""
    agent, events, _ = await run_then_plan(files, *tasks, **options)
    return agent, events


async def run_then_plan(
    files: Files, *tasks: TaskSpec, **options: Any
) -> tuple[Briefs, list[Event], ScriptedLauncher]:
    """Run ``tasks`` as :func:`run` does, with the session's launcher, which plays a planner
    that chats."""
    agent = Briefs()
    session, _, launcher = session_for(agent, gives_up, file_names=files, **options)
    launcher.planner_turns = [chats, chats]
    for task in tasks:
        await send(session, AddTask(task=task))
    await send(session, RunTasks())
    events = await until_idle(session)
    if PLANNER in options.get("roles", ROLES):
        await plan(session, "Revise the plan.")
        await plan(session, "And again.")
    return agent, events, launcher


async def test_a_record_whose_number_was_taken_moves_in_its_task_and_those_to_come() -> None:
    files = Files({"/work/coder/docs": TAKEN})
    agent, events = await run(files, WRITE, LATER, tree=FakeTree())
    assert NEW in agent.briefs[0] and OLD not in agent.briefs[0]
    assert [t.task.prompt for t in board(events)] == [
        WRITE.prompt.replace(OLD, NEW),
        LATER.prompt.replace(OLD, NEW),
    ]
    assert Notice(message=f"Renamed {OLD} to {NEW}: another record took its number.") in events
    assert files.asked[0] == "/work/coder/docs"


async def test_a_record_whose_number_is_free_keeps_it() -> None:
    files = Files({"/work/coder/docs": ("00023-bugfix-pause.md",)})
    agent, events = await run(files, WRITE, tree=FakeTree())
    assert OLD in agent.briefs[0]
    assert [e for e in events if isinstance(e, Notice)] == [Notice(message=NO_STEPS_NOTE)]


async def test_without_a_tree_the_workspace_itself_is_listed() -> None:
    files = Files({"/repo/docs": TAKEN})
    agent, _ = await run(files, WRITE, root="/repo", tree=NO_TREE)
    assert NEW in agent.briefs[0]
    assert files.asked == ["/repo/docs"]


async def test_a_task_naming_no_record_lists_nothing() -> None:
    files = Files({})
    await run(files, TaskSpec(prompt="Add a flag."), tree=FakeTree())
    assert files.asked == []


async def test_the_planner_hears_of_a_moved_record_on_its_next_turn_only() -> None:
    files = Files({"/work/coder/docs": TAKEN})
    _, _, launcher = await run_then_plan(files, WRITE, tree=FakeTree())
    first, second = (launch.prompt for launch in launcher.launches[-2:])
    assert first.endswith(f"{planner_note(OLD, NEW)}\n\nRevise the plan.")
    assert second == "And again."


async def test_a_record_moves_in_a_session_without_a_planner() -> None:
    roles = {name: role for name, role in ROLES.items() if name != PLANNER}
    agent, _ = await run(Files({"/work/coder/docs": TAKEN}), WRITE, tree=FakeTree(), roles=roles)
    assert NEW in agent.briefs[0]


async def test_a_task_naming_a_moved_record_not_yet_written_follows_the_move() -> None:
    files = Files({"/work/coder/docs": TAKEN})
    moved = TaskSpec(prompt=f"Write the metrics record\n\nCreate `{NEW_ELSEWHERE}`.")
    agent, events = await run(files, LATER, moved, tree=FakeTree())
    assert f"Plan: {NEW_ELSEWHERE}" in agent.briefs[0]
    assert Notice(message=moved_note(OLD, NEW_ELSEWHERE)) in events


async def test_a_move_is_saved_with_the_note_for_the_planner_until_a_turn_delivers_it() -> None:
    store = FakeStore()
    files = Files({"/work/coder/docs": TAKEN})
    agent = Briefs()
    session, _, launcher = session_for(
        agent, gives_up, file_names=files, tree=FakeTree(), store=store
    )
    launcher.planner_turns = [chats]
    await send(session, AddTask(task=WRITE))
    await send(session, RunTasks())
    await until_idle(session)
    assert planner_note(OLD, NEW) in [note for r in store.saved for note in r.planner_notes]
    assert store.moves == {OLD: NEW}
    await plan(session, "Revise the plan.")
    assert store.last.planner_notes == ()


async def test_without_a_clash_the_other_tasks_prompts_are_not_scanned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def scanned(texts: object) -> tuple[str, ...]:
        raise AssertionError("scanned the other tasks' prompts")

    monkeypatch.setattr("orbit.agent.application.record_moves.named_records", scanned)
    files = Files({"/work/coder/docs": ("00023-bugfix-pause.md",)})
    agent, _ = await run(files, WRITE, tree=FakeTree())
    assert OLD in agent.briefs[0]
