"""The agents pane."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

from orbit.protocol import (
    PLAN_TASK,
    STARTUP_TASK,
    AgentContainer,
    AgentExited,
    AgentReply,
    AgentRequest,
    AgentStarted,
    Event,
    ReviewStatus,
    RunningAgent,
    Snapshot,
    TurnFinished,
    TurnStarted,
    Usage,
)
from orbit.tui.view.usage import cost_text

NO_AGENTS_LABEL = "No agents running"

SHORT_ID = 12
"""How many characters of a container's id, and of its image's digest after its algorithm, a
row shows, as Podman's short ids do."""


@dataclass(frozen=True)
class AgentRow:
    """A running agent: which, in what role, on which task, and its unanswered orbit calls
    as ``(request_id, tool)`` pairs, oldest first, what its finished turns cost (``spent``), and
    the ``container`` its turn runs in, while one does."""

    agent_id: str
    role: str
    task_id: str
    open_requests: tuple[tuple[str, str], ...] = ()
    spent: Usage = field(default_factory=Usage)
    container: AgentContainer | None = None


def track_agents(rows: tuple[AgentRow, ...], event: Event) -> tuple[AgentRow, ...]:
    """The running agents after ``event``; a snapshot replaces them."""
    if isinstance(event, Snapshot):
        return tuple(_row(agent) for agent in event.agents)
    if isinstance(event, AgentRequest | AgentReply):
        return _track_requests(rows, event)
    if isinstance(event, TurnStarted | TurnFinished):
        return tuple(_track_turn(row, event) for row in rows)
    return _track_starts(rows, event)


def _track_turn(row: AgentRow, event: TurnStarted | TurnFinished) -> AgentRow:
    """``row`` with the turn ``event`` starts or ends, if it's ``row``'s agent's: one starting
    in the container it names, if any; one ending out of its container, with what it cost
    added."""
    if row.agent_id != event.agent_id:
        return row
    if isinstance(event, TurnStarted):
        return replace(row, container=event.container)
    spent = row.spent if event.usage is None else row.spent + event.usage
    return replace(row, spent=spent, container=None)


def _track_starts(rows: tuple[AgentRow, ...], event: Event) -> tuple[AgentRow, ...]:
    """``rows`` with the agent ``event`` starts added, unless it's there, or the one it exits
    removed."""
    if isinstance(event, AgentStarted) and not _shown(rows, event.agent_id):
        return (*rows, AgentRow(event.agent_id, event.role, event.task_id))
    if isinstance(event, AgentExited):
        return tuple(row for row in rows if row.agent_id != event.agent_id)
    return rows


def _shown(rows: tuple[AgentRow, ...], agent_id: str) -> bool:
    """Whether agent ``agent_id`` has a row in ``rows``."""
    return any(row.agent_id == agent_id for row in rows)


def _row(agent: RunningAgent) -> AgentRow:
    """``agent`` as a row, with its open requests and what it has cost so far."""
    requests = tuple((r.request_id, r.tool) for r in agent.open_requests)
    return AgentRow(
        agent.agent_id, agent.role, agent.task_id, requests, agent.spent, agent.container
    )


def _track_requests(
    rows: tuple[AgentRow, ...], event: AgentRequest | AgentReply
) -> tuple[AgentRow, ...]:
    """``rows`` with the request ``event`` makes opened, or the one it answers closed."""
    return tuple(_answer(row, event) for row in rows)


def _answer(row: AgentRow, event: AgentRequest | AgentReply) -> AgentRow:
    """``row`` with ``event``'s request opened, or the request it replies to closed, if
    ``event`` is from ``row``'s agent."""
    if row.agent_id != event.agent_id:
        return row
    if isinstance(event, AgentRequest):
        return _open(row, event)
    still_open = tuple(pair for pair in row.open_requests if pair[0] != event.request_id)
    return replace(row, open_requests=still_open)


def _open(row: AgentRow, event: AgentRequest) -> AgentRow:
    """``row`` with ``event``'s request opened, unless it's open already."""
    if any(pair[0] == event.request_id for pair in row.open_requests):
        return row
    opened = (*row.open_requests, (event.request_id, event.tool))
    return replace(row, open_requests=opened)


def word_container(container: AgentContainer) -> str:
    """How a row names ``container``: by the first :data:`SHORT_ID` characters of its id, and
    of its image's digest after its algorithm, ``container 0123456789ab from
    sha256:5a1ce0123456``."""
    algorithm, _, digest = container.digest.rpartition(":")
    short_digest = f"{algorithm}:{digest[:SHORT_ID]}" if algorithm else digest[:SHORT_ID]
    return f"container {container.container_id[:SHORT_ID]} from {short_digest}"


def agent_line(row: AgentRow) -> str:
    """``row`` as a line, naming its task by its id, then the container its turn runs in, if
    one does, ending with what its agent has cost so far once it has."""
    if row.task_id == STARTUP_TASK:
        task = "base commit"
    elif row.task_id == PLAN_TASK:
        task = "planning"
    else:
        task = f"task {row.task_id}"
    doing = f"waiting on {row.open_requests[0][1]}" if row.open_requests else "working"
    cost = cost_text(row.spent)
    container = () if row.container is None else (word_container(row.container),)
    return " · ".join(
        [f"{row.agent_id} {row.role}", task, doing, *container, *([cost] if cost else [])]
    )


def review_line(status: ReviewStatus | None) -> str:
    """Whether review is paused, for the agents pane; empty when there's no review."""
    if status is None:
        return ""
    if status.paused:
        return "review: paused"
    return "review: active" + (f" · {status.open_batches} open" if status.open_batches else "")


class AgentsView(Protocol):
    """What shows the agents running, a row each, and the review line, and what the user
    highlights there, as the widget keeps it."""

    @property
    def highlighted(self) -> int | None:
        """The row highlighted, if any."""
        ...

    def list_agents(self, rows: Sequence[tuple[str, str]]) -> None:
        """List ``rows``, each an agent's id and its line, or the empty row for none."""
        ...

    def show_review_line(self, line: str) -> None:
        """Show ``line``, saying whether review is paused."""
        ...

    def ask_to_cancel(self, agent_id: str) -> None:
        """Ask to cancel agent ``agent_id``'s work."""
        ...


class AgentsList:
    """The agents running, shown in ``view`` a row each by what each is doing, its task by its
    id, and whether review is paused; cancelling asks to cancel the highlighted agent's work."""

    def __init__(self, view: AgentsView) -> None:
        self._view = view
        self.rows: tuple[AgentRow, ...] = ()

    def show(self) -> None:
        """Show the rows, the empty row when no agents are running."""
        self._view.list_agents([(row.agent_id, agent_line(row)) for row in self.rows])

    def track(self, event: Event) -> None:
        """Follow the agents through ``event``, showing them again if they changed."""
        rows = track_agents(self.rows, event)
        if rows != self.rows:
            self.rows = rows
            self.show()

    def show_review(self, status: ReviewStatus | None) -> None:
        """Show whether review is paused, as ``status`` says."""
        self._view.show_review_line(review_line(status))

    def cancel(self) -> None:
        """Ask to cancel the highlighted agent's work, if an agent is highlighted."""
        highlighted = self._view.highlighted
        if highlighted is not None and highlighted < len(self.rows):
            self._view.ask_to_cancel(self.rows[highlighted].agent_id)
