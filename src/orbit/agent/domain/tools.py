from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.protocol import (
    APPEAL_ORIGIN,
    AgentContainer,
    Event,
    TaskState,
    ToolCallStarted,
    TurnStarted,
)

GET_TASK = "get_task"
COMPLETE_TASK = "complete_task"
RUN_CHECK = "run_check"
CHECK_MY_WORK = "check_my_work"
REPORT_PROGRESS = "report_progress"
GIVE_UP = "give_up"
SUGGEST_TASK = "suggest_task"
REPORT_FINDING = "report_finding"
DISMISS_FINDING = "dismiss_finding"
VERIFY_FINDING = "verify_finding"
ATTACH_PROOF = "attach_proof"
CANNOT_PROVE = "cannot_prove"
REPAIR_PROOF = "repair_proof"
REFER_APPEAL = "refer_appeal"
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
PROPOSE_SCENARIO = "propose_scenario"
SAVE_SCENARIO = "save_scenario"
LIST_SCENARIOS = "list_scenarios"
READ_SCENARIO = "read_scenario"
JUDGE_SCENARIO = "judge_scenario"
RUN_BACKGROUND_TESTS = "run_background_tests"
RUN_COMMAND = "run_command"

SCENARIO_TOOLS = (PROPOSE_SCENARIO, SAVE_SCENARIO, LIST_SCENARIOS, READ_SCENARIO)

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
    VERIFY_FINDING,
    ATTACH_PROOF,
    CANNOT_PROVE,
    REPAIR_PROOF,
    REFER_APPEAL,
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
    *SCENARIO_TOOLS,
    JUDGE_SCENARIO,
    RUN_BACKGROUND_TESTS,
    RUN_COMMAND,
)

PEER_TOOLS = frozenset({SEND_TO_PEER, CHECK_PEER, REQUEST_CONTRACT_CHANGE})
FINDING_PROOF_TOOLS = frozenset({ATTACH_PROOF, CANNOT_PROVE})
REPAIR_TOOLS = frozenset({REPAIR_PROOF, REFER_APPEAL})


ProverJob = Literal["finding", "repair"]


def choose_prover_job(state: TaskState | None) -> ProverJob:
    """What a prover of task ``state`` does: repair an appealed test, for a task an appeal queued,
    or else prove a finding."""
    return "repair" if state is not None and state.origin == APPEAL_ORIGIN else "finding"


def withhold_prover_tools(job: ProverJob) -> frozenset[str]:
    """The tools an agent doing ``job`` is never granted: a repair's for any other task, and a
    finding's proof tools for a repair."""
    return FINDING_PROOF_TOOLS if job == "repair" else REPAIR_TOOLS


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
