import asyncio
import base64
import io
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.control_plane import ControlPlane
from orbit.headless.exchange_progress import Failed
from orbit.protocol import (
    BUSY,
    PLANNER,
    STORAGE_FAILED,
    UNKNOWN,
    AcceptTask,
    ActivateSession,
    AgentStarted,
    AnswerScenario,
    ApprovalRequested,
    ApproveScenarios,
    AssistantMessage,
    Attach,
    AttachedFile,
    AutoEnded,
    CancelTurn,
    Catalog,
    Command,
    DecideApproval,
    DecideToolCall,
    ErrorOccurred,
    Event,
    EventEnvelope,
    Hello,
    History,
    HistoryPage,
    MessageSent,
    NewSession,
    Notice,
    RemoveTask,
    RetireScenarios,
    RunningAgent,
    RunTasks,
    SendMessage,
    SessionStateChanged,
    SessionSummary,
    SetPlannerDepth,
    ShowTask,
    TaskListChanged,
    TaskShown,
    ToolCallHeld,
    TurnFinished,
    Welcome,
)
from orbit.protocol.commands import MAX_SCENARIO_ANSWER_CHARACTERS
from orbit.wording import strip_controls
from tests.agent_fakes import PLANE_PARTS
from tests.driving_script import LAUNCHER, SCRIPT, SKILL, Driven, main
from tests.loop_quiet import quiet_within
from tests.overview_fakes import (
    REPOSITORY,
    SESSION,
    WORKSPACE,
    Answer,
    answering,
    catalog,
    changed,
    merged,
    paused,
    refusing,
    session_summary,
    snapshot,
    viewing,
    writer,
)
from tests.plane_fakes import workspace
from tests.server_fakes import serving_plane

DONE, FAILED, ATTENTION, TIME_UP = 0, 1, 3, 4

RUNNING = session_summary().model_copy(update={"state": "running"})
SAVED = SessionSummary(id="session-2", name="earlier")
HELD = ToolCallHeld(call=3, agent_id="a", role="coder", server="git", tool="push", arguments={})
ASKED = ApprovalRequested(
    consultation=2, asker="planner", consultant="security", title="Safe?", asked=9
)
STOPPED = SessionStateChanged(session=SESSION, active=True, state="idle", viewers=1)


def serving(listed: Catalog) -> dict[type[Command], Answer]:
    return {Hello: lambda command_id: (Welcome(command_id=command_id, server_version="1"), listed)}


def log(*events: Event, first: int = 40) -> tuple[EventEnvelope, ...]:
    return tuple(
        EventEnvelope(seq=seq, session=SESSION, payload=event)
        for seq, event in enumerate(events, first)
    )


async def test_sessions_lists_each_workspace_with_its_sessions_and_the_open_one() -> None:
    driven = Driven(serving(catalog((RUNNING, SAVED))))
    assert await driven.run("sessions") == DONE
    assert driven.said == [
        f"project · {WORKSPACE} · {REPOSITORY}",
        f"  {SESSION} · overview · open · running",
        "  session-2 · earlier · idle",
    ]


async def test_idle_says_nothing_runs() -> None:
    driven = Driven()
    assert await driven.run("idle") == DONE
    assert driven.said == ["Nothing runs."]


async def test_idle_counts_a_session_paused_until_the_usage_limit_lifts_as_working() -> None:
    until = datetime(2026, 12, 25, 14, 30, tzinfo=UTC)
    waits = session_summary("usage_limit").model_copy(update={"paused_until": until})
    driven = Driven(serving(catalog((waits,))))
    assert await driven.run("idle") == ATTENTION
    assert "idle · run paused: usage limit on claude; starts again at" in driven.said[0]


async def test_check_opens_every_session_and_names_the_one_that_fails() -> None:
    def open_first(command_id: str) -> tuple[Event, ...]:
        opened = len([c for c in driven.connection.commands if isinstance(c, Attach)]) == 1
        refused = refusing(UNKNOWN, "It can't be read.")(command_id)
        return (snapshot(),) if opened else tuple(refused)

    driven = Driven({**serving(catalog((session_summary(), SAVED))), Attach: open_first})
    assert await driven.run("check") == FAILED
    assert driven.said == ["session-2 · earlier: It can't be read.", "1 of 2 sessions opened."]


async def test_check_passes_once_every_session_opens() -> None:
    driven = Driven()
    assert await driven.run("check") == DONE
    assert driven.said == ["1 of 1 sessions opened."]


async def test_show_gives_the_unfinished_tasks_the_agents_and_what_waits_for_the_owner() -> None:
    state = snapshot(
        writer("completed", task_id="1"),
        writer("error", "Unit tests failed", task_id="2"),
        agents=(RunningAgent(agent_id="a", role="coder", task_id="2"),),
    ).model_copy(
        update={"tool_calls": (HELD,), "approvals": (ASKED,), "storage_halt": "Disk full."}
    )
    driven = Driven({Attach: lambda _: (state,)})
    assert await driven.run("show", "project") == DONE
    assert driven.said == [
        f"{SESSION} · overview · open · idle",
        "tasks: 1 completed, 1 error",
        "  task 2 error (Unit tests failed): Update the project overview.",
        "running: coder · task 2",
        "planner depth: behaviour",
        "WAITS FOR THE OWNER tool-call 3: coder wants git's push with {}",
        "WAITS FOR THE OWNER consultation 2: planner asks security: Safe?",
        "HALTED: Disk full.",
    ]


async def test_task_prints_its_whole_prompt() -> None:
    shown = TaskShown(session=SESSION, task=writer("pending", task_id="7"))
    driven = Driven({ShowTask: answering(shown)})
    assert await driven.run("task", WORKSPACE, "7") == DONE
    assert driven.connection.commands[-1] == ShowTask(session=SESSION, task="7")
    assert driven.said == [
        "task 7 pending: Update the project overview.",
        "",
        "Update the project overview.",
    ]


async def test_task_prints_its_reason_detail_a_line_at_a_time_without_control_sequences() -> None:
    failed = writer("error", "Unit tests failed", task_id="7")
    detailed = failed.model_copy(update={"reason_detail": "Tests failed.\n\x1b[31mtest_x"})
    driven = Driven({ShowTask: answering(TaskShown(session=SESSION, task=detailed))})
    assert await driven.run("task", WORKSPACE, "7") == DONE
    assert driven.said[-2:] == ["Tests failed.", strip_controls("\x1b[31mtest_x")]


MARK = "\x1b[31m"
MARKED_SESSION = RUNNING.model_copy(update={"name": f"{MARK}over\nview"})
MARKED_TASK = writer("error", f"{MARK}Tests\nfailed", task_id="7")
MARKED_HELD = HELD.model_copy(update={"role": f"{MARK}co\nder"})
SESSION_END = "view · open · running"
TASK_END = "failed): Update the project overview."


def mark_catalog() -> Catalog:
    listed = catalog((MARKED_SESSION,), path=f"{MARK}/src/project")
    [entry] = listed.workspaces
    marked = entry.model_copy(update={"label": f"{MARK}project"})
    return listed.model_copy(update={"workspaces": (marked,)})


MARKED_RUNS: dict[str, tuple[tuple[str, ...], dict[type[Command], Answer], tuple[Event, ...]]] = {
    "sessions": (("sessions",), {}, ()),
    "idle": (("idle",), {}, ()),
    "check": (("check",), {Attach: refusing(UNKNOWN, f"{MARK}It can't\nbe read.")}, ()),
    "show": (("show", WORKSPACE), {Attach: answering(snapshot(MARKED_TASK))}, ()),
    "task": (
        ("task", WORKSPACE, "7"),
        {ShowTask: answering(TaskShown(session=SESSION, task=MARKED_TASK))},
        (),
    ),
    "watch until time is up": (
        ("watch", WORKSPACE, "--minutes", "0.002"),
        {},
        (Notice(message=f"{MARK}Next\nphase."),),
    ),
    "watch what waits": (
        ("watch", WORKSPACE),
        {Attach: answering(snapshot().model_copy(update={"tool_calls": (MARKED_HELD,)}))},
        (),
    ),
}

MARKED_LINES: dict[str, tuple[int, tuple[str, ...]]] = {
    "sessions": (DONE, (f"{strip_controls(MARK)}project · {WORKSPACE} · [31m/src/project",)),
    "idle": (ATTENTION, (SESSION_END,)),
    "check": (FAILED, ("view: [31mIt can't be read.",)),
    "show": (DONE, (SESSION_END, TASK_END)),
    "task": (DONE, (TASK_END,)),
    "watch until time is up": (TIME_UP, ("phase.", SESSION_END)),
    "watch what waits": (ATTENTION, ("der wants git's push with {}",)),
}


@pytest.mark.parametrize("name", MARKED_RUNS)
async def test_every_line_from_orbit_is_said_a_line_at_a_time_without_control_sequences(
    name: str,
) -> None:
    argv, answers, later = MARKED_RUNS[name]
    exit_code, expected = MARKED_LINES[name]
    driven = Driven({**serving(mark_catalog()), **answers})
    driven.tell_once_attached(*later)
    assert await driven.run(*argv) == exit_code
    assert [line for line in driven.said if "\x1b" in line or "\n" in line] == []
    assert [line for line in expected if line not in driven.said] == []


async def test_log_words_what_was_said_and_done_with_the_planner_in_full() -> None:
    events = log(
        MessageSent(
            command_id="c",
            agent=PLANNER,
            text="Build this.",
            attachments=(AttachedFile(name="spec.md", media_type="text/markdown", size=3),),
        ),
        AgentStarted(agent_id="p", role=PLANNER, task_id="plan"),
        AssistantMessage(turn_id="t", agent_id="p", text="Planned.\n\x1b[1mTwo tasks."),
        AssistantMessage(turn_id="t", agent_id="x", text="Coded.\nAt length."),
        changed("running"),
        changed("running"),
        TaskListChanged(changed=(writer("completed"),), order=("task-1",)),
        merged(),
        TurnFinished(turn_id="t", reason="completed"),
        Notice(message="Resumed."),
        ErrorOccurred(code="agent_failed", message="It crashed."),
        AutoEnded(outcome="done", phases=2, summary="All built."),
    )
    state = snapshot().model_copy(update={"transcript": events})
    driven = Driven({Attach: lambda _: (state,)})
    assert await driven.run("log", REPOSITORY) == DONE
    assert driven.said == [
        "to planner: Build this. [spec.md]",
        "planner: Planned.",
        strip_controls("\x1b[1mTwo tasks."),
        "x: Coded.",
        "task task-1 running: Update the project overview.",
        "task task-1 completed: Update the project overview.",
        "task task-1 merged 0123456789abcdef0123456789abcdef01234567",
        "notice: Resumed.",
        "error agent_failed: It crashed.",
        "auto ended, done: All built.",
        "Older: log --before 40",
    ]


@pytest.mark.parametrize(
    ("more", "end"), [(True, "Older: log --before 5"), (False, "This is the start.")]
)
async def test_an_older_page_of_the_log_says_whether_there_is_more(more: bool, end: str) -> None:
    page = HistoryPage(session=SESSION, events=log(Notice(message="Hi."), first=5), more=more)
    driven = Driven({History: answering(page)})
    assert await driven.run("log", "project", "--before", "40") == DONE
    assert driven.connection.commands[-1] == History(session=SESSION, before_seq=40, limit=500)
    assert driven.said == ["notice: Hi.", end]


ACTIONS: tuple[tuple[tuple[str, ...], Command], ...] = (
    (("send", "project", "Build it."), SendMessage(agent=PLANNER, text="Build it.")),
    (("send", "project", "Hi.", "--to", "security"), SendMessage(agent="security", text="Hi.")),
    (("new", "project", "Snapshots"), NewSession(name="Snapshots")),
    (("open", "project", "--session", "overview"), ActivateSession(session=SESSION)),
    (("depth", "project", "auto"), SetPlannerDepth(depth="auto")),
    (("accept", "project", "4"), AcceptTask(task_id="4")),
    (("remove", "project", "4"), RemoveTask(task_id="4")),
    (("run", "project"), RunTasks()),
    (("stop", "project", "--lane", "planner"), CancelTurn(lane="planner")),
    (("decide", "project", "tool-call", "3", "deny"), DecideToolCall(call=3, decision="deny")),
    (
        ("decide", "project", "consultation", "2", "allow_hour"),
        DecideApproval(consultation=2, decision="allow_hour"),
    ),
    (("decide", "project", "scenario", "3", "allow"), ApproveScenarios(scenario_ids=(3,))),
    (
        ("decide", "project", "scenario", "3", "allow", "--standing"),
        ApproveScenarios(scenario_ids=(3,), standing=True),
    ),
    (("answer", "project", "1", "a"), AnswerScenario(scenario_id=1, answer="a")),
    (
        ("retire", "project", "2", "--session", "overview"),
        RetireScenarios(scenario_ids=(2,)),
    ),
)


@pytest.mark.parametrize(("argv", "command"), ACTIONS, ids=[" ".join(argv) for argv, _ in ACTIONS])
async def test_an_action_views_the_session_then_sends_its_command(
    argv: tuple[str, ...], command: Command
) -> None:
    driven = Driven()
    assert await driven.run(*argv) == DONE
    viewed = Attach(workspace=WORKSPACE, session=SESSION)
    assert driven.connection.commands[1:] == [viewed, command]
    assert driven.said == [f"{argv[0]}: handled, in project."]


@pytest.mark.parametrize("decision", ["deny", "allow_hour"])
async def test_a_scenario_answered_but_allow_fails_sending_nothing(decision: str) -> None:
    driven = Driven()
    outcome = await driven.run("decide", "project", "scenario", "3", decision)
    assert outcome == Failed("A scenario's title can only be approved: answer allow.")
    assert [type(sent) for sent in driven.connection.commands] == [Hello]


async def test_an_answer_of_the_longest_length_is_sent() -> None:
    driven = Driven()
    text = "a" * MAX_SCENARIO_ANSWER_CHARACTERS
    assert await driven.run("answer", "project", "3", text) == DONE
    assert driven.connection.commands[-1] == AnswerScenario(scenario_id=3, answer=text)


@pytest.mark.usefixtures("token_file")
async def test_a_scenario_answered_deny_exits_1_saying_why(
    capsys: pytest.CaptureFixture[str],
) -> None:
    plane = ControlPlane([workspace("a")], parts=PLANE_PARTS)
    async with serving_plane(plane, plane.close) as (url, _):
        argv = ("--connect", url, "decide", "a", "scenario", "3", "deny")
        exited = await asyncio.to_thread(main, argv)
    assert exited == FAILED
    assert capsys.readouterr().err == "A scenario's title can only be approved: answer allow.\n"


async def test_an_action_prints_the_workspace_label_without_its_control_sequences() -> None:
    listed = catalog()
    [entry] = listed.workspaces
    marked = entry.model_copy(update={"label": "\x1b[31mproject"})
    driven = Driven(serving(listed.model_copy(update={"workspaces": (marked,)})))
    assert await driven.run("run", WORKSPACE) == DONE
    assert driven.said == [f"run: handled, in {strip_controls(marked.label)}."]
    assert "\x1b" not in driven.said[0]


async def test_a_message_and_a_file_are_read_from_standard_input() -> None:
    driven = Driven()
    await driven.run("send", "project", "-", stdin=b"Long text.")
    assert driven.connection.commands[-1] == SendMessage(agent=PLANNER, text="Long text.")
    await driven.run("send", "project", "Build it.", "--attach", "spec.md", stdin=b"# Spec")
    sent = driven.connection.commands[-1]
    assert isinstance(sent, SendMessage)
    [file] = sent.attachments
    assert (sent.text, file.name, base64.b64decode(file.content)) == (
        "Build it.",
        "spec.md",
        b"# Spec",
    )


async def test_a_refused_action_fails_with_orbits_reason() -> None:
    driven = Driven({NewSession: refusing(BUSY, "The open session is running.")})
    assert await driven.run("new", "project", "Next") == Failed("The open session is running.")


async def test_removing_a_running_task_fails_with_orbits_reason() -> None:
    driven = Driven({RemoveTask: refusing(BUSY, "Task 4 is running.")})
    assert await driven.run("remove", "project", "4") == Failed("Task 4 is running.")


@pytest.mark.parametrize("command", ["show", "log", "watch", "run", "task"])
async def test_a_session_that_cant_be_viewed_fails_every_command(command: str) -> None:
    driven = Driven({Attach: refusing(UNKNOWN, "No such session.")})
    given = ("7",) if command == "task" else ()
    assert await driven.run(command, "project", *given) == Failed("No such session.")


@pytest.mark.parametrize(
    ("argv", "answers"),
    [(("task", "project", "7"), ShowTask), (("log", "project", "--before", "9"), History)],
)
async def test_a_task_or_page_refused_fails(argv: tuple[str, ...], answers: type[Command]) -> None:
    driven = Driven({answers: refusing(UNKNOWN, "There is none.")})
    assert await driven.run(*argv) == Failed("There is none.")


async def test_a_workspace_not_served_fails_naming_those_that_are() -> None:
    outcome = await Driven().run("show", "nope")
    assert outcome == Failed(f"0 workspaces match nope. Served: project ({WORKSPACE}).")


async def test_a_session_name_two_share_asks_for_its_id() -> None:
    twin = SAVED.model_copy(update={"name": "overview"})
    driven = Driven(serving(catalog((session_summary(), twin))))
    outcome = await driven.run("show", "project", "--session", "overview")
    assert outcome == Failed("2 sessions match overview; give its id, as sessions lists it.")


async def test_watch_says_what_happens_and_ends_once_the_session_stays_idle() -> None:
    driven = Driven({**serving(catalog((RUNNING,))), Attach: viewing})
    driven.tell_once_attached(changed("completed"), STOPPED)
    assert await driven.run("watch", "project", "--quiet", "0.05") == DONE
    assert driven.said == [
        "task task-1 completed: Update the project overview.",
        f"{SESSION} · overview · open · idle",
        "Idle.",
    ]


async def test_watch_goes_on_when_the_session_works_again_within_the_quiet_time() -> None:
    driven = Driven()
    watching = asyncio.ensure_future(driven.run("watch", "project", "--quiet", "30"))
    assert await quiet_within(1)
    for event in (paused(None), Notice(message="Next phase."), HELD):
        driven.connection.tell(event)
    assert await watching == ATTENTION
    assert "notice: Next phase." in driven.said


async def test_watch_follows_the_catalog_and_snapshot_a_reconnection_brings() -> None:
    driven = Driven(serving(catalog((RUNNING,))))
    driven.tell_once_attached(catalog(), snapshot(), catalog((SAVED,)))
    assert await driven.run("watch", "project", "--quiet", "0.05") == DONE


@pytest.mark.parametrize(
    "event", [HELD, ASKED, ErrorOccurred(code=STORAGE_FAILED, message="Full.")]
)
async def test_watch_ends_at_once_when_something_waits_for_the_owner(event: Event) -> None:
    driven = Driven(serving(catalog((RUNNING,))))
    driven.tell_once_attached(event)
    assert await driven.run("watch", "project") == ATTENTION
    assert len(driven.said) == 1


async def test_watch_ends_at_once_when_something_already_waits() -> None:
    state = snapshot().model_copy(update={"tool_calls": (HELD,)})
    driven = Driven({Attach: lambda _: (state,)})
    assert await driven.run("watch", "project") == ATTENTION


async def test_watch_says_time_is_up_while_the_session_still_works() -> None:
    driven = Driven(serving(catalog((RUNNING,))))
    assert await driven.run("watch", "project", "--minutes", "0.001") == TIME_UP
    assert driven.said[-1] == "Time is up and it still works; watch again."


async def test_watch_fails_when_the_connection_ends() -> None:
    driven = Driven({**serving(catalog((RUNNING,))), Attach: viewing})

    def open_then_end(command_id: str) -> tuple[Event, ...]:
        asyncio.get_running_loop().call_soon(driven.connection.end)
        return (snapshot(),)

    driven.connection.answers[Attach] = open_then_end
    outcome = await driven.run("watch", "project")
    assert isinstance(outcome, Failed)


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (("send", "p", "-", "--attach", "a.md"), "--attach takes standard input, not -."),
        (("open", "p"), "open needs --session."),
        (("remove", "p"), "the following arguments are required: task"),
        (("decide", "p", "tool-call", "1", "allow_hour"), "a tool-call is answered allow or deny."),
        (
            ("decide", "p", "consultation", "1", "allow", "--standing"),
            "--standing approves a scenario, not a consultation.",
        ),
    ],
)
def test_wrong_usage_exits_with_status_2(
    argv: tuple[str, ...], said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit, match="2"):
        main(argv)
    assert said in capsys.readouterr().err


def test_no_orbit_running_here_fails(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(("sessions",)) == FAILED
    assert "No orbit serve is running here" in capsys.readouterr().err


ORBIT_COMMANDS = {
    "script": "#!{python}\nimport orbit\n",
    "wrapper": '#!/bin/sh\nexec {python} -I -m orbit "$@"\n',
}
STAND_IN_PYTHON = "#!/bin/sh\nprintf '%s\\0' \"$@\"\n"


def write_executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def put_orbit_on_path(directory: Path, command: str, python: str) -> dict[str, str]:
    write_executable(directory / "orbit", command.format(python=python))
    unset = {"ORBIT_PYTHON", "ORBIT_EXEC"}
    kept = {name: value for name, value in os.environ.items() if name not in unset}
    return {**kept, "PATH": f"{directory}:/usr/bin:/bin"}


def run_stand_in(env: dict[str, str]) -> list[str]:
    ran = subprocess.run([LAUNCHER, "--help"], env=env, capture_output=True, timeout=40)
    assert (ran.returncode, ran.stderr) == (0, b"")
    return ran.stdout.decode().split("\0")[:-1]


def read_launched_script() -> str:
    return SCRIPT.read_text("utf-8").rstrip("\n")


@pytest.mark.usefixtures("token_file")
async def test_the_launcher_drives_a_real_control_plane_with_the_python_orbit_names(
    tmp_path: Path,
) -> None:
    found = put_orbit_on_path(tmp_path, ORBIT_COMMANDS["wrapper"], sys.executable)
    env = {**found, "ORBIT_EXEC": "env"}
    plane = ControlPlane([workspace("a")], parts=PLANE_PARTS)
    async with serving_plane(plane, plane.close) as (url, _):
        command = [str(LAUNCHER), "--connect", url, "sessions"]
        listed = await asyncio.to_thread(
            lambda: subprocess.run(command, capture_output=True, env=env, timeout=40)
        )
    assert (listed.returncode, listed.stdout.splitlines()[0]) == (
        DONE,
        b"a \xc2\xb7 a \xc2\xb7 /src/a",
    )


@pytest.mark.usefixtures("token_file")
async def test_main_sets_the_planner_depth_on_a_real_control_plane(
    capsys: pytest.CaptureFixture[str],
) -> None:
    plane = ControlPlane([workspace("a")], parts=PLANE_PARTS)
    async with serving_plane(plane, plane.close) as (url, _):
        renamed = await asyncio.to_thread(main, ("--connect", url, "depth", "a", "auto"))
    assert (renamed, capsys.readouterr().out) == (DONE, "depth: handled, in a.\n")


@pytest.mark.usefixtures("token_file")
async def test_main_sends_standard_input_and_prints_a_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plane = ControlPlane([workspace("a")], parts=PLANE_PARTS)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"  ")))
    async with serving_plane(plane, plane.close) as (url, _):
        listed = await asyncio.to_thread(main, ("--connect", url, "idle"))
        failed = await asyncio.to_thread(main, ("--connect", url, "show", "b"))
    assert (listed, failed) == (DONE, FAILED)
    said = capsys.readouterr()
    assert (said.out, said.err.startswith("0 workspaces match b.")) == ("Nothing runs.\n", True)


@pytest.mark.parametrize("command", ORBIT_COMMANDS.values(), ids=ORBIT_COMMANDS)
def test_the_launcher_runs_the_python_the_orbit_command_names(tmp_path: Path, command: str) -> None:
    python = write_executable(tmp_path / "bin" / "python3.13", STAND_IN_PYTHON)
    env = put_orbit_on_path(tmp_path, command, str(python))
    assert run_stand_in(env) == ["-I", "-c", read_launched_script(), "--help"]


def test_the_launcher_runs_the_python_orbit_python_names_without_an_orbit_command(
    tmp_path: Path,
) -> None:
    python = write_executable(tmp_path / "bin" / "python3.13", STAND_IN_PYTHON)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "ORBIT_PYTHON": str(python)}
    assert run_stand_in(env) == ["-I", "-c", read_launched_script(), "--help"]


def test_the_launcher_says_what_to_set_without_an_orbit_command(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    failed = subprocess.run([LAUNCHER, "idle"], env=env, capture_output=True, text=True, timeout=40)
    assert (failed.returncode, failed.stderr) == (
        1,
        "drive: no orbit command here; set ORBIT_EXEC.\n",
    )


def test_the_skill_names_every_command_and_the_files_it_has() -> None:
    skill = (SKILL / "SKILL.md").read_text("utf-8")
    reads = {"sessions", "idle", "check", "show", "task", "log", "watch"}
    commands = reads | {argv[0] for argv, _ in ACTIONS}
    assert {name for name in commands if f"`drive {name}" not in skill} == set()
    assert skill.startswith("---\nname: driving-orbit\ndescription: ")
    assert "`redeploying.md`" in skill
    assert (SKILL / "redeploying.md").is_file()
