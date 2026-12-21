"""What a claim's verification may count passes from: the check window once the stream reported
the claim's ``complete_task`` start, within a bound, if the agent left no process running."""

import asyncio
from datetime import timedelta
from functools import partial

import pytest

from orbit.agent.api import Verification
from orbit.agent.application import run_window as run_window_module
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import ContainerScanner, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import Reuse
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.stray_processes import UNSCANNED
from orbit.protocol import Event, TaskSpec, TurnEndReason
from tests.agent_fakes import STEP, FakeHost, Steps, agents_for, local_step_images
from tests.claim_fakes import (
    BUILD,
    EDIT,
    FOREIGN,
    REJECTED,
    RUNTIME,
    Call,
    ClaimsVerifier,
    FakeLiveProcesses,
    FedLauncher,
    FedScript,
    Feed,
    Watch,
    completion,
    started,
)
from tests.waiting import eventually

LOCAL_ENVIRONMENT = "digest:local"
"""The environment check reuse records for a step run from the slice ``local``."""


async def ignore(event: Event) -> None:
    return None


def scanning(live: FakeLiveProcesses) -> ContainerScanner:
    """A scanner of a turn's container, each scan the next ``live`` gives."""
    return lambda container_id: partial(live, container_id)


async def reuses_of(
    script: FedScript, *results: bool, live: FakeLiveProcesses | None = None
) -> tuple[Reuse | None, ...]:
    """What each verification of a coder's run, whose agent plays ``script``, may count passes
    from, its step coming out as ``results`` say and its processes scanned by ``live``."""
    watch = Watch()
    host = FakeHost()
    launcher = FedLauncher(host, script, watch)
    agents, _ = agents_for(
        host=host,
        task_checks=(STEP,),
        launchers={CLAUDE: launcher},
        container_scanner=scanning(live or FakeLiveProcesses()),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verifier = ClaimsVerifier(Verification(Steps(*results)), lambda: (STEP,), tasks, ignore, None)
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, AgentDesk(agents, ignore))
    run.start_turn("c1")
    await asyncio.wait_for(run.run(None, "."), 10)
    return verifier.reuses


async def claims_after_its_start(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    """Runs the step, has its start and its ``complete_task``'s reported, claims the task done,
    then starts a foreign call."""
    await call("get_task")
    feed(started("check", "run_check", step=STEP.name))
    await call("run_check", step=STEP.name)
    feed(completion())
    await call("complete_task", summary="done")
    feed(FOREIGN)
    return "completed"


async def claims_before_its_start(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    """Claims the task done, and has its ``complete_task`` start reported once the run waits."""
    await call("get_task")
    claiming = asyncio.create_task(call("complete_task", summary="done"))
    await eventually(watch.waiting, poll=0)
    feed(completion())
    await claiming
    return "completed"


async def claims_without_its_start(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    """Claims the task done, and has its ``complete_task`` start reported only once answered."""
    await call("get_task")
    await call("complete_task", summary="done")
    feed(completion())
    return "completed"


@pytest.fixture
def short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have a claim wait a moment for its ``complete_task`` start."""
    monkeypatch.setattr(run_window_module, "COMPLETION_WAIT", timedelta(seconds=0.05))


async def test_a_claim_reported_before_it_arrives_reuses_the_window_as_it_stood() -> None:
    [reuse] = await reuses_of(claims_after_its_start, True, True)

    assert reuse is not None
    assert reuse.environment == LOCAL_ENVIRONMENT
    assert reuse.window.completions == {"done": 1}
    assert [(entry.step, entry.run is not None) for entry in reuse.window.entries] == [
        (STEP.name, True)
    ]


async def test_a_claim_whose_start_arrives_within_the_wait_reuses_the_window() -> None:
    [reuse] = await reuses_of(claims_before_its_start, True)

    assert reuse is not None
    assert (reuse.window.completions, reuse.environment) == ({"done": 1}, LOCAL_ENVIRONMENT)


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_whose_start_arrives_late_reuses_nothing() -> None:
    assert await reuses_of(claims_without_its_start, True) == (None,)


async def claims_twice(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    """Claims the task done with its start reported, then again, the second start reported only
    once answered."""
    await call("get_task")
    feed(completion("done-1"))
    await call("complete_task", summary="done")
    await call("complete_task", summary="done again")
    feed(completion("done-2", "done again"))
    return "completed"


@pytest.mark.usefixtures("short_wait")
async def test_a_second_claim_waits_for_its_own_start() -> None:
    first, second = await reuses_of(claims_twice, False, True)

    assert first is not None
    assert first.window.completions == {"done": 1}
    assert second is None


async def refuses_then_claims_without_its_start(
    call: Call, feed: Feed, watch: Watch
) -> TurnEndReason:
    """Claims the task done before fetching it, that refused call's start reported, then fetches
    it and claims it done, the claim's start reported only once answered."""
    feed(completion("early"))
    await call("complete_task", summary="done")
    await eventually(lambda: watch.reported(1), poll=0)
    await call("get_task")
    await call("complete_task", summary="done")
    feed(completion())
    return "completed"


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_after_a_refused_call_waits_for_its_own_start() -> None:
    assert await reuses_of(refuses_then_claims_without_its_start, True) == (None,)


async def refuses_then_claims_after_a_foreign_call(
    call: Call, feed: Feed, watch: Watch
) -> TurnEndReason:
    """Claims the task done before fetching it, that refused call's start reported, then runs the
    step and claims the task done, a foreign start and then the claim's reported once the run
    waits."""
    feed(completion("early"))
    await call("complete_task", summary="done")
    await eventually(lambda: watch.reported(1), poll=0)
    await call("get_task")
    feed(started("check", "run_check", step=STEP.name))
    await call("run_check", step=STEP.name)
    claiming = asyncio.create_task(call("complete_task", summary="done"))
    await eventually(watch.waiting, poll=0)
    feed(FOREIGN)
    feed(completion())
    await claiming
    return "completed"


async def test_a_claim_after_a_refused_call_reuses_the_window_its_start_left() -> None:
    [reuse] = await reuses_of(refuses_then_claims_after_a_foreign_call, True, True)

    assert reuse is not None
    assert reuse.window.completions == {"done": 2}
    assert reuse.window.entries == ()
    assert reuse.window.in_flight == {FOREIGN.call_id}


async def claims_refused_while_verifying(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    """Claims the task done, claims it again while the first claim waits, both starts reported,
    then claims it a third time, that start reported only once answered."""
    await call("get_task")
    claiming = asyncio.create_task(call("complete_task", summary="done"))
    await eventually(watch.waiting, poll=0)
    await call("complete_task", summary="done")
    feed(completion("done-1"))
    feed(completion("done-2"))
    await claiming
    await eventually(lambda: watch.reported(2), poll=0)
    await call("complete_task", summary="done")
    feed(completion("done-3"))
    return "completed"


@pytest.mark.usefixtures("short_wait")
async def test_a_call_refused_while_verifying_doesnt_let_the_next_claim_skip_its_start() -> None:
    first, second = await reuses_of(claims_refused_while_verifying, False, True)

    assert first is not None
    assert second is None


async def claims_after_a_rejected_call_without_its_start(
    call: Call, feed: Feed, watch: Watch
) -> TurnEndReason:
    """Starts a ``complete_task`` call rejected for its arguments, then fetches the task, runs
    the step after a foreign call, and claims the task done, the claim's start reported, after
    another foreign call, only once answered."""
    feed(REJECTED)
    await eventually(lambda: watch.reported(1), poll=0)
    await call("get_task")
    feed(FOREIGN)
    feed(started("check", "run_check", step=STEP.name))
    await call("run_check", step=STEP.name)
    await call("complete_task", summary="done")
    feed(EDIT)
    feed(completion())
    return "completed"


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_after_a_rejected_call_waits_for_its_own_start() -> None:
    assert await reuses_of(claims_after_a_rejected_call_without_its_start, True, True) == (None,)


async def claims_after_a_rejected_call(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    """Starts a ``complete_task`` call rejected for its arguments, then fetches the task, runs
    the step after a foreign call, and claims the task done, another foreign start and then the
    claim's reported once the run waits."""
    feed(REJECTED)
    await eventually(lambda: watch.reported(1), poll=0)
    await call("get_task")
    feed(FOREIGN)
    feed(started("check", "run_check", step=STEP.name))
    await call("run_check", step=STEP.name)
    claiming = asyncio.create_task(call("complete_task", summary="done"))
    await eventually(watch.waiting, poll=0)
    feed(EDIT)
    feed(completion())
    await claiming
    return "completed"


async def test_a_claim_after_a_rejected_call_reuses_the_window_its_start_left() -> None:
    [reuse] = await reuses_of(claims_after_a_rejected_call, True, True)

    assert reuse is not None
    assert reuse.window.completions == {None: 1, "done": 1}
    assert reuse.window.entries == ()
    assert reuse.window.in_flight == {FOREIGN.call_id, EDIT.call_id}


@pytest.mark.parametrize(
    "live",
    [FakeLiveProcesses(RUNTIME, RUNTIME | {BUILD}), FakeLiveProcesses(RUNTIME, UNSCANNED)],
    ids=["strays", "unknown"],
)
async def test_a_claim_with_processes_not_clear_reuses_nothing(live: FakeLiveProcesses) -> None:
    assert await reuses_of(claims_after_its_start, True, True, live=live) == (None,)


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_without_a_known_baseline_reuses_nothing() -> None:
    live = FakeLiveProcesses(UNSCANNED)

    assert await reuses_of(claims_after_its_start, True, True, live=live) == (None,)


async def exits(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    """Fetches the task and exits without claiming it done."""
    await call("get_task")
    feed(completion())
    return "completed"


async def test_an_exit_without_a_claim_reuses_nothing() -> None:
    assert await reuses_of(exits, True) == (None,)


async def test_a_run_cancelled_while_waiting_answers_the_claim_as_cancelled() -> None:
    watch = Watch()
    replies: list[Reply] = []

    async def claims(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("complete_task", summary="done"))
        return "completed"

    host = FakeHost()
    agents, _ = agents_for(
        host=host,
        task_checks=(STEP,),
        launchers={CLAUDE: FedLauncher(host, claims, watch)},
        container_scanner=scanning(FakeLiveProcesses()),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verifier = Verifier(Verification(Steps(True)), lambda: (STEP,), tasks, ignore, None)
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, AgentDesk(agents, ignore))
    run.start_turn("c1")
    running = asyncio.create_task(run.run(None, "."))
    await eventually(watch.waiting, poll=0)

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    await eventually(lambda: replies)

    assert replies == [Reply("The task was cancelled.", is_error=True)]
