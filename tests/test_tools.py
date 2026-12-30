import pytest

from orbit.agent.domain.tools import (
    DRAFT_TOOLS,
    ORBIT_TOOLS,
    OrbitToolGrant,
    mark_container,
    mark_orbit_tool,
    name_orbit_tools,
    orbit_tool_grant,
)
from orbit.protocol import AgentContainer, Event, ToolCallFinished, ToolCallStarted, TurnStarted

CLAUDE_NAMES = {f"mcp__orbit__{tool}": tool for tool in ORBIT_TOOLS}


def test_no_agent_tool_retires_a_scenario_as_retiring_is_the_owners_alone() -> None:
    assert [tool for tool in ORBIT_TOOLS if "retire" in tool] == []


def test_orbit_tools_are_the_forty_six_in_order() -> None:
    assert ORBIT_TOOLS == (
        "get_task",
        "complete_task",
        "run_check",
        "check_my_work",
        "report_progress",
        "give_up",
        "suggest_task",
        "report_finding",
        "dismiss_finding",
        "verify_finding",
        "attach_proof",
        "cannot_prove",
        "repair_proof",
        "refer_appeal",
        "propose_task",
        "propose_paired_task",
        "revise_contract",
        "answer_appeal",
        "consult",
        "save_report",
        "list_reports",
        "read_report",
        "list_drafts",
        "read_draft",
        "edit_draft",
        "remove_draft",
        "move_draft",
        "finish_goal",
        "list_tasks",
        "read_task",
        "list_findings",
        "read_skill",
        "propose_habitat",
        "needs_habitat",
        "appeal_spec",
        "fetch_page",
        "send_to_peer",
        "check_peer",
        "request_contract_change",
        "propose_scenario",
        "save_scenario",
        "list_scenarios",
        "read_scenario",
        "judge_scenario",
        "run_background_tests",
        "run_command",
    )


def test_draft_tools_are_the_six_in_order() -> None:
    assert DRAFT_TOOLS == (
        "list_drafts",
        "read_draft",
        "edit_draft",
        "remove_draft",
        "move_draft",
        "finish_goal",
    )


def test_an_orbit_tool_grant_gives_the_roles_tools_and_withholds_orbits_others() -> None:
    grant = orbit_tool_grant(("complete_task", "get_task"))
    assert grant.granted == ("complete_task", "get_task")
    assert grant.withheld == (
        "run_check",
        "check_my_work",
        "report_progress",
        "give_up",
        "suggest_task",
        "report_finding",
        "dismiss_finding",
        "verify_finding",
        "attach_proof",
        "cannot_prove",
        "repair_proof",
        "refer_appeal",
        "propose_task",
        "propose_paired_task",
        "revise_contract",
        "answer_appeal",
        "consult",
        "save_report",
        "list_reports",
        "read_report",
        "list_drafts",
        "read_draft",
        "edit_draft",
        "remove_draft",
        "move_draft",
        "finish_goal",
        "list_tasks",
        "read_task",
        "list_findings",
        "read_skill",
        "propose_habitat",
        "needs_habitat",
        "appeal_spec",
        "fetch_page",
        "send_to_peer",
        "check_peer",
        "request_contract_change",
        "propose_scenario",
        "save_scenario",
        "list_scenarios",
        "read_scenario",
        "judge_scenario",
        "run_background_tests",
        "run_command",
    )


def test_an_orbit_tool_grant_of_every_tool_withholds_none() -> None:
    assert orbit_tool_grant(ORBIT_TOOLS) == OrbitToolGrant(ORBIT_TOOLS, ())


def test_an_orbit_tool_grant_of_no_tools_withholds_every_one() -> None:
    assert orbit_tool_grant(()) == OrbitToolGrant((), ORBIT_TOOLS)


def test_name_orbit_tools_names_each_of_orbits_tools_as_the_runtime_does() -> None:
    assert name_orbit_tools(lambda tool: f"mcp__orbit__{tool}") == CLAUDE_NAMES


def _started(name: str) -> ToolCallStarted:
    return ToolCallStarted(turn_id="t", call_id="c1", name=name, arguments={})


def test_mark_orbit_tool_names_a_start_of_one_of_orbits_tools_by_orbits_name() -> None:
    marked = mark_orbit_tool(_started("mcp__orbit__give_up"), CLAUDE_NAMES)

    assert marked == _started("mcp__orbit__give_up").model_copy(update={"orbit_tool": "give_up"})


def test_mark_orbit_tool_leaves_a_start_of_a_foreign_tool_unmarked() -> None:
    assert mark_orbit_tool(_started("Bash"), CLAUDE_NAMES) == _started("Bash")


def test_mark_orbit_tool_leaves_an_event_other_than_a_start_as_it_is() -> None:
    finished = ToolCallFinished(turn_id="t", call_id="c1", output="")

    assert mark_orbit_tool(finished, CLAUDE_NAMES) is finished


CONTAINER = AgentContainer(container_id="container-1", digest="sha256:5a1ce")


@pytest.mark.parametrize(
    ("event", "container", "expected"),
    [
        (TurnStarted(turn_id="t"), CONTAINER, TurnStarted(turn_id="t", container=CONTAINER)),
        (_started("Bash"), CONTAINER, _started("Bash")),
    ],
)
def test_mark_container_marks_only_a_turns_start_with_a_container(
    event: Event, container: AgentContainer, expected: Event
) -> None:
    assert mark_container(event, container) == expected
