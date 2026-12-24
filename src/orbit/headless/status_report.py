from datetime import tzinfo

from pydantic import AwareDatetime, BaseModel, ConfigDict

from orbit.protocol import (
    PAUSED_FOR_HABITAT,
    AgentRef,
    AgentsChanged,
    Catalog,
    PauseReason,
    SessionState,
    SessionSummary,
    Usage,
    UsageTotals,
    Welcome,
    WorkspaceEntry,
)
from orbit.protocol.habitats import word_habitat_pause
from orbit.protocol.status_words import (
    ACTIVE_NOTE,
    NO_COST,
    find_coder_wait,
    word_coder_wait,
    word_cost,
    word_pause,
)


class _Report(BaseModel):
    model_config = ConfigDict(frozen=True)


class SessionStatus(_Report):
    id: str
    name: str
    active: bool
    state: SessionState
    waiting_for_coder: bool
    coder_position: int | None
    paused_until: AwareDatetime | None
    paused_for: PauseReason | None
    paused_runtime: str | None
    paused_needs: tuple[str, ...] = ()


class WorkspaceStatus(_Report):
    id: str
    label: str
    path: str | None
    sessions: tuple[SessionStatus, ...]


class AgentStatus(_Report):
    workspace: str
    workspace_label: str
    session: str
    agent_id: str
    role: str
    task_id: str


class Spend(_Report):
    tokens: int
    cost_usd: float
    credits: float


class UsageStatus(_Report):
    today: Spend
    lifetime: Spend


class StatusReport(_Report):
    url: str
    server_version: str
    workspaces: tuple[WorkspaceStatus, ...]
    agents: tuple[AgentStatus, ...]
    usage: UsageStatus


def build_status_report(
    welcome: Welcome, catalog: Catalog, agents: AgentsChanged, totals: UsageTotals, url: str
) -> StatusReport:
    labels = {entry.id: entry.label for entry in catalog.workspaces}
    running = sorted((_build_agent(ref, labels) for ref in agents.agents), key=_order_agent)
    return StatusReport(
        url=url,
        server_version=welcome.server_version,
        workspaces=tuple(_build_workspace(entry) for entry in catalog.workspaces),
        agents=tuple(running),
        usage=UsageStatus(today=_spend(totals.total.today), lifetime=_spend(totals.total.lifetime)),
    )


def _build_workspace(entry: WorkspaceEntry) -> WorkspaceStatus:
    sessions = tuple(_build_session(summary) for summary in entry.sessions)
    return WorkspaceStatus(id=entry.id, label=entry.label, path=entry.path, sessions=sessions)


def _build_session(summary: SessionSummary) -> SessionStatus:
    wait = find_coder_wait(summary.activity)
    return SessionStatus(
        id=summary.id,
        name=summary.name,
        active=summary.active,
        state=summary.state,
        waiting_for_coder=wait is not None,
        coder_position=None if wait is None else wait.position,
        paused_until=summary.paused_until,
        paused_for=summary.paused_for,
        paused_runtime=summary.paused_runtime,
        paused_needs=summary.paused_needs,
    )


def _build_agent(ref: AgentRef, labels: dict[str, str]) -> AgentStatus:
    return AgentStatus(
        workspace=ref.workspace,
        workspace_label=labels.get(ref.workspace, ref.workspace),
        session=ref.session,
        agent_id=ref.agent_id,
        role=ref.role,
        task_id=ref.task_id,
    )


def _order_agent(agent: AgentStatus) -> tuple[str, str, str]:
    return agent.workspace_label, agent.role, agent.task_id


def _spend(usage: Usage) -> Spend:
    return Spend(tokens=usage.tokens, cost_usd=usage.cost_usd, credits=usage.credits)


def format_status_json(report: StatusReport) -> str:
    return report.model_dump_json(indent=2)


def format_status_text(report: StatusReport, zone: tzinfo | None = None) -> str:
    workspaces = [
        line for each in report.workspaces for line in _format_workspace_lines(each, zone)
    ]
    agents = [f"  {_format_agent_line(agent)}" for agent in report.agents]
    sections = [
        [f"orbit serve {report.server_version} at {report.url}"],
        _make_section("Workspaces", workspaces),
        _make_section("Agents", agents),
        _make_section("Usage", _format_usage_lines(report.usage)),
    ]
    return "\n\n".join("\n".join(lines) for lines in sections)


def _make_section(title: str, lines: list[str]) -> list[str]:
    return [title, *(lines or ["  none"])]


def _format_workspace_lines(workspace: WorkspaceStatus, zone: tzinfo | None) -> list[str]:
    heading = workspace.label if workspace.path is None else f"{workspace.label}  {workspace.path}"
    sessions = [f"    {_format_session_line(session, zone)}" for session in workspace.sessions]
    return [f"  {heading}", *(sessions or ["    no sessions"])]


def _format_session_line(session: SessionStatus, zone: tzinfo | None) -> str:
    notes = [session.name, *([ACTIVE_NOTE] if session.active else [])]
    notes.append(
        word_coder_wait(session.coder_position) if session.waiting_for_coder else session.state
    )
    paused = _pause_words(session, zone)
    return " · ".join([*notes, *([paused] if paused is not None else [])])


def _pause_words(session: SessionStatus, zone: tzinfo | None) -> str | None:
    if session.paused_for == PAUSED_FOR_HABITAT:
        return word_habitat_pause(session.paused_needs)
    if session.paused_until is None:
        return None
    return word_pause(session.paused_until, session.paused_for, session.paused_runtime, zone)


def _format_agent_line(agent: AgentStatus) -> str:
    return f"{agent.workspace_label} · {agent.role} · task {agent.task_id}"


def _format_usage_lines(usage: UsageStatus) -> list[str]:
    return [f"  today     {_spend_text(usage.today)}", f"  lifetime  {_spend_text(usage.lifetime)}"]


def _spend_text(spend: Spend) -> str:
    cost = word_cost(Usage(cost_usd=spend.cost_usd, credits=spend.credits))
    if spend.credits and not spend.tokens:
        return cost
    return f"{spend.tokens:,} tokens · {cost or NO_COST}"
