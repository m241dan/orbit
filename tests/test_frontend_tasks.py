"""The task list as the frontend follows it, without Textual: the board and totals it shows, the
tasks announced, the wait for a coder, and what running, reviewing and editing send."""

from orbit.protocol import (
    BUSY,
    KNOWLEDGE_REVIEW,
    KNOWLEDGE_SWEEP,
    NOT_CONFIGURED,
    OVERVIEW,
    SUPER_REVIEW,
    UNKNOWN,
    Activity,
    AddTask,
    AgentEntry,
    BusyChanged,
    Catalog,
    EditTask,
    ErrorOccurred,
    FireTrigger,
    RunTasks,
    SessionStateChanged,
    SessionSummary,
    Settings,
    SettingsChanged,
    TaskChanged,
    TasksChanged,
    TaskSpec,
    TaskStarted,
    TaskState,
    TurnFinished,
    Usage,
    WorkspaceEntry,
)
from orbit.tui.view.opening import Opening
from orbit.tui.view.task_editor import SavedTask, TaskChoices, role_defaults
from tests.frontend_fakes import Shell
from tests.session_apps import CATALOG
from tests.tui_fakes import board, opened


async def test_the_list_shows_the_board_the_backend_reports() -> None:
    shell = Shell()
    one, two = board("one", "two", status="completed").tasks
    fix = TaskState(id="3", task=TaskSpec(prompt="fix one"), fixes="1")
    await shell.feed(TasksChanged(tasks=(one, fix, two)))
    assert shell.task_view.rows == [
        "1. ✅ one  coder\n      default · read + web",
        "   1.1 ⏳ fix one  coder\n          default · read + web",
        "2. ✅ two  coder\n      default · read + web",
        "+ new task",
    ]


async def test_a_changed_task_replaces_its_row_and_leaves_the_others_and_their_numbers() -> None:
    shell = Shell()
    one, two = board("one", "two", status="completed").tasks
    fix = TaskState(id="3", task=TaskSpec(prompt="fix one"), fixes="1")
    await shell.feed(TasksChanged(tasks=(one, fix, two)))
    running = fix.model_copy(update={"status": "running", "attempt": 1, "max_attempts": 5})
    await shell.feed(TaskChanged(task=running))
    assert shell.task_view.rows[0] == "1. ✅ one  coder\n      default · read + web"
    assert shell.task_view.rows[1].startswith("   1.1 ")
    assert "fix one" in shell.task_view.rows[1] and "⏳" not in shell.task_view.rows[1]
    assert shell.task_view.rows[2:] == [
        "2. ✅ two  coder\n      default · read + web",
        "+ new task",
    ]
    await shell.feed(TaskStarted(task_id="3"))
    assert shell.entries() == [("Task 1.1: fix one", "user")]


async def test_a_change_to_a_task_not_on_the_list_leaves_the_list_as_it_is() -> None:
    shell = Shell()
    await shell.feed(board("one"))
    rows = shell.task_view.rows
    gone = TaskState(id="9", task=TaskSpec(prompt="gone"), status="completed")
    await shell.feed(TaskChanged(task=gone))
    assert shell.task_view.rows == rows


async def test_a_started_task_is_announced_by_its_number_in_the_list() -> None:
    shell = Shell()
    one, two = board("one", "two").tasks
    fix = TaskState(id="3", task=TaskSpec(prompt="fix one"), fixes="1")
    await shell.feed(
        TasksChanged(tasks=(one, fix, two)), TaskStarted(task_id="2"), TaskStarted(task_id="3")
    )
    assert shell.entries() == [("Task 2: two", "user"), ("Task 1.1: fix one", "user")]


async def test_running_tasks_is_asked_for_unless_the_work_lane_is_busy() -> None:
    shell = Shell()
    await shell.frontend.run_tasks()
    assert shell.wire.commands == [RunTasks()]
    await shell.feed(BusyChanged(busy=True))
    await shell.frontend.run_tasks()
    assert shell.wire.commands == [RunTasks()]
    await shell.feed(BusyChanged(busy=False))
    await shell.frontend.run_tasks()
    assert shell.wire.commands == [RunTasks(), RunTasks()]
    # The planner has a lane of its own, so its turns don't hold up runs.
    await shell.feed(BusyChanged(busy=True, lane="planner"))
    await shell.frontend.run_tasks()
    assert shell.wire.commands == [RunTasks(), RunTasks(), RunTasks()]


async def test_a_super_review_is_asked_for_even_while_busy() -> None:
    shell = Shell()
    await shell.feed(BusyChanged(busy=True))
    await shell.frontend.super_review()
    assert shell.wire.commands == [FireTrigger(trigger=SUPER_REVIEW)]


async def test_a_knowledge_review_is_asked_for_even_while_busy() -> None:
    shell = Shell()
    await shell.feed(BusyChanged(busy=True))
    await shell.frontend.knowledge_review()
    assert shell.wire.commands == [FireTrigger(trigger=KNOWLEDGE_REVIEW)]


async def test_a_knowledge_sweep_is_asked_for_even_while_busy() -> None:
    shell = Shell()
    await shell.feed(BusyChanged(busy=True))
    await shell.frontend.knowledge_sweep()
    assert shell.wire.commands == [FireTrigger(trigger=KNOWLEDGE_SWEEP)]


async def test_an_overview_update_is_asked_for_even_while_busy() -> None:
    shell = Shell()
    await shell.feed(BusyChanged(busy=True))
    await shell.frontend.update_overview()
    assert shell.wire.commands == [FireTrigger(trigger=OVERVIEW)]


async def test_the_list_shows_each_tasks_usage_and_the_sessions_total() -> None:
    shell = Shell()
    assert shell.task_view.usage == ""
    spent = TaskState(
        id="1", task=TaskSpec(prompt="one"), usage=Usage(input_tokens=1_500, cost_usd=0.2)
    )
    await shell.feed(TasksChanged(tasks=(spent,)))
    assert shell.task_view.rows[0].endswith("default · read + web · 1.5k tok · $0.20")
    # Every metered turn counts towards the session, whether or not a task ran it.
    await shell.feed(
        TurnFinished(turn_id="a", reason="completed", usage=Usage(input_tokens=1_000)),
        TurnFinished(turn_id="b", reason="completed"),
        TurnFinished(
            turn_id="c",
            reason="error",
            agent_id="agent-1",
            usage=Usage(output_tokens=500, cost_usd=0.3),
        ),
    )
    assert shell.task_view.usage == "session: 1.5k tok · $0.30"


async def test_opening_a_session_replaces_the_total_with_its_saved_spend() -> None:
    shell = Shell()
    spent = Usage(input_tokens=1_000, cost_usd=0.84)
    await shell.feed(TurnFinished(turn_id="a", reason="completed", usage=spent))
    saved = Usage(input_tokens=2_000, cost_usd=2.0)
    await shell.feed(opened(SessionSummary(id="b", name="b", usage=saved)))
    assert shell.task_view.usage == "session: 2k tok · $2.00"


async def test_a_refused_planner_prompt_frees_the_prompt() -> None:
    shell = Shell()
    await shell.cycle_conversations()
    await shell.submit("plan")
    assert shell.marks.title == "Prompt · planner · busy"
    refused = ErrorOccurred(
        code=NOT_CONFIGURED, message="Planning needs agents and a planner role."
    )
    await shell.feed(refused, BusyChanged(busy=False, lane="planner"))
    assert shell.marks.title == "Prompt · planner"


def waiting_state(*activity: Activity) -> SessionStateChanged:
    """The active session ``now`` running ``activity``."""
    return SessionStateChanged(
        session="now", active=True, state="running", viewers=1, activity=activity
    )


async def test_the_next_task_shows_the_wait_for_a_coder_until_it_starts() -> None:
    shell = Shell()
    tasks = TasksChanged(
        tasks=tuple(TaskState(id=f"t{n}", task=TaskSpec(prompt=f"task {n}")) for n in (1, 2))
    )
    run = Activity(kind="task_run", task_id="t1")
    wait = Activity(kind="waiting_for_coder", position=1, busy=2)
    await shell.feed(CATALOG, tasks, waiting_state(run, wait))
    assert shell.task_view.rows[:2] == [
        "1. ⏳ task 1  coder\n      default · read + web · ⏳ waiting: 2 coders busy",
        "2. ⏳ task 2  coder\n      default · read + web",
    ]
    await shell.feed(waiting_state(run))
    assert shell.task_view.rows[0] == "1. ⏳ task 1  coder\n      default · read + web"


async def test_a_running_task_cant_be_edited_and_the_user_is_told() -> None:
    shell = Shell()
    running = TaskState(id="3", task=TaskSpec(prompt="go"), status="running")
    shell.frontend.edit_task(running)
    assert shell.app.warnings == ["Task '3' can't be edited while it runs."]
    assert shell.app.editors == []


async def test_the_editor_opens_with_the_settings_shown_and_its_task_is_saved() -> None:
    shell = Shell()
    settings = Settings(model="opus", tool_access="off")
    await shell.feed(SettingsChanged(settings=settings, model_choices=()))
    pending = TaskState(id="2", task=TaskSpec(prompt="go"))
    shell.frontend.edit_task(None)
    shell.frontend.edit_task(pending)
    [(new, new_choices, add), (old, _, edit)] = shell.app.editors
    assert (new, new_choices, old) == (None, TaskChoices(settings), pending.task)
    await add(SavedTask(TaskSpec(prompt="new")))
    await edit(SavedTask(TaskSpec(prompt="changed")))
    await edit(None)
    assert shell.wire.commands == [
        AddTask(task=TaskSpec(prompt="new")),
        EditTask(task_id="2", task=TaskSpec(prompt="changed")),
    ]


PYTON = "Task skills names pyton, which isn't a skill; the skills are python."
"""Why a task naming the skill ``pyton`` is refused."""


async def test_a_refused_new_task_shows_why_and_opens_the_editor_again_on_what_was_typed() -> None:
    shell = Shell()
    shell.frontend.edit_task(None)
    [(_, choices, add)] = shell.app.editors
    typed = SavedTask(TaskSpec(prompt="Add it", skills=("pyton",)), frozenset({"model"}))
    await add(typed)
    await shell.refuse(UNKNOWN, PYTON)
    assert shell.entries() == [(PYTON, "error")]
    assert shell.app.editors[1][:2] == (None, choices)
    assert shell.app.typed == [None, typed]
    # Saving it again adds it as a new task.
    await shell.app.editors[1][2](SavedTask(TaskSpec(prompt="Add it", skills=("python",))))
    assert shell.wire.commands[-1] == AddTask(task=TaskSpec(prompt="Add it", skills=("python",)))


async def test_a_refused_edit_opens_the_editor_again_on_what_was_typed_for_the_task_now() -> None:
    shell = Shell()
    pending = TaskState(id="2", task=TaskSpec(prompt="go", skills=("python",)))
    await shell.feed(TasksChanged(tasks=(pending,)))
    shell.frontend.edit_task(pending)
    [(_, _, edit)] = shell.app.editors
    typed = SavedTask(TaskSpec(prompt="go!", skills=("pyton",)), frozenset({"effort"}))
    await edit(typed)
    renamed = pending.model_copy(update={"task": TaskSpec(prompt="went", skills=("python",))})
    await shell.feed(TasksChanged(tasks=(renamed,)))
    await shell.refuse(UNKNOWN, PYTON)
    assert shell.app.editors[1][0] == renamed.task
    assert shell.app.typed == [None, typed]
    await shell.app.editors[1][2](typed)
    assert shell.wire.commands == [EditTask(task_id="2", task=typed.task)] * 2


async def test_a_refused_edit_of_a_task_now_running_says_so_rather_than_opening_the_editor() -> (
    None
):
    shell = Shell()
    pending = TaskState(id="2", task=TaskSpec(prompt="go"))
    await shell.feed(TasksChanged(tasks=(pending,)))
    shell.frontend.edit_task(pending)
    [(_, _, edit)] = shell.app.editors
    await edit(SavedTask(TaskSpec(prompt="go!")))
    await shell.feed(TasksChanged(tasks=(pending.model_copy(update={"status": "running"}),)))
    await shell.refuse(BUSY, "Task '2' can't be edited while it runs.")
    assert shell.app.warnings == ["Task '2' can't be edited while it runs."]
    assert len(shell.app.editors) == 1


async def test_a_refused_edit_of_a_task_gone_from_the_list_opens_no_editor() -> None:
    shell = Shell()
    pending = TaskState(id="2", task=TaskSpec(prompt="go"))
    await shell.feed(TasksChanged(tasks=(pending,)))
    shell.frontend.edit_task(pending)
    [(_, _, edit)] = shell.app.editors
    await edit(SavedTask(TaskSpec(prompt="go!")))
    await shell.feed(TasksChanged(tasks=()))
    await shell.refuse(UNKNOWN, "No task with id '2'.")
    assert shell.entries() == [("No task with id '2'.", "error")]
    assert (len(shell.app.editors), shell.app.warnings) == (1, [])


async def test_an_accepted_save_opens_no_editor() -> None:
    shell = Shell()
    shell.frontend.edit_task(None)
    [(_, _, add)] = shell.app.editors
    await add(SavedTask(TaskSpec(prompt="Add it", skills=("python",))))
    await shell.accept_last()
    assert len(shell.app.editors) == 1


async def test_the_editor_opens_with_the_default_settings_before_any_are_reported() -> None:
    shell = Shell()
    shell.frontend.edit_task(None)
    [(_, choices, _)] = shell.app.editors
    assert choices == TaskChoices(Settings())


SECURITY = AgentEntry(name="security", label="security", conversational=False, lane="security")
AUDITOR = AgentEntry(name="auditor", label="auditor", conversational=False)
IN_A = SECURITY.model_copy(update={"effort": "high", "model": "opus"})
IN_B = SECURITY.model_copy(
    update={"effort": "low", "workspace_level": "shell", "tool_access": "full"}
)
TWO = Catalog(
    workspaces=(
        WorkspaceEntry(id="a", label="a", path="/src/a", sessions=(), agents=(IN_A, AUDITOR)),
        WorkspaceEntry(id="b", label="b", path="/src/b", sessions=(), agents=(IN_B,)),
    ),
    agents=(IN_A, AUDITOR),
    triggers=(),
    lanes=(),
)


def edited_choices(shell: Shell) -> TaskChoices:
    """What the editor ``shell``'s frontend opens on a new task offers."""
    shell.frontend.edit_task(None)
    [(_, choices, _)] = shell.app.editors
    return choices


async def test_the_editor_offers_the_agents_of_the_open_sessions_workspace() -> None:
    shell = Shell(Opening(repository="/src/a"))
    await shell.feed(TWO)
    assert edited_choices(shell).agents == (IN_A, AUDITOR)


async def test_another_workspaces_agents_and_their_defaults_arent_offered() -> None:
    shell = Shell(Opening(repository="/src/b"))
    await shell.feed(TWO)
    choices = edited_choices(shell)
    assert choices.agents == (IN_B,)
    assert role_defaults(choices.settings, IN_B, ()) == Settings(tool_access="full", effort="low")


async def test_before_a_workspace_is_open_the_editor_offers_no_agents() -> None:
    shell = Shell(linked=True)
    await shell.feed(TWO)
    assert edited_choices(shell).agents == ()
