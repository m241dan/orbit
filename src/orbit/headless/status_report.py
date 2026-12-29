from datetime import datetime, timedelta, tzinfo
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from orbit.protocol import (
    BACKGROUND_BROKEN,
    BACKGROUND_CANCELLED,
    BACKGROUND_FINISHED,
    BACKGROUND_NOT_IN_USE,
    BACKGROUND_NOT_READY,
    BACKGROUND_RESTING,
    BACKGROUND_WAITING,
    AgentRef,
    AgentsChanged,
    BackgroundSetEntry,
    BackgroundSetState,
    BackgroundSettings,
    Catalog,
    PauseReason,
    SessionState,
    SessionSummary,
    Usage,
    UsageTotals,
    Welcome,
    WorkspaceEntry,
)
from orbit.protocol.status_words import (
    ACTIVE_NOTE,
    NO_COST,
    find_coder_wait,
    word_coder_wait,
    word_cost,
    word_session_pause,
)

BACKGROUND_STATE_WORDS: dict[BackgroundSetState, str] = {
    BACKGROUND_WAITING: "waiting for a place",
    BACKGROUND_NOT_IN_USE: "not in use",
    BACKGROUND_FINISHED: "finished at this commit",
    BACKGROUND_BROKEN: "broken at this commit",
    BACKGROUND_CANCELLED: "cancelled at this commit",
    BACKGROUND_NOT_READY: "workspace not ready",
    BACKGROUND_RESTING: "between rounds",
}
BACKGROUND_TURNED_OFF = "Background tests are turned off for this Orbit."
MINUTE = timedelta(minutes=1)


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


class BackgroundSetStatus(_Report):
    name: str
    switch: Literal["on", "off"]
    state: BackgroundSetState
    asked_until: AwareDatetime | None


class WorkspaceStatus(_Report):
    id: str
    label: str
    path: str | None
    sessions: tuple[SessionStatus, ...]
    background_sets: tuple[BackgroundSetStatus, ...] = ()


class BackgroundStatus(_Report):
    enabled: bool
    max_at_once: int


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
    background: BackgroundStatus | None = None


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
        background=_build_background(catalog.background),
    )


def _build_workspace(entry: WorkspaceEntry) -> WorkspaceStatus:
    return WorkspaceStatus(
        id=entry.id,
        label=entry.label,
        path=entry.path,
        sessions=tuple(_build_session(summary) for summary in entry.sessions),
        background_sets=tuple(_build_background_set(each) for each in entry.background_sets),
    )


def _build_background_set(entry: BackgroundSetEntry) -> BackgroundSetStatus:
    return BackgroundSetStatus(
        name=entry.name, switch=entry.switch, state=entry.state, asked_until=entry.asked_until
    )


def _build_background(settings: BackgroundSettings | None) -> BackgroundStatus | None:
    if settings is None:
        return None
    return BackgroundStatus(enabled=settings.enabled, max_at_once=settings.max_at_once)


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


def format_status_text(
    report: StatusReport, zone: tzinfo | None = None, now: datetime | None = None
) -> str:
    workspaces = [
        line for each in report.workspaces for line in _format_workspace_lines(each, zone)
    ]
    agents = [f"  {_format_agent_line(agent)}" for agent in report.agents]
    background = _format_background_section(report, now)
    sections = [
        [f"orbit serve {report.server_version} at {report.url}"],
        _make_section("Workspaces", workspaces),
        _make_section("Agents", agents),
        *([background] if background is not None else []),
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
    paused = word_session_pause(
        session.paused_until,
        session.paused_for,
        session.paused_runtime,
        session.paused_needs,
        zone,
    )
    return " · ".join([*notes, *([paused] if paused is not None else [])])


def _format_agent_line(agent: AgentStatus) -> str:
    return f"{agent.workspace_label} · {agent.role} · task {agent.task_id}"


def _format_background_section(report: StatusReport, now: datetime | None) -> list[str] | None:
    background = report.background
    if background is None:
        return None
    if not background.enabled:
        return ["Background tests", f"  {BACKGROUND_TURNED_OFF}"]
    sets = [line for each in report.workspaces for line in _format_background_workspace(each, now)]
    return [
        "Background tests",
        f"  {word_background_limit(background.max_at_once)}",
        *(sets or ["  none"]),
    ]


def word_background_limit(max_at_once: int) -> str:
    return f"At most {max_at_once} at once." if max_at_once else "Any number at once."


def _format_background_workspace(workspace: WorkspaceStatus, now: datetime | None) -> list[str]:
    if not workspace.background_sets:
        return []
    sets = [f"    {_format_background_set(each, now)}" for each in workspace.background_sets]
    return [f"  {workspace.label}", *sets]


def _format_background_set(background_set: BackgroundSetStatus, now: datetime | None) -> str:
    until = background_set.asked_until
    left = [] if until is None or now is None else [word_time_left(until - now)]
    state = word_background_state(background_set.state)
    return " · ".join([background_set.name, background_set.switch, state, *left])


def word_background_state(state: BackgroundSetState) -> str:
    return BACKGROUND_STATE_WORDS.get(state, state)


def word_time_left(left: timedelta) -> str:
    hours, minutes = divmod(max(left // MINUTE, 0), 60)
    words = [
        *([f"{hours} h"] if hours else []),
        *([f"{minutes} min"] if minutes or not hours else []),
    ]
    return f"{' '.join(words)} left"


def _format_usage_lines(usage: UsageStatus) -> list[str]:
    return [f"  today     {_spend_text(usage.today)}", f"  lifetime  {_spend_text(usage.lifetime)}"]


def _spend_text(spend: Spend) -> str:
    cost = word_cost(Usage(cost_usd=spend.cost_usd, credits=spend.credits))
    if spend.credits and not spend.tokens:
        return cost
    return f"{spend.tokens:,} tokens · {cost or NO_COST}"
