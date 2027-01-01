"""Drive the sessions of a running orbit serve from a terminal, as the web app does from a browser.

Exits with status 0 once done, 1 if orbit refused or can't be reached, 2 for wrong usage, 3 when
something waits for the owner or, for idle, still runs, and 4 when --minutes ran out."""

import argparse
import asyncio
import base64
import os
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Literal

from orbit import __version__
from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.finding import (
    FoundControlPlane,
    find_local_control_plane,
    find_named_control_plane,
)
from orbit.cli.joined import close_after, join_found
from orbit.cli.joining import ClientFiles
from orbit.headless.drive_progress import (
    Ending,
    Exit,
    Place,
    Teller,
    Watch,
    check_answer,
    check_number,
    check_scenario_answer,
    decide_end,
    decide_idle,
    decide_opened,
    find_place,
    find_usage_problem,
    list_state,
    list_working,
    step_watch,
    tell_all,
    word_older,
    word_session,
    word_task,
)
from orbit.headless.exchange import Channel, Greeting, Say, exchange, send_command, wait_for
from orbit.headless.exchange_progress import (
    INTERRUPTED_EXIT,
    Failed,
    Item,
    pick_answer,
    pick_refusal,
)
from orbit.protocol import (
    PLANNER,
    AcceptTask,
    ActivateSession,
    AnswerScenario,
    ApproveScenarios,
    Attach,
    Attachment,
    CancelTurn,
    Catalog,
    Command,
    DecideApproval,
    DecideToolCall,
    Event,
    History,
    HistoryPage,
    NewSession,
    RemoveTask,
    RetireScenarios,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
    ShowTask,
    Snapshot,
    TaskShown,
)
from orbit.protocol.attachments import find_media_type
from orbit.wording import strip_controls

GREETING = Greeting(f"orbit-drive {__version__}", "hello")
ANSWER_WAIT = timedelta(minutes=2)
DEPTHS = ("technical", "behaviour", "product", "auto", "autonomous")


@dataclass(frozen=True)
class Run:
    """One command's run: its ``args``, the text or file given on ``stdin``, the ``channel`` to
    orbit, and ``say``, which prints a line."""

    args: argparse.Namespace
    stdin: bytes
    channel: Channel
    say: Say


def say_text(say: Say, text: str) -> None:
    for line in text.splitlines():
        say(strip_controls(line))


def say_lines(say: Say, texts: Iterable[str]) -> None:
    for text in texts:
        say_text(say, text)


async def attach(channel: Channel, items: asyncio.Queue[Item], place: Place) -> Snapshot | Failed:
    where = Attach(workspace=place.workspace.id, session=place.session.id)
    await send_command(channel.connection, "attach", where)

    def pick(event: Event) -> Snapshot | Failed | None:
        if isinstance(event, Snapshot) and event.session.id == place.session.id:
            return event
        return pick_refusal(event, "attach")

    return await wait_for(items, pick)


async def ask_for[T: Event](
    channel: Channel, items: asyncio.Queue[Item], command: Command, kind: type[T]
) -> T | Failed:
    await send_command(channel.connection, "ask", command)

    def pick(event: Event) -> T | Failed | None:
        if isinstance(event, kind):
            return event
        return pick_refusal(event, "ask")

    return await wait_for(items, pick)


async def list_sessions(run: Run, catalog: Catalog, _: asyncio.Queue[Item]) -> Exit:
    for entry in catalog.workspaces:
        say_text(run.say, f"{entry.label} · {entry.id} · {entry.path or 'no path'}")
        say_lines(run.say, (f"  {word_session(session)}" for session in entry.sessions))
    return Exit.DONE


async def check_idle(run: Run, catalog: Catalog, _: asyncio.Queue[Item]) -> Exit:
    working = list_working(catalog)
    say_lines(run.say, (f"working: {word_session(session)}" for session in working))
    verdict = decide_idle(working)
    run.say(verdict.line)
    return verdict.exit


async def check_sessions(run: Run, catalog: Catalog, items: asyncio.Queue[Item]) -> Exit:
    places = [Place(entry, session) for entry in catalog.workspaces for session in entry.sessions]
    opened = tuple([await attach(run.channel, items, place) for place in places])
    failed = tuple((p, o) for p, o in zip(places, opened, strict=True) if isinstance(o, Failed))
    say_lines(run.say, (f"{p.session.id} · {p.session.name}: {r.message}" for p, r in failed))
    verdict = decide_opened(len(places), len(failed))
    run.say(verdict.line)
    return verdict.exit


async def show_session(run: Run, place: Place, items: asyncio.Queue[Item]) -> Exit | Failed:
    snapshot = await attach(run.channel, items, place)
    if isinstance(snapshot, Failed):
        return snapshot
    say_lines(run.say, (word_session(place.session), *list_state(snapshot)))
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
    if run.args.before is None:
        say_lines(run.say, tell_all(Teller(), (e.payload for e in snapshot.transcript)))
        return _say_older(run.say, snapshot.oldest_seq)
    asked = History(session=place.session.id, before_seq=run.args.before, limit=500)
    page = await ask_for(run.channel, items, asked, HistoryPage)
    if isinstance(page, Failed):
        return page
    say_lines(run.say, tell_all(Teller(), (e.payload for e in page.events)))
    return _say_older(run.say, page.oldest_seq if page.more else None)


def _say_older(say: Say, seq: int | None) -> Exit:
    say(word_older(seq))
    return Exit.DONE


class Watcher:
    """Holds the ``watch`` of a session, replacing it as each event comes and saying its lines."""

    def __init__(self, watch: Watch, say: Say) -> None:
        self.watch = watch
        self._say = say

    def take(self, event: Event) -> Literal["moved"] | None:
        step = step_watch(self.watch, event)
        self.watch = step.watch
        say_lines(self._say, step.lines)
        return step.move if step.move == "moved" else None


async def watch_session(run: Run, place: Place, items: asyncio.Queue[Item]) -> Exit | Failed:
    """Follow the session until something waits for the owner, it has been idle for --quiet
    seconds, as auto pauses between phases, or --minutes pass."""
    opened = await attach(run.channel, items, place)
    if isinstance(opened, Failed):
        return opened
    watcher = Watcher(Watch(place.session), run.say)
    watcher.take(opened)
    clock = asyncio.get_running_loop().time
    end = clock() + run.args.minutes * 60
    while watcher.watch.waiting == "unattended":
        left = end - clock()
        wait = left if watcher.watch.working else min(left, run.args.quiet)
        try:
            async with asyncio.timeout(wait):
                moved = await wait_for(items, watcher.take)
        except TimeoutError:
            return _say_end(run.say, watcher.watch, "time up" if clock() >= end else "quiet")
        if isinstance(moved, Failed):
            return moved
    return Exit.ATTENTION


def _say_end(say: Say, watch: Watch, ending: Ending) -> Exit:
    say_text(say, word_session(watch.session))
    end = decide_end(ending, watch.session)
    say(end.line)
    return end.exit


def build_message(run: Run) -> SendMessage:
    if run.args.attach is None:
        text = run.stdin.decode() if run.args.text == "-" else run.args.text
        return SendMessage(agent=run.args.to, text=text)
    name = run.args.attach
    content = base64.b64encode(run.stdin).decode()
    file = Attachment(name=name, media_type=find_media_type(name), content=content)
    return SendMessage(agent=run.args.to, text=run.args.text, attachments=(file,))


def build_decision(run: Run) -> Command | Failed:
    refused = check_number(run.args.what, run.args.number) or check_answer(
        run.args.what, run.args.decision
    )
    if refused is not None:
        return refused
    if run.args.what == "scenario":
        return ApproveScenarios(scenario_ids=(run.args.number,), standing=run.args.standing)
    if run.args.what == "consultation":
        return DecideApproval(consultation=run.args.number, decision=run.args.decision)
    return DecideToolCall(call=run.args.number, decision=run.args.decision)


def build_answer(run: Run) -> AnswerScenario | Failed:
    refused = check_scenario_answer(run.args.scenario, run.args.text)
    if refused is not None:
        return refused
    return AnswerScenario(scenario_id=run.args.scenario, answer=run.args.text)


def build_retirement(run: Run) -> RetireScenarios | Failed:
    refused = check_number("scenario", run.args.scenario)
    if refused is not None:
        return refused
    return RetireScenarios(scenario_ids=(run.args.scenario,))


type Build = Callable[[Run, Place], Command | Failed]

BUILDS: dict[str, Build] = {
    "accept": lambda run, _: AcceptTask(task_id=run.args.task),
    "answer": lambda run, _: build_answer(run),
    "remove": lambda run, _: RemoveTask(task_id=run.args.task),
    "retire": lambda run, _: build_retirement(run),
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
    if isinstance(command, Failed):
        return command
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
    add("remove", "take a task off the list").add_argument("task")
    add("run", "run the task list")
    add("stop", "stop the work in a lane").add_argument("--lane", default="work")
    decide = add("decide", "give the owner's answer to what waits")
    decide.add_argument("what", choices=("tool-call", "consultation", "scenario"))
    decide.add_argument("number", type=int)
    decide.add_argument("decision", choices=("allow", "allow_hour", "deny"))
    decide.add_argument(
        "--standing",
        action="store_true",
        help="a scenario approved under the owner's standing permission, not by the owner",
    )
    answer = add("answer", "answer a scenario's question")
    answer.add_argument("scenario", type=int)
    answer.add_argument("text")
    add("retire", "retire a hidden scenario, so it no longer counts or runs").add_argument(
        "scenario", type=int
    )
    return parser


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
    problem = find_usage_problem(vars(args))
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
