import pytest
from rich.cells import cell_len
from textual import events
from textual.app import App, ComposeResult
from textual.pilot import Pilot

from orbit.agent import WorkspaceHost
from orbit.protocol import (
    CODER,
    REVIEWER,
    AcceptTask,
    ActivateSession,
    Activity,
    AgentEntry,
    Catalog,
    RemoveTask,
    SessionSummary,
    Settings,
    TasksChanged,
    TaskSpec,
    TaskState,
    TaskStatus,
    Usage,
    WorkspaceEntry,
)
from orbit.tui import OrbitApp
from orbit.tui.sessions import SessionsScreen
from orbit.tui.tasks import TaskList
from orbit.tui.view.common import (
    SPINNER_FPS,
    WAITS_FOR_CHECKS,
    WAITS_FOR_MEMORY,
    TaskWait,
    coder_wait_row,
    find_wait_rows,
    spinner_frame,
)
from orbit.tui.view.tasks import RowNotes, task_label, task_numbers
from orbit.tui.view.usage import usage_label
from orbit.tui.widgets import ChatPrompt
from tests.agent_fakes import frontend
from tests.session_apps import with_agents
from tests.tui_fakes import (
    FakeSession,
    board,
    editor,
    feed_events,
    open_task_list,
    opened,
    selected,
)


def test_label_shows_status_title_and_settings() -> None:
    task = TaskSpec(prompt="Fix it\nlong details", settings=Settings(model="opus"))
    icons = {
        "pending": "⏳",
        "completed": "✅",
        "unverified": "❗",
        "cancelled": "🛑",
        "error": "❌",
    }
    for status, icon in icons.items():
        state = TaskState(id="1", task=task, status=status)  # type: ignore[arg-type]
        # Long prompts (like fix tasks) are titled by their first line; settings line up
        # under the title.
        label = task_label(state, "1", "◠ ")
        assert str(label) == f"1. {icon} Fix it  coder\n      opus · read + web"
    assert str(task_label(TaskState(id="1", task=TaskSpec(prompt="x")), "12", "◠ ")) == (
        "12. ⏳ x  coder\n       default · read + web"
    )


def test_running_tasks_show_the_spinner_frame() -> None:
    running = TaskState(id="1", task=TaskSpec(prompt="go"), status="running")
    assert str(task_label(running, "1", "◠ ")) == "1. ◠  go  coder\n      default · read + web"
    # Verifying shows the magnifying glass without a spinner; the verification panel spins.
    verifying = running.model_copy(update={"status": "verifying"})
    assert str(task_label(verifying, "1", "◠ ")) == "1. 🔍 go  coder\n      default · read + web"


def test_usage_reads_as_tokens_and_cost() -> None:
    assert usage_label(Usage(input_tokens=512)) == "512 tok · $0.00"
    assert usage_label(Usage(input_tokens=12_000, output_tokens=345, cost_usd=0.1)) == (
        "12k tok · $0.10"
    )
    big = Usage(cache_read_input_tokens=1_200_000, output_tokens=34_567, cost_usd=0.836)
    assert usage_label(big) == "1.2M tok · $0.84"
    assert usage_label(Usage(input_tokens=999)) == "999 tok · $0.00"
    assert usage_label(Usage(input_tokens=1_000)) == "1k tok · $0.00"
    assert usage_label(Usage(input_tokens=999_950)) == "999k tok · $0.00"


def test_label_shows_what_a_task_spent_once_it_spent_anything() -> None:
    usage = Usage(cache_read_input_tokens=1_200_000, cost_usd=0.84)
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status="completed", usage=usage)
    assert str(task_label(state, "1", "◠ ")) == (
        "1. ✅ go  coder\n      default · read + web · 1.2M tok · $0.84"
    )


def test_label_shows_what_a_task_spent_in_credits() -> None:
    usage = Usage(credits=0.62, turns=1)
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status="completed", usage=usage)
    assert str(task_label(state, "1", "◠ ")) == (
        "1. ✅ go  coder\n      default · read + web · 0.62 credits"
    )


def test_fix_tasks_are_indented_under_their_task() -> None:
    fix = TaskState(id="2", task=TaskSpec(prompt="Fix it"), fixes="1")
    assert (
        str(task_label(fix, "1.1", "◠ "))
        == "   1.1 ⏳ Fix it  coder\n          default · read + web"
    )


def test_a_task_with_a_reason_shows_it_on_a_dim_red_line_under_the_details() -> None:
    state = TaskState(
        id="1", task=TaskSpec(prompt="go"), status="unverified", reason="Unit tests failed"
    )
    label = task_label(state, "1", "◠ ", width=80)
    assert str(label) == "1. ❗ go  coder\n      default · read + web\n      ↳ Unit tests failed"
    reason_start = str(label).index("↳")
    assert any(
        span.style == "dim red" and span.start <= reason_start < span.end for span in label.spans
    )


def test_a_task_without_a_reason_keeps_its_two_lines() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status="completed")
    assert (
        str(task_label(state, "1", "◠ ", width=80)) == "1. ✅ go  coder\n      default · read + web"
    )


def test_a_fix_tasks_reason_lines_up_under_its_details() -> None:
    fix = TaskState(
        id="2", task=TaskSpec(prompt="Fix it"), fixes="1", status="error", reason="boom"
    )
    assert str(task_label(fix, "1.1", "◠ ", width=80)) == (
        "   1.1 ❌ Fix it  coder\n          default · read + web\n          ↳ boom"
    )


def test_a_reason_is_shown_whole_without_a_width() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status="unverified", reason="word " * 20)
    assert str(task_label(state, "1", "◠ ")).split("\n")[2] == f"      ↳ {'word ' * 20}"


def test_a_long_reason_is_cut_to_the_width_with_an_ellipsis() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status="unverified", reason="word " * 20)
    reason_line = str(task_label(state, "1", "◠ ", width=20)).split("\n")[2]
    assert reason_line == "      ↳ word word w…"
    assert cell_len(reason_line) == 20


def test_a_pending_task_waiting_for_a_coder_says_so_after_its_settings() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"))
    label = task_label(state, "2", "◠ ", notes=RowNotes(waiting="⏳ waiting: 3 coders busy"))
    assert str(label) == "2. ⏳ go  coder\n      default · read + web · ⏳ waiting: 3 coders busy"


def test_a_task_that_started_no_longer_says_it_waits() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status="running")
    label = task_label(state, "2", "◠ ", notes=RowNotes(waiting="⏳ waiting: 3 coders busy"))
    assert str(label) == "2. ◠  go  coder\n      default · read + web"


def test_a_task_in_a_lane_other_than_work_shows_its_role_and_lane_as_a_dim_tag() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="Review it", role="reviewer"))
    label = task_label(state, "1", "◠ ", notes=RowNotes(lane="review"))
    assert str(label) == "1. ⏳ Review it  reviewer · review\n      default · read + web"
    tag_start = str(label).index("reviewer · review\n")
    assert any(span.style == "dim" and span.start <= tag_start < span.end for span in label.spans)


def test_a_task_in_the_work_lane_or_an_unknown_one_shows_just_its_role() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"))
    for lane in ("work", None):
        label = task_label(state, "1", "◠ ", notes=RowNotes(lane=lane))
        assert str(label) == "1. ⏳ go  coder\n      default · read + web"


def test_a_task_whose_roles_usage_is_unknown_says_so_in_place_of_what_it_spent() -> None:
    usage = Usage(input_tokens=1_500, cost_usd=0.2)
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status="completed", usage=usage)
    label = task_label(state, "1", "◠ ", notes=RowNotes(usage_unknown=True))
    assert str(label) == "1. ✅ go  coder\n      default · read + web · usage unknown"
    pending = TaskState(id="1", task=TaskSpec(prompt="go"))
    label = task_label(pending, "1", "◠ ", notes=RowNotes(usage_unknown=True))
    assert str(label) == "1. ⏳ go  coder\n      default · read + web · usage unknown"


def waiting(busy: int | None) -> tuple[Activity, ...]:
    """A task run whose task ``t1`` waits next in line for a coder while ``busy`` run."""
    return (
        Activity(kind="task_run", task_id="t1"),
        Activity(kind="waiting_for_coder", position=1, busy=busy),
    )


def test_the_task_about_to_run_says_how_many_coders_are_busy() -> None:
    assert coder_wait_row(waiting(3)) == ("t1", "⏳ waiting: 3 coders busy")
    assert coder_wait_row(waiting(1)) == ("t1", "⏳ waiting: 1 coder busy")


def test_the_task_about_to_run_just_waits_when_the_busy_coders_are_not_known() -> None:
    assert coder_wait_row(waiting(None)) == ("t1", "⏳ waiting for a coder")


def test_no_task_waits_without_a_wait_or_a_task_run() -> None:
    assert coder_wait_row(waiting(3)[:1]) is None
    assert coder_wait_row(waiting(3)[1:]) is None


def test_tasks_are_numbered_and_every_fix_in_a_chain_under_the_first_task() -> None:
    def state(task_id: str, fixes: str | None = None) -> TaskState:
        return TaskState(id=task_id, task=TaskSpec(prompt=task_id), fixes=fixes)

    tasks = [
        state("a"),
        state("b"),
        state("b-fix", fixes="b"),
        state("b-fix-fix", fixes="b-fix"),
        state("c"),
        state("c-fix", fixes="c"),
    ]
    assert task_numbers(tasks) == ["1", "2", "2.1", "2.2", "3", "3.1"]
    assert task_numbers([]) == []


class TaskListApp(App[None]):
    """An app showing just a task list, for what the list does on its own."""

    def compose(self) -> ComposeResult:
        yield TaskList(id="task-list")


async def show(pilot: Pilot[None], changed: TasksChanged) -> None:
    """Show the tasks ``changed`` reports on the app's task list, and let it take them in."""
    pilot.app.query_one(TaskList).show(changed.tasks)
    await pilot.pause()


async def activate(pilot: Pilot[None]) -> None:
    """Activate the app's task list, as enter on it does."""
    pilot.app.query_one(TaskList).enter_list_mode()
    await pilot.pause()


def shown_rows(task_list: TaskList) -> list[str]:
    return [str(task_list.get_option_at_index(i).prompt) for i in range(task_list.option_count)]


async def test_highlight_stays_on_its_task_as_the_board_changes() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        await show(pilot, board("one", "two"))
        await activate(pilot)
        tasks = app.query_one(TaskList)
        await pilot.press("j")
        assert tasks.highlighted == 1  # on "two"

        # A fix task appears before it: the highlight follows "two" down.
        fix = TaskState(id="9", task=TaskSpec(prompt="fix"))
        one, two = board("one", "two").tasks
        await show(pilot, TasksChanged(tasks=(one, fix, two)))
        assert tasks.highlighted == 2

        # On the new-task row, it stays there as tasks are added.
        await pilot.press("j")
        new = TaskState(id="10", task=TaskSpec(prompt="three"))
        await show(pilot, TasksChanged(tasks=(one, fix, two, new)))
        assert tasks.highlighted == 4

        # Leaving and re-entering the list keeps the highlight where it was.
        await pilot.press("escape")
        await activate(pilot)
        assert tasks.highlighted == 4


async def test_enter_activates_the_task_list() -> None:
    app = OrbitApp(FakeSession())
    async with app.run_test() as pilot:
        tasks = app.query_one(TaskList)
        await pilot.press("l", "k")
        selected_border = tasks.styles.border_top
        await pilot.press("enter")
        assert app.focused is tasks
        assert tasks.highlighted == 0
        assert tasks.styles.border_top != selected_border  # active, not just selected

        # h/j/k/l don't leave the list while it's active; esc does.
        await pilot.press("h", "l", "i")
        assert selected(app) == ["task-list"]
        assert app.focused is tasks
        await pilot.press("escape")
        assert app.focused is None
        await pilot.press("h")
        assert selected(app) == ["transcript"]


async def test_side_windows_do_not_take_focus_on_click() -> None:
    app = OrbitApp(FakeSession())
    async with app.run_test() as pilot:
        for window in ("#transcript", "#task-list", "#verification-steps"):
            await pilot.click(window)
            assert app.focused is None
        await pilot.press("k")
        assert selected(app) == ["transcript"]


async def test_clicking_a_row_of_the_active_list_opens_it() -> None:
    app = OrbitApp(FakeSession())
    async with app.run_test() as pilot:
        await open_task_list(pilot)
        await pilot.click("#task-list", offset=(3, 1))
        assert editor(app).title_text == "New task"


def test_tasks_being_fixed_show_which_fix_they_are_on() -> None:
    state = TaskState(
        id="1", task=TaskSpec(prompt="go"), status="running", attempt=2, max_attempts=5
    )
    assert (
        str(task_label(state, "1", "◠ ")) == "1. ◠  go  coder\n      default · read + web · fix 2/5"
    )


async def test_a_accepts_the_highlighted_draft_and_x_removes_a_task() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        draft = TaskState(id="1", task=TaskSpec(prompt="plan step"), status="draft")
        queued = TaskState(id="2", task=TaskSpec(prompt="queued"))
        await feed_events(session, pilot, TasksChanged(tasks=(draft, queued)))
        await open_task_list(pilot)
        await pilot.press("a")
        await pilot.press("j", "a")  # Not a draft: nothing to accept.
        await pilot.press("x")
        await pilot.press("j", "a", "x")  # The new-task row.
        assert session.commands == [AcceptTask(task_id="1"), RemoveTask(task_id="2")]


async def test_a_planner_less_session_leaves_the_prompt_usable() -> None:
    app = OrbitApp(frontend(WorkspaceHost()))
    async with app.run_test(size=(120, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        await pilot.press("ctrl+t", "i", *"plan", "enter")
        for _ in range(5):
            await pilot.pause()
        assert prompt.border_title == "Prompt · planner"


def options(task_list: TaskList) -> list[object]:
    return [task_list.get_option_at_index(i) for i in range(task_list.option_count)]


async def test_tasks_coming_or_going_rebuild_the_rows() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        await show(pilot, board("one", "two"))
        task_list = app.query_one(TaskList)
        before = options(task_list)
        await show(pilot, board("one", "two", "three"))
        assert len(options(task_list)) == 4
        assert not any(option in before for option in options(task_list))
        assert [row.split()[0] for row in shown_rows(task_list)[:3]] == ["1.", "2.", "3."]


def cached_rows(task_list: TaskList) -> set[int]:
    """The rows whose drawing the list has cached, and so won't draw again."""
    keys = task_list._option_render_cache.keys()  # LRUCache isn't iterable itself.
    cached = {key[0] for key in keys}
    return {i for i, option in enumerate(options(task_list)) if option in cached}


async def test_spinning_and_relabelling_redraw_only_their_rows() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        task_list.clock = lambda: 0.0
        one, two, three = board("one", "two", "three").tasks
        running = two.model_copy(update={"status": "running"})
        await show(pilot, TasksChanged(tasks=(one, running, three)))
        await pilot.pause()
        before = cached_rows(task_list)
        assert {0, 1, 2} <= before
        task_list.clock = lambda: 0.25
        task_list.tick()
        assert cached_rows(task_list) == before - {1}
        await pilot.pause()
        done = three.model_copy(update={"status": "completed"})
        task_list.show((one, running, done))
        assert cached_rows(task_list) == before - {2}
        assert shown_rows(task_list)[2] == str(task_label(done, "3", spinner_frame(0.25)))


async def test_a_changed_task_redraws_only_its_row_and_keeps_the_numbering() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        task_list.clock = lambda: 0.0
        one, two, three = board("one", "two", "three").tasks
        fix = TaskState(id="4", task=TaskSpec(prompt="fix one"), fixes="1")
        await show(pilot, TasksChanged(tasks=(one, fix, two, three)))
        before = cached_rows(task_list)
        assert {0, 1, 2, 3} <= before
        spent = two.model_copy(update={"usage": Usage(input_tokens=512)})
        task_list.board.show_task(spent)
        assert cached_rows(task_list) == before - {2}
        frame = spinner_frame(0.0)
        assert shown_rows(task_list)[:4] == [
            str(task_label(state, number, frame))
            for state, number in zip((one, fix, spent, three), ("1", "1.1", "2", "3"), strict=True)
        ]


async def test_task_list_ticks_only_while_a_task_runs() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        tasks = app.query_one(TaskList)
        assert not tasks.ticking
        await show(pilot, board("one", "two"))
        assert not tasks.ticking
        await show(pilot, board("one", "two", status="running"))
        assert tasks.ticking
        await show(pilot, board("one", "two", status="verifying"))
        assert not tasks.ticking


def many(count: int, running: int | None = None) -> TasksChanged:
    """A board of ``count`` pending tasks, with task ``running`` (from 0) running if given."""
    tasks = board(*(f"task {n}" for n in range(count))).tasks
    if running is not None:
        changed = tasks[running].model_copy(update={"status": "running"})
        tasks = (*tasks[:running], changed, *tasks[running + 1 :])
    return TasksChanged(tasks=tasks)


def in_view(task_list: TaskList, index: int) -> bool:
    top, height = task_list.row_lines()[index]
    view_top = round(task_list.scroll_y)
    return view_top <= top and top + height <= view_top + task_list.scrollable_content_region.height


async def test_the_list_follows_the_active_task_down_the_board() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        assert task_list.following
        await show(pilot, many(30))
        assert task_list.scroll_y == 0  # Nothing active: it stays put.
        await show(pilot, many(30, running=25))
        assert in_view(task_list, 25)
        # Scrolled just enough: the task is on the last lines.
        top, height = task_list.row_lines()[25]
        assert top + height == task_list.scroll_y + task_list.scrollable_content_region.height
        assert task_list.highlighted is None  # Following only scrolls.


async def test_the_list_follows_the_active_task_when_resized() -> None:
    app = TaskListApp()
    async with app.run_test(size=(120, 60)) as pilot:
        task_list = app.query_one(TaskList)
        await show(pilot, many(30, running=12))
        assert task_list.scroll_y == 0
        await pilot.resize_terminal(120, 24)
        await pilot.pause()
        assert in_view(task_list, 12)


async def test_the_list_keeps_following_once_its_scrollbar_narrows_the_rows() -> None:
    # At 26 columns a two-digit task's first line fits beside no scrollbar but wraps beside one,
    # which comes only once the rows are shown; the spinner turning then remeasures the rows.
    app = TaskListApp()
    async with app.run_test(size=(26, 12)) as pilot:
        task_list = app.query_one(TaskList)
        task_list.clock = lambda: 0.0
        await show(pilot, many(30, running=25))
        task_list.clock = lambda: 1 / SPINNER_FPS
        task_list.tick()
        await pilot.pause()
        assert in_view(task_list, 25)


def wordy(count: int, running: int) -> TasksChanged:
    """A board like ``many``'s, but with titles long enough to wrap in a narrow list."""
    tasks = board(*(f"task {n} " + "word " * 30 for n in range(count))).tasks
    changed = tasks[running].model_copy(update={"status": "running"})
    return TasksChanged(tasks=(*tasks[:running], changed, *tasks[running + 1 :]))


async def test_the_list_follows_the_active_task_when_a_resize_rewraps_the_rows() -> None:
    app = TaskListApp()
    async with app.run_test(size=(400, 60)) as pilot:
        task_list = app.query_one(TaskList)
        await show(pilot, wordy(30, running=25))
        await pilot.resize_terminal(80, 30)
        await pilot.pause()
        assert task_list.row_lines()[25][1] > 1  # The rows really did wrap.
        assert in_view(task_list, 25)


def with_reasons(
    changed: TasksChanged, *indices: int, reason: str = "Unit tests failed"
) -> TasksChanged:
    """``changed`` with the tasks at ``indices`` ended unverified for ``reason``."""
    tasks = list(changed.tasks)
    for i in indices:
        tasks[i] = tasks[i].model_copy(update={"status": "unverified", "reason": reason})
    return TasksChanged(tasks=tuple(tasks))


async def test_the_list_follows_the_active_task_below_rows_with_a_reason() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await show(pilot, with_reasons(many(30, running=25), *range(25)))
        heights = [height for _, height in task_list.row_lines()]
        assert heights[24] == heights[26] + 1  # The reason's line.
        assert in_view(task_list, 25)
        top, height = task_list.row_lines()[25]
        assert top + height == task_list.scroll_y + task_list.scrollable_content_region.height


async def test_the_list_follows_the_active_task_as_reasons_come_and_go_above_it() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await show(pilot, many(30, running=25))
        await show(pilot, with_reasons(many(30, running=25), *range(25)))
        await pilot.pause()
        assert in_view(task_list, 25)
        await show(pilot, many(30, running=25))
        await pilot.pause()
        heights = [height for _, height in task_list.row_lines()]
        assert heights[24] == heights[26]
        assert in_view(task_list, 25)


async def test_a_long_reason_is_cut_to_the_list_rather_than_wrapped() -> None:
    app = TaskListApp()
    async with app.run_test(size=(400, 30)) as pilot:
        task_list = app.query_one(TaskList)
        await show(pilot, with_reasons(many(2), 0, reason="word " * 200))
        for size in ((400, 30), (80, 30)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            heights = [height for _, height in task_list.row_lines()]
            assert heights[0] == heights[1] + 1  # The reason takes one line, however long.
            assert shown_rows(task_list)[0].endswith("…")


async def test_activating_the_list_highlights_the_active_task() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await show(pilot, many(30, running=25))
        await activate(pilot)
        assert task_list.highlighted == 25
        assert in_view(task_list, 25)
        # It lands there even when the highlight was elsewhere.
        await pilot.press("k", "k", "escape")
        await activate(pilot)
        assert task_list.highlighted == 25


def test_a_list_not_laid_out_yet_has_nothing_to_follow() -> None:
    task_list = TaskList(id="task-list")
    verifying = board("one", status="verifying").tasks
    task_list.show(verifying)
    assert task_list.row_lines() == []
    assert task_list.scroll_y == 0


def title(task_list: TaskList) -> str:
    return str(task_list.border_title)


def wheel(task_list: TaskList, down: bool = True) -> None:
    """Scroll ``task_list`` one notch with the mouse wheel."""
    kind = events.MouseScrollDown if down else events.MouseScrollUp
    task_list.post_message(kind(task_list, 0, 0, 0, 1 if down else -1, 0, False, False, False))


async def test_the_first_escape_leaves_list_mode_still_held() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await feed_events(session, pilot, many(30, running=25))
        await open_task_list(pilot)
        await pilot.press("k", "escape")
        assert app.focused is None
        assert not task_list.following
        assert title(task_list) == "Task list · held"
        assert task_list.highlighted == 24


async def test_the_mouse_wheel_holds_the_list() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await feed_events(session, pilot, many(30))
        wheel(task_list)
        await pilot.pause()
        assert not task_list.following
        assert title(task_list) == "Task list · held"
        await pilot.press("l", "k", "escape")
        assert task_list.following
        assert title(task_list) == "Task list"
        assert selected(app) == ["task-list"]
        wheel(task_list, down=False)
        await pilot.pause()
        assert not task_list.following
        assert title(task_list) == "Task list · held"


async def test_following_scrolls_do_not_hold_the_list() -> None:
    app = TaskListApp()
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await show(pilot, many(30, running=25))
        await show(pilot, many(30, running=3))
        assert task_list.scroll_y > 0
        assert task_list.following
        assert title(task_list) == "Task list"


async def test_opening_a_session_lets_go_of_the_list() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await feed_events(session, pilot, many(30))
        await open_task_list(pilot)
        await pilot.press("escape")
        snapshot = opened(SessionSummary(id="s", name="s"))
        await feed_events(session, pilot, snapshot, many(30, running=25))
        assert task_list.following
        assert title(task_list) == "Task list"
        assert in_view(task_list, 25)


async def test_opening_a_session_while_the_list_is_active_leaves_list_mode_and_lets_go() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await feed_events(session, pilot, many(30))
        await open_task_list(pilot)
        snapshot = opened(SessionSummary(id="s", name="s"))
        await feed_events(session, pilot, snapshot, many(30, running=25))
        assert app.focused is None
        assert task_list.following
        assert title(task_list) == "Task list"
        assert in_view(task_list, 25)


async def test_switching_session_through_ctrl_p_while_the_list_is_active_leaves_list_mode() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await feed_events(session, pilot, many(30))
        await open_task_list(pilot)
        other = SessionSummary(id="old", name="old")
        workspace = WorkspaceEntry(id="w", label="project", sessions=(other,))
        await feed_events(
            session, pilot, Catalog(workspaces=(workspace,), agents=(), triggers=(), lanes=())
        )
        await pilot.press("ctrl+p", "enter")
        await feed_events(session, pilot, opened(other), many(30, running=25))
        assert session.commands[-1] == ActivateSession(session="old")
        assert not isinstance(app.screen, SessionsScreen)
        assert app.focused is None
        assert task_list.following
        assert title(task_list) == "Task list"
        assert in_view(task_list, 25)


LANED = with_agents(
    AgentEntry(name=CODER, label="Coder", conversational=False),
    AgentEntry(name=REVIEWER, label="Reviewer", conversational=False, lane="review"),
    AgentEntry(name="security", label="security", conversational=False, lane="security"),
)
"""A catalog listing the coder, in lane work, the reviewer, in review, and a security role, in
its own lane."""


def in_roles(*roles: str) -> TasksChanged:
    """A board whose tasks have ids "1", "2", …, each in the role given and prompted with its
    name."""
    return TasksChanged(
        tasks=tuple(
            TaskState(id=str(i), task=TaskSpec(prompt=role, role=role))
            for i, role in enumerate(roles, 1)
        )
    )


def titles(task_list: TaskList) -> list[str]:
    """The first line of each row ``task_list`` shows."""
    return [row.split("\n")[0] for row in shown_rows(task_list)]


async def test_a_review_tasks_row_shows_its_role_and_lane_and_a_coder_tasks_its_role() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        await feed_events(session, pilot, LANED, in_roles(CODER, REVIEWER))
        assert shown_rows(app.query_one(TaskList))[:2] == [
            "1. ⏳ coder  coder\n      default · read + web",
            "2. ⏳ reviewer  reviewer · review\n      default · read + web",
        ]


async def test_a_task_rows_usage_is_unknown_when_its_roles_runtime_doesnt_report_it() -> None:
    unmetered = AgentEntry(name=REVIEWER, label="Reviewer", conversational=False, usage_known=False)
    catalog = with_agents(LANED.agents[0], unmetered)
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        await feed_events(session, pilot, catalog, in_roles(CODER, REVIEWER))
        assert shown_rows(app.query_one(TaskList))[:2] == [
            "1. ⏳ coder  coder\n      default · read + web",
            "2. ⏳ reviewer  reviewer\n      default · read + web · usage unknown",
        ]


async def test_l_in_list_mode_cycles_the_lane_filter_through_the_lanes_present() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await feed_events(session, pilot, LANED, in_roles("security", REVIEWER))
        await open_task_list(pilot)
        seen: list[tuple[str, list[str]]] = []
        for _ in range(3):
            await pilot.press("L")
            seen.append((title(task_list), titles(task_list)))
        assert seen == [
            ("Task list · held · review", ["2. ⏳ reviewer  reviewer · review", "+ new task"]),
            ("Task list · held · security", ["1. ⏳ security  security · security", "+ new task"]),
            (
                "Task list · held",
                [
                    "1. ⏳ security  security · security",
                    "2. ⏳ reviewer  reviewer · review",
                    "+ new task",
                ],
            ),
        ]


async def test_opening_another_session_shows_its_tasks_unfiltered() -> None:
    session = FakeSession()
    app = OrbitApp(session)
    async with app.run_test() as pilot:
        task_list = app.query_one(TaskList)
        await feed_events(session, pilot, LANED, in_roles(REVIEWER))
        await open_task_list(pilot)
        await pilot.press("L")
        assert title(task_list) == "Task list · held · review"
        snapshot = opened(SessionSummary(id="s", name="s"))
        await feed_events(session, pilot, snapshot, in_roles(CODER, "security"))
        assert title(task_list) == "Task list"
        assert titles(task_list) == [
            "1. ⏳ coder  coder",
            "2. ⏳ security  security · security",
            "+ new task",
        ]


def test_a_draft_a_role_edited_ends_its_details_with_who_edited_it() -> None:
    draft = TaskState(id="5", task=TaskSpec(prompt="x"), status="draft", proposed_by="planner")
    edited = draft.model_copy(update={"edited": True})
    assert str(task_label(edited, "5", "◠ ")).endswith("default · read + web · edited by planner")
    assert str(task_label(draft, "5", "◠ ")).endswith("default · read + web")
    accepted = edited.model_copy(update={"status": "pending"})
    assert "edited" not in str(task_label(accepted, "5", "◠ "))


def test_a_task_with_skills_ends_its_details_with_them_in_order() -> None:
    task = TaskSpec(prompt="x", skills=("python", "application"))
    row = str(task_label(TaskState(id="1", task=task), "1", "◠ "))
    assert row == "1. ⏳ x  coder\n      default · read + web · skills: python, application"


def test_a_tasks_skills_come_after_the_rest_of_its_details() -> None:
    task = TaskSpec(prompt="x", skills=("python",))
    draft = TaskState(
        id="5",
        task=task,
        status="draft",
        proposed_by="planner",
        edited=True,
        usage=Usage(input_tokens=1_000, cost_usd=0.5),
    )
    assert str(task_label(draft, "5", "◠ ")).endswith(
        "default · read + web · 1k tok · $0.50 · edited by planner · skills: python"
    )


def test_a_task_without_skills_says_nothing_of_them() -> None:
    assert "skills" not in str(task_label(TaskState(id="1", task=TaskSpec(prompt="x")), "1", ""))


def skills_of(task_skills: tuple[str, ...], notes: RowNotes) -> str:
    """What the details line of a task naming ``task_skills`` says of skills, with ``notes``."""
    task = TaskState(id="1", task=TaskSpec(prompt="x", skills=task_skills))
    return str(task_label(task, "1", "", notes=notes)).partition("default · read + web")[2]


def test_a_rows_skills_are_its_roles_then_its_tasks_then_the_mapped_ones() -> None:
    notes = RowNotes(
        role_skills=("code-style", "review-bugs"),
        mapped_skills=("application", "python", "layers", "orbit"),
    )
    assert skills_of(("python",), notes) == (
        " · skills: code-style, review-bugs + python, application, layers, orbit"
    )


def test_a_skill_the_task_and_its_role_both_name_shows_once_before_the_plus() -> None:
    notes = RowNotes(role_skills=("code-style",))
    assert skills_of(("code-style", "python"), notes) == " · skills: code-style + python"


def test_a_repeated_role_skill_still_puts_the_tasks_skill_after_the_plus() -> None:
    notes = RowNotes(role_skills=("code-style", "code-style"))
    assert skills_of(("python",), notes) == " · skills: code-style + python"


def test_with_a_repeated_role_skill_each_skill_shows_once_where_first_named() -> None:
    notes = RowNotes(role_skills=("code-style", "code-style"), mapped_skills=("layers",))
    assert skills_of(("code-style", "python"), notes) == " · skills: code-style + python, layers"


def test_without_role_skills_a_rows_skills_have_no_plus() -> None:
    notes = RowNotes(mapped_skills=("layers",))
    assert skills_of(("python",), notes) == " · skills: python, layers"


def test_with_only_role_skills_a_rows_skills_have_no_plus() -> None:
    assert skills_of((), RowNotes(role_skills=("code-style",))) == " · skills: code-style"


def test_a_row_with_no_skills_anywhere_says_nothing_of_them() -> None:
    assert skills_of((), RowNotes()) == ""


def checks_waiting(position: int | None, task_id: str | None = "t1") -> tuple[Activity, ...]:
    """A task run on ``t1`` while task ``task_id``'s checks wait at ``position`` in line for a
    slot."""
    return (
        Activity(kind="task_run", task_id="t1"),
        Activity(kind="waiting_for_checks", task_id=task_id, position=position, busy=2),
    )


@pytest.mark.parametrize(
    ("position", "note"),
    [
        (2, "⏳ waiting for checks: 2nd in line"),
        (1, "⏳ waiting for checks: next in line"),
        (None, "⏳ waiting for checks"),
    ],
)
def test_the_task_whose_checks_wait_says_where_in_line(position: int | None, note: str) -> None:
    assert find_wait_rows(checks_waiting(position)) == (TaskWait("t1", note, WAITS_FOR_CHECKS),)


def test_the_task_about_to_run_says_it_waits_for_a_coder_while_it_is_pending() -> None:
    assert find_wait_rows(waiting(3)) == (TaskWait("t1", "⏳ waiting: 3 coders busy"),)


def test_a_lane_tasks_waiting_checks_show_on_its_row_not_the_work_lane_tasks() -> None:
    activity = (*checks_waiting(1, "t4"), Activity(kind="task_run", task_id="t4"))
    note = "⏳ waiting for checks: next in line"
    assert find_wait_rows(activity) == (TaskWait("t4", note, WAITS_FOR_CHECKS),)


def test_a_review_tasks_waiting_checks_show_on_its_row_while_no_task_run_runs() -> None:
    activity = (
        Activity(kind="review", task_id="t2"),
        Activity(kind="task_run", task_id="r1"),
        Activity(kind="waiting_for_checks", task_id="r1", position=2, busy=2),
    )
    note = "⏳ waiting for checks: 2nd in line"
    assert find_wait_rows(activity) == (TaskWait("r1", note, WAITS_FOR_CHECKS),)


def test_every_task_whose_checks_wait_says_so_on_its_own_row() -> None:
    activity = (
        *checks_waiting(1),
        Activity(kind="waiting_for_checks", task_id="t4", position=3, busy=2),
    )
    assert find_wait_rows(activity) == (
        TaskWait("t1", "⏳ waiting for checks: next in line", WAITS_FOR_CHECKS),
        TaskWait("t4", "⏳ waiting for checks: 3rd in line", WAITS_FOR_CHECKS),
    )


def test_no_task_waits_for_checks_without_a_wait_or_its_task() -> None:
    assert find_wait_rows(checks_waiting(1)[:1]) == ()
    assert find_wait_rows(checks_waiting(1, None)) == ()


@pytest.mark.parametrize("status", ["running", "verifying"])
def test_a_task_whose_checks_wait_says_so_after_its_settings(status: TaskStatus) -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status=status)
    note = "⏳ waiting for checks: 2nd in line"
    notes = RowNotes(waiting=note, waits_while=WAITS_FOR_CHECKS)
    label = task_label(state, "2", "◠ ", notes=notes)
    assert str(label).endswith(f"default · read + web · {note}")


def test_a_pending_task_does_not_say_its_checks_wait() -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"))
    notes = RowNotes(waiting="⏳ waiting for checks", waits_while=WAITS_FOR_CHECKS)
    assert str(task_label(state, "2", "◠ ", notes=notes)).endswith("default · read + web")


MEMORY_NOTE = "⏳ waiting for memory: 1.2 GB free, needs 2 GB"
"""What the row of a task one of whose runs waits for memory says."""


def memory_waiting(task_id: str | None = "t1") -> tuple[Activity, ...]:
    """A task run on ``t1`` while a run of task ``task_id`` waits for memory, 1.2 GB free of
    the 2 GB it needs."""
    return (
        Activity(kind="task_run", task_id="t1"),
        Activity(
            kind="waiting_for_memory",
            task_id=task_id,
            free_bytes=1_200_000_000,
            needed_bytes=2_000_000_000,
        ),
    )


def test_the_task_waiting_for_memory_says_how_much_is_free_and_needed() -> None:
    assert find_wait_rows(memory_waiting()) == (TaskWait("t1", MEMORY_NOTE, WAITS_FOR_MEMORY),)


def test_a_wait_for_memory_no_task_asked_for_shows_on_no_row() -> None:
    assert find_wait_rows(memory_waiting(None)) == ()


def test_a_wait_for_memory_without_its_numbers_says_just_that_it_waits() -> None:
    activity = (Activity(kind="waiting_for_memory", task_id="t1"),)
    expected = TaskWait("t1", "⏳ waiting for memory", WAITS_FOR_MEMORY)
    assert find_wait_rows(activity) == (expected,)


@pytest.mark.parametrize("status", ["pending", "running", "verifying"])
def test_a_task_waiting_for_memory_says_so_before_it_starts_or_as_it_checks(
    status: TaskStatus,
) -> None:
    state = TaskState(id="1", task=TaskSpec(prompt="go"), status=status)
    notes = RowNotes(waiting=MEMORY_NOTE, waits_while=WAITS_FOR_MEMORY)
    label = task_label(state, "2", "◠ ", notes=notes)
    assert str(label).endswith(f"default · read + web · {MEMORY_NOTE}")
