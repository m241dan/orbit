from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.headless.drive_progress import (
    Ending,
    Exit,
    Place,
    Teller,
    Watch,
    WatchEnd,
    WatchStep,
    decide_end,
    find_listed,
    find_place,
    find_session,
    is_for_owner,
    is_working,
    list_state,
    list_waiting,
    take_event,
    tell_all,
    word_event,
    word_session,
    word_task,
    word_task_counts,
)
from orbit.headless.exchange_progress import Failed
from orbit.protocol import (
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_HABITAT,
    PAUSED_FOR_USAGE_LIMIT,
    PLANNER,
    STORAGE_FAILED,
    AgentStarted,
    ApprovalRequested,
    AssistantMessage,
    AttachedFile,
    AutoEnded,
    Catalog,
    ErrorOccurred,
    Event,
    MessageSent,
    Notice,
    RunningAgent,
    SessionSummary,
    TaskListChanged,
    TaskStatus,
    ToolCallHeld,
    TurnFinished,
    WorkspaceEntry,
)
from tests.overview_fakes import changed, merged, paused, snapshot, writer

SHOWN_AND_HIDDEN: tuple[TaskStatus, ...] = (
    "completed",
    "unverified",
    "gave_up",
    "cancelled",
    "error",
    "pending",
)
UNTIL = datetime(2026, 12, 25, 14, 30, tzinfo=UTC)
IDLE = SessionSummary(id="session-1", name="overview")
HELD = ToolCallHeld(call=3, agent_id="a", role="coder", server="git", tool="push", arguments={})
ASKED = ApprovalRequested(
    consultation=2, asker="planner", consultant="security", title="Safe?", asked=9
)


def test_exit_codes_are_those_the_driver_documents() -> None:
    assert [int(code) for code in Exit] == [0, 1, 3, 4]


def test_an_idle_session_is_worded_by_its_id_name_and_state() -> None:
    assert word_session(IDLE) == "session-1 · overview · idle"


def test_an_open_unreadable_session_says_so() -> None:
    session = IDLE.model_copy(update={"active": True, "unreadable": "Bad JSON."})
    assert word_session(session) == "session-1 · overview · open · idle · unreadable: Bad JSON."


@pytest.mark.parametrize(
    ("reason", "runtime", "words"),
    [
        (PAUSED_FOR_USAGE_LIMIT, None, "run paused: usage limit on claude; starts again at 14:30"),
        (
            PAUSED_FOR_API_UNAVAILABLE,
            "kiro",
            "run paused: kiro's API isn't answering; trying again at 14:30",
        ),
        (None, None, "run paused; starts again at 14:30"),
    ],
)
def test_a_session_paused_until_a_time_is_worded_by_the_protocol(
    reason: str | None, runtime: str | None, words: str
) -> None:
    paused = {"paused_until": UNTIL, "paused_for": reason, "paused_runtime": runtime}
    session = IDLE.model_copy(update=paused)
    assert word_session(session, UTC) == f"session-1 · overview · idle · {words}"


def test_a_session_waiting_for_its_habitat_says_what_it_is_to_gain() -> None:
    session = IDLE.model_copy(
        update={"paused_for": PAUSED_FOR_HABITAT, "paused_needs": ("podman", "protoc")}
    )
    assert word_session(session) == (
        "session-1 · overview · idle"
        " · Run paused: waiting for the habitat to gain podman and protoc"
    )


def test_a_session_paused_for_a_reason_without_a_time_words_no_pause() -> None:
    session = IDLE.model_copy(update={"paused_for": PAUSED_FOR_USAGE_LIMIT})
    assert word_session(session) == "session-1 · overview · idle"


@pytest.mark.parametrize(
    ("update", "working"),
    [
        ({}, False),
        ({"state": "running"}, True),
        ({"paused_for": PAUSED_FOR_USAGE_LIMIT}, True),
        ({"paused_until": UNTIL}, True),
        ({"paused_for": PAUSED_FOR_HABITAT, "paused_needs": ("podman",)}, True),
    ],
)
def test_a_session_works_while_it_runs_or_waits_to_start_again(
    update: dict[str, object], working: bool
) -> None:
    assert is_working(IDLE.model_copy(update=update)) is working


def test_a_task_is_worded_with_its_status_reason_and_title() -> None:
    assert word_task(writer("error", "Unit tests failed", task_id="2")) == (
        "task 2 error (Unit tests failed): Update the project overview."
    )


def test_a_task_without_a_reason_leaves_out_the_brackets() -> None:
    assert word_task(writer("pending", task_id="7")) == (
        "task 7 pending: Update the project overview."
    )


def test_nothing_waits_in_a_quiet_snapshot() -> None:
    assert list_waiting(snapshot()) == ()


def test_held_calls_consultations_and_a_halt_wait_for_the_owner_in_that_order() -> None:
    state = snapshot().model_copy(
        update={"tool_calls": (HELD,), "approvals": (ASKED,), "storage_halt": "Disk full."}
    )
    assert list_waiting(state) == (
        "WAITS FOR THE OWNER tool-call 3: coder wants git's push with {}",
        "WAITS FOR THE OWNER consultation 2: planner asks security: Safe?",
        "HALTED: Disk full.",
    )


def test_no_tasks_count_as_none() -> None:
    assert word_task_counts(()) == "none"


def test_tasks_are_counted_by_status_in_the_order_first_seen() -> None:
    tasks = (writer("running"), writer("completed"), writer("running"))
    assert word_task_counts(tasks) == "2 running, 1 completed"


def test_the_state_lists_every_task_but_those_ended_for_good() -> None:
    tasks = tuple(
        writer(status, task_id=str(number)) for number, status in enumerate(SHOWN_AND_HIDDEN, 1)
    )
    agents = (RunningAgent(agent_id="a", role="coder", task_id="6"),)
    lines = tuple(list_state(snapshot(*tasks, agents=agents)))
    assert lines == (
        "tasks: 1 completed, 1 unverified, 1 gave_up, 1 cancelled, 1 error, 1 pending",
        "  task 4 cancelled: Update the project overview.",
        "  task 5 error: Update the project overview.",
        "  task 6 pending: Update the project overview.",
        "running: coder · task 6",
        "planner depth: behaviour",
    )


def test_events_without_words_say_nothing() -> None:
    assert word_event(TurnFinished(turn_id="t", reason="completed")) == ()


def test_events_are_worded_one_line_each() -> None:
    sent = MessageSent(
        command_id="c",
        agent=PLANNER,
        text="Build this.",
        attachments=(AttachedFile(name="spec.md", media_type="text/markdown", size=3),),
    )
    events = (
        sent,
        merged(),
        Notice(message="Resumed."),
        ErrorOccurred(code="agent_failed", message="It crashed."),
        AutoEnded(outcome="done", phases=2, summary="All built."),
        HELD,
        ASKED,
    )
    assert [word_event(event) for event in events] == [
        ("to planner: Build this. [spec.md]",),
        ("task task-1 merged 0123456789abcdef0123456789abcdef01234567",),
        ("notice: Resumed.",),
        ("error agent_failed: It crashed.",),
        ("auto ended, done: All built.",),
        ("WAITS FOR THE OWNER tool-call 3: coder wants git's push with {}",),
        ("WAITS FOR THE OWNER consultation 2: planner asks security: Safe?",),
    ]


def test_the_teller_names_a_started_agent_by_its_role_and_gives_the_planner_in_full() -> None:
    started, said = Teller().tell(AgentStarted(agent_id="p", role=PLANNER, task_id="plan"))
    message = AssistantMessage(turn_id="t", agent_id="p", text="Planned.\nTwo tasks.")
    assert said == ()
    assert started.tell(message)[1] == ("planner: Planned.\nTwo tasks.",)


def test_the_teller_gives_other_agents_only_their_title() -> None:
    teller = Teller().learn(
        snapshot(agents=(RunningAgent(agent_id="c", role="coder", task_id="1"),))
    )
    message = AssistantMessage(turn_id="t", agent_id="c", text="Coded.\nAt length.")
    assert teller.tell(message)[1] == ("coder: Coded.",)


def test_the_teller_names_an_unknown_agent_by_its_id_or_as_agent() -> None:
    teller = Teller()
    assert teller.tell(AssistantMessage(turn_id="t", agent_id="x", text="Hi."))[1] == ("x: Hi.",)
    assert teller.tell(AssistantMessage(turn_id="t", text="Hi."))[1] == ("agent: Hi.",)


def test_the_teller_tells_a_task_only_as_its_status_changes() -> None:
    teller = Teller().learn(snapshot(writer("pending")))
    listed = TaskListChanged(changed=(writer("completed"),), order=("task-1",))
    events = (changed("pending"), changed("running"), changed("running"), listed)
    assert tell_all(teller, events) == (
        "task task-1 running: Update the project overview.",
        "task task-1 completed: Update the project overview.",
    )


def test_the_teller_words_other_events_as_word_event_does() -> None:
    assert Teller().tell(Notice(message="Resumed.")) == (Teller(), ("notice: Resumed.",))


def test_telling_leaves_the_teller_told_unchanged() -> None:
    teller = Teller()
    teller.tell(AgentStarted(agent_id="p", role=PLANNER, task_id="plan"))
    assert teller == Teller()


def test_telling_nothing_says_nothing() -> None:
    assert tell_all(Teller(), ()) == ()


def test_opening_a_watch_says_what_already_waits_and_keeps_it_waiting() -> None:
    step = take_event(Watch(IDLE), snapshot().model_copy(update={"tool_calls": (HELD,)}))
    assert step == WatchStep(
        replace(step.watch, waiting=True),
        ("WAITS FOR THE OWNER tool-call 3: coder wants git's push with {}",),
        "moved",
    )


def test_a_watch_takes_its_session_fresh_from_a_catalog_and_moves_once_it_works() -> None:
    running = IDLE.model_copy(update={"state": "running"})
    listed = serve(PROJECT.model_copy(update={"sessions": (running,)}))
    assert take_event(Watch(IDLE), listed) == WatchStep(Watch(running), (), "moved")


def test_a_session_starting_to_work_moves_the_watch() -> None:
    step = take_event(Watch(IDLE), paused(None))
    assert (step.watch.working, step.lines, step.move) == (True, (), "moved")


def test_a_session_state_that_leaves_it_working_moves_nothing() -> None:
    running = IDLE.model_copy(update={"state": "running"})
    assert take_event(Watch(running), paused(None)).move == "still"


def test_an_event_for_the_owner_moves_the_watch_and_says_what_waits() -> None:
    step = take_event(Watch(IDLE), HELD)
    assert step == WatchStep(
        Watch(IDLE, waiting=True),
        ("WAITS FOR THE OWNER tool-call 3: coder wants git's push with {}",),
        "moved",
    )


def test_a_watch_stays_waiting_after_later_events() -> None:
    waiting = take_event(Watch(IDLE), ASKED).watch
    step = take_event(waiting, Notice(message="Resumed."))
    assert (step.watch.waiting, step.lines, step.move) == (True, ("notice: Resumed.",), "still")


def test_an_event_that_changes_nothing_says_its_line_without_moving() -> None:
    step = take_event(Watch(IDLE), AgentStarted(agent_id="p", role=PLANNER, task_id="plan"))
    assert step == WatchStep(Watch(IDLE, teller=Teller(roles={"p": PLANNER})), (), "still")


OPEN = IDLE.model_copy(update={"active": True})
OTHER = SessionSummary(id="session-2", name="later")
PROJECT = WorkspaceEntry(id="w1", label="project", path="/src/project", sessions=(OPEN, OTHER))
SPARE = WorkspaceEntry(id="w2", label="spare", path=None, sessions=())


def serve(*workspaces: WorkspaceEntry) -> Catalog:
    return Catalog(workspaces=workspaces, agents=(), triggers=(), lanes=())


@pytest.mark.parametrize(
    "event",
    [
        HELD,
        ASKED,
        ErrorOccurred(code=STORAGE_FAILED, message="Disk full."),
    ],
)
def test_held_calls_consultations_and_storage_failures_wait_for_the_owner(event: Event) -> None:
    assert is_for_owner(event)


@pytest.mark.parametrize(
    "event",
    [
        ErrorOccurred(code="bad_command", message="No."),
        TurnFinished(turn_id="t", reason="completed"),
    ],
)
def test_other_errors_and_ordinary_events_wait_for_no_one(event: Event) -> None:
    assert not is_for_owner(event)


def test_a_listed_session_is_taken_fresh_from_the_catalog() -> None:
    running = OPEN.model_copy(update={"state": "running"})
    listed = serve(PROJECT.model_copy(update={"sessions": (running,)}))
    assert find_listed(listed, OPEN) == running


def test_a_session_the_catalog_leaves_out_stays_as_it_was() -> None:
    assert find_listed(serve(SPARE), OPEN) == OPEN


@pytest.mark.parametrize(
    ("ending", "session", "end"),
    [
        (
            "time up",
            IDLE.model_copy(update={"state": "running"}),
            WatchEnd(Exit.TIME_UP, "Time is up and it still works; watch again."),
        ),
        ("time up", IDLE, WatchEnd(Exit.DONE, "Idle.")),
        ("quiet", IDLE, WatchEnd(Exit.DONE, "Idle.")),
    ],
)
def test_a_watch_ends_timed_out_only_while_the_session_still_works(
    ending: Ending, session: SessionSummary, end: WatchEnd
) -> None:
    assert decide_end(ending, session) == end


@pytest.mark.parametrize("workspace", ["w1", "project", "/src/project"])
def test_a_workspace_is_found_by_its_id_label_or_path(workspace: str) -> None:
    assert find_place(serve(PROJECT, SPARE), workspace, None) == Place(PROJECT, OPEN)


def test_no_matching_workspace_fails_naming_those_served() -> None:
    assert find_place(serve(PROJECT, SPARE), "elsewhere", None) == Failed(
        "0 workspaces match elsewhere. Served: project (w1), spare (w2)."
    )


def test_a_name_several_workspaces_share_fails() -> None:
    twin = SPARE.model_copy(update={"label": "project"})
    assert find_place(serve(PROJECT, twin), "project", None) == Failed(
        "2 workspaces match project. Served: project (w1), project (w2)."
    )


def test_no_workspaces_served_says_none() -> None:
    assert find_place(serve(), "project", None) == Failed(
        "0 workspaces match project. Served: none."
    )


@pytest.mark.parametrize("session", ["session-2", "later"])
def test_a_session_is_found_by_its_id_or_name(session: str) -> None:
    assert find_session(PROJECT, session) == Place(PROJECT, OTHER)


def test_the_open_session_is_found_when_none_is_given() -> None:
    assert find_session(PROJECT, None) == Place(PROJECT, OPEN)


def test_no_matching_session_fails_asking_for_its_id() -> None:
    assert find_session(PROJECT, "gone") == Failed(
        "0 sessions match gone; give its id, as sessions lists it."
    )


def test_no_open_session_fails_saying_so() -> None:
    assert find_session(SPARE, None) == Failed(
        "0 sessions match open; give its id, as sessions lists it."
    )


def test_a_name_several_sessions_share_fails() -> None:
    twins = PROJECT.model_copy(
        update={"sessions": (OPEN, OTHER.model_copy(update={"name": "overview"}))}
    )
    assert find_session(twins, "overview") == Failed(
        "2 sessions match overview; give its id, as sessions lists it."
    )
