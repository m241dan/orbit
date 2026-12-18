"""Orbit's tools: the names of those its MCP server offers agents, and which of them an agent may
call, granted or withheld, as each runtime is told."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.protocol import AgentContainer, Event, ToolCallStarted, TurnStarted

GET_TASK = "get_task"
COMPLETE_TASK = "complete_task"
RUN_CHECK = "run_check"
REPORT_PROGRESS = "report_progress"
GIVE_UP = "give_up"
SUGGEST_TASK = "suggest_task"
REPORT_FINDING = "report_finding"
DISMISS_FINDING = "dismiss_finding"
PROPOSE_TASK = "propose_task"
PROPOSE_PAIRED_TASK = "propose_paired_task"
CONSULT = "consult"
SAVE_REPORT = "save_report"
LIST_REPORTS = "list_reports"
READ_REPORT = "read_report"
LIST_DRAFTS = "list_drafts"
READ_DRAFT = "read_draft"
EDIT_DRAFT = "edit_draft"
REMOVE_DRAFT = "remove_draft"
MOVE_DRAFT = "move_draft"
LIST_TASKS = "list_tasks"
READ_TASK = "read_task"
READ_SKILL = "read_skill"
FINISH_GOAL = "finish_goal"
PROPOSE_HABITAT = "propose_habitat"
NEEDS_HABITAT = "needs_habitat"
FETCH_PAGE = "fetch_page"
SEND_TO_PEER = "send_to_peer"
CHECK_PEER = "check_peer"
REQUEST_CONTRACT_CHANGE = "request_contract_change"
REVISE_CONTRACT = "revise_contract"

DRAFT_TOOLS = (LIST_DRAFTS, READ_DRAFT, EDIT_DRAFT, REMOVE_DRAFT, MOVE_DRAFT, FINISH_GOAL)
"""The tools a role that proposes tasks is granted for its drafts, and to say its goal is done."""

ORBIT_TOOLS = (
    GET_TASK,
    COMPLETE_TASK,
    RUN_CHECK,
    REPORT_PROGRESS,
    GIVE_UP,
    SUGGEST_TASK,
    REPORT_FINDING,
    DISMISS_FINDING,
    PROPOSE_TASK,
    PROPOSE_PAIRED_TASK,
    REVISE_CONTRACT,
    CONSULT,
    SAVE_REPORT,
    LIST_REPORTS,
    READ_REPORT,
    *DRAFT_TOOLS,
    LIST_TASKS,
    READ_TASK,
    READ_SKILL,
    PROPOSE_HABITAT,
    NEEDS_HABITAT,
    FETCH_PAGE,
    SEND_TO_PEER,
    CHECK_PEER,
    REQUEST_CONTRACT_CHANGE,
)
"""Every tool orbit's MCP server offers agents."""

PEER_TOOLS = frozenset({SEND_TO_PEER, CHECK_PEER, REQUEST_CONTRACT_CHANGE})
"""The tools a coder is granted only while its task is a side of a working pair: without one,
its grant goes without them."""

HABITAT_TOOLS = frozenset(
    {NEEDS_HABITAT, FETCH_PAGE, PROPOSE_PAIRED_TASK, REVISE_CONTRACT, *PEER_TOOLS}
)
"""The tools granted only while habitats are enabled: with them off, every role's grant goes
without them."""


@dataclass(frozen=True)
class OrbitToolGrant:
    """Orbit's tools an agent may call, and its others, which it may not, by orbit's names for
    them; each runtime names them its own way."""

    granted: tuple[str, ...]
    withheld: tuple[str, ...]


def orbit_tool_grant(tools: Sequence[str]) -> OrbitToolGrant:
    """Which of orbit's tools an agent granted ``tools`` may call: those, in their order, and
    none of orbit's others, in orbit's."""
    return OrbitToolGrant(tuple(tools), tuple(tool for tool in ORBIT_TOOLS if tool not in tools))


OrbitToolNames = Mapping[str, str]
"""Orbit's own name for each of its tools, by the name a runtime's stream reports it by, such as
``run_check`` by Claude's ``mcp__orbit__run_check``."""


def name_orbit_tools(name: Callable[[str], str]) -> OrbitToolNames:
    """Orbit's tools as a runtime reports them, each by the ``name`` it gives Orbit's tool."""
    return {name(tool): tool for tool in ORBIT_TOOLS}


def mark_orbit_tool(event: Event, names: OrbitToolNames) -> Event:
    """``event``, a tool call's start carrying Orbit's own name for the tool when the runtime's
    ``names`` say it's one of Orbit's; any other event as it is."""
    match event:
        case ToolCallStarted(name=name) if name in names:
            return event.model_copy(update={"orbit_tool": names[name]})
        case _:
            return event


def mark_container(event: Event, container: AgentContainer | None) -> Event:
    """``event``, a turn's start marked with the ``container`` the turn runs in, if any."""
    if container is None or not isinstance(event, TurnStarted):
        return event
    return event.model_copy(update={"container": container})
