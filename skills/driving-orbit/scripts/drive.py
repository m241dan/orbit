"""Drive the sessions of a running orbit serve from a terminal, as the web app does from a browser.

Exits with status 0 once done, 1 if orbit refused or can't be reached, 2 for wrong usage, 3 when
something waits for the owner or, for idle, still runs, and 4 when --minutes ran out."""

import argparse
import asyncio
import base64
import os
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import IntEnum
from functools import partial
from pathlib import Path
from typing import Any

from orbit import __version__
from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.finding import (
    FoundControlPlane,
    find_local_control_plane,
    find_named_control_plane,
)
from orbit.cli.joined import close_after, join_found
from orbit.cli.joining import ClientFiles
from orbit.headless.exchange import Channel, Greeting, Say, exchange, send_command, wait_for
from orbit.headless.exchange_progress import INTERRUPTED_EXIT, Failed, Item, pick_answer
from orbit.protocol import (
    PLANNER,
    STORAGE_FAILED,
    AcceptTask,
    ActivateSession,
    AgentStarted,
    ApprovalRequested,
    AssistantMessage,
    Attach,
    Attachment,
    AutoEnded,
    CancelTurn,
    Catalog,
    Command,
    DecideApproval,
    DecideToolCall,
    ErrorOccurred,
    Event,
    EventEnvelope,
    History,
    HistoryPage,
    MessageSent,
    NewSession,
    Notice,
    RunTasks,
    SendMessage,
    SessionStateChanged,
    SessionSummary,
    SetPlannerDepth,
    ShowTask,
    Snapshot,
    TaskChanged,
    TaskListChanged,
    TaskMerged,
    TaskShown,
    TaskState,
    ToolCallHeld,
    WorkspaceEntry,
    extract_title,
    with_state,
)
from orbit.protocol.attachments import find_media_type
from orbit.wording import strip_controls

GREETING = Greeting(f"orbit-drive {__version__}", "hello")
ANSWER_WAIT = timedelta(minutes=2)
FINISHED = frozenset({"completed", "cancelled"})
DEPTHS = ("technical", "behaviour", "product", "auto", "autonomous")


class Exit(IntEnum):
    DONE = 0
    FAILED = 1
    ATTENTION = 3
    TIME_UP = 4


@dataclass(frozen=True)
class Place:
    workspace: WorkspaceEntry
    session: SessionSummary


@dataclass(frozen=True)
class Run:
    """One command's run: its ``args``, the text or file given on ``stdin``, the ``channel`` to
    orbit, and ``say``, which prints a line."""

    args: argparse.Namespace
    stdin: bytes
    channel: Channel
    say: Say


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


def is_working(session: SessionSummary) -> bool:
    return session.state == "running" or bool(list_pauses(session))


def list_pauses(session: SessionSummary) -> tuple[str, ...]:
    until = session.paused_until
    words = (
        session.paused_for and f"paused for {session.paused_for}",
        until and f"paused until {until:%F %H:%M %Z}",
        session.paused_needs and f"waits for the habitat to gain {', '.join(session.paused_needs)}",
    )
    return tuple(word for word in words if word)


def word_session(session: SessionSummary) -> str:
    marks = (
        session.active and "open",
        session.state,
        *list_pauses(session),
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


def say_text(say: Say, text: str) -> None:
    for line in text.splitlines():
        say(strip_controls(line))


def tell_all(say: Say, teller: Teller, events: Iterable[EventEnvelope]) -> None:
    for envelope in events:
        for text in teller.tell(envelope.payload):
            say_text(say, text)


async def attach(channel: Channel, items: asyncio.Queue[Item], place: Place) -> Snapshot | Failed:
    where = Attach(workspace=place.workspace.id, session=place.session.id)
    await send_command(channel.connection, "attach", where)

    def pick(event: Event) -> Snapshot | Failed | None:
        if isinstance(event, Snapshot) and event.session.id == place.session.id:
            return event
        answer = pick_answer(event, "attach", lambda _: None)
        return answer if isinstance(answer, Failed) else None

    return await wait_for(items, pick)


async def ask_for[T: Event](
    channel: Channel, items: asyncio.Queue[Item], command: Command, kind: type[T]
) -> T | Failed:
    await send_command(channel.connection, "ask", command)

    def pick(event: Event) -> T | Failed | None:
        if isinstance(event, kind):
            return event
        answer = pick_answer(event, "ask", lambda _: None)
        return answer if isinstance(answer, Failed) else None

    return await wait_for(items, pick)


async def list_sessions(run: Run, catalog: Catalog, _: asyncio.Queue[Item]) -> Exit:
    for entry in catalog.workspaces:
        say_text(run.say, f"{entry.label} · {entry.id} · {entry.path or 'no path'}")
        for session in entry.sessions:
            say_text(run.say, f"  {word_session(session)}")
    return Exit.DONE


async def check_idle(run: Run, catalog: Catalog, _: asyncio.Queue[Item]) -> Exit:
    sessions = (session for entry in catalog.workspaces for session in entry.sessions)
    working = tuple(filter(is_working, sessions))
    for session in working:
        say_text(run.say, f"working: {word_session(session)}")
    run.say("Something still runs." if working else "Nothing runs.")
    return Exit.ATTENTION if working else Exit.DONE


async def check_sessions(run: Run, catalog: Catalog, items: asyncio.Queue[Item]) -> Exit:
    places = [Place(entry, session) for entry in catalog.workspaces for session in entry.sessions]
    opened = tuple([await attach(run.channel, items, place) for place in places])
    failed = tuple((p, o) for p, o in zip(places, opened, strict=True) if isinstance(o, Failed))
    for place, refusal in failed:
        say_text(run.say, f"{place.session.id} · {place.session.name}: {refusal.message}")
    failures = len(failed)
    run.say(f"{len(places) - failures} of {len(places)} sessions opened.")
    return Exit.FAILED if failures else Exit.DONE


def list_waiting(snapshot: Snapshot) -> tuple[str, ...]:
    halts = () if snapshot.storage_halt is None else (f"HALTED: {snapshot.storage_halt}",)
    calls = (word_held(call) for call in snapshot.tool_calls)
    return (*calls, *(word_held(asked) for asked in snapshot.approvals), *halts)


def count_tasks(tasks: Iterable[TaskState]) -> str:
    counts = Counter(task.status for task in tasks)
    return ", ".join(f"{count} {status}" for status, count in counts.items()) or "none"


def _list_state(snapshot: Snapshot) -> Iterator[str]:
    yield f"tasks: {count_tasks(snapshot.tasks)}"
    yield from (f"  {word_task(t)}" for t in snapshot.tasks if t.status not in FINISHED)
    yield from (f"running: {a.role} · task {a.task_id}" for a in snapshot.agents)
    yield f"planner depth: {snapshot.planner_depth_in_effect}"
    yield from list_waiting(snapshot)


async def show_session(run: Run, place: Place, items: asyncio.Queue[Item]) -> Exit | Failed:
    snapshot = await attach(run.channel, items, place)
    if isinstance(snapshot, Failed):
        return snapshot
    say_text(run.say, word_session(place.session))
    for text in _list_state(snapshot):
        say_text(run.say, text)
    return Exit.DONE


async def show_task(run: Run, place: Place, items: asyncio.Queue[Item]) -> Exit | Failed:
    asked = ShowTask(session=place.session.id, task=run.args.task)
    opened = await attach(run.channel, items, place)
    if isinstance(opened, Failed):
        return opened
    shown = await ask_for(run.channel, items, asked, TaskShown)
    if isinstance(shown, Failed):
        return shown
    say_text(run.say, f"{word_task(shown.task)}\n\n{shown.task.task.prompt}")
    say_text(run.say, shown.task.reason_detail)
    return Exit.DONE


async def show_log(run: Run, place: Place, items: asyncio.Queue[Item]) -> Exit | Failed:
    snapshot = await attach(run.channel, items, place)
    if isinstance(snapshot, Failed):
        return snapshot
    teller = Teller()
    if run.args.before is None:
        tell_all(run.say, teller, snapshot.transcript)
        return _say_older(run.say, snapshot.oldest_seq)
    asked = History(session=place.session.id, before_seq=run.args.before, limit=500)
    page = await ask_for(run.channel, items, asked, HistoryPage)
    if isinstance(page, Failed):
        return page
    tell_all(run.say, teller, page.events)
    return _say_older(run.say, page.oldest_seq if page.more else None)


def _say_older(say: Say, seq: int | None) -> Exit:
    say("This is the start." if seq is None or seq <= 1 else f"Older: log --before {seq}")
    return Exit.DONE


class Watcher:
    """Follows ``session`` as events come, saying each; ``working`` says whether it still works,
    and ``waiting`` whether something in it waits for the owner."""

    def __init__(self, session: SessionSummary, say: Say) -> None:
        self.session = session
        self.waiting = False
        self._say = say
        self._teller = Teller()

    @property
    def working(self) -> bool:
        return is_working(self.session)

    def open(self, snapshot: Snapshot) -> None:
        self._teller.learn(snapshot)
        waiting = list_waiting(snapshot)
        self.waiting = self.waiting or bool(waiting)
        for text in waiting:
            say_text(self._say, text)

    def take(self, event: Event) -> bool | None:
        """``True`` once the session starts or stops working or something waits for the owner."""
        before = (self.working, self.waiting)
        self._apply(event)
        return True if (self.working, self.waiting) != before else None

    def _apply(self, event: Event) -> None:
        match event:
            case Snapshot():
                self.open(event)
            case Catalog():
                self.session = find_listed(event, self.session)
            case SessionStateChanged():
                self.session = with_state(self.session, event)
            case _:
                self._tell(event)

    def _tell(self, event: Event) -> None:
        self.waiting = self.waiting or is_for_owner(event)
        for text in self._teller.tell(event):
            say_text(self._say, text)


def find_listed(catalog: Catalog, session: SessionSummary) -> SessionSummary:
    listed = {s.id: s for entry in catalog.workspaces for s in entry.sessions}
    return listed.get(session.id, session)


def is_for_owner(event: Event) -> bool:
    if isinstance(event, ErrorOccurred):
        return event.code == STORAGE_FAILED
    return isinstance(event, ToolCallHeld | ApprovalRequested)


async def watch_session(run: Run, place: Place, items: asyncio.Queue[Item]) -> Exit | Failed:
    """Follow the session until something waits for the owner, it has been idle for --quiet
    seconds, as auto pauses between phases, or --minutes pass."""
    opened = await attach(run.channel, items, place)
    if isinstance(opened, Failed):
        return opened
    watcher = Watcher(place.session, run.say)
    watcher.open(opened)
    clock = asyncio.get_running_loop().time
    end = clock() + run.args.minutes * 60
    while not watcher.waiting:
        left = end - clock()
        wait = left if watcher.working else min(left, run.args.quiet)
        try:
            async with asyncio.timeout(wait):
                moved = await wait_for(items, watcher.take)
        except TimeoutError:
            return _say_end(run.say, watcher, clock() >= end)
        if isinstance(moved, Failed):
            return moved
    return Exit.ATTENTION


def _say_end(say: Say, watcher: Watcher, late: bool) -> Exit:
    say_text(say, word_session(watcher.session))
    if late and watcher.working:
        say("Time is up and it still works; watch again.")
        return Exit.TIME_UP
    say("Idle.")
    return Exit.DONE


def build_message(run: Run) -> SendMessage:
    if run.args.attach is None:
        text = run.stdin.decode() if run.args.text == "-" else run.args.text
        return SendMessage(agent=run.args.to, text=text)
    name = run.args.attach
    content = base64.b64encode(run.stdin).decode()
    file = Attachment(name=name, media_type=find_media_type(name), content=content)
    return SendMessage(agent=run.args.to, text=run.args.text, attachments=(file,))


def build_decision(run: Run) -> Command:
    if run.args.what == "consultation":
        return DecideApproval(consultation=run.args.number, decision=run.args.decision)
    return DecideToolCall(call=run.args.number, decision=run.args.decision)


type Build = Callable[[Run, Place], Command]

BUILDS: dict[str, Build] = {
    "accept": lambda run, _: AcceptTask(task_id=run.args.task),
    "decide": lambda run, _: build_decision(run),
    "depth": lambda run, _: SetPlannerDepth(depth=run.args.depth),
    "new": lambda run, _: NewSession(name=run.args.name),
    "open": lambda _, place: ActivateSession(session=place.session.id),
    "run": lambda *_: RunTasks(),
    "send": lambda run, _: build_message(run),
    "stop": lambda run, _: CancelTurn(lane=run.args.lane),
}


async def act(run: Run, place: Place, items: asyncio.Queue[Item]) -> Exit | Failed:
    command = BUILDS[run.args.command](run, place)
    opened = await attach(run.channel, items, place)
    if isinstance(opened, Failed):
        return opened
    await send_command(run.channel.connection, "act", command)
    accepted = await wait_for(items, partial(pick_answer, command_id="act", answer=lambda a: a))
    if isinstance(accepted, Failed):
        return accepted
    say_text(run.say, f"{run.args.command}: {accepted.disposition}, in {place.workspace.label}.")
    return Exit.DONE


EVERYWHERE = {"sessions": list_sessions, "idle": check_idle, "check": check_sessions}

IN_SESSION = {"show": show_session, "task": show_task, "log": show_log, "watch": watch_session}


async def drive(run: Run) -> Exit | Failed:
    async def ask(catalog: Catalog, items: asyncio.Queue[Item]) -> Exit | Failed:
        name = run.args.command
        if name in EVERYWHERE:
            return await EVERYWHERE[name](run, catalog, items)
        place = find_place(catalog, run.args.workspace, run.args.session)
        if isinstance(place, Failed):
            return place
        return await IN_SESSION.get(name, act)(run, place, items)

    limit = None if run.args.command == "watch" else ANSWER_WAIT.total_seconds()
    try:
        async with asyncio.timeout(limit):
            return await exchange(run.channel, ask)
    except TimeoutError:
        return Failed("Orbit didn't answer in time.")


def add_everywhere(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    commands.add_parser("sessions", help="list the workspaces served and their sessions")
    commands.add_parser("idle", help="whether nothing runs anywhere, planners included")
    commands.add_parser("check", help="open every session read-only, as after a redeploy")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="drive", description=__doc__)
    parser.add_argument("--connect", help="the control plane's ws:// or wss:// URL")
    parser.add_argument("--remote", help="a control plane named in your config.toml")
    for name in ("token-file", "ca", "cert", "key", "config-dir", "state-dir"):
        parser.add_argument(f"--{name}", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    add_everywhere(commands)

    def add(name: str, described: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=described)
        command.add_argument("workspace", help="its label, id or path")
        command.add_argument(
            "--session", help="its id or name; the workspace's open one unless given"
        )
        return command

    add("show", "a session's tasks, agents and what waits for the owner")
    add("task", "one task whole").add_argument("task")
    add("log", "what was said and done").add_argument("--before", type=int, metavar="SEQ")
    watch = add("watch", "follow a session until it's idle or something waits for the owner")
    watch.add_argument("--minutes", type=float, default=60)
    watch.add_argument("--quiet", type=float, default=60, metavar="SECONDS")
    send = add("send", "message a conversational agent, the planner unless --to says")
    send.add_argument("text", help="the message, or - to read it from standard input")
    send.add_argument("--attach", metavar="NAME", help="send standard input as a file named NAME")
    send.add_argument("--to", default=PLANNER, metavar="AGENT")
    add("new", "start a new session and open it").add_argument("name")
    add("open", "make the session --session names the open one")
    add("depth", "how the planner asks").add_argument("depth", choices=DEPTHS)
    add("accept", "make a draft task real").add_argument("task")
    add("run", "run the task list")
    add("stop", "stop the work in a lane").add_argument("--lane", default="work")
    decide = add("decide", "give the owner's answer to what waits")
    decide.add_argument("what", choices=("tool-call", "consultation"))
    decide.add_argument("number", type=int)
    decide.add_argument("decision", choices=("allow", "allow_hour", "deny"))
    return parser


USAGE_PROBLEMS: tuple[tuple[dict[str, Any], str], ...] = (
    ({"command": "send", "text": "-", "attached": True}, "--attach takes standard input, not -."),
    ({"command": "open", "session": None}, "open needs --session."),
    ({"what": "tool-call", "decision": "allow_hour"}, "a tool-call is answered allow or deny."),
)


def find_usage_problem(args: argparse.Namespace) -> str | None:
    given = {**vars(args), "attached": getattr(args, "attach", None) is not None}
    problems = (said for wrong, said in USAGE_PROBLEMS if wrong.items() <= given.items())
    return next(problems, None)


def read_stdin(args: argparse.Namespace) -> bytes:
    takes = args.command == "send" and (args.attach is not None or args.text == "-")
    return sys.stdin.buffer.read() if takes else b""


def find_orbit(args: argparse.Namespace, config_dir: Path) -> FoundControlPlane | None:
    given = ClientFiles(args.token_file, args.ca, args.cert, args.key)
    named = find_named_control_plane(args.connect, args.remote, config_dir, given)
    if named is not None:
        return FoundControlPlane(named.url, named.files)
    return find_local_control_plane(
        resolve_state_dir(args.state_dir, os.environ), config_dir, given
    )


def print_line(line: str) -> None:
    print(line, flush=True)


def main(argv: Sequence[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    problem = find_usage_problem(args)
    if problem is not None:
        parser.error(problem)
    config_dir = resolve_config_dir(args.config_dir, os.environ)
    found = find_orbit(args, config_dir)
    if found is None:
        print("No orbit serve is running here; start one, or give --connect.", file=sys.stderr)
        return Exit.FAILED
    client = join_found(found, config_dir)
    run = Run(args, read_stdin(args), Channel(client, client, GREETING), print_line)
    try:
        outcome = asyncio.run(close_after(client, drive(run)))
    except KeyboardInterrupt:
        return INTERRUPTED_EXIT
    if isinstance(outcome, Failed):
        print(strip_controls(outcome.message), file=sys.stderr)
        return Exit.FAILED
    return outcome


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
