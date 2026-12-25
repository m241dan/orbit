import asyncio
from datetime import timedelta
from functools import partial

import pytest

from orbit.agent.application import run_window as run_window_module
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import ContainerScanner, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import SCAN_FAILED, Reuse, ReuseStop
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.stray_processes import UNSCANNED
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited
from orbit.protocol import TaskSpec, TurnEndReason
from tests.agent_fakes import RUN_PLACE, STEP, FakeHost, Steps, build_desk, local_step_images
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


def scanning(live: FakeLiveProcesses) -> ContainerScanner:
    return lambda container_id: partial(live, container_id)


async def reuses_of(
    script: FedScript, *results: bool, live: FakeLiveProcesses | None = None
) -> tuple[Reuse | ReuseStop | None, ...]:
    watch = Watch()
    host = FakeHost()
    launcher = FedLauncher(host, script, watch)
    desk, _ = build_desk(
        ignore_awaited,
        host=host,
        task_checks=(STEP,),
        launchers={CLAUDE: launcher},
        container_scanner=scanning(live or FakeLiveProcesses()),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verifier = ClaimsVerifier(
        Verification(Steps(*results)), lambda: (STEP,), tasks, ignore_awaited, None
    )
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(run.run(NotTaken(), ".", place=RUN_PLACE), 10)
    return verifier.reuses


async def claims_after_its_start(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    await call("get_task")
    feed(started("check", "run_check", step=STEP.name))
    await call("run_check", step=STEP.name)
    feed(completion())
    await call("complete_task", summary="done")
    feed(FOREIGN)
    return "completed"


async def claims_before_its_start(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    await call("get_task")
    claiming = asyncio.create_task(call("complete_task", summary="done"))
    await eventually(watch.waiting, poll=0)
    feed(completion())
    await claiming
    return "completed"


async def claims_without_its_start(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="done")
    feed(completion())
    return "completed"


@pytest.fixture
def short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_window_module, "COMPLETION_WAIT", timedelta(seconds=0.05))


async def test_a_claim_reported_before_it_arrives_reuses_the_window_as_it_stood() -> None:
    [reuse] = await reuses_of(claims_after_its_start, True, True)

    assert isinstance(reuse, Reuse)
    assert reuse.environment == LOCAL_ENVIRONMENT
    assert reuse.window.completions == {"done": 1}
    assert [(entry.step, entry.run is not None) for entry in reuse.window.entries] == [
        (STEP.name, True)
    ]


async def test_a_claim_whose_start_arrives_within_the_wait_reuses_the_window() -> None:
    [reuse] = await reuses_of(claims_before_its_start, True)

    assert isinstance(reuse, Reuse)
    assert (reuse.window.completions, reuse.environment) == ({"done": 1}, LOCAL_ENVIRONMENT)


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_whose_start_arrives_late_reuses_nothing() -> None:
    assert await reuses_of(claims_without_its_start, True) == (
        ReuseStop("completion_not_seen", ""),
    )


async def claims_twice(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    await call("get_task")
    feed(completion("done-1"))
    await call("complete_task", summary="done")
    await call("complete_task", summary="done again")
    feed(completion("done-2", "done again"))
    return "completed"


@pytest.mark.usefixtures("short_wait")
async def test_a_second_claim_waits_for_its_own_start() -> None:
    first, second = await reuses_of(claims_twice, False, True)

    assert isinstance(first, Reuse)
    assert first.window.completions == {"done": 1}
    assert second == ReuseStop("completion_not_seen", "")


async def refuses_then_claims_without_its_start(
    call: Call, feed: Feed, watch: Watch
) -> TurnEndReason:
    feed(completion("early"))
    await call("complete_task", summary="done")
    await eventually(lambda: watch.reported(1), poll=0)
    await call("get_task")
    await call("complete_task", summary="done")
    feed(completion())
    return "completed"


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_after_a_refused_call_waits_for_its_own_start() -> None:
    assert await reuses_of(refuses_then_claims_without_its_start, True) == (
        ReuseStop("completion_not_seen", ""),
    )


async def refuses_then_claims_after_a_foreign_call(
    call: Call, feed: Feed, watch: Watch
) -> TurnEndReason:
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

    assert isinstance(reuse, Reuse)
    assert reuse.window.completions == {"done": 2}
    assert reuse.window.entries == ()
    assert reuse.window.in_flight == {FOREIGN.call_id}


async def claims_refused_while_verifying(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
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

    assert isinstance(first, Reuse)
    assert second == ReuseStop("completion_not_seen", "")


async def claims_after_a_rejected_call_without_its_start(
    call: Call, feed: Feed, watch: Watch
) -> TurnEndReason:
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
    assert await reuses_of(claims_after_a_rejected_call_without_its_start, True, True) == (
        ReuseStop("completion_not_seen", ""),
    )


async def claims_after_a_rejected_call(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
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

    assert isinstance(reuse, Reuse)
    assert reuse.window.completions == {None: 1, "done": 1}
    assert reuse.window.entries == ()
    assert reuse.window.in_flight == {FOREIGN.call_id, EDIT.call_id}


@pytest.mark.parametrize(
    ("live", "stop"),
    [
        (FakeLiveProcesses(RUNTIME, RUNTIME | {BUILD}), ReuseStop("strays", f"pid {BUILD.pid}", 1)),
        (FakeLiveProcesses(RUNTIME, UNSCANNED), ReuseStop("no_baseline", SCAN_FAILED)),
    ],
    ids=["strays", "unknown"],
)
async def test_a_claim_with_processes_not_clear_reuses_nothing(
    live: FakeLiveProcesses, stop: ReuseStop
) -> None:
    assert await reuses_of(claims_after_its_start, True, True, live=live) == (stop,)


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_without_a_known_baseline_reuses_nothing() -> None:
    live = FakeLiveProcesses(UNSCANNED)

    assert await reuses_of(claims_after_its_start, True, True, live=live) == (
        ReuseStop("no_baseline", ""),
    )


async def exits(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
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
    desk, _ = build_desk(
        ignore_awaited,
        host=host,
        task_checks=(STEP,),
        launchers={CLAUDE: FedLauncher(host, claims, watch)},
        container_scanner=scanning(FakeLiveProcesses()),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verifier = Verifier(Verification(Steps(True)), lambda: (STEP,), tasks, ignore_awaited, None)
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, desk)
    running = asyncio.create_task(run.run(NotTaken(), ".", place=RUN_PLACE))
    await eventually(watch.waiting, poll=0)

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    await eventually(lambda: replies)

    assert replies == [Reply("The task was cancelled.", is_error=True)]
