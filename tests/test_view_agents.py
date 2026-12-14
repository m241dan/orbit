"""The agents pane's rows, tracked from the Snapshot and the agent events, and how each
reads."""

from orbit.protocol import (
    AgentContainer,
    AgentExited,
    AgentReply,
    AgentRequest,
    AgentStarted,
    Notice,
    OpenRequest,
    ReviewStatus,
    RunningAgent,
    SessionSummary,
    Settings,
    Snapshot,
    TurnFinished,
    TurnStarted,
    Usage,
)
from orbit.tui.view.agents import (
    NO_AGENTS_LABEL,
    AgentRow,
    agent_line,
    review_line,
    track_agents,
    word_container,
)

CONTAINER = AgentContainer(
    container_id="0123456789abcdef0123", digest="sha256:5a1ce0123456789abcdef"
)


def test_agents_are_tracked_from_their_events() -> None:
    rows: tuple[AgentRow, ...] = ()
    for event in (
        AgentStarted(agent_id="agent-1", role="coder", task_id="1"),
        AgentStarted(agent_id="agent-2", role="reviewer", task_id="2"),
        AgentRequest(agent_id="agent-1", request_id="r", tool="complete_task", arguments={}),
    ):
        rows = track_agents(rows, event)
    assert rows == (
        AgentRow("agent-1", "coder", "1", open_requests=(("r", "complete_task"),)),
        AgentRow("agent-2", "reviewer", "2"),
    )
    rows = track_agents(rows, AgentReply(agent_id="agent-1", request_id="r", text="ok"))
    assert rows[0].open_requests == ()
    rows = track_agents(rows, AgentExited(agent_id="agent-2", reason="finished"))
    assert [r.agent_id for r in rows] == ["agent-1"]
    assert track_agents(rows, Notice(message="x")) == rows


def test_a_snapshot_replaces_the_rows_with_its_agents_and_their_open_requests() -> None:
    rows = (AgentRow("agent-1", "coder", "1"),)
    request = OpenRequest(request_id="r", tool="get_task")
    snapshot = Snapshot(
        session=SessionSummary(id="s1", name="auth"),
        settings=Settings(),
        model_choices=(),
        busy={},
        tasks=(),
        steps=(),
        review=None,
        agents=(
            RunningAgent(
                agent_id="agent-2", role="reviewer", task_id="2", open_requests=(request,)
            ),
        ),
    )
    assert track_agents(rows, snapshot) == (
        AgentRow("agent-2", "reviewer", "2", open_requests=(("r", "get_task"),)),
    )


def test_an_agent_waits_until_every_open_request_is_answered() -> None:
    rows: tuple[AgentRow, ...] = ()
    for event in (
        AgentStarted(agent_id="agent-1", role="coder", task_id="1"),
        AgentRequest(agent_id="agent-1", request_id="a", tool="complete_task", arguments={}),
        AgentRequest(agent_id="agent-1", request_id="b", tool="report_progress", arguments={}),
        AgentReply(agent_id="agent-1", request_id="b", text="ok"),
    ):
        rows = track_agents(rows, event)
    assert agent_line(rows[0]) == "agent-1 coder · task 1 · waiting on complete_task"
    rows = track_agents(rows, AgentReply(agent_id="agent-1", request_id="a", text="ok"))
    assert agent_line(rows[0]) == "agent-1 coder · task 1 · working"


def test_an_agent_line_names_its_earliest_open_request() -> None:
    row = AgentRow("agent-1", "coder", "1", open_requests=(("a", "complete_task"), ("b", "x")))
    assert agent_line(row) == "agent-1 coder · task 1 · waiting on complete_task"


def test_agent_lines_say_what_each_is_doing() -> None:
    assert agent_line(AgentRow("agent-1", "coder", "4")) == "agent-1 coder · task 4 · working"
    waiting = AgentRow("agent-3", "reviewer", "5", open_requests=(("r", "complete_task"),))
    assert agent_line(waiting) == "agent-3 reviewer · task 5 · waiting on complete_task"
    planner = AgentRow("agent-4", "planner", "plan")
    assert agent_line(planner) == "agent-4 planner · planning · working"


def test_the_review_line_says_whether_review_is_paused() -> None:
    assert review_line(None) == ""
    assert review_line(ReviewStatus(paused=False, open_batches=0)) == "review: active"
    assert review_line(ReviewStatus(paused=False, open_batches=2)) == "review: active · 2 open"
    assert review_line(ReviewStatus(paused=True, open_batches=0)) == "review: paused"


def test_an_empty_agents_pane_says_no_agents_run() -> None:
    assert NO_AGENTS_LABEL == "No agents running"


def test_a_repeated_start_leaves_the_rows_unchanged() -> None:
    started = AgentStarted(agent_id="agent-1", role="coder", task_id="1")
    rows = track_agents((), started)
    assert track_agents(rows, started) == rows


def test_a_repeated_request_leaves_the_rows_unchanged() -> None:
    request = AgentRequest(agent_id="agent-1", request_id="r", tool="get_task", arguments={})
    rows = track_agents((AgentRow("agent-1", "coder", "1"),), request)
    assert track_agents(rows, request) == rows


def test_a_snapshot_keeps_each_agents_cost_and_later_turns_add_to_it() -> None:
    snapshot = Snapshot(
        session=SessionSummary(id="s1", name="auth"),
        settings=Settings(),
        model_choices=(),
        busy={},
        tasks=(),
        steps=(),
        review=None,
        agents=(
            RunningAgent(agent_id="agent-3", role="coder", task_id="1", spent=Usage(cost_usd=0.4)),
        ),
    )
    rows = track_agents((), snapshot)
    assert agent_line(rows[0]) == "agent-3 coder · task 1 · working · $0.40"
    turn = TurnFinished(
        turn_id="t", reason="completed", agent_id="agent-3", usage=Usage(cost_usd=0.2)
    )
    rows = track_agents(rows, turn)
    assert agent_line(rows[0]) == "agent-3 coder · task 1 · working · $0.60"


def test_a_running_agent_without_a_cost_parses_as_having_cost_nothing() -> None:
    agent = RunningAgent.model_validate({"agent_id": "a", "role": "coder", "task_id": "1"})
    assert agent.spent == Usage()


def test_a_turn_starting_in_a_container_shows_it_until_the_turn_ends() -> None:
    rows: tuple[AgentRow, ...] = (AgentRow("agent-1", "coder", "1"), AgentRow("agent-2", "x", "2"))
    started = track_agents(rows, TurnStarted(turn_id="t", agent_id="agent-1", container=CONTAINER))
    assert [row.container for row in started] == [CONTAINER, None]
    ended = track_agents(started, TurnFinished(turn_id="t", agent_id="agent-1", reason="completed"))
    assert ended == rows


def test_a_snapshot_shows_the_container_each_agents_turn_runs_in() -> None:
    snapshot = Snapshot(
        session=SessionSummary(id="s1", name="auth"),
        settings=Settings(),
        model_choices=(),
        busy={},
        tasks=(),
        steps=(),
        review=None,
        agents=(RunningAgent(agent_id="agent-1", role="coder", task_id="1", container=CONTAINER),),
    )
    assert track_agents((), snapshot) == (AgentRow("agent-1", "coder", "1", container=CONTAINER),)


def test_an_agent_line_names_its_container_by_short_ids() -> None:
    row = AgentRow("agent-1", "coder", "4", container=CONTAINER)
    assert agent_line(row) == (
        "agent-1 coder · task 4 · working · container 0123456789ab from sha256:5a1ce0123456"
    )


def test_a_digest_without_an_algorithm_is_cut_short_as_it_is() -> None:
    bare = AgentContainer(container_id="c1", digest="5a1ce0123456789abcdef")
    assert word_container(bare) == "container c1 from 5a1ce0123456"
