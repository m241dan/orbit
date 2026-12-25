import asyncio
from datetime import UTC, timedelta, timezone

import pytest

from orbit.agent.application.tasks import Tasks, make_id
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.execution import ignore_awaited
from orbit.protocol import Event, TaskChanged, TaskListChanged, TaskMerged, TaskSpec, Usage
from tests.task_clocks import NOW


def tasks_on(published: list[Event], acted: list[str] | None = None) -> Tasks:
    async def publish(event: Event) -> None:
        published.append(event)

    async def changed() -> None:
        if acted is not None:
            acted.append("changed")

    return Tasks(TaskBoard(), publish, changed)


USAGE = Usage(input_tokens=10)

LARGE_BOARD = 1_500


def listed_whole(board: TaskBoard) -> TaskListChanged:
    return TaskListChanged(changed=board.tasks, order=tuple(state.id for state in board.tasks))


def large_board_published(published: list[Event]) -> Tasks:
    tasks = tasks_on(published)
    for number in range(LARGE_BOARD):
        tasks.board.add(TaskSpec(prompt=f"task {number}"))
    tasks.board.take_list_change()
    return tasks


async def test_publish_publishes_every_task_changed_since_with_the_order() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    tasks.board.add(TaskSpec(prompt="a"))

    await tasks.publish()

    assert published == [listed_whole(tasks.board)]


async def test_a_finish_on_a_large_board_publishes_the_finished_task_alone_with_the_order() -> None:
    published: list[Event] = []
    tasks = large_board_published(published)

    await tasks.finish("700", "completed")

    order = tuple(state.id for state in tasks.board.tasks)
    assert published == [TaskListChanged(changed=(tasks.board.get("700"),), order=order)]


async def test_a_removal_publishes_the_removed_id_and_the_order_without_it() -> None:
    published: list[Event] = []
    tasks = large_board_published(published)

    await tasks.change(lambda board: board.remove("700"))

    [change] = published
    assert isinstance(change, TaskListChanged)
    assert (change.changed, change.removed) == ((), ("700",))
    assert change.order == tuple(state.id for state in tasks.board.tasks)
    assert "700" not in change.order and len(change.order) == LARGE_BOARD - 1


async def test_a_task_published_alone_is_published_again_with_the_next_list_change() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    first, second = tasks.board.add(TaskSpec(prompt="a")), tasks.board.add(TaskSpec(prompt="b"))
    await tasks.publish()

    await tasks.start(first)
    await tasks.change(lambda board: board.remove(second))

    assert published[-1] == TaskListChanged(
        changed=(tasks.board.get(first),), removed=(second,), order=(first,)
    )


async def test_start_marks_the_task_running_and_publishes_that_task_alone() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    tasks.board.add(TaskSpec(prompt="b"))

    await tasks.start(task_id)

    assert tasks.board.get(task_id).status == "running"
    assert published == [TaskChanged(task=tasks.board.get(task_id))]


async def test_finish_ends_the_task_and_publishes_it() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    await tasks.start(task_id)

    await tasks.finish(task_id, "completed")

    assert tasks.board.get(task_id).status == "completed"
    assert published[-1] == listed_whole(tasks.board)
    assert len(published) == 2


async def test_start_and_finish_time_the_task_by_the_clock_in_utc() -> None:
    times = iter((NOW.astimezone(timezone(timedelta(hours=2))), NOW + timedelta(minutes=5)))

    async def publish(event: Event) -> None:
        pass

    tasks = Tasks(TaskBoard(), publish, clock=lambda: next(times))
    task_id = tasks.board.add(TaskSpec(prompt="a"))

    await tasks.start(task_id)
    await tasks.finish(task_id, "completed")

    state = tasks.board.get(task_id)
    assert (state.started_at, state.ended_at) == (NOW, NOW + timedelta(minutes=5))
    assert state.started_at is not None and state.started_at.tzinfo == UTC


def test_tasks_tell_the_time_now_in_utc_unless_given_a_clock() -> None:
    async def publish(event: Event) -> None:
        pass

    assert Tasks(TaskBoard(), publish).now().tzinfo == UTC


async def test_finish_records_why_the_task_ended() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    task_id = tasks.board.add(TaskSpec(prompt="a"))

    await tasks.finish(task_id, "unverified", "Unit tests failed", "1 failed")

    state = tasks.board.get(task_id)
    assert (state.status, state.reason, state.reason_detail) == (
        "unverified",
        "Unit tests failed",
        "1 failed",
    )
    assert published == [listed_whole(tasks.board)]


async def test_change_publishes_once_and_returns_the_changes_result() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)

    task_id = await tasks.change(lambda board: board.add(TaskSpec(prompt="a")))

    assert tasks.board.get(task_id).task.prompt == "a"
    assert published == [listed_whole(tasks.board)]


async def test_change_refused_by_the_board_publishes_nothing() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)

    with pytest.raises(Refused):
        await tasks.change(lambda board: board.remove("missing"))

    assert published == []


def removes_missing(board: TaskBoard) -> str:
    board.remove("missing")
    return "removed"


def adds(board: TaskBoard) -> None:
    board.add(TaskSpec(prompt="a"))


async def test_change_refused_by_the_board_is_handed_to_refused_with_nothing_published() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    errors: list[Refused] = []

    async def refused(error: Refused) -> str:
        errors.append(error)
        return "refused"

    assert await tasks.change(removes_missing, refused) == "refused"
    assert len(errors) == 1
    assert published == []


async def test_a_value_error_that_is_not_a_refusal_escapes_refused() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    errors: list[Refused] = []

    async def refused(error: Refused) -> None:
        errors.append(error)

    def breaks(board: TaskBoard) -> None:
        raise ValueError("a bug in the change")

    with pytest.raises(ValueError, match="a bug in the change"):
        await tasks.change(breaks, refused)

    assert errors == []
    assert published == []


async def test_a_value_error_after_the_board_changed_escapes_refused() -> None:
    async def publish(event: Event) -> None:
        raise ValueError("publishing tripped")

    tasks = Tasks(TaskBoard(), publish)

    with pytest.raises(ValueError, match="publishing tripped"):
        await tasks.change(adds, ignore_awaited)

    assert len(tasks.board.tasks) == 1


async def test_a_change_made_elsewhere_is_acted_on_with_nothing_published() -> None:
    published: list[Event] = []
    acted: list[str] = []

    async def changed() -> None:
        acted.append("changed")

    async def publish(event: Event) -> None:
        published.append(event)

    await Tasks(TaskBoard(), publish, changed).changed_elsewhere()

    assert (acted, published) == (["changed"], [])


async def test_a_wait_for_a_change_ends_once_the_board_is_published() -> None:
    tasks = tasks_on([])
    waits = asyncio.create_task(tasks.moved())
    await asyncio.sleep(0)
    assert not waits.done()

    await tasks.change(adds)

    await asyncio.wait_for(waits, 1)


async def test_a_wait_begun_after_a_change_waits_for_the_next() -> None:
    tasks = tasks_on([])
    await tasks.change(adds)

    waits = asyncio.create_task(tasks.moved())
    await asyncio.sleep(0)

    assert not waits.done()
    waits.cancel()


async def test_a_change_to_one_task_publishes_that_task_alone_and_is_acted_on() -> None:
    published: list[Event] = []
    acted: list[str] = []
    tasks = tasks_on(published, acted)
    tasks.board.add(TaskSpec(prompt="a"))
    task_id = tasks.board.add(TaskSpec(prompt="b"))

    await tasks.change_task(task_id, lambda board: board.set_prompt(task_id, "b!"))

    assert published == [TaskChanged(task=tasks.board.get(task_id))]
    assert tasks.board.get(task_id).task.prompt == "b!"
    assert acted == ["changed"]


async def test_a_change_to_one_task_the_board_refuses_is_handed_to_refused_unpublished() -> None:
    published: list[Event] = []
    acted: list[str] = []
    tasks = tasks_on(published, acted)

    async def refused(error: Refused) -> str:
        return error.message

    def edits(board: TaskBoard) -> str:
        board.set_status("missing", "running", NOW)
        return "edited"

    assert await tasks.change_task("missing", edits, refused) == "No task with id 'missing'."
    assert (published, acted) == ([], [])


async def test_a_turns_usage_publishes_its_task_alone_and_is_not_acted_on() -> None:
    published: list[Event] = []
    acted: list[str] = []
    tasks = tasks_on(published, acted)
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    tasks.board.add(TaskSpec(prompt="b"))

    await tasks.add_usage(task_id, USAGE, ignore_awaited)

    assert tasks.board.get(task_id).usage == USAGE
    assert published == [TaskChanged(task=tasks.board.get(task_id))]
    assert acted == []


async def test_a_change_of_status_after_a_turns_usage_is_acted_on() -> None:
    acted: list[str] = []
    tasks = tasks_on([], acted)
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    await tasks.add_usage(task_id, USAGE, ignore_awaited)

    await tasks.start(task_id)

    assert acted == ["changed"]


async def test_a_removed_tasks_usage_is_handed_to_refused_unpublished() -> None:
    published: list[Event] = []
    tasks = tasks_on(published)
    errors: list[Refused] = []

    async def refused(error: Refused) -> None:
        errors.append(error)

    await tasks.add_usage("missing", USAGE, refused)

    assert [error.message for error in errors] == ["No task with id 'missing'."]
    assert published == []


async def test_a_merge_noted_for_a_removed_task_publishes_nothing_and_is_not_acted_on() -> None:
    published: list[Event] = []
    acted: list[str] = []
    tasks = tasks_on(published, acted)

    await tasks.note_merge(TaskMerged(task_id="missing", result="merged", commit="c1"))

    assert (published, acted) == ([], [])


async def test_a_wait_for_a_change_ends_once_a_task_of_the_board_is_published() -> None:
    tasks = tasks_on([])
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    waits = asyncio.create_task(tasks.moved())
    await asyncio.sleep(0)

    await tasks.add_usage(task_id, USAGE, ignore_awaited)

    await asyncio.wait_for(waits, 1)


def test_the_default_id_maker_makes_fresh_ids_of_32_hex_characters() -> None:
    first, second = make_id(), make_id()
    assert len(first) == 32 and set(first) <= set("0123456789abcdef")
    assert first != second
