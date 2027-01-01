from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import tzinfo
from enum import IntEnum
from itertools import accumulate
from typing import Any, Literal

from orbit.headless.exchange_progress import Failed
from orbit.protocol import (
    ENDED_FOR_GOOD_STATUSES,
    PLANNER,
    STORAGE_FAILED,
    AgentStarted,
    ApprovalRequested,
    AssistantMessage,
    AutoEnded,
    Catalog,
    ErrorOccurred,
    Event,
    MessageSent,
    Notice,
    ScenarioChanged,
    SessionStateChanged,
    SessionSummary,
    Snapshot,
    TaskChanged,
    TaskListChanged,
    TaskMerged,
    TaskState,
    ToolCallHeld,
    WorkspaceEntry,
    extract_title,
    with_state,
)
from orbit.protocol.commands import MAX_SCENARIO_ANSWER_CHARACTERS
from orbit.protocol.scenarios import is_waiting_for_approval
from orbit.protocol.status_words import word_session_pause


class Exit(IntEnum):
    DONE = 0
    FAILED = 1
    ATTENTION = 3
    TIME_UP = 4


type Ending = Literal["time up", "quiet"]


@dataclass(frozen=True)
class Place:
    workspace: WorkspaceEntry
    session: SessionSummary


@dataclass(frozen=True)
class Verdict:
    exit: Exit
    line: str


def find_place(catalog: Catalog, workspace: str, session: str | None) -> Place | Failed:
    entries = [w for w in catalog.workspaces if workspace in (w.id, w.label, w.path)]
    if len(entries) != 1:
        served = ", ".join([f"{w.label} ({w.id})" for w in catalog.workspaces])
        return Failed(f"{len(entries)} workspaces match {workspace}. Served: {served or 'none'}.")
    return find_session(entries[0], session)


def find_session(entry: WorkspaceEntry, session: str | None) -> Place | Failed:
    found = [summary for summary in entry.sessions if _is_session(summary, session)]
    if len(found) == 1:
        return Place(entry, found[0])
    wanted = "open" if session is None else session
    return Failed(f"{len(found)} sessions match {wanted}; give its id, as sessions lists it.")


def _is_session(summary: SessionSummary, wanted: str | None) -> bool:
    return summary.active if wanted is None else wanted in (summary.id, summary.name)


def find_listed(catalog: Catalog, session: SessionSummary) -> SessionSummary:
    listed = {s.id: s for entry in catalog.workspaces for s in entry.sessions}
    return listed.get(session.id, session)


def is_paused(session: SessionSummary) -> bool:
    return session.paused_for is not None or session.paused_until is not None


def is_working(session: SessionSummary) -> bool:
    return session.state == "running" or is_paused(session)


def word_session(session: SessionSummary, zone: tzinfo | None = None) -> str:
    marks = (
        session.active and "open",
        session.state,
        word_session_pause(
            session.paused_until,
            session.paused_for,
            session.paused_runtime,
            session.paused_needs,
            zone,
        ),
        session.unreadable and f"unreadable: {session.unreadable}",
    )
    return " · ".join((session.id, session.name, *(mark for mark in marks if mark)))


def decide_end(ending: Ending, session: SessionSummary) -> Verdict:
    if ending == "time up" and is_working(session):
        return Verdict(Exit.TIME_UP, "Time is up and it still works; watch again.")
    return Verdict(Exit.DONE, "Idle.")


def list_working(catalog: Catalog) -> tuple[SessionSummary, ...]:
    sessions = (session for entry in catalog.workspaces for session in entry.sessions)
    return tuple(filter(is_working, sessions))


def decide_idle(working: Sequence[SessionSummary]) -> Verdict:
    if working:
        return Verdict(Exit.ATTENTION, "Something still runs.")
    return Verdict(Exit.DONE, "Nothing runs.")


def decide_opened(total: int, failures: int) -> Verdict:
    line = f"{total - failures} of {total} sessions opened."
    return Verdict(Exit.FAILED if failures else Exit.DONE, line)


def word_older(seq: int | None) -> str:
    return "This is the start." if seq is None or seq <= 1 else f"Older: log --before {seq}"


SCENARIO_ANSWER = "A scenario's title can only be approved: answer allow."
USAGE_PROBLEMS: tuple[tuple[Mapping[str, object], str], ...] = (
    ({"command": "send", "text": "-", "attached": True}, "--attach takes standard input, not -."),
    ({"command": "open", "session": None}, "open needs --session."),
    ({"what": "tool-call", "decision": "allow_hour"}, "a tool-call is answered allow or deny."),
    ({"what": "tool-call", "standing": True}, "--standing approves a scenario, not a tool-call."),
    (
        {"what": "consultation", "standing": True},
        "--standing approves a scenario, not a consultation.",
    ),
)


def find_usage_problem(args: Mapping[str, object]) -> str | None:
    given = {**args, "attached": args.get("attach") is not None}
    problems = (said for wrong, said in USAGE_PROBLEMS if wrong.items() <= given.items())
    return next(problems, None)


def check_answer(what: str, decision: str) -> Failed | None:
    if what == "scenario" and decision != "allow":
        return Failed(SCENARIO_ANSWER)
    return None


def check_number(what: str, number: int) -> Failed | None:
    return None if number >= 1 else Failed(f"There is no {what} {number}: they count from 1.")


def check_scenario_answer(scenario: int, answer: str) -> Failed | None:
    if 1 <= len(answer) <= MAX_SCENARIO_ANSWER_CHARACTERS:
        return check_number("scenario", scenario)
    return Failed(
        f"An answer holds 1 to {MAX_SCENARIO_ANSWER_CHARACTERS} characters, not {len(answer)}."
    )


def word_task(task: TaskState) -> str:
    reason = f" ({task.reason})" if task.reason else ""
    return f"task {task.id} {task.status}{reason}: {extract_title(task.task.prompt)}"


def is_for_owner(event: Event, drafts: frozenset[int]) -> bool:
    if isinstance(event, ErrorOccurred):
        return event.code == STORAGE_FAILED
    if isinstance(event, ScenarioChanged):
        asks = event.question is not None
        return asks or (is_waiting_scenario(event) and event.scenario_id not in drafts)
    return isinstance(event, ToolCallHeld | ApprovalRequested)


def is_waiting_scenario(scenario: ScenarioChanged) -> bool:
    return is_waiting_for_approval(scenario.approval, scenario.status)


def word_held(event: ToolCallHeld | ApprovalRequested) -> str:
    if isinstance(event, ToolCallHeld):
        asked = f"{event.role} wants {event.server}'s {event.tool} with {event.arguments}"
        return f"WAITS FOR THE OWNER tool-call {event.call}: {asked}"
    asked = f"{event.asker} asks {event.consultant}: {event.title}"
    return f"WAITS FOR THE OWNER consultation {event.consultation}: {asked}"


def word_scenario_waiting(scenario: ScenarioChanged) -> str:
    return (
        f'WAITS FOR THE OWNER scenario {scenario.scenario_id}: approve the title "{scenario.title}"'
    )


def word_scenario_question(scenario: ScenarioChanged, question: str) -> str:
    return f'WAITS FOR THE OWNER scenario {scenario.scenario_id}: answer "{question}"'


def word_scenario(scenario: ScenarioChanged) -> str:
    if scenario.question is not None:
        return word_scenario_question(scenario, scenario.question)
    if is_waiting_scenario(scenario):
        return word_scenario_waiting(scenario)
    state = f"{scenario.approval}, {scenario.status}"
    return f'scenario {scenario.scenario_id} {state}: "{scenario.title}"'


def _word_sent(event: MessageSent) -> str:
    return f"to {event.agent}: {event.text}" + "".join(f" [{f.name}]" for f in event.attachments)


def _word_merged(event: TaskMerged) -> str:
    return f"task {event.task_id} {event.result} {event.commit} {event.detail}".rstrip()


def _word_auto_ended(event: AutoEnded) -> str:
    said = event.summary if event.reason is None else event.reason
    return f"auto ended, {event.outcome}: {said}"


WORDS: dict[type[Event], Callable[[Any], str]] = {
    ApprovalRequested: word_held,
    AutoEnded: _word_auto_ended,
    ErrorOccurred: lambda event: f"error {event.code}: {event.message}",
    MessageSent: _word_sent,
    Notice: lambda event: f"notice: {event.message}",
    ScenarioChanged: word_scenario,
    TaskMerged: _word_merged,
    ToolCallHeld: word_held,
}


def word_event(event: Event) -> tuple[str, ...]:
    word = WORDS.get(type(event))
    return () if word is None else (word(event),)


@dataclass(frozen=True)
class Teller:
    """Words events as lines, remembering each agent's role in ``roles``, each task's status
    in ``statuses``, so a task is told only as its status changes, and in ``drafts`` the ids of
    the scenarios seen waiting for their title's approval."""

    roles: Mapping[str, str] = field(default_factory=dict)
    statuses: Mapping[str, str] = field(default_factory=dict)
    drafts: frozenset[int] = frozenset()

    def learn(self, snapshot: Snapshot) -> Teller:
        roles = {**self.roles, **{agent.agent_id: agent.role for agent in snapshot.agents}}
        statuses = {**self.statuses, **{task.id: task.status for task in snapshot.tasks}}
        waiting = {s.scenario_id for s in snapshot.scenarios if is_waiting_scenario(s)}
        return Teller(roles, statuses, self.drafts | waiting)

    def tell(self, event: Event) -> Told:
        match event:
            case AgentStarted(agent_id=agent_id, role=role):
                return replace(self, roles={**self.roles, agent_id: role}), ()
            case TaskChanged(task=task):
                return self._tell_tasks((task,))
            case TaskListChanged(changed=changed):
                return self._tell_tasks(changed)
            case AssistantMessage(agent_id=agent_id, text=text):
                return self, (self._word_message(agent_id, text),)
            case _:
                return self._note(event), word_event(event)

    def _tell_tasks(self, tasks: Iterable[TaskState]) -> Told:
        told = tuple(task for task in tasks if self.statuses.get(task.id) != task.status)
        statuses = {**self.statuses, **{task.id: task.status for task in told}}
        return replace(self, statuses=statuses), tuple(word_task(task) for task in told)

    def _note(self, event: Event) -> Teller:
        if not isinstance(event, ScenarioChanged):
            return self
        if is_waiting_scenario(event):
            return replace(self, drafts=self.drafts | {event.scenario_id})
        return replace(self, drafts=self.drafts - {event.scenario_id})

    def _word_message(self, agent_id: str | None, text: str) -> str:
        role = self.roles.get(agent_id or "", agent_id or "agent")
        return f"{role}: {text if role == PLANNER else extract_title(text)}"


type Told = tuple[Teller, tuple[str, ...]]


def tell_all(teller: Teller, events: Iterable[Event]) -> tuple[str, ...]:
    start: Told = (teller, ())
    steps = accumulate(events, lambda told, event: told[0].tell(event), initial=start)
    return tuple(line for _, lines in steps for line in lines)


def list_waiting(snapshot: Snapshot) -> tuple[str, ...]:
    halts = () if snapshot.storage_halt is None else (f"HALTED: {snapshot.storage_halt}",)
    calls = (word_held(call) for call in snapshot.tool_calls)
    asked = (word_held(asked) for asked in snapshot.approvals)
    return (*calls, *asked, *_list_scenarios_waiting(snapshot.scenarios), *halts)


def _list_scenarios_waiting(scenarios: Sequence[ScenarioChanged]) -> tuple[str, ...]:
    titles = (word_scenario_waiting(s) for s in scenarios if is_waiting_scenario(s))
    questions = (word_scenario_question(s, s.question) for s in scenarios if s.question is not None)
    return (*titles, *questions)


def is_holding_work(snapshot: Snapshot) -> bool:
    return bool(snapshot.tool_calls or snapshot.approvals or snapshot.storage_halt is not None)


def word_task_counts(tasks: Iterable[TaskState]) -> str:
    counts = Counter(task.status for task in tasks)
    return ", ".join(f"{count} {status}" for status, count in counts.items()) or "none"


def list_state(snapshot: Snapshot) -> Iterator[str]:
    yield f"tasks: {word_task_counts(snapshot.tasks)}"
    unfinished = (t for t in snapshot.tasks if t.status not in ENDED_FOR_GOOD_STATUSES)
    yield from (f"  {word_task(t)}" for t in unfinished)
    yield from (f"running: {a.role} · task {a.task_id}" for a in snapshot.agents)
    yield f"planner depth: {snapshot.planner_depth_in_effect}"
    yield from list_waiting(snapshot)


type Move = Literal["moved", "still"]
type Waiting = Literal["waiting", "unattended"]


@dataclass(frozen=True)
class Watch:
    """A session followed as events come: ``session`` as last heard, ``waiting`` whether
    something in it has waited for the owner, which stays once it has, and the ``teller`` that
    words its events. A scenario's title waits for the owner only as it newly asks for approval:
    drafts a snapshot already holds, and later changes to a known draft, leave ``waiting``."""

    session: SessionSummary
    waiting: Waiting = "unattended"
    teller: Teller = field(default_factory=Teller)

    @property
    def working(self) -> bool:
        return is_working(self.session)


@dataclass(frozen=True)
class WatchStep:
    """The ``watch`` an event leaves, the ``lines`` it says, and whether it ``move``d: the
    session started or stopped working, or something began to wait for the owner."""

    watch: Watch
    lines: tuple[str, ...]
    move: Move


def step_watch(watch: Watch, event: Event) -> WatchStep:
    after, lines = advance_watch(watch, event)
    moved = (after.working, after.waiting) != (watch.working, watch.waiting)
    return WatchStep(after, lines, "moved" if moved else "still")


def advance_watch(watch: Watch, event: Event) -> tuple[Watch, tuple[str, ...]]:
    match event:
        case Snapshot():
            return learn_snapshot(watch, event)
        case Catalog():
            return replace(watch, session=find_listed(event, watch.session)), ()
        case SessionStateChanged():
            return replace(watch, session=with_state(watch.session, event)), ()
        case _:
            teller, lines = watch.teller.tell(event)
            waiting = "waiting" if is_for_owner(event, watch.teller.drafts) else watch.waiting
            return replace(watch, waiting=waiting, teller=teller), lines


def learn_snapshot(watch: Watch, snapshot: Snapshot) -> tuple[Watch, tuple[str, ...]]:
    lines = list_waiting(snapshot)
    waiting = "waiting" if is_holding_work(snapshot) else watch.waiting
    return replace(watch, waiting=waiting, teller=watch.teller.learn(snapshot)), lines
