"""What ``orbit overview`` makes of what a control plane tells it: the commands it sends from its
greeting to the writer's task, the line it says for each step and each pause, how it ends on the
task's end, a merge, a refusal, a failed link or the user's Ctrl+C, and the exit code and last
line of each ending."""

from dataclasses import replace

import pytest

from orbit.headless.overview_progress import (
    CLOSED,
    NO_OPEN_SESSION,
    NOT_SERVED,
    NOTHING_QUEUED,
    QUEUED_FOR_OWNER,
    TASK_REMOVED,
    UNLANDED,
    WAITING_TO_LAND,
    ExitCode,
    Failed,
    Interrupt,
    Interrupted,
    Landed,
    Next,
    Outcome,
    Overview,
    RunStart,
    Step,
    Written,
    begin,
    exit_code,
    name_command,
    take,
    word_link_failure,
    word_outcome,
    word_pause,
)
from orbit.protocol import (
    BUSY,
    INVALID,
    OVERVIEW,
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_HABITAT,
    PAUSED_FOR_USAGE_LIMIT,
    PROTOCOL_VERSION,
    QUEUED_UNTIL_OWNED,
    AgentStarted,
    Attach,
    CancelAgent,
    CommandAccepted,
    CommandRefused,
    Connected,
    ContractChanged,
    Ended,
    Event,
    FireTrigger,
    HabitatChanged,
    HabitatProgress,
    HandshakeFailed,
    Hello,
    LinkState,
    Notice,
    PairChanged,
    PeerMessageSent,
    Reconnecting,
    RemoveTask,
    RunningAgent,
    RunTasks,
    Snapshot,
    Stopped,
    TasksChanged,
    TaskState,
    TokenRefused,
)
from tests.overview_fakes import (
    AGENT,
    COMMIT,
    REPOSITORY,
    SESSION,
    TASK,
    WORKSPACE,
    Taken,
    catalog,
    changed,
    envelope,
    holding,
    merged,
    paused,
    session_summary,
    snapshot,
    take_all,
    writer,
)

FIRE_ID = name_command(FireTrigger(trigger=OVERVIEW))
RUN_ID = name_command(RunTasks())
"""The ids ``orbit overview`` sends its ``FireTrigger`` and its ``RunTasks`` with."""


def watching(*tasks: TaskState, start: RunStart = "start") -> Overview:
    """Where ``orbit overview`` stands once its trigger fired, watching the writer's task among
    ``tasks``, a pending one if none are given."""
    listed = tasks or (writer("pending"),)
    return Overview(
        REPOSITORY,
        start,
        phase="watching",
        session=SESSION,
        tasks={task.id: task for task in listed},
        task=TASK,
    )


def firing(*tasks: TaskState, start: RunStart = "start") -> Overview:
    """Where ``orbit overview`` stands once it fired its trigger, the session's tasks ``tasks``."""
    listed = {task.id: task for task in tasks}
    return Overview(REPOSITORY, start, phase="firing", session=SESSION, tasks=listed)


def test_orbit_overview_begins_by_saying_hello_as_its_client() -> None:
    first = begin(REPOSITORY, "start", "orbit-overview 1.0")
    assert first.commands == (
        Hello(client="orbit-overview 1.0", protocol_version=PROTOCOL_VERSION),
    )
    assert first.state == Overview(REPOSITORY, "start")


def test_orbit_overview_with_no_commit_begins_keeping_the_work_uncommitted() -> None:
    first = begin(REPOSITORY, "start", "orbit-overview 1.0", "no_commit")
    assert first.state == Overview(REPOSITORY, "start", committing="no_commit")


def test_the_catalog_attaches_to_the_active_session_of_the_workspace_at_the_repository() -> None:
    other = session_summary().model_copy(update={"id": "older", "active": False})
    taken = take_all(Overview(REPOSITORY, "start"), catalog((other, session_summary())))
    assert taken.commands == [Attach(workspace=WORKSPACE, session=SESSION)]


def test_a_catalog_without_the_repository_fails_saying_its_not_served() -> None:
    taken = take_all(Overview(REPOSITORY, "leave"), catalog(path="/elsewhere"))
    assert taken.outcome == Failed(NOT_SERVED.format(repository=REPOSITORY))


def test_a_workspace_with_no_active_session_fails_saying_so() -> None:
    idle = session_summary().model_copy(update={"active": False})
    taken = take_all(Overview(REPOSITORY, "leave"), catalog((idle,)))
    assert taken.outcome == Failed(NO_OPEN_SESSION.format(repository=REPOSITORY))


def test_a_catalog_after_the_greeting_changes_nothing() -> None:
    state = watching()
    assert take(state, envelope(catalog())) == Next(state)


def test_the_snapshot_once_attached_fires_the_overview_trigger() -> None:
    state = Overview(REPOSITORY, "start", phase="attaching")
    taken = take_all(state, snapshot())
    assert taken.commands == [FireTrigger(trigger=OVERVIEW)]
    assert take(state, envelope(snapshot())).state.phase == "firing"


def test_a_snapshot_of_a_paused_run_says_the_pause_then_fires() -> None:
    state = Overview(REPOSITORY, "start", phase="attaching")
    taken = take_all(state, snapshot(paused_for=PAUSED_FOR_USAGE_LIMIT))
    assert taken.lines == ["Paused: usage limit on claude; waiting."]
    assert taken.commands == [FireTrigger(trigger=OVERVIEW)]


def test_a_snapshot_while_watching_follows_the_writers_task_it_holds() -> None:
    taken = take_all(watching(), snapshot(writer("completed")))
    assert taken.outcome == Written()


def test_the_trigger_fired_starts_the_run_its_pending_task_waits_in() -> None:
    taken = take_all(firing(writer("pending")), CommandAccepted(command_id=FIRE_ID))
    assert taken.commands == [RunTasks()]
    assert taken.outcome is None


def test_the_trigger_fired_handed_off_leaves_the_run_to_the_orbit_running() -> None:
    taken = take_all(firing(writer("pending"), start="leave"), CommandAccepted(command_id=FIRE_ID))
    assert taken.commands == []


def test_a_writers_task_already_running_is_followed_without_starting_a_run() -> None:
    finished = writer("completed", task_id="old")
    taken = take_all(firing(finished, writer("running")), CommandAccepted(command_id=FIRE_ID))
    assert taken.commands == []
    assert taken.lines == [Step.WRITING.value]


def test_the_trigger_fired_with_no_writers_task_to_run_fails() -> None:
    taken = take_all(firing(writer("completed")), CommandAccepted(command_id=FIRE_ID))
    assert taken.outcome == Failed(NOTHING_QUEUED)


QUEUED_FIRE = CommandAccepted(command_id=FIRE_ID, disposition=QUEUED_UNTIL_OWNED)
"""The ``FireTrigger`` accepted as queued until the orbit owns the repository."""

READ_ONLY = snapshot().model_copy(update={"read_only": True})
"""The snapshot of a read-only session with no writer's task."""


def attaching_queued(viewed: Snapshot = READ_ONLY) -> Taken:
    """What ``orbit overview`` attaching to the session ``viewed``, with no writer's task, does
    as its trigger is accepted as queued until owned, then as the owning orbit adds a pending
    writer's task that runs and completes."""
    added = TasksChanged(tasks=(writer("pending"),))
    state = Overview(REPOSITORY, "leave", phase="attaching")
    return take_all(state, viewed, QUEUED_FIRE, added, changed("completed"))


def test_the_trigger_queued_by_a_read_only_orbit_follows_the_writers_task_it_adds() -> None:
    assert attaching_queued().outcome == Written()


def test_the_trigger_queued_by_a_read_only_orbit_says_once_it_waits_for_the_owner() -> None:
    assert attaching_queued().lines == [QUEUED_FOR_OWNER]


def test_the_trigger_queued_while_taking_ownership_follows_the_writers_task_added_later() -> None:
    taken = attaching_queued(snapshot())
    assert taken.lines == [QUEUED_FOR_OWNER]
    assert taken.outcome == Written()


def test_the_trigger_handled_with_no_writers_task_fails_though_the_snapshot_was_read_only() -> None:
    state = Overview(REPOSITORY, "leave", phase="attaching")
    taken = take_all(state, READ_ONLY, CommandAccepted(command_id=FIRE_ID))
    assert taken.outcome == Failed(NOTHING_QUEUED)


def test_the_trigger_queued_by_a_read_only_orbit_waits_past_other_task_changes() -> None:
    other = TasksChanged(tasks=(writer("completed", task_id="old"),))
    state = Overview(REPOSITORY, "start", phase="attaching")
    taken = take_all(state, READ_ONLY, QUEUED_FIRE, other, changed("pending"))
    assert taken.outcome is None
    assert taken.commands == [FireTrigger(trigger=OVERVIEW), RunTasks()]


def test_a_snapshot_while_queued_by_a_read_only_orbit_picks_up_the_writers_task() -> None:
    state = Overview(REPOSITORY, "leave", phase="attaching")
    taken = take_all(state, READ_ONLY, QUEUED_FIRE, snapshot(writer("running")))
    assert taken.lines == [QUEUED_FOR_OWNER, Step.WRITING.value]


def test_the_interrupt_while_queued_by_a_read_only_orbit_ends_interrupted() -> None:
    state = Overview(REPOSITORY, "leave", phase="attaching")
    taken = take_all(state, READ_ONLY, QUEUED_FIRE, Interrupt())
    assert taken.outcome == Interrupted(None)
    assert exit_code(Interrupted(None)) == ExitCode.INTERRUPTED


def test_the_trigger_accepted_by_an_owning_orbit_with_no_writers_task_fails() -> None:
    state = Overview(REPOSITORY, "leave", phase="attaching")
    taken = take_all(state, snapshot(), CommandAccepted(command_id=FIRE_ID))
    assert taken.outcome == Failed(NOTHING_QUEUED)


def test_the_tasks_added_as_the_trigger_fires_give_the_writers_task() -> None:
    added = TasksChanged(tasks=(writer("pending"),))
    taken = take_all(firing(), added, CommandAccepted(command_id=FIRE_ID))
    assert taken.commands == [RunTasks()]


def test_the_trigger_refused_fails_with_the_refusals_message() -> None:
    message = "The overview-writer role is disabled in this project's config."
    refusal = CommandRefused(command_id=FIRE_ID, code=INVALID, message=message)
    assert take_all(firing(), refusal).outcome == Failed(message)


def test_the_run_refused_as_one_is_going_carries_on() -> None:
    refusal = CommandRefused(command_id=RUN_ID, code=BUSY, message="A run is in progress.")
    assert take_all(watching(), refusal) == Taken([], [], None)


def test_the_run_refused_for_another_reason_fails_with_its_message() -> None:
    refusal = CommandRefused(command_id=RUN_ID, code=INVALID, message="Halted.")
    assert take_all(watching(), refusal).outcome == Failed("Halted.")


def test_answers_to_commands_orbit_overview_didnt_send_change_nothing() -> None:
    refusal = CommandRefused(command_id="tui-1", code=INVALID, message="No.")
    taken = take_all(watching(), refusal, CommandAccepted(command_id="tui-2"))
    assert taken == Taken([], [], None)


def test_each_step_of_the_writers_task_is_said_once_as_it_begins() -> None:
    taken = take_all(
        watching(), changed("running"), changed("running"), changed("verifying"), changed("running")
    )
    assert taken.lines == [Step.WRITING.value, Step.VERIFYING.value, Step.WRITING.value]


def test_the_writers_work_merged_says_landing_then_lands_once_the_task_completes() -> None:
    taken = take_all(
        watching(), changed("verifying"), merged(), changed("verifying"), changed("completed")
    )
    assert taken.lines == [Step.VERIFYING.value, Step.LANDING.value]
    assert taken.outcome == Landed(COMMIT)


def test_a_merge_of_another_tasks_work_is_ignored() -> None:
    other = merged().model_copy(update={"task_id": "task-2"})
    taken = take_all(watching(), other, changed("completed"))
    assert taken.outcome == Written()


def test_the_writers_task_completed_with_no_commit_was_written_uncommitted() -> None:
    state = replace(watching(), committing="no_commit")
    taken = take_all(state, changed("running"), changed("completed"))
    assert taken.outcome == Written("no_commit")


@pytest.mark.parametrize(
    ("result", "detail", "message"),
    [
        ("conflict", "The work on orbit/coder conflicts with main: a.py.", None),
        ("blocked", "Your changes to a.py would be overwritten.", None),
        ("detached", "", "The overview's work didn't land (detached)."),
    ],
)
def test_work_that_doesnt_merge_fails_saying_why(
    result: str, detail: str, message: str | None
) -> None:
    landing = merged().model_copy(update={"result": result, "detail": detail})
    taken = take_all(watching(), landing, changed("completed"))
    assert taken.outcome == Failed(message or detail)


def test_the_writers_work_held_back_waits_once_then_lands_when_merged() -> None:
    taken = take_all(
        watching(),
        changed("verifying"),
        holding(TASK),
        changed("completed"),
        holding(TASK),
        changed("completed"),
        merged(),
        holding(),
    )
    assert taken.lines == [Step.VERIFYING.value, WAITING_TO_LAND, Step.LANDING.value]
    assert taken.outcome == Landed(COMMIT)


def test_the_writers_completed_task_told_waiting_afterwards_waits_too() -> None:
    taken = take_all(watching(writer("completed")), holding(TASK))
    assert taken.lines == [WAITING_TO_LAND]
    assert taken.outcome is None


def test_a_snapshot_with_the_writers_work_waiting_waits_for_its_merge() -> None:
    taken = take_all(watching(), snapshot(writer("completed"), waiting=(TASK,)))
    assert taken.lines == [WAITING_TO_LAND]
    assert taken.outcome is None


def test_the_writers_held_back_work_that_doesnt_merge_fails_saying_why() -> None:
    conflict = merged("conflict", "The work on orbit/coder conflicts with main: a.py.")
    taken = take_all(watching(), holding(TASK), changed("completed"), conflict)
    assert taken.outcome == Failed("The work on orbit/coder conflicts with main: a.py.")


def test_the_writers_work_leaving_the_wait_without_a_merge_fails() -> None:
    taken = take_all(watching(), holding(TASK), changed("completed"), holding())
    assert taken.outcome == Failed(UNLANDED)
    assert exit_code(Failed(UNLANDED)) == ExitCode.FAILED


def test_other_tasks_work_waiting_leaves_the_writers_written() -> None:
    taken = take_all(watching(), holding("task-2"), changed("completed"))
    assert taken.outcome == Written()


def test_the_interrupt_while_the_work_waits_to_land_stops_nothing_and_leaves_it_waiting() -> None:
    started = AgentStarted(agent_id=AGENT, role="overview-writer", task_id=TASK)
    taken = take_all(watching(), started, holding(TASK), changed("completed"), Interrupt())
    assert taken.lines == [WAITING_TO_LAND]
    assert taken.commands == []
    assert taken.outcome == Interrupted(None, "waiting")


def test_the_interrupt_once_the_writers_task_completed_stops_nothing() -> None:
    started = AgentStarted(agent_id=AGENT, role="overview-writer", task_id=TASK)
    taken = take_all(watching(writer("completed")), started, Interrupt())
    assert taken.commands == []
    assert taken.outcome == Interrupted(None, "waiting")


@pytest.mark.parametrize(
    ("status", "reason", "message"),
    [
        ("gave_up", "No HTML parser.", "The overview writer gave up: No HTML parser."),
        (
            "unverified",
            "Unit tests failed",
            "The overview didn't pass verification: Unit tests failed",
        ),
        ("error", "", "The overview writer failed."),
        ("cancelled", "", "The overview writer's task was stopped."),
        ("draft", "", "The overview writer's task ended."),
    ],
)
def test_the_writers_task_ending_undone_fails_saying_why(
    status: str, reason: str, message: str
) -> None:
    ended = changed("pending").model_copy(
        update={"task": writer("pending").model_copy(update={"status": status, "reason": reason})}
    )
    assert take_all(watching(), ended).outcome == Failed(message)


def test_the_writers_task_taken_off_the_list_fails() -> None:
    taken = take_all(watching(), TasksChanged(tasks=()))
    assert taken.outcome == Failed(TASK_REMOVED)


def test_a_pause_is_said_once_and_again_after_it_lifts() -> None:
    taken = take_all(
        watching(),
        paused(PAUSED_FOR_USAGE_LIMIT),
        paused(PAUSED_FOR_API_UNAVAILABLE),
        paused(None),
        paused(PAUSED_FOR_API_UNAVAILABLE, "kiro"),
    )
    assert taken.lines == [
        "Paused: usage limit on claude; waiting.",
        "Paused: kiro's API isn't answering; waiting.",
    ]
    assert taken.outcome is None


def test_a_pause_for_the_habitat_says_what_it_waits_for() -> None:
    waiting = paused(PAUSED_FOR_HABITAT).model_copy(update={"paused_needs": ("protoc", "\x1bpg")})
    assert take_all(watching(), waiting).lines == [
        "Run paused: waiting for the habitat to gain protoc and pg."
    ]


def test_a_pause_of_another_session_is_ignored() -> None:
    other = paused(PAUSED_FOR_USAGE_LIMIT).model_copy(update={"session": "session-2"})
    assert take_all(watching(), other).lines == []


def test_a_pause_for_a_reason_this_orbit_doesnt_know_names_the_reason() -> None:
    assert word_pause("maintenance", None) == "maintenance"


def test_the_interrupt_stops_the_writers_agent() -> None:
    started = AgentStarted(agent_id=AGENT, role="overview-writer", task_id=TASK)
    taken = take_all(watching(), started, changed("running"), Interrupt())
    assert taken.commands == [CancelAgent(agent_id=AGENT)]
    assert taken.outcome == Interrupted(AGENT)


def test_the_interrupt_before_the_writer_starts_stops_nothing() -> None:
    taken = take_all(firing(), Interrupt())
    assert taken.commands == []
    assert taken.outcome == Interrupted(None)


def test_the_interrupt_stops_the_writers_agent_known_from_the_snapshot() -> None:
    running = RunningAgent(agent_id=AGENT, role="overview-writer", task_id=TASK)
    viewed = snapshot(writer("running"), agents=(running,))
    state = Overview(REPOSITORY, "leave", phase="attaching")
    taken = take_all(state, viewed, CommandAccepted(command_id=FIRE_ID), Interrupt())
    assert taken.commands == [FireTrigger(trigger=OVERVIEW), CancelAgent(agent_id=AGENT)]
    assert taken.outcome == Interrupted(AGENT)


def test_the_interrupt_while_the_writers_task_is_pending_takes_it_off_the_list() -> None:
    taken = take_all(watching(), Interrupt())
    assert taken.commands == [RemoveTask(task_id=TASK)]
    assert taken.outcome == Interrupted(None, "removed")


def test_the_interrupt_while_the_writers_task_runs_with_no_agent_known_sends_nothing() -> None:
    taken = take_all(watching(writer("running")), Interrupt())
    assert taken.commands == []
    assert taken.outcome == Interrupted(None)


def test_the_events_ending_fail_it() -> None:
    assert take_all(watching(), None).outcome == Failed(CLOSED)


def test_other_events_change_nothing() -> None:
    state = watching()
    assert take(state, envelope(Notice(message="Workspace: /repo"))) == Next(state)


def test_the_workspaces_habitat_changes_nothing() -> None:
    state = watching()
    habitat = HabitatChanged(workspace_id=WORKSPACE, state="building", source="builder")
    assert take(state, envelope(habitat)) == Next(state)


def test_the_habitats_build_progress_changes_nothing() -> None:
    state = watching()
    progress = HabitatProgress(workspace_id=WORKSPACE, phase="slice", line="COPY tools")
    assert take(state, envelope(progress)) == Next(state)


@pytest.mark.parametrize(
    "event",
    [
        PairChanged(
            pair_id="p1",
            state="integrating",
            provider_task="t1",
            provider_workspace=WORKSPACE,
            consumer_task="t7",
            consumer_workspace="w2",
        ),
        ContractChanged(pair_id="p1", version=2),
        PeerMessageSent(
            id="m1",
            pair_id="p1",
            from_task="t7",
            from_workspace="w2",
            to_task="t1",
            to_workspace=WORKSPACE,
            kind="contract_request",
            text="Add a page size.",
        ),
    ],
)
def test_a_pairs_events_change_nothing(event: Event) -> None:
    state = watching()
    assert take(state, envelope(event)) == Next(state)


@pytest.mark.parametrize(
    "link",
    [Connected("ws://here"), Reconnecting("ws://here", 1.0), Stopped("ws://here")],
)
def test_a_link_up_or_being_retried_changes_nothing(link: LinkState) -> None:
    state = watching()
    assert take(state, link) == Next(state)


@pytest.mark.parametrize(
    ("link", "message"),
    [
        (
            TokenRefused("The control plane refused the token."),
            "The control plane refused the token.",
        ),
        (HandshakeFailed("wss://here", "Untrusted."), "Untrusted."),
        (
            Ended("ws://here", "going away"),
            "The connection to orbit at ws://here ended: going away.",
        ),
        (Ended("ws://here", ""), "The connection to orbit at ws://here ended."),
    ],
)
def test_a_link_failed_for_good_fails_saying_why(link: LinkState, message: str) -> None:
    assert word_link_failure(link) == message
    assert take_all(watching(), link).outcome == Failed(message)


@pytest.mark.parametrize(
    ("outcome", "code", "line"),
    [
        (Landed(COMMIT), ExitCode.DONE, "Landed docs/overview.html in 0123456."),
        (Written(), ExitCode.DONE, "Wrote docs/overview.html."),
        (Written("no_commit"), ExitCode.DONE, "Wrote docs/overview.html (not committed)."),
        (Failed("No."), ExitCode.FAILED, "No."),
        (
            Interrupted(AGENT),
            ExitCode.INTERRUPTED,
            "Interrupted: the overview writer was stopped, its work kept as a stopped task's.",
        ),
        (
            Interrupted(None),
            ExitCode.INTERRUPTED,
            "Interrupted before the overview writer started.",
        ),
        (
            Interrupted(None, "removed"),
            ExitCode.INTERRUPTED,
            "Interrupted before the overview writer started; its task was taken off the list.",
        ),
        (
            Interrupted(None, "waiting"),
            ExitCode.INTERRUPTED,
            "Interrupted: the overview's work stays waiting and lands when the merge hold lifts.",
        ),
    ],
)
def test_each_ending_has_its_exit_code_and_last_line(
    outcome: Outcome, code: ExitCode, line: str
) -> None:
    assert exit_code(outcome) == code
    assert word_outcome(outcome) == line


HOSTILE = "bad\x1b]52;c;aGk=\x07 news\n\x1b[1ALanded"
"""Text from the control plane holding an OSC 52 clipboard write, a line break and a cursor
move."""

CLEANED = "bad]52;c;aGk= news [1ALanded"
"""``HOSTILE`` as it's printed, its control characters gone."""


def test_a_reason_the_writer_gave_up_with_is_printed_without_control_characters() -> None:
    taken = take_all(watching(), changed("gave_up", HOSTILE))
    assert taken.outcome is not None
    assert word_outcome(taken.outcome) == f"The overview writer gave up: {CLEANED}"


def test_a_merges_detail_is_printed_without_control_characters() -> None:
    taken = take_all(watching(), merged("conflict", HOSTILE), changed("completed"))
    assert taken.outcome is not None
    assert word_outcome(taken.outcome) == CLEANED


def test_a_refusals_message_is_printed_without_control_characters() -> None:
    refusal = CommandRefused(command_id=FIRE_ID, code=INVALID, message=HOSTILE)
    taken = take_all(firing(), refusal)
    assert taken.outcome is not None
    assert word_outcome(taken.outcome) == CLEANED


def test_a_links_reason_for_ending_is_printed_without_control_characters() -> None:
    taken = take_all(watching(), Ended("ws://here", HOSTILE))
    assert taken.outcome is not None
    assert word_outcome(taken.outcome) == f"The connection to orbit at ws://here ended: {CLEANED}."


def test_a_pause_for_an_unknown_reason_is_said_without_control_characters() -> None:
    taken = take_all(watching(), paused(HOSTILE))
    assert taken.lines == [f"Paused: {CLEANED}; waiting."]


def test_a_pauses_runtime_is_said_without_control_characters() -> None:
    assert word_pause(PAUSED_FOR_USAGE_LIMIT, "kiro\x1b[2J") == "usage limit on kiro[2J"
