import json
from datetime import UTC, datetime, timedelta

import pytest

from orbit.headless.status_report import (
    build_status_report,
    format_status_json,
    format_status_text,
    word_background_state,
    word_time_left,
)
from orbit.protocol import (
    BACKGROUND_BROKEN,
    BACKGROUND_CANCELLED,
    BACKGROUND_FINISHED,
    BACKGROUND_NOT_IN_USE,
    BACKGROUND_NOT_READY,
    BACKGROUND_OFF,
    BACKGROUND_RESTING,
    BACKGROUND_RUNNING,
    BACKGROUND_WAITING,
    PAUSED_FOR_HABITAT,
    PAUSED_FOR_USAGE_LIMIT,
    Activity,
    AgentRef,
    AgentsChanged,
    BackgroundSetEntry,
    BackgroundSettings,
    Catalog,
    SessionSummary,
    Usage,
    UsageTotal,
    UsageTotals,
    Welcome,
    WorkspaceEntry,
)

URL = "ws://127.0.0.1:7433/"
WELCOME = Welcome(command_id="hello", server_version="0.1.0")
UNTIL = datetime(2026, 10, 25, 18, 1, tzinfo=UTC)

MAIN = SessionSummary(id="s1", name="main", active=True, state="running")
WAITING = SessionSummary(
    id="s2",
    name="docs",
    state="running",
    activity=(
        Activity(kind="task_run", task_id="t2"),
        Activity(kind="waiting_for_coder", position=2, busy=4),
    ),
)
PAUSED = SessionSummary(
    id="s3",
    name="old",
    paused_until=UNTIL,
    paused_for=PAUSED_FOR_USAGE_LIMIT,
    paused_runtime="claude",
)

CATALOG = Catalog(
    workspaces=(
        WorkspaceEntry(id="w1", label="orbit", path="/src/orbit", sessions=(MAIN, WAITING, PAUSED)),
        WorkspaceEntry(id="w2", label="scratch", sessions=()),
    ),
    agents=(),
    triggers=(),
    lanes=(),
)
AGENTS = AgentsChanged(
    agents=(
        AgentRef(workspace="w1", session="s1", agent_id="agent-4", role="reviewer", task_id="t0"),
        AgentRef(workspace="w1", session="s1", agent_id="agent-3", role="coder", task_id="t1"),
    )
)
TODAY = Usage(input_tokens=1000, output_tokens=200, cost_usd=0.25)
LIFETIME = Usage(input_tokens=5000, cache_read_input_tokens=1000, cost_usd=1.5)
TOTALS = UsageTotals(workspaces=(), total=UsageTotal(today=TODAY, lifetime=LIFETIME))

NOTHING = Catalog(workspaces=(), agents=(), triggers=(), lanes=())
NO_AGENTS = AgentsChanged(agents=())
NO_TOTALS = UsageTotals(workspaces=(), total=UsageTotal(today=Usage(), lifetime=Usage()))

TEXT = """\
orbit serve 0.1.0 at ws://127.0.0.1:7433/

Workspaces
  orbit  /src/orbit
    main · active · running
    docs · waiting for a coder: 2nd in line
    old · idle · run paused: usage limit on claude; starts again at 18:01
  scratch
    no sessions

Agents
  orbit · coder · task t1
  orbit · reviewer · task t0

Usage
  today     1,200 tokens · $0.25
  lifetime  6,000 tokens · $1.50"""


def test_the_text_gives_the_server_its_workspaces_sessions_agents_and_usage() -> None:
    report = build_status_report(WELCOME, CATALOG, AGENTS, TOTALS, URL)
    assert format_status_text(report, UTC) == TEXT


def test_a_session_waiting_for_a_coder_is_reported_with_its_place_in_line() -> None:
    (workspace, _) = build_status_report(WELCOME, CATALOG, AGENTS, TOTALS, URL).workspaces
    docs = workspace.sessions[1]
    assert (docs.state, docs.waiting_for_coder, docs.coder_position) == ("running", True, 2)
    assert (docs.paused_until, docs.paused_for, docs.paused_runtime) == (None, None, None)


def test_a_paused_session_is_reported_with_when_why_and_on_which_runtime() -> None:
    (workspace, _) = build_status_report(WELCOME, CATALOG, AGENTS, TOTALS, URL).workspaces
    old = workspace.sessions[2]
    assert (old.state, old.waiting_for_coder, old.coder_position) == ("idle", False, None)
    assert (old.paused_until, old.paused_for, old.paused_runtime) == (
        UNTIL,
        PAUSED_FOR_USAGE_LIMIT,
        "claude",
    )


def test_a_session_waiting_for_the_habitat_says_what_it_waits_for() -> None:
    waiting = SessionSummary(
        id="s4", name="proto", paused_for=PAUSED_FOR_HABITAT, paused_needs=("protoc", "postgres")
    )
    entry = WorkspaceEntry(id="w1", label="orbit", sessions=(waiting,))
    catalog = NOTHING.model_copy(update={"workspaces": (entry,)})
    report = build_status_report(WELCOME, catalog, NO_AGENTS, NO_TOTALS, URL)
    assert report.workspaces[0].sessions[0].paused_needs == ("protoc", "postgres")
    assert (
        "    proto · idle · Run paused: waiting for the habitat to gain protoc and postgres\n"
        in format_status_text(report)
    )


def test_a_wait_for_a_coder_with_no_place_in_line_says_just_that() -> None:
    waiting = WAITING.model_copy(update={"activity": (Activity(kind="waiting_for_coder"),)})
    entry = WorkspaceEntry(id="w1", label="orbit", sessions=(waiting,))
    catalog = NOTHING.model_copy(update={"workspaces": (entry,)})
    text = format_status_text(build_status_report(WELCOME, catalog, NO_AGENTS, NO_TOTALS, URL))
    assert "    docs · waiting for a coder\n" in text


def test_agents_are_ordered_by_workspace_role_and_task() -> None:
    agents = AgentsChanged(
        agents=(
            AgentRef(workspace="w2", session="s9", agent_id="agent-9", role="coder", task_id="a"),
            AgentRef(workspace="w1", session="s1", agent_id="agent-2", role="coder", task_id="t2"),
            AgentRef(workspace="w1", session="s1", agent_id="agent-1", role="coder", task_id="t1"),
        )
    )
    report = build_status_report(WELCOME, CATALOG, agents, TOTALS, URL)
    assert [agent.agent_id for agent in report.agents] == ["agent-1", "agent-2", "agent-9"]
    assert [agent.workspace_label for agent in report.agents] == ["orbit", "orbit", "scratch"]


def test_an_agent_of_a_workspace_the_catalog_doesnt_list_goes_by_its_id() -> None:
    agents = AgentsChanged(
        agents=(AgentRef(workspace="w7", session="s", agent_id="a", role="coder", task_id="t"),)
    )
    report = build_status_report(WELCOME, NOTHING, agents, NO_TOTALS, URL)
    assert "  w7 · coder · task t\n" in format_status_text(report)


def test_nothing_served_running_or_spent_says_so() -> None:
    report = build_status_report(WELCOME, NOTHING, NO_AGENTS, NO_TOTALS, URL)
    assert format_status_text(report) == (
        "orbit serve 0.1.0 at ws://127.0.0.1:7433/\n\n"
        "Workspaces\n  none\n\n"
        "Agents\n  none\n\n"
        "Usage\n  today     0 tokens · $0.00\n  lifetime  0 tokens · $0.00"
    )


def test_the_json_is_one_object_with_the_same_values() -> None:
    report = build_status_report(WELCOME, CATALOG, AGENTS, TOTALS, URL)
    parsed = json.loads(format_status_json(report))
    assert (parsed["url"], parsed["server_version"]) == (URL, "0.1.0")
    orbit, scratch = parsed["workspaces"]
    assert (orbit["id"], orbit["label"], orbit["path"]) == ("w1", "orbit", "/src/orbit")
    assert (scratch["path"], scratch["sessions"]) == (None, [])
    assert orbit["sessions"][0] == {
        "id": "s1",
        "name": "main",
        "active": True,
        "state": "running",
        "waiting_for_coder": False,
        "coder_position": None,
        "paused_until": None,
        "paused_for": None,
        "paused_runtime": None,
        "paused_needs": [],
    }
    assert orbit["sessions"][1]["coder_position"] == 2
    assert orbit["sessions"][2]["paused_until"] == "2026-10-25T18:01:00Z"
    assert orbit["sessions"][2]["paused_for"] == "usage_limit"
    assert orbit["sessions"][2]["paused_runtime"] == "claude"
    assert parsed["agents"][0] == {
        "workspace": "w1",
        "workspace_label": "orbit",
        "session": "s1",
        "agent_id": "agent-3",
        "role": "coder",
        "task_id": "t1",
    }
    assert parsed["usage"] == {
        "today": {"tokens": 1200, "cost_usd": 0.25, "credits": 0.0},
        "lifetime": {"tokens": 6000, "cost_usd": 1.5, "credits": 0.0},
    }


def test_credits_are_reported_beside_dollars() -> None:
    lifetime = LIFETIME + Usage(credits=0.62)
    totals = UsageTotals(workspaces=(), total=UsageTotal(today=Usage(credits=2), lifetime=lifetime))
    report = build_status_report(WELCOME, NOTHING, NO_AGENTS, totals, URL)
    assert format_status_text(report).endswith(
        "Usage\n  today     2.00 credits\n  lifetime  6,000 tokens · $1.50 · 0.62 credits"
    )
    assert json.loads(format_status_json(report))["usage"] == {
        "today": {"tokens": 0, "cost_usd": 0.0, "credits": 2.0},
        "lifetime": {"tokens": 6000, "cost_usd": 1.5, "credits": 0.62},
    }


NOW = datetime(2026, 12, 29, 9, 40, tzinfo=UTC)
FUZZ = BackgroundSetEntry(
    name="fuzz",
    switch="on",
    state=BACKGROUND_RUNNING,
    asked_until=NOW + timedelta(hours=5, minutes=20),
)
MUTATION = BackgroundSetEntry(name="mutation", switch="off", state=BACKGROUND_OFF)
BACKGROUND_CATALOG = CATALOG.model_copy(
    update={
        "workspaces": (
            CATALOG.workspaces[0].model_copy(update={"background_sets": (FUZZ, MUTATION)}),
            CATALOG.workspaces[1],
        ),
        "background": BackgroundSettings(enabled=True, max_at_once=2),
    }
)

BACKGROUND_TEXT = """\
orbit serve 0.1.0 at ws://127.0.0.1:7433/

Workspaces
  orbit  /src/orbit
    main · active · running
    docs · waiting for a coder: 2nd in line
    old · idle · run paused: usage limit on claude; starts again at 18:01
  scratch
    no sessions

Agents
  orbit · coder · task t1
  orbit · reviewer · task t0

Background tests
  At most 2 at once.
  orbit
    fuzz · on · running · 5 h 20 min left
    mutation · off · off

Usage
  today     1,200 tokens · $0.25
  lifetime  6,000 tokens · $1.50"""


def background_text(catalog: Catalog) -> str:
    report = build_status_report(WELCOME, catalog, AGENTS, TOTALS, URL)
    return format_status_text(report, UTC, NOW)


def test_the_text_lists_each_projects_background_sets_after_the_agents() -> None:
    assert background_text(BACKGROUND_CATALOG) == BACKGROUND_TEXT


def test_a_limit_of_0_allows_any_number_at_once() -> None:
    settings = BackgroundSettings(enabled=True, max_at_once=0)
    catalog = BACKGROUND_CATALOG.model_copy(update={"background": settings})
    assert "\n\nBackground tests\n  Any number at once.\n  orbit\n" in background_text(catalog)


def test_background_tests_turned_off_say_only_that() -> None:
    settings = BackgroundSettings(enabled=False, max_at_once=2)
    catalog = BACKGROUND_CATALOG.model_copy(update={"background": settings})
    assert (
        "\n\nBackground tests\n  Background tests are turned off for this Orbit.\n\nUsage\n"
        in background_text(catalog)
    )


def test_no_background_sets_anywhere_says_none() -> None:
    catalog = CATALOG.model_copy(
        update={"background": BackgroundSettings(enabled=True, max_at_once=2)}
    )
    assert "\n\nBackground tests\n  At most 2 at once.\n  none\n\nUsage\n" in background_text(
        catalog
    )


def test_a_catalog_without_background_settings_leaves_the_section_out() -> None:
    assert background_text(CATALOG) == TEXT


def test_a_set_asked_for_shows_no_time_left_without_the_time_now() -> None:
    report = build_status_report(WELCOME, BACKGROUND_CATALOG, AGENTS, TOTALS, URL)
    assert "    fuzz · on · running\n" in format_status_text(report, UTC)


@pytest.mark.parametrize(
    ("state", "words"),
    [
        (BACKGROUND_RUNNING, "running"),
        (BACKGROUND_WAITING, "waiting for a place"),
        (BACKGROUND_NOT_IN_USE, "not in use"),
        (BACKGROUND_OFF, "off"),
        (BACKGROUND_FINISHED, "finished at this commit"),
        (BACKGROUND_BROKEN, "broken at this commit"),
        (BACKGROUND_CANCELLED, "cancelled at this commit"),
        (BACKGROUND_NOT_READY, "workspace not ready"),
        (BACKGROUND_RESTING, "between rounds"),
        ("paused_for_lunch", "paused_for_lunch"),
    ],
)
def test_each_background_state_has_its_words(state: str, words: str) -> None:
    assert word_background_state(state) == words


@pytest.mark.parametrize(
    ("left", "words"),
    [
        (timedelta(hours=5, minutes=20, seconds=59), "5 h 20 min left"),
        (timedelta(hours=2), "2 h left"),
        (timedelta(minutes=7), "7 min left"),
        (timedelta(seconds=30), "0 min left"),
        (timedelta(minutes=-3), "0 min left"),
    ],
)
def test_the_time_left_is_worded_in_whole_hours_and_minutes(left: timedelta, words: str) -> None:
    assert word_time_left(left) == words


def test_the_json_carries_the_background_settings_and_sets() -> None:
    report = build_status_report(WELCOME, BACKGROUND_CATALOG, AGENTS, TOTALS, URL)
    parsed = json.loads(format_status_json(report))
    assert parsed["background"] == {"enabled": True, "max_at_once": 2}
    orbit, scratch = parsed["workspaces"]
    assert orbit["background_sets"] == [
        {
            "name": "fuzz",
            "switch": "on",
            "state": "running",
            "asked_until": "2026-12-29T15:00:00Z",
        },
        {"name": "mutation", "switch": "off", "state": "off", "asked_until": None},
    ]
    assert scratch["background_sets"] == []


def test_the_json_of_an_older_server_has_no_background() -> None:
    report = build_status_report(WELCOME, CATALOG, AGENTS, TOTALS, URL)
    assert json.loads(format_status_json(report))["background"] is None
