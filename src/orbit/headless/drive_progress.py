from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from datetime import tzinfo
from enum import IntEnum
from typing import Any

from orbit.protocol import (
    ENDED_FOR_GOOD_STATUSES,
    PAUSED_FOR_HABITAT,
    PLANNER,
    AgentStarted,
    ApprovalRequested,
    AssistantMessage,
    AutoEnded,
    ErrorOccurred,
    Event,
    MessageSent,
    Notice,
    SessionSummary,
    Snapshot,
    TaskChanged,
    TaskListChanged,
    TaskMerged,
    TaskState,
    ToolCallHeld,
    extract_title,
)
from orbit.protocol.habitats import word_habitat_pause
from orbit.protocol.status_words import word_pause


class Exit(IntEnum):
    DONE = 0
    FAILED = 1
    ATTENTION = 3
    TIME_UP = 4


def is_paused(session: SessionSummary) -> bool:
    return session.paused_for is not None or session.paused_until is not None


def is_working(session: SessionSummary) -> bool:
    return session.state == "running" or is_paused(session)


def word_session_pause(session: SessionSummary, zone: tzinfo | None = None) -> str | None:
    if session.paused_for == PAUSED_FOR_HABITAT:
        return word_habitat_pause(session.paused_needs)
    if session.paused_until is None:
        return None
    return word_pause(session.paused_until, session.paused_for, session.paused_runtime, zone)


def word_session(session: SessionSummary, zone: tzinfo | None = None) -> str:
    marks = (
        session.active and "open",
        session.state,
        word_session_pause(session, zone),
        session.unreadable and f"unreadable: {session.unreadable}",
    )
    return " · ".join((session.id, session.name, *(mark for mark in marks if mark)))


def word_task(task: TaskState) -> str:
    reason = f" ({task.reason})" if task.reason else ""
    return f"task {task.id} {task.status}{reason}: {extract_title(task.task.prompt)}"


def word_held(event: ToolCallHeld | ApprovalRequested) -> str:
    if isinstance(event, ToolCallHeld):
        asked = f"{event.role} wants {event.server}'s {event.tool} with {event.arguments}"
        return f"WAITS FOR THE OWNER tool-call {event.call}: {asked}"
    asked = f"{event.asker} asks {event.consultant}: {event.title}"
    return f"WAITS FOR THE OWNER consultation {event.consultation}: {asked}"


def _word_sent(event: MessageSent) -> str:
    return f"to {event.agent}: {event.text}" + "".join(f" [{f.name}]" for f in event.attachments)


def _word_merged(event: TaskMerged) -> str:
    return f"task {event.task_id} {event.result} {event.commit} {event.detail}".rstrip()


WORDS: dict[type[Event], Callable[[Any], str]] = {
    ApprovalRequested: word_held,
    AutoEnded: lambda event: f"auto ended, {event.outcome}: {event.summary}",
    ErrorOccurred: lambda event: f"error {event.code}: {event.message}",
    MessageSent: _word_sent,
    Notice: lambda event: f"notice: {event.message}",
    TaskMerged: _word_merged,
    ToolCallHeld: word_held,
}


def word_event(event: Event) -> tuple[str, ...]:
    word = WORDS.get(type(event))
    return () if word is None else (word(event),)


class Teller:
    """Words events as lines, remembering each agent's role and each task's status, so a task is
    told only as its status changes."""

    def __init__(self) -> None:
        self._roles: dict[str, str] = {}
        self._statuses: dict[str, str] = {}

    def learn(self, snapshot: Snapshot) -> None:
        self._roles.update({agent.agent_id: agent.role for agent in snapshot.agents})
        self._statuses.update({task.id: task.status for task in snapshot.tasks})

    def tell(self, event: Event) -> tuple[str, ...]:
        match event:
            case AgentStarted(agent_id=agent_id, role=role):
                self._roles[agent_id] = role
                return ()
            case TaskChanged(task=task):
                return self._tell_tasks((task,))
            case TaskListChanged(changed=changed):
                return self._tell_tasks(changed)
            case AssistantMessage(agent_id=agent_id, text=text):
                return (self._word_message(agent_id, text),)
            case _:
                return word_event(event)

    def _tell_tasks(self, tasks: Iterable[TaskState]) -> tuple[str, ...]:
        told = tuple(task for task in tasks if self._statuses.get(task.id) != task.status)
        self._statuses.update({task.id: task.status for task in told})
        return tuple(word_task(task) for task in told)

    def _word_message(self, agent_id: str | None, text: str) -> str:
        role = self._roles.get(agent_id or "", agent_id or "agent")
        return f"{role}: {text if role == PLANNER else extract_title(text)}"


def list_waiting(snapshot: Snapshot) -> tuple[str, ...]:
    halts = () if snapshot.storage_halt is None else (f"HALTED: {snapshot.storage_halt}",)
    calls = (word_held(call) for call in snapshot.tool_calls)
    return (*calls, *(word_held(asked) for asked in snapshot.approvals), *halts)


def count_tasks(tasks: Iterable[TaskState]) -> str:
    counts = Counter(task.status for task in tasks)
    return ", ".join(f"{count} {status}" for status, count in counts.items()) or "none"


def list_state(snapshot: Snapshot) -> Iterator[str]:
    yield f"tasks: {count_tasks(snapshot.tasks)}"
    unfinished = (t for t in snapshot.tasks if t.status not in ENDED_FOR_GOOD_STATUSES)
    yield from (f"  {word_task(t)}" for t in unfinished)
    yield from (f"running: {a.role} · task {a.task_id}" for a in snapshot.agents)
    yield f"planner depth: {snapshot.planner_depth_in_effect}"
    yield from list_waiting(snapshot)
