"""The task list's board without the widget showing it: its rows headed by ids, its spinners,
following the active task, holding and letting go, the tasks the user picks, the session's
total, the wait for a coder, the lanes, as tags and a filter, and the holds on merges with the
work waiting for them."""

from rich.cells import cell_len

from orbit.protocol import PAIR_INTEGRATION, MergeHold, TaskSpec, TaskState, TaskStatus, Usage
from orbit.tui.view.common import WAITS_FOR_CHECKS, TaskWait, spinner_frame
from orbit.tui.view.tasks import TaskBoard, task_label
from tests.view_fakes import TaskView


def board(*prompts: str, status: TaskStatus = "pending") -> tuple[TaskState, ...]:
    """Tasks with ids "1", "2", … and the given prompts."""
    return tuple(
        TaskState(id=str(i), task=TaskSpec(prompt=p), status=status)
        for i, p in enumerate(prompts, 1)
    )


def started(height: int = 10, now: float = 0.0) -> tuple[TaskBoard, TaskView]:
    """A board started in a view ``height`` lines high, its clock stopped at ``now``."""
    view = TaskView(height)
    tasks = TaskBoard(view, lambda: now)
    tasks.start()
    return tasks, view


def activate(tasks: TaskBoard, view: TaskView) -> None:
    """Activate the list as list mode does: held, the first row highlighted if none is, then
    the active task, if there is one."""
    tasks.hold()
    if view.highlighted is None:
        view.highlighted = 0
    tasks.activated(True)


def many(count: int, running: int | None = None) -> tuple[TaskState, ...]:
    """A board of ``count`` pending tasks, with task ``running`` (from 0) running if given."""
    tasks = board(*(f"task {n}" for n in range(count)))
    if running is None:
        return tasks
    changed = tasks[running].model_copy(update={"status": "running"})
    return (*tasks[:running], changed, *tasks[running + 1 :])


def with_reasons(
    tasks: tuple[TaskState, ...], *indices: int, reason: str = "Unit tests failed"
) -> tuple[TaskState, ...]:
    """``tasks`` with those at ``indices`` ended unverified for ``reason``."""
    changed = list(tasks)
    for i in indices:
        changed[i] = changed[i].model_copy(update={"status": "unverified", "reason": reason})
    return tuple(changed)


def in_view(view: TaskView, index: int) -> bool:
    top, height = view.row_lines()[index]
    return view.scroll_top <= top and top + height <= view.scroll_top + view.view_height


def at_bottom(view: TaskView, index: int) -> bool:
    """Whether row ``index`` is on the last lines in view."""
    top, height = view.row_lines()[index]
    return top + height == view.scroll_top + view.view_height


def heights(view: TaskView) -> list[int]:
    return [height for _, height in view.row_lines()]


def test_starting_shows_only_the_new_task_row_under_its_title() -> None:
    tasks, view = started()
    assert view.rows == ["+ new task"]
    assert view.labels[-1].style == "dim italic"
    assert view.title == "Task list" and tasks.following
    assert not view.usage  # Nothing spent yet.


def test_the_board_heads_each_task_by_its_id_with_fixes_under_their_task() -> None:
    tasks, view = started()
    one, two = board("one", "two", status="completed")
    fix = TaskState(id="3", task=TaskSpec(prompt="fix one"), fixes="1")
    tasks.show((one, fix, two))
    assert view.rows == [
        "1. ✅ one  coder\n      default · read + web",
        "   3 ⏳ fix one  coder\n        default · read + web",
        "2. ✅ two  coder\n      default · read + web",
        "+ new task",
    ]
    assert view.keys == ["1", "3", "2", None]


def test_the_board_heads_its_rows_by_the_tasks_ids_whatever_their_positions() -> None:
    tasks, view = started()
    seven, twelve, forty = (
        TaskState(id=task_id, task=TaskSpec(prompt="go")) for task_id in ("7", "12", "40")
    )
    fix = TaskState(id="41", task=TaskSpec(prompt="fix"), fixes="40")
    fix_of_fix = TaskState(id="42", task=TaskSpec(prompt="fix"), fixes="41")
    tasks.show((seven, twelve, forty, fix, fix_of_fix))
    heads = [row.partition(" ⏳")[0] for row in view.rows[:-1]]
    assert heads == ["7.", "12.", "40.", "   41", "   42"]
    assert tasks.tasks == (seven, twelve, forty, fix, fix_of_fix)


def test_running_tasks_spin_in_place_and_nothing_spins_once_nothing_runs() -> None:
    now = [0.0]
    view = TaskView()
    tasks = TaskBoard(view, lambda: now[0])
    tasks.start()
    one, two, three = board("one", "two", "three")
    tasks.show(
        (
            one.model_copy(update={"status": "completed"}),
            two.model_copy(update={"status": "running"}),
            three.model_copy(update={"status": "verifying"}),
        )
    )
    activate(tasks, view)
    assert view.highlighted == 1  # On the running task, "two".
    view.highlighted = 2
    assert [r.split("\n")[0] for r in view.rows[:3]] == [
        "1. ✅ one  coder",
        "2. ◜  two  coder",
        "3. 🔍 three  coder",
    ]

    keys = view.keys
    now[0] = 0.25  # Two frames on, at 8 a second.
    tasks.redraw()
    assert view.rows[1].startswith("2. ◝  two")
    assert view.rows[2].startswith("3. 🔍 three")  # Only running tasks spin.
    assert view.keys == keys and view.highlighted == 2  # Relabelled in place.

    tasks.show(board("one", "two", "three", status="completed"))
    before = view.rows
    now[0] = 0.5
    tasks.redraw()
    assert view.rows == before


def test_the_highlight_stays_on_its_task_as_the_board_changes() -> None:
    tasks, view = started()
    one, two = board("one", "two")
    tasks.show((one, two))
    activate(tasks, view)
    view.highlighted = 1  # On "two".

    # A fix task appears before it: the highlight follows "two" down.
    fix = TaskState(id="9", task=TaskSpec(prompt="fix"))
    tasks.show((one, fix, two))
    assert view.highlighted == 2

    # On the new-task row, it stays there as tasks are added.
    view.highlighted = 3
    tasks.show((one, fix, two, TaskState(id="10", task=TaskSpec(prompt="three"))))
    assert view.highlighted == 4

    # Activating the list again keeps the highlight where it was.
    activate(tasks, view)
    assert view.highlighted == 4


def test_removing_the_only_task_leaves_nothing_to_select() -> None:
    tasks, view = started()
    tasks.show(board("one"))
    activate(tasks, view)
    assert view.highlighted == 0
    tasks.show(())
    assert view.highlighted is None
    tasks.select()
    assert view.edits == []


def test_select_asks_to_edit_the_task_highlighted_or_a_new_one() -> None:
    tasks, view = started()
    one, two = board("one", "two")
    tasks.show((one, two))
    view.highlighted = 1
    tasks.select()
    view.highlighted = 2
    tasks.select()
    assert view.edits == [two, None]


def test_a_accepts_the_highlighted_draft_and_x_removes_a_task() -> None:
    tasks, view = started()
    draft = TaskState(id="1", task=TaskSpec(prompt="plan step"), status="draft")
    queued = TaskState(id="2", task=TaskSpec(prompt="queued"))
    tasks.show((draft, queued))
    activate(tasks, view)
    tasks.accept()
    view.highlighted = 1
    tasks.accept()  # Not a draft: nothing to accept.
    tasks.remove()
    view.highlighted = 2  # The new-task row.
    tasks.accept()
    tasks.remove()
    assert (view.accepted, view.removed) == (["1"], ["2"])


def test_why_a_task_ended_shows_for_a_task_with_a_reason() -> None:
    tasks, view = started()
    one, two = board("one", "two")
    failed = two.model_copy(update={"status": "error", "reason": "boom"})
    fix = TaskState(id="3", task=TaskSpec(prompt="fix one"), fixes="1", reason="gave up")
    tasks.show((one, fix, failed))
    for row in range(4):
        view.highlighted = row
        tasks.explain()
    assert view.whys == [fix, failed]


def test_nothing_highlighted_picks_no_task() -> None:
    tasks, view = started()
    tasks.show(board("one"))
    tasks.select()
    tasks.accept()
    tasks.remove()
    tasks.explain()
    assert (view.edits, view.accepted, view.removed, view.whys) == ([], [], [], [])
    assert tasks.highlighted_task is None


def test_an_unchanged_board_is_left_alone() -> None:
    tasks, view = started()
    tasks.show(board("one", "two"))
    redraws = view.redraws
    tasks.show(board("one", "two"))
    assert view.redraws == redraws


def test_a_changed_task_relabels_its_row_in_place() -> None:
    tasks, view = started()
    one, two = board("one", "two")
    tasks.show((one, two))
    keys = view.keys
    done = one.model_copy(update={"status": "completed"})
    tasks.show((done, two))
    assert view.keys == keys  # The same rows, one with a new label.
    assert view.rows[0] == str(task_label(done, spinner_frame(0.0)))
    assert view.rows[1] == str(task_label(two, spinner_frame(0.0)))


def test_tasks_coming_or_going_change_the_rows_keys() -> None:
    tasks, view = started()
    tasks.show(board("one", "two"))
    tasks.show(board("one", "two", "three"))
    assert view.keys == ["1", "2", "3", None]
    assert [row.split()[0] for row in view.rows[:3]] == ["1.", "2.", "3."]


def test_only_a_running_task_relabels_as_the_spinners_turn() -> None:
    now = [0.0]
    view = TaskView()
    tasks = TaskBoard(view, lambda: now[0])
    one, two, three = board("one", "two", "three")
    running = two.model_copy(update={"status": "running"})
    tasks.show((one, running, three))
    before = view.rows
    now[0] = 0.25
    tasks.redraw()
    assert [i for i, row in enumerate(view.rows) if row != before[i]] == [1]
    done = three.model_copy(update={"status": "completed"})
    spun = view.rows
    tasks.show((one, running, done))
    assert [i for i, row in enumerate(view.rows) if row != spun[i]] == [2]
    assert view.rows[2] == str(task_label(done, spinner_frame(0.25)))


def test_the_spinners_turn_only_while_a_task_runs() -> None:
    tasks, view = started()
    assert not view.ticking
    tasks.show(board("one", "two"))
    assert not view.ticking
    tasks.show(board("one", "two", status="running"))
    assert view.ticking
    tasks.show(board("one", "two", status="verifying"))
    assert not view.ticking


def test_the_board_follows_the_active_task_down_the_board() -> None:
    tasks, view = started()
    assert tasks.following
    tasks.show(many(30))
    assert view.scroll_top == 0 and view.scrolls == []  # Nothing active: it stays put.
    tasks.show(many(30, running=25))
    assert in_view(view, 25)
    assert at_bottom(view, 25)  # Scrolled just enough: the task is on the last lines.
    assert view.highlighted is None  # Following only scrolls.


def test_the_board_scrolls_back_up_to_the_active_task_with_a_row_above_it() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    tasks.show(many(30, running=3))
    assert view.scroll_top == view.row_lines()[2][0]


def test_the_board_does_not_scroll_while_the_active_task_is_in_view() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    scrolls = list(view.scrolls)
    tasks.show(many(30, running=24))
    assert view.scrolls == scrolls


def test_fitting_a_smaller_view_follows_the_active_task() -> None:
    tasks, view = started(height=60)
    tasks.show(many(30, running=12))
    assert view.scroll_top == 0
    view.view_height = 10
    tasks.redraw()
    tasks.follow()
    assert in_view(view, 12)


def test_the_board_follows_the_active_task_below_rows_with_a_reason() -> None:
    tasks, view = started()
    tasks.show(with_reasons(many(30, running=25), *range(25)))
    assert heights(view)[24] == heights(view)[26] + 1  # The reason's line.
    assert in_view(view, 25) and at_bottom(view, 25)


def test_the_board_follows_the_active_task_as_reasons_come_and_go_above_it() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    tasks.show(with_reasons(many(30, running=25), *range(25)))
    assert in_view(view, 25)
    tasks.show(many(30, running=25))
    assert heights(view)[24] == heights(view)[26]
    assert in_view(view, 25)


def test_a_long_reason_is_cut_to_the_rows_width() -> None:
    tasks, view = started()
    view.row_width = 400
    tasks.show(with_reasons(many(2), 0, reason="word " * 200))
    for width in (400, 80):
        view.row_width = width
        tasks.redraw()
        reason_line = view.rows[0].split("\n")[-1]
        assert reason_line.endswith("…") and cell_len(reason_line) == width
        assert heights(view)[0] == heights(view)[1] + 1  # The reason takes one line.


def test_following_leaves_the_highlight_alone() -> None:
    tasks, view = started()
    tasks.show(many(30, running=1))
    activate(tasks, view)
    view.highlighted = 0
    tasks.let_go()
    assert tasks.following
    assert view.highlighted == 0
    tasks.show(many(30, running=25))
    assert view.scroll_top > 0
    assert in_view(view, 25)
    assert view.highlighted == 0


def test_activating_the_list_highlights_the_active_task() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    activate(tasks, view)
    assert view.highlighted == 25
    assert in_view(view, 25)
    # It lands there even when the highlight was elsewhere.
    view.highlighted = 23
    activate(tasks, view)
    assert view.highlighted == 25


def test_a_list_that_took_no_focus_highlights_nothing() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    tasks.hold()
    tasks.activated(False)
    assert view.highlighted is None
    assert view.title == "Task list · held"


def test_a_board_not_measured_yet_has_nothing_to_follow() -> None:
    view = TaskView()
    view.measured = False
    tasks = TaskBoard(view, lambda: 0.0)
    tasks.show(board("one", status="verifying"))
    assert view.scrolls == []


def test_activating_the_list_holds_it() -> None:
    tasks, view = started()
    assert view.title == "Task list"
    activate(tasks, view)
    assert not tasks.following
    assert view.title == "Task list · held"


def test_a_held_list_stays_held_and_highlighted_until_let_go() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    activate(tasks, view)
    view.highlighted = 24
    assert not tasks.following
    assert view.title == "Task list · held"
    assert view.highlighted == 24


def test_letting_go_follows_again_and_scrolls_to_the_active_task() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    activate(tasks, view)
    view.highlighted, view.scroll_top = 0, 0  # The list scrolled to the highlight.
    tasks.follow()
    assert view.scroll_top == 0
    tasks.let_go()
    assert tasks.following
    assert view.title == "Task list"
    assert in_view(view, 25)
    assert view.highlighted == 0  # Letting go only scrolls.


def test_holding_and_letting_go_again() -> None:
    tasks, view = started()
    tasks.show(many(30))
    tasks.hold()
    assert not tasks.following
    assert view.title == "Task list · held"
    tasks.let_go()
    assert tasks.following
    assert view.title == "Task list"
    tasks.hold()
    assert not tasks.following
    assert view.title == "Task list · held"


def test_following_scrolls_do_not_hold_the_list() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    tasks.show(many(30, running=3))
    assert view.scroll_top > 0
    assert tasks.following
    assert view.title == "Task list"


def test_a_held_list_does_not_scroll_as_the_board_changes_or_fits() -> None:
    tasks, view = started()
    tasks.show(many(30))
    activate(tasks, view)
    tasks.show(many(30, running=25))
    assert view.scroll_top == 0
    view.view_height = 8
    tasks.redraw()
    tasks.follow()
    assert view.scroll_top == 0 and view.scrolls == []


def test_letting_go_of_a_list_not_held_is_harmless() -> None:
    tasks, view = started()
    tasks.show(many(30, running=25))
    scrolls, title = list(view.scrolls), view.title
    tasks.let_go()
    assert tasks.following
    assert view.scrolls == scrolls
    assert view.title == title == "Task list"


def test_each_turn_counts_towards_the_sessions_total() -> None:
    tasks, view = started()
    spent = TaskState(
        id="1", task=TaskSpec(prompt="one"), usage=Usage(input_tokens=1_500, cost_usd=0.2)
    )
    tasks.show((spent,))
    assert view.rows[0].endswith("default · read + web · 1.5k tok · $0.20")
    tasks.count(Usage(input_tokens=1_000))
    tasks.count(Usage(output_tokens=500, cost_usd=0.3))
    assert view.usage == "session: 1.5k tok · $0.30"


def test_a_saved_spend_replaces_the_total_and_turns_add_to_it() -> None:
    tasks, view = started()
    tasks.count(Usage(input_tokens=1_000, cost_usd=0.84))
    tasks.reset_usage(Usage(input_tokens=2_000, cost_usd=2.0))
    assert view.usage == "session: 2k tok · $2.00"
    tasks.reset_usage(Usage(cost_usd=2.0))
    tasks.count(Usage(cost_usd=0.5))
    assert view.usage == "session: $2.50"


def test_a_turn_that_spent_nothing_shows_no_total() -> None:
    tasks, view = started()
    tasks.count(Usage())
    assert not view.usage


def test_counting_and_resetting_to_the_same_total_show_the_same() -> None:
    tasks, view = started()
    total = Usage(input_tokens=1_000, cost_usd=0.84)
    tasks.count(total)
    counted = view.usage
    tasks.reset_usage(total)
    assert view.usage == counted == "session: 1k tok · $0.84"
    tasks.reset_usage(Usage())
    assert not view.usage


def test_a_new_session_clears_the_total() -> None:
    tasks, view = started()
    tasks.count(Usage(input_tokens=1_000, cost_usd=0.84))
    tasks.reset_usage(Usage())
    assert not view.usage
    assert tasks.session_usage == Usage()


def test_the_next_task_shows_the_wait_for_a_coder_until_it_stops_waiting() -> None:
    tasks, view = started()
    tasks.show(tuple(TaskState(id=f"{n}", task=TaskSpec(prompt=f"task {n}")) for n in (1, 2)))
    tasks.show_waiting((TaskWait("1", "⏳ waiting: 2 coders busy"),))
    assert view.rows[:2] == [
        "1. ⏳ task 1  coder\n      default · read + web · ⏳ waiting: 2 coders busy",
        "2. ⏳ task 2  coder\n      default · read + web",
    ]
    redraws = view.redraws
    tasks.show_waiting((TaskWait("1", "⏳ waiting: 2 coders busy"),))
    assert view.redraws == redraws
    tasks.show_waiting(())
    assert view.rows[0] == "1. ⏳ task 1  coder\n      default · read + web"


def test_each_task_whose_checks_wait_says_so_on_its_own_row_and_no_other() -> None:
    tasks, view = started()
    states = (
        TaskState(id="t1", task=TaskSpec(prompt="task 1"), status="running"),
        TaskState(id="t2", task=TaskSpec(prompt="task 2"), status="running"),
        TaskState(id="t3", task=TaskSpec(prompt="task 3"), status="running"),
    )
    tasks.show(states)
    note = "⏳ waiting for checks: next in line"
    tasks.show_waiting((TaskWait("t2", note, WAITS_FOR_CHECKS),))
    assert [note in row for row in view.rows[:3]] == [False, True, False]


STRESS_HOLD = MergeHold(set="stress", commit="1a2b3c4", reason="Stress tests failed")


def test_holds_on_merges_title_the_list_and_mark_the_work_waiting_until_they_lift() -> None:
    tasks, view = started()
    tasks.show(board("one", "two", status="completed"))
    tasks.show_merge_holds((STRESS_HOLD,), ("1",))
    assert view.title == "Task list · merges held: stress failed"
    assert view.rows[:2] == [
        "1. ✅ one  coder\n      default · read + web · waiting to merge",
        "2. ✅ two  coder\n      default · read + web",
    ]
    assert tasks.held_sets == ("stress",)
    redraws = view.redraws
    tasks.show_merge_holds((STRESS_HOLD,), ("1",))
    assert view.redraws == redraws
    tasks.show_merge_holds((), ())
    assert view.title == "Task list"
    assert view.rows[0] == "1. ✅ one  coder\n      default · read + web"


def test_a_finding_holding_merges_titles_the_list_beside_the_sets() -> None:
    tasks, view = started()
    finding = MergeHold(
        set="bugs-reviewer", commit="c1", reason="blocking finding", finding="Fix the crash"
    )
    tasks.show_merge_holds((STRESS_HOLD, finding), ())
    assert view.title == "Task list · merges held: stress failed, blocking finding"
    assert (tasks.held_sets, tasks.held_findings) == (("stress",), ("bugs-reviewer",))


def test_a_held_list_with_merges_held_says_both() -> None:
    tasks, view = started()
    soak = STRESS_HOLD.model_copy(update={"set": "soak"})
    tasks.show_merge_holds((STRESS_HOLD, soak), ())
    tasks.hold()
    assert view.title == "Task list · merges held: stress, soak failed · held"


PAIR_HOLD = MergeHold(set="p1", commit="c2", reason=PAIR_INTEGRATION)


def test_a_pair_hold_alone_says_the_pair_waits_and_holds_no_merges() -> None:
    tasks, view = started()
    tasks.show_merge_holds((PAIR_HOLD,), ())
    assert view.title == "Task list · pair p1 awaits its integration check"
    assert (tasks.held_sets, tasks.held_findings, tasks.held_pairs) == ((), (), ("p1",))


def test_a_pair_hold_beside_a_set_names_only_the_set_as_holding_merges() -> None:
    tasks, view = started()
    tasks.show_merge_holds((PAIR_HOLD, STRESS_HOLD), ())
    assert view.title == (
        "Task list · merges held: stress failed · pair p1 awaits its integration check"
    )
    assert (tasks.held_sets, tasks.held_pairs) == (("stress",), ("p1",))


def test_find_gives_the_task_with_an_id_on_the_list() -> None:
    tasks, _ = started()
    one, two = board("one", "two")
    tasks.show((one, two))
    assert (tasks.find("2"), tasks.find("3")) == (two, None)


LANES = {"coder": "work", "reviewer": "review", "security": "security"}


def in_roles(*roles: str, status: TaskStatus = "pending") -> tuple[TaskState, ...]:
    """Tasks with ids "1", "2", …, each in the role given and prompted with its name."""
    return tuple(
        TaskState(id=str(i), task=TaskSpec(prompt=role, role=role), status=status)
        for i, role in enumerate(roles, 1)
    )


def narrowed(*roles: str, lanes: int = 1) -> tuple[TaskBoard, TaskView]:
    """A started board of tasks in ``roles``, knowing :data:`LANES`, with the lane filter moved
    on ``lanes`` times."""
    tasks, view = started()
    tasks.show_lanes(LANES)
    tasks.show(in_roles(*roles))
    for _ in range(lanes):
        tasks.cycle_lane()
    return tasks, view


def test_a_review_task_shows_its_lane_once_the_lanes_are_known_and_a_coder_task_its_role() -> None:
    tasks, view = started()
    tasks.show(in_roles("coder", "reviewer"))
    assert view.rows[1] == "2. ⏳ reviewer  reviewer\n      default · read + web"
    tasks.show_lanes(LANES)
    assert view.rows[:2] == [
        "1. ⏳ coder  coder\n      default · read + web",
        "2. ⏳ reviewer  reviewer · review\n      default · read + web",
    ]


def test_the_same_lanes_again_leave_the_board_alone() -> None:
    tasks, view = started()
    tasks.show(in_roles("reviewer"))
    tasks.show_lanes(LANES)
    redraws = view.redraws
    tasks.show_lanes(dict(LANES))
    assert view.redraws == redraws


def test_a_task_in_a_role_whose_usage_is_unknown_says_so_once_that_is_known() -> None:
    tasks, view = started()
    tasks.show(in_roles("coder", "reviewer"))
    assert view.rows[1] == "2. ⏳ reviewer  reviewer\n      default · read + web"
    tasks.show_usage_unknown(frozenset({"reviewer"}))
    assert view.rows[:2] == [
        "1. ⏳ coder  coder\n      default · read + web",
        "2. ⏳ reviewer  reviewer\n      default · read + web · usage unknown",
    ]


def test_the_same_roles_of_unknown_usage_again_leave_the_board_alone() -> None:
    tasks, view = started()
    tasks.show(in_roles("reviewer"))
    tasks.show_usage_unknown(frozenset({"reviewer"}))
    redraws = view.redraws
    tasks.show_usage_unknown(frozenset({"reviewer"}))
    assert view.redraws == redraws


def test_cycling_the_lanes_goes_from_all_through_each_lane_back_to_all() -> None:
    tasks, view = narrowed("security", "reviewer", "security", lanes=0)
    tasks.cycle_lane()
    assert (view.title, view.keys) == ("Task list · review", ["2", None])
    tasks.cycle_lane()
    assert (view.title, view.keys) == ("Task list · security", ["1", "3", None])
    tasks.cycle_lane()
    assert (view.title, view.keys) == ("Task list", ["1", "2", "3", None])


def test_the_work_lane_is_cycled_through_when_its_tasks_are_listed() -> None:
    tasks, view = narrowed("reviewer", "coder", lanes=0)
    titles: list[str] = []
    for _ in range(3):
        tasks.cycle_lane()
        titles.append(view.title)
    assert titles == ["Task list · work", "Task list · review", "Task list"]


def test_with_no_lanes_known_the_list_stays_whole() -> None:
    tasks, view = started()
    tasks.show(in_roles("coder", "reviewer"))
    tasks.cycle_lane()
    assert (view.title, view.keys) == ("Task list", ["1", "2", None])


def test_a_narrowed_list_held_says_both() -> None:
    tasks, view = narrowed("reviewer")
    tasks.hold()
    assert view.title == "Task list · held · review"
    tasks.let_go()
    assert view.title == "Task list · review"


def test_a_narrowed_list_heads_its_rows_by_the_same_ids() -> None:
    tasks, view = started()
    tasks.show_lanes(LANES)
    coder = TaskState(id="7", task=TaskSpec(prompt="coder", role="coder"))
    review = TaskState(id="12", task=TaskSpec(prompt="reviewer", role="reviewer"))
    tasks.show((coder, review))
    tasks.cycle_lane()
    tasks.cycle_lane()
    assert view.rows == [
        "12. ⏳ reviewer  reviewer · review\n       default · read + web",
        "+ new task",
    ]
    assert tasks.find("7") is not None


def test_a_narrowed_list_picks_tasks_among_the_rows_it_shows() -> None:
    tasks, view = narrowed("coder", "reviewer", "reviewer", lanes=2)
    view.highlighted = 1
    tasks.select()
    tasks.remove()
    view.highlighted = 2  # The new-task row.
    tasks.select()
    assert view.edits == [tasks.tasks[2], None]
    assert view.removed == ["3"]


def test_a_narrowed_list_explains_a_task_by_its_number_on_the_whole_list() -> None:
    tasks, view = started()
    tasks.show_lanes(LANES)
    coder, review = in_roles("coder", "reviewer")
    failed = review.model_copy(update={"status": "error", "reason": "boom"})
    tasks.show((coder, failed))
    tasks.cycle_lane()
    tasks.cycle_lane()
    view.highlighted = 0
    tasks.explain()
    assert view.whys == [failed]


def test_a_narrowed_list_follows_and_highlights_the_active_task_among_its_rows() -> None:
    tasks, view = started(height=4)
    tasks.show_lanes(LANES)
    reviews = in_roles(*["reviewer"] * 5)
    running = reviews[4].model_copy(update={"status": "running"})
    tasks.show((*in_roles("coder", status="running"), *reviews[1:4], running))
    tasks.cycle_lane()
    tasks.cycle_lane()
    assert view.title == "Task list · review"
    assert in_view(view, 3)
    activate(tasks, view)
    assert view.highlighted == 3


def test_tasks_changing_on_a_narrowed_list_show_only_those_in_its_lane() -> None:
    tasks, view = narrowed("reviewer")
    tasks.show(in_roles("reviewer", "coder", "reviewer"))
    assert view.keys == ["1", "3", None]


def test_lanes_changing_on_a_narrowed_list_narrow_it_afresh() -> None:
    tasks, view = narrowed("reviewer", "security")
    tasks.show_lanes({**LANES, "security": "review"})
    assert view.keys == ["1", "2", None]
    assert view.rows[1] == "2. ⏳ security  security · review\n      default · read + web"


def test_widening_a_narrowed_list_shows_all_its_tasks_under_its_title() -> None:
    tasks, view = narrowed("coder", "reviewer", lanes=2)
    assert view.title == "Task list · review"
    tasks.widen()
    assert (view.title, view.keys) == ("Task list", ["1", "2", None])
    tasks.cycle_lane()
    assert view.title == "Task list · work"  # The filter starts over from all.


def test_widening_a_held_narrowed_list_keeps_it_held() -> None:
    tasks, view = narrowed("coder", "reviewer", lanes=2)
    tasks.hold()
    tasks.widen()
    assert (view.title, view.keys) == ("Task list · held", ["1", "2", None])


def test_widening_a_whole_list_leaves_it_alone() -> None:
    tasks, view = narrowed("coder", "reviewer", lanes=0)
    redraws = view.redraws
    tasks.widen()
    assert view.redraws == redraws


def test_a_tick_relabels_only_running_rows() -> None:
    now = [0.0]
    view = TaskView()
    tasks = TaskBoard(view, lambda: now[0])
    tasks.start()
    tasks.show(many(3, running=1))
    before = list(view.labels)
    now[0] = 1 / 8
    tasks.redraw()
    assert view.labels[0] is before[0] and view.labels[2] is before[2]
    assert view.labels[1] is not before[1]
    assert str(view.labels[1]) != str(before[1])  # The spinner turned.


def test_a_changed_task_or_width_relabels_its_rows() -> None:
    tasks, view = started()
    shown = many(2)
    tasks.show(shown)
    before = list(view.labels)
    changed = shown[0].model_copy(update={"status": "completed"})
    tasks.show((changed, shown[1]))
    assert view.labels[0] is not before[0] and view.labels[1] is before[1]
    view.row_width -= 1
    kept = list(view.labels)
    tasks.redraw()
    assert all(new is not old for new, old in zip(view.labels, kept, strict=True))


ROLE_SKILLS = {"reviewer": ("code-style", "review-bugs")}


def skilled(*roles: str, status: TaskStatus = "pending") -> tuple[TaskState, ...]:
    """Tasks in ``roles``, as :func:`in_roles` makes them, each naming the skill ``python``."""
    return tuple(
        state.model_copy(update={"task": state.task.model_copy(update={"skills": ("python",)})})
        for state in in_roles(*roles, status=status)
    )


def test_a_rows_skills_follow_its_roles_and_the_mapped_skills_once_known() -> None:
    tasks, view = started()
    tasks.show(skilled("reviewer"))
    assert view.rows[0].endswith(" · skills: python")
    tasks.show_role_skills(ROLE_SKILLS)
    tasks.show_mapped_skills(("application", "python"))
    assert view.rows[0].endswith(" · skills: code-style, review-bugs + python, application")


def test_a_draft_row_shows_the_skills_it_would_once_running() -> None:
    tasks, view = started()
    tasks.show_role_skills(ROLE_SKILLS)
    tasks.show_mapped_skills(("layers",))
    draft_task, running_task = skilled("reviewer", "reviewer", status="draft")
    tasks.show((draft_task, running_task.model_copy(update={"status": "running"})))
    draft, running = (row.partition("\n")[2] for row in view.rows[:2])
    assert draft == running
    assert draft.endswith(" · skills: code-style, review-bugs + python, layers")


def test_a_task_whose_role_is_gone_shows_its_own_and_the_mapped_skills() -> None:
    tasks, view = started()
    tasks.show_role_skills(ROLE_SKILLS)
    tasks.show_mapped_skills(("layers",))
    tasks.show(skilled("security"))
    assert view.rows[0].endswith(" · skills: python, layers")


def test_new_mapped_skills_redraw_the_rows_and_the_same_ones_leave_them_alone() -> None:
    tasks, view = started()
    tasks.show(skilled("reviewer"))
    tasks.show_mapped_skills(("layers",))
    assert view.rows[0].endswith(" · skills: python, layers")
    redraws = view.redraws
    tasks.show_mapped_skills(("layers",))
    assert view.redraws == redraws


def test_the_same_role_skills_again_leave_the_board_alone() -> None:
    tasks, view = started()
    tasks.show(skilled("reviewer"))
    tasks.show_role_skills(ROLE_SKILLS)
    redraws = view.redraws
    tasks.show_role_skills(dict(ROLE_SKILLS))
    assert view.redraws == redraws


def test_changed_role_skills_redraw_the_rows() -> None:
    tasks, view = started()
    tasks.show(skilled("reviewer"))
    tasks.show_role_skills(ROLE_SKILLS)
    redraws = view.redraws
    tasks.show_role_skills({"reviewer": ("code-style",)})
    assert view.redraws == redraws + 1
    assert view.rows[0].endswith(" · skills: code-style + python")


def test_changed_mapped_skills_redraw_the_rows() -> None:
    tasks, view = started()
    tasks.show(skilled("reviewer"))
    tasks.show_mapped_skills(("layers",))
    redraws = view.redraws
    tasks.show_mapped_skills(["orbit"])
    assert view.redraws == redraws + 1
    assert view.rows[0].endswith(" · skills: python, orbit")
