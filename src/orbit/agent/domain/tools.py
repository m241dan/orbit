from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.protocol import AgentContainer, Event, ToolCallStarted, TurnStarted

GET_TASK = "get_task"
COMPLETE_TASK = "complete_task"
RUN_CHECK = "run_check"
CHECK_MY_WORK = "check_my_work"
REPORT_PROGRESS = "report_progress"
GIVE_UP = "give_up"
SUGGEST_TASK = "suggest_task"
REPORT_FINDING = "report_finding"
DISMISS_FINDING = "dismiss_finding"
ATTACH_PROOF = "attach_proof"
CANNOT_PROVE = "cannot_prove"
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
LIST_FINDINGS = "list_findings"
READ_SKILL = "read_skill"
FINISH_GOAL = "finish_goal"
PROPOSE_HABITAT = "propose_habitat"
NEEDS_HABITAT = "needs_habitat"
FETCH_PAGE = "fetch_page"
SEND_TO_PEER = "send_to_peer"
CHECK_PEER = "check_peer"
REQUEST_CONTRACT_CHANGE = "request_contract_change"
REVISE_CONTRACT = "revise_contract"
APPEAL_SPEC = "appeal_spec"
ANSWER_APPEAL = "answer_appeal"

DRAFT_TOOLS = (LIST_DRAFTS, READ_DRAFT, EDIT_DRAFT, REMOVE_DRAFT, MOVE_DRAFT, FINISH_GOAL)

ORBIT_TOOLS = (
    GET_TASK,
    COMPLETE_TASK,
    RUN_CHECK,
    CHECK_MY_WORK,
    REPORT_PROGRESS,
    GIVE_UP,
    SUGGEST_TASK,
    REPORT_FINDING,
    DISMISS_FINDING,
    ATTACH_PROOF,
    CANNOT_PROVE,
    PROPOSE_TASK,
    PROPOSE_PAIRED_TASK,
    REVISE_CONTRACT,
    ANSWER_APPEAL,
    CONSULT,
    SAVE_REPORT,
    LIST_REPORTS,
    READ_REPORT,
    *DRAFT_TOOLS,
    LIST_TASKS,
    READ_TASK,
    LIST_FINDINGS,
    READ_SKILL,
    PROPOSE_HABITAT,
    NEEDS_HABITAT,
    APPEAL_SPEC,
    FETCH_PAGE,
    SEND_TO_PEER,
    CHECK_PEER,
    REQUEST_CONTRACT_CHANGE,
)

PEER_TOOLS = frozenset({SEND_TO_PEER, CHECK_PEER, REQUEST_CONTRACT_CHANGE})


@dataclass(frozen=True)
class OrbitToolGrant:
    granted: tuple[str, ...]
    withheld: tuple[str, ...]


def orbit_tool_grant(tools: Sequence[str]) -> OrbitToolGrant:
    return OrbitToolGrant(tuple(tools), tuple(tool for tool in ORBIT_TOOLS if tool not in tools))


OrbitToolNames = Mapping[str, str]


def name_orbit_tools(name: Callable[[str], str]) -> OrbitToolNames:
    return {name(tool): tool for tool in ORBIT_TOOLS}


def mark_orbit_tool(event: Event, names: OrbitToolNames) -> Event:
    match event:
        case ToolCallStarted(name=name) if name in names:
            return event.model_copy(update={"orbit_tool": names[name]})
        case _:
            return event


def mark_container(event: Event, container: AgentContainer) -> Event:
    if not isinstance(event, TurnStarted):
        return event
    return event.model_copy(update={"container": container})
