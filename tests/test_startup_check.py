"""The startup check: the verification steps run once in the background on the base commit, as
the startup-check trigger asks on session_started, and a failing step's draft fix from the
startup-fix trigger."""

import asyncio

import pytest

from orbit.agent import HostParts, Setup, Verification, VerificationStep, WorkspaceHost
from orbit.agent.application import triggers as triggers_module
from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.ports import (
    Place,
    TreeFailed,
)
from orbit.agent.application.startup_check import CANCELLED_NOTE, CheckSite, StartupCheck
from orbit.agent.domain.verification import StepOutcome, StepPassed, startup_fix_prompt
from orbit.protocol import (
    CODER,
    GIT_FAILED,
    INTERNAL,
    PLANNER,
    UNKNOWN,
    AgentExited,
    AgentStarted,
    CancelAgent,
    ErrorOccurred,
    Event,
    Notice,
    SendMessage,
    StartupChecked,
    StepState,
    TaskStarted,
    VerificationChanged,
)
from tests.agent_fakes import (
    ACCEPTED,
    LINT,
    ROLES,
    STEP,
    FakeTree,
    Steps,
    agent_exited,
    board,
    chats,
    checked,
    checking,
    claims_done,
    events_until,
    payloads,
    refused,
    run,
    send,
    session_for,
)
from tests.connection_helpers import quiet
from tests.habitat_path import HOST_PATH
from tests.waiting import eventually

SNAPSHOT = "/work/review-HEAD"


def titled(*statuses: str) -> VerificationChanged:
    names = (LINT.name, STEP.name)
    return VerificationChanged(
        steps=tuple(StepState(name=n, status=s) for n, s in zip(names, statuses, strict=True)),  # type: ignore[arg-type]
        title="Startup check",
    )


async def until_checked(session: WorkspaceHost) -> list[Event]:
    """The events until the startup check's agent exits."""
    return await events_until(session, agent_exited("startup-check"))


async def test_the_steps_run_in_a_set_up_snapshot_of_the_base_and_pass() -> None:
    steps = Steps(True, True, True)
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    session, _, _ = session_for(
        verification=checked(steps), tree=tree, check_at_startup=True, habitats=HOST_PATH
    )

    events = await until_checked(session)

    # Never in the coder's tree: in a snapshot of the base, set up first, then dropped.
    assert tree.snapshots == ["HEAD"] and tree.prepared == []
    assert steps.runs == ["setup", "Lint", "Unit tests"]
    assert steps.roots == [SNAPSHOT] * 3
    assert tree.dropped == [SNAPSHOT]
    startup = [e for e in events if not isinstance(e, VerificationChanged) or e.title]
    assert startup[-8:] == [
        AgentStarted(agent_id="startup-check", role="checker", task_id="startup"),
        titled("pending", "pending"),
        titled("running", "pending"),
        titled("passed", "pending"),
        titled("passed", "running"),
        titled("passed", "passed"),
        StartupChecked(passed=True),
        AgentExited(agent_id="startup-check", reason="finished"),
    ]
    await session.close()


async def test_it_runs_every_task_check_whatever_their_paths() -> None:
    steps = Steps(True, True)
    narrowed = (
        VerificationStep("Docs", ("okflint",), paths=("docs/**",)),
        VerificationStep("Tests", ("pytest",), paths=("src/**",)),
    )
    session, _, _ = session_for(
        verification=checking(narrowed, steps),
        tree=FakeTree(),
        check_at_startup=True,
        habitats=HOST_PATH,
    )

    await until_checked(session)

    assert steps.runs == ["Docs", "Tests"]
    await session.close()


async def test_a_failing_step_adds_a_draft_task_to_fix_it() -> None:
    steps = Steps(False)
    tree = FakeTree()
    coder = ROLES[CODER].model_copy(update={"model": "sonnet"})
    session, _, _ = session_for(
        verification=checked(steps),
        tree=tree,
        check_at_startup=True,
        habitats=HOST_PATH,
        roles={**ROLES, CODER: coder},
    )

    events = await until_checked(session)

    assert steps.runs == ["Lint"]
    assert titled("failed", "pending") in events
    assert StartupChecked(passed=False, step="Lint", output="1 test failed") in events
    [draft] = board(events)
    assert (draft.status, draft.origin) == ("draft", "startup-fix")
    assert draft.task.prompt == startup_fix_prompt(LINT, "1 test failed")
    assert draft.task.settings == coder.settings
    assert draft.task.role == CODER
    assert draft.proposed_by is None
    assert AgentExited(agent_id="startup-check", reason="finished") in events
    await session.close()


async def test_a_failing_setup_is_the_failing_check() -> None:
    steps = Steps(False)
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    session, _, _ = session_for(
        verification=checked(steps), tree=tree, check_at_startup=True, habitats=HOST_PATH
    )

    events = await until_checked(session)

    assert steps.runs == ["setup"]
    assert StartupChecked(passed=False, step="setup", output="1 test failed") in events
    assert board(events)[0].task.prompt.startswith("Fix failing check: setup\n")
    await session.close()


async def test_with_agents_but_no_tree_it_runs_in_the_workspaces_directory() -> None:
    steps = Steps(True, True)
    session, _, _ = session_for(
        verification=checked(steps), check_at_startup=True, habitats=HOST_PATH, root="/src/project"
    )

    await until_checked(session)

    assert steps.roots == ["/src/project", "/src/project"]
    await session.close()


async def test_it_is_skipped_without_steps_or_agents_whose_triggers_run_it_or_when_not_asked() -> (
    None
):
    sessions = [
        WorkspaceHost(HostParts(check_at_startup=True)),
        WorkspaceHost(HostParts(verification=Verification(Steps()), check_at_startup=True)),
        WorkspaceHost(HostParts(verification=Verification(Steps()))),
        WorkspaceHost(HostParts(verification=Verification(Steps(True)), check_at_startup=True)),
        WorkspaceHost(
            HostParts(
                verification=Verification(Steps(True)),
                workspace="/src/project",
                check_at_startup=True,
            )
        ),
    ]
    for session in sessions:
        events = await quiet(payloads(session))
        assert not [e for e in events if isinstance(e, AgentStarted | StartupChecked)]
        await session.close()


def but_accepted(events: list[Event]) -> list[Event]:
    """``events`` without the outcomes of commands accepted."""
    return [event for event in events if event != ACCEPTED]


async def test_cancelling_its_agent_stops_it() -> None:
    steps = Steps(True)
    steps.gate = asyncio.Event()
    tree = FakeTree()
    session, _, _ = session_for(
        verification=checked(steps), tree=tree, check_at_startup=True, habitats=HOST_PATH
    )
    events: list[Event] = []
    async for event in payloads(session):
        events.append(event)
        if event == titled("running", "pending"):
            await send(session, CancelAgent(agent_id="startup-check"))
        if isinstance(event, AgentExited):
            break

    assert ACCEPTED in events
    assert but_accepted(events)[-3:] == [
        titled("cancelled", "pending"),
        Notice(message=CANCELLED_NOTE),
        AgentExited(agent_id="startup-check", reason="killed"),
    ]
    assert tree.dropped == [SNAPSHOT]
    assert not [e for e in events if isinstance(e, StartupChecked)]
    # Once it's over, there's no agent by that name to cancel.
    await send(session, CancelAgent(agent_id="startup-check"))
    assert await anext(payloads(session)) == refused(UNKNOWN, "No running agent 'startup-check'.")
    await session.close()


async def test_cancelling_it_while_setting_up_leaves_the_steps_pending() -> None:
    steps = Steps(True)
    steps.gate = asyncio.Event()
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    session, _, _ = session_for(
        verification=checked(steps), tree=tree, check_at_startup=True, habitats=HOST_PATH
    )
    events: list[Event] = []
    async for event in payloads(session):
        events.append(event)
        if event == titled("pending", "pending"):
            await send(session, CancelAgent(agent_id="startup-check"))
        if isinstance(event, AgentExited):
            break

    assert but_accepted(events)[-3:] == [
        titled("pending", "pending"),
        Notice(message=CANCELLED_NOTE),
        AgentExited(agent_id="startup-check", reason="killed"),
    ]
    await session.close()


async def test_closing_the_session_stops_it() -> None:
    steps = Steps(True)
    steps.gate = asyncio.Event()
    session, _, _ = session_for(
        verification=checked(steps), check_at_startup=True, habitats=HOST_PATH
    )
    async for event in payloads(session):
        if event == titled("running", "pending"):
            break
    await session.close()
    assert steps.runs == ["Lint"]


async def test_closing_before_it_starts_is_harmless() -> None:
    async def add_fix(step: VerificationStep, output: str) -> bool:
        return False

    passing = checked(Steps())
    put = asyncio.Queue[Event]().put
    check = StartupCheck(
        passing.verification, passing.task_checks, CheckSite(None, "."), put, add_fix
    )
    await check.close()
    assert not check.running


async def test_a_snapshot_that_cannot_be_dropped_leaves_the_failure_reported() -> None:
    tree = FakeTree()
    tree.failures["drop"] = TreeFailed("git worktree remove failed")
    session, _, _ = session_for(
        verification=checked(Steps(False)), tree=tree, check_at_startup=True, habitats=HOST_PATH
    )

    events = await until_checked(session)

    message = (
        f"The snapshot at {SNAPSHOT} couldn't be removed and is left over:"
        " git worktree remove failed"
    )
    assert ErrorOccurred(code=GIT_FAILED, message=message) in events
    assert StartupChecked(passed=False, step="Lint", output="1 test failed") in events
    [draft] = board(events)
    assert draft.task.prompt.splitlines()[0] == "Fix failing check: Lint"
    assert AgentExited(agent_id="startup-check", reason="finished") in events
    await session.close()


async def test_a_snapshot_git_cannot_make_is_reported() -> None:
    class Broken(FakeTree):
        async def snapshot(self, commit: str) -> str:
            raise TreeFailed("git worktree failed: no commits")

    steps = Steps()
    session, _, _ = session_for(
        verification=checked(steps), tree=Broken(), check_at_startup=True, habitats=HOST_PATH
    )

    events = await until_checked(session)

    assert events[-2:] == [
        ErrorOccurred(
            code=GIT_FAILED,
            message="The startup check couldn't run: git worktree failed: no commits",
        ),
        AgentExited(agent_id="startup-check", reason="crashed"),
    ]
    assert steps.runs == []
    await session.close()


async def test_tasks_run_while_it_does_and_take_the_panel_over() -> None:
    gate = asyncio.Event()

    async def runner(step: VerificationStep, root: str, place: Place) -> StepOutcome:
        if root == SNAPSHOT:  # Only the startup check waits.
            await gate.wait()
        return StepPassed("ok")

    tree = FakeTree()
    session, _, _ = session_for(
        claims_done,
        verification=checking((LINT, STEP), runner),
        tree=tree,
        check_at_startup=True,
        habitats=HOST_PATH,
    )

    # The task runs to the end while the startup check waits on its first step.
    events = await run(session)
    assert board(events)[0].status == "completed"
    assert TaskStarted(task_id="1") in events

    gate.set()
    rest = await until_checked(session)
    assert StartupChecked(passed=True) in rest
    # The task's verification has the panel now; the startup check no longer reports to it.
    assert not [e for e in rest if isinstance(e, VerificationChanged) and e.title]
    await session.close()


async def test_a_crash_is_reported_and_closing_still_stops_the_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(step: VerificationStep, output: str) -> str:
        raise ValueError("bug")

    monkeypatch.setattr(triggers_module, "failure_report", broken)
    session, host, launcher = session_for(
        verification=checked(Steps(False)), check_at_startup=True, habitats=HOST_PATH
    )
    launcher.planner_turns.append(chats)
    await send(session, SendMessage(agent=PLANNER, text="Hello."))  # Starts the host.
    events: list[Event] = []
    async for event in payloads(session):
        events.append(event)
        if isinstance(event, ErrorOccurred):
            break

    assert events[-1] == ErrorOccurred(
        code=INTERNAL,
        message="The startup check lane stopped on an unexpected error: bug",
    )
    assert AgentExited(agent_id="startup-check", reason="killed") in events
    await session.close()
    assert host.stops == 1


class SlotWatch:
    """A step runner playing ``steps`` that notes, as each step runs, how many check runs'
    slots ``slots`` has taken."""

    def __init__(self, steps: Steps, slots: CheckSlots) -> None:
        self.steps = steps
        self.slots = slots
        self.taken: list[int] = []

    async def __call__(self, step: VerificationStep, root: str, place: Place) -> StepOutcome:
        self.taken.append(self.slots.taken)
        return await self.steps(step, root, place)


def seated_check(steps: Steps, slots: CheckSlots) -> tuple[StartupCheck, SlotWatch]:
    """A startup check of ``LINT`` and ``STEP``, played by ``steps`` in a set-up tree, holding
    a slot of ``slots`` as it runs, and what notes the slots taken as each step runs."""

    async def add_fix(step: VerificationStep, output: str) -> bool:
        return False

    watch = SlotWatch(steps, slots)
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    site = CheckSite(tree, ".", CheckSeat(lambda: slots, "ws", lambda: BACKGROUND))
    put = asyncio.Queue[Event]().put
    return StartupCheck(Verification(watch), (LINT, STEP), site, put, add_fix), watch


@pytest.mark.parametrize("results", [(True, True, True), (True, False)], ids=["pass", "fail"])
async def test_it_holds_a_check_slot_from_its_setup_to_its_end(results: tuple[bool, ...]) -> None:
    slots = CheckSlots(1)
    check, watch = seated_check(Steps(*results), slots)
    check.start()
    await eventually(lambda: not check.running)

    assert watch.taken == [1] * len(results)
    assert slots.taken == 0


async def test_it_waits_in_line_for_a_check_slot_running_nothing_until_then() -> None:
    slots = CheckSlots(1)
    check, watch = seated_check(Steps(True, True, True), slots)
    await slots.acquire("other", "s")
    check.start()
    await eventually(lambda: slots.waiting == 1)

    assert watch.taken == []
    slots.release()
    await eventually(lambda: not check.running)
    assert watch.steps.runs == ["setup", "Lint", "Unit tests"]
    assert slots.taken == 0


async def test_cancelled_it_gives_its_check_slot_back() -> None:
    steps = Steps(True)
    steps.gate = asyncio.Event()
    slots = CheckSlots(1)
    check, _ = seated_check(steps, slots)
    check.start()
    await eventually(lambda: steps.runs == ["setup"])
    await check.stop()

    assert slots.taken == 0
