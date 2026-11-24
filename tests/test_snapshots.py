"""The frontend replacing what it shows with a snapshot of the open session, without Textual: the
sidebar and prompt, the transcript and its tabs, and the calls replayed."""

from orbit.protocol import (
    PLANNER,
    PLANNER_LANE,
    AgentRequest,
    AgentStarted,
    AssistantMessage,
    BusyChanged,
    CommandAccepted,
    CommandRefused,
    ConversationReset,
    Event,
    EventEnvelope,
    MessageSent,
    Notice,
    RunningAgent,
    SessionSummary,
    StepState,
    TaskStarted,
    ToolCallFinished,
    ToolCallStarted,
    TurnFinished,
    TurnStarted,
)
from orbit.tui.view.agents import AgentRow
from tests.frontend_fakes import Shell
from tests.tui_fakes import CODER, PINNED, SNAPSHOT, STRIP, TASKS, opened


def logged(*events: Event) -> tuple[EventEnvelope, ...]:
    """``events`` as a snapshot's transcript, numbered from 1."""
    return tuple(
        EventEnvelope(seq=seq, session="s1", payload=event)
        for seq, event in enumerate(events, start=1)
    )


PLANNER_TURN = (
    TurnStarted(turn_id="p1", agent_id=PLANNER),
    AssistantMessage(turn_id="p1", agent_id=PLANNER, text="Two tasks, then."),
    TurnFinished(turn_id="p1", agent_id=PLANNER, reason="completed"),
)
CODER_CALL = (
    AgentStarted(agent_id="agent-3", role="coder", task_id="1"),
    ToolCallStarted(turn_id="c1", agent_id="agent-3", call_id="x", name="Read", arguments={}),
    ToolCallFinished(turn_id="c1", agent_id="agent-3", call_id="x", output="text"),
)
REVIEWER_TURN = (
    AgentStarted(agent_id="agent-5", role="reviewer", task_id="2"),
    AssistantMessage(turn_id="r1", agent_id="agent-5", text="Looks good."),
    TurnFinished(turn_id="r1", agent_id="agent-5", reason="completed"),
)
CRASHED_CALL = CODER_CALL[:2]
"""A coder's call whose orbit crashed before it finished: no result, and no exit."""
RESTARTED_CALL = (
    AgentStarted(agent_id="agent-3", role="coder", task_id="2"),
    ToolCallStarted(turn_id="c2", agent_id="agent-3", call_id="y", name="Read", arguments={}),
)
"""A coder's call in a run orbit started, after a restart, under the crashed run's id."""


def call_statuses(shell: Shell, key: str | None) -> list[str]:
    """The statuses of the calls and requests under the tab keyed ``key``."""
    entries = shell.window.conversation.entries(key)
    return [entry.call.status for entry in entries if entry.call is not None]


async def test_a_snapshot_shows_its_tasks_busy_planner_agents_and_steps() -> None:
    shell = Shell()
    await shell.feed(SNAPSHOT)
    assert shell.tasks.tasks == TASKS
    assert shell.task_view.usage == "session: 2k tok · $2.00"
    assert shell.marks.title == "Prompt · planner · busy"
    assert shell.marks.subtitle == (
        "planner's model: opus · depth: behaviour · new tasks' tools: read + web"
    )
    assert shell.agents.rows == (AgentRow("agent-3", "coder", "1", (("r1", "complete_task"),)),)
    assert shell.agents_view.review == "review: paused"
    assert (shell.steps.steps, shell.steps.title) == (SNAPSHOT.steps, "Startup check")
    assert shell.window.title == "Conversation — auth rework"


async def test_a_snapshot_shows_a_failed_sets_output_under_its_title() -> None:
    shell = Shell()
    failed = (StepState(name="Mutation tests", status="failed"),)
    update = {"steps": failed, "steps_title": "mutation", "steps_output": "3 mutants survived"}
    await shell.feed(SNAPSHOT.model_copy(update=update))
    assert shell.steps_view.texts[-1] == "mutation\n❌ Mutation tests\n3 mutants survived"


async def test_a_read_only_snapshot_marks_the_prompt_until_one_that_isnt() -> None:
    shell = Shell()
    await shell.feed(SNAPSHOT.model_copy(update={"read_only": True}))
    assert shell.marks.title == "Prompt · planner · busy · read-only"
    await shell.feed(BusyChanged(busy=False, lane=PLANNER_LANE))
    assert shell.marks.title == "Prompt · planner · read-only"
    await shell.feed(SNAPSHOT)
    assert shell.marks.title == "Prompt · planner · busy"


async def test_a_snapshot_replaces_the_agents_and_the_transcript() -> None:
    shell = Shell()
    started = AgentStarted(agent_id="agent-1", role="planner", task_id="plan")
    await shell.feed(started, Notice(message="Workspace: /work"))
    await shell.feed(SNAPSHOT.model_copy(update={"agents": ()}))
    assert shell.agents.rows == ()
    assert shell.entries() == []
    assert shell.tab_entries(PLANNER) == []


async def test_a_snapshots_transcript_shows_its_turns_and_tool_calls_in_their_tabs() -> None:
    shell = Shell()
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": logged(*PLANNER_TURN, *CODER_CALL)}))
    assert "Two tasks, then." in shell.tab_entries(PLANNER)
    assert call_statuses(shell, "coder") == ["passed"]
    assert shell.tab_entries(None)[0] == "Two tasks, then."


async def test_a_snapshots_transcript_shows_the_users_prompt() -> None:
    shell = Shell()
    prompt = MessageSent(command_id="m", agent=PLANNER, text="add a login page")
    transcript = logged(prompt, *PLANNER_TURN, CODER_CALL[0])
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": transcript}))
    assert shell.tab_entries(PLANNER)[:2] == ["add a login page", "Two tasks, then."]
    assert shell.tab_entries(None)[0] == "add a login page"


async def test_a_later_snapshot_of_another_session_replaces_the_transcript() -> None:
    shell = Shell()
    other = opened(SessionSummary(id="s2", name="docs"))
    note = Notice(message="Notes on docs.")
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": logged(*PLANNER_TURN, *CODER_CALL)}))
    await shell.feed(other.model_copy(update={"transcript": logged(note)}))
    assert shell.tab_entries(None) == ["📌 Notes on docs."]
    assert shell.tab_entries(PLANNER) == []
    assert shell.tab_entries("coder") == []
    assert shell.window.title == "Conversation — docs"


async def test_a_snapshot_closes_the_agent_tabs_its_transcript_doesnt_open() -> None:
    shell = Shell()
    checker = AgentStarted(agent_id="agent-4", role="checker", task_id="1")
    running = RunningAgent(agent_id="agent-4", role="checker", task_id="1")
    empty = opened(SessionSummary(id="s1", name="auth"))
    await shell.feed(checker)
    assert shell.tab_strip == [*STRIP, "checker"]
    await shell.feed(empty)
    assert shell.tab_strip == STRIP
    await shell.feed(empty.model_copy(update={"transcript": logged(checker), "agents": (running,)}))
    assert shell.tab_strip == [*STRIP, "checker"]


async def test_a_snapshots_agents_started_but_not_running_get_no_tab_or_marker() -> None:
    shell = Shell()
    checker = AgentStarted(agent_id="agent-4", role="checker", task_id="1")
    crashed = opened(SessionSummary(id="s1", name="auth")).model_copy(
        update={"transcript": logged(*CODER_CALL, checker)}
    )
    await shell.feed(crashed)
    assert shell.tab_strip == STRIP
    assert "Read" in "".join(shell.tab_entries("coder"))


async def test_a_running_agent_started_before_the_transcript_gets_its_roles_tab() -> None:
    shell = Shell()
    checker = RunningAgent(agent_id="agent-4", role="checker", task_id="2")
    cut = SNAPSHOT.model_copy(
        update={"agents": (CODER, checker), "transcript": logged(*CODER_CALL[1:])}
    )
    await shell.feed(cut)
    assert shell.tab_strip == [
        "All",
        "● planner",
        "experimenter",
        "● coder",
        *PINNED[3:],
        "checker",
    ]
    assert call_statuses(shell, "coder") == ["passed"]
    assert shell.tab_entries("agent-3") == []


async def test_a_snapshots_transcript_marks_no_tab_unread() -> None:
    shell = Shell()
    transcript = logged(TaskStarted(task_id="1"), *PLANNER_TURN, *CODER_CALL, *REVIEWER_TURN)
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": transcript}))
    assert shell.tab_strip == ["All", "● planner", "experimenter", "● coder", *PINNED[3:]]
    assert "Looks good." in shell.tab_entries("reviewer")


async def test_a_live_event_after_a_snapshot_marks_its_tab_unread() -> None:
    shell = Shell()
    said = AssistantMessage(turn_id="c2", agent_id="agent-3", text="Done.")
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": logged(*CODER_CALL)}))
    await shell.feed(said, TaskStarted(task_id="1"))
    assert shell.tab_strip == ["All", "● planner", "experimenter", "● coder *", *PINNED[3:]]


async def test_a_replayed_call_of_an_agent_not_running_shows_no_result() -> None:
    shell = Shell()
    await shell.feed(
        SNAPSHOT.model_copy(update={"agents": (), "transcript": logged(*CRASHED_CALL)})
    )
    assert call_statuses(shell, "coder") == ["no_result"]
    assert call_statuses(shell, None) == ["no_result"]
    assert not shell.window.ticking


async def test_a_replayed_call_of_a_running_agent_stays_running() -> None:
    shell = Shell()
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": logged(*CRASHED_CALL)}))
    assert call_statuses(shell, "coder") == ["running"]
    assert shell.window.ticking


async def test_a_replayed_request_of_an_agent_not_running_shows_no_result() -> None:
    shell = Shell()
    request = AgentRequest(agent_id="agent-3", request_id="r1", tool="get_task", arguments={})
    transcript = logged(CODER_CALL[0], request)
    await shell.feed(SNAPSHOT.model_copy(update={"agents": (), "transcript": transcript}))
    assert call_statuses(shell, "coder") == ["no_result"]
    assert not shell.window.ticking


async def test_a_replayed_call_of_the_planner_listed_running_stays_running() -> None:
    shell = Shell()
    planner = RunningAgent(agent_id="agent-1", role=PLANNER, task_id="plan")
    started = AgentStarted(agent_id="agent-1", role=PLANNER, task_id="plan")
    call = ToolCallStarted(turn_id="p1", agent_id="agent-1", call_id="y", name="Read", arguments={})
    transcript = logged(started, call, *CRASHED_CALL)
    await shell.feed(
        SNAPSHOT.model_copy(update={"agents": (planner, CODER), "transcript": transcript})
    )
    assert call_statuses(shell, PLANNER) == ["running"]
    assert call_statuses(shell, "coder") == ["running"]


async def test_a_replayed_call_of_an_earlier_run_under_a_running_agents_id_shows_no_result() -> (
    None
):
    shell = Shell()
    await shell.feed(
        SNAPSHOT.model_copy(update={"transcript": logged(*CRASHED_CALL, *RESTARTED_CALL)})
    )
    assert call_statuses(shell, "coder") == ["no_result", "running"]
    assert call_statuses(shell, None) == ["no_result", "running"]


async def test_a_replayed_request_of_an_earlier_run_under_a_running_agents_id_shows_no_result() -> (
    None
):
    shell = Shell()
    request = AgentRequest(agent_id="agent-3", request_id="r0", tool="get_task", arguments={})
    transcript = logged(CODER_CALL[0], request, *RESTARTED_CALL)
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": transcript}))
    assert call_statuses(shell, "coder") == ["no_result", "running"]
    assert call_statuses(shell, None) == ["no_result", "running"]


async def test_an_agent_starting_under_an_id_ends_the_earlier_runs_calls_live() -> None:
    shell = Shell()
    await shell.feed(SNAPSHOT.model_copy(update={"agents": ()}))
    await shell.feed(*CRASHED_CALL)
    assert shell.window.ticking
    await shell.feed(RESTARTED_CALL[0])
    assert call_statuses(shell, "coder") == ["no_result"]
    assert not shell.window.ticking


async def test_a_snapshots_transcript_shows_a_reset_and_a_refusal_as_they_were_shown() -> None:
    shell = Shell()
    refused = CommandRefused(command_id="c", code="busy", message="Task 1 is running.")
    tail = logged(ConversationReset(agent=PLANNER), refused, CommandAccepted(command_id="d"))
    await shell.feed(ConversationReset(agent=PLANNER), refused)
    live = shell.entries()
    await shell.feed(SNAPSHOT.model_copy(update={"transcript": tail}))
    assert shell.entries() == live
