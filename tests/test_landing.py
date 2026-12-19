"""Landing finished work: committing it in the coder's tree and merging it into the base."""

import asyncio
from collections.abc import AsyncIterator, Callable
from functools import partial
from typing import Any

import pytest

from orbit.agent.application.ports import (
    Merge,
)
from orbit.agent.application.startup_check import StartupCheck
from orbit.agent.application.usage_monitor import UsageMonitor
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.verification import StepKilled, failure_report
from orbit.protocol import (
    GIT_FAILED,
    ErrorOccurred,
    Event,
    MergeResult,
    Notice,
    TaskMerged,
    TaskSpec,
    TurnEndReason,
    VerificationStarted,
)
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    ROLES,
    STEP,
    Call,
    FakeTree,
    Steps,
    board,
    claims_done,
    ended_unverified,
    gives_up,
    keeps_claiming,
    no_usage,
    payloads,
    run,
    session_for,
    statuses,
    verified,
)
from tests.habitat_path import HOST_PATH
from tests.loop_quiet import quiet_within

adds_the_flag = partial(claims_done, summary="Add the --fast flag")


async def test_finished_work_is_done_in_the_tree_then_committed_and_merged() -> None:
    tree = FakeTree()
    steps = Steps(True)
    session, _, launcher = session_for(adds_the_flag, verification=verified(steps), tree=tree)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="Make it faster.")), 5)

    assert tree.prepared == [False]
    assert launcher.launches[0].cwd == tree.path
    assert steps.roots == [tree.path]
    [message] = tree.commits
    assert message.startswith("Add the --fast flag\n\n")
    assert "Make it faster." in message
    assert TaskMerged(task_id="1", result="merged", commit="c1") in events
    assert statuses(events) == ["completed"]


async def test_work_that_did_not_pass_is_not_committed() -> None:
    tree = FakeTree()
    session, _, _ = session_for(gives_up, tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    assert tree.commits == []
    assert not any(isinstance(e, TaskMerged) for e in events)
    assert statuses(events) == ["gave_up"]


async def test_a_fallback_fix_continues_from_the_failed_work() -> None:
    tree = FakeTree()
    session, _, _ = session_for(
        keeps_claiming,
        adds_the_flag,
        verification=verified(Steps(False, False, True)),
        limits=Limits(max_attempts=1),
        tree=tree,
    )
    events = await asyncio.wait_for(run(session), 5)
    assert tree.prepared == [False, True]
    [message] = tree.commits
    # The fix's commit quotes the failed step and command, not the output in its prompt.
    assert "Fix the failed verification step: Unit tests\n\n" in message
    assert "pytest" in message and "1 test failed" not in message
    assert statuses(events) == ["completed", "completed"]


async def test_work_rebased_onto_a_moved_base_is_verified_again_before_merging() -> None:
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    steps = Steps(True, True)
    session, _, _ = session_for(adds_the_flag, verification=verified(steps), tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    assert steps.runs == ["Unit tests", "Unit tests"]
    assert TaskMerged(task_id="1", result="merged", commit="c1") in events
    assert statuses(events) == ["completed"]


async def test_rebased_work_in_a_role_that_is_not_verified_lands_without_checks() -> None:
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    steps = Steps()
    roles = {**ROLES, "docs-writer": ROLES["coder"].model_copy(update={"verify": False})}
    session, _, _ = session_for(adds_the_flag, verification=verified(steps), tree=tree, roles=roles)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="Docs.", role="docs-writer")), 5)
    assert steps.runs == []
    assert not any(isinstance(e, VerificationStarted) for e in events)
    assert TaskMerged(task_id="1", result="merged", commit="c1") in events
    assert statuses(events) == ["completed"]


async def test_rebased_work_that_fails_verification_falls_back() -> None:
    tree = FakeTree(Merge("rebased"))
    session, _, launcher = session_for(
        adds_the_flag, adds_the_flag, verification=verified(Steps(True, False, True)), tree=tree
    )
    events = await asyncio.wait_for(run(session), 5)
    first, fix = board(events)
    assert fix.fixes == first.id
    assert len(launcher.launches) == 2
    assert tree.prepared == [False, True]
    assert statuses(events) == ["completed", "completed"]


async def test_rebased_work_that_fails_verification_says_it_failed_after_rebasing() -> None:
    tree = FakeTree(Merge("rebased"))
    session, _, _ = session_for(
        adds_the_flag, adds_the_flag, verification=verified(Steps(True, False, True)), tree=tree
    )
    events = await asyncio.wait_for(run(session), 5)

    first = ended_unverified(events, "1")
    assert first.reason == "Unit tests failed after rebasing"
    assert first.reason_detail == failure_report(STEP, "1 test failed")


async def test_rebased_work_whose_recheck_is_killed_every_time_fails_without_a_fix() -> None:
    tree = FakeTree(Merge("rebased"))
    killed = StepKilled("Killed")
    steps = Steps(True, killed, killed, killed)
    session, _, launcher = session_for(adds_the_flag, verification=verified(steps), tree=tree)
    events = await asyncio.wait_for(run(session), 5)

    [first] = board(events)
    assert (first.status, first.reason) == (
        "unverified",
        "Unit tests was killed, likely out of memory",
    )
    assert len(launcher.launches) == 1


async def test_work_that_cannot_be_merged_stays_completed_with_the_reason() -> None:
    results: tuple[MergeResult, ...] = ("conflict", "blocked", "detached")
    for result in results:
        tree = FakeTree(Merge(result, "why it didn't merge"))
        session, _, _ = session_for(adds_the_flag, tree=tree)
        events = await asyncio.wait_for(run(session), 5)
        merged = TaskMerged(task_id="1", result=result, detail="why it didn't merge", commit="c1")
        assert merged in events
        assert statuses(events) == ["completed"]


async def test_a_tree_that_cannot_be_prepared_fails_the_task() -> None:
    tree = FakeTree(broken="Setting up the coder's tree failed: no network")
    session, _, launcher = session_for(adds_the_flag, adds_the_flag, tree=tree)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a"), TaskSpec(prompt="b")), 5)
    assert launcher.launches == []
    assert statuses(events) == ["error", "error"]
    assert (
        ErrorOccurred(code=GIT_FAILED, message="Setting up the coder's tree failed: no network")
        in events
    )


async def test_leftovers_from_earlier_runs_are_announced_once_at_the_start() -> None:
    tree = FakeTree(leftovers=("2 commits on orbit/coder not yet merged into main.",))
    session, _, _ = session_for(tree=tree)
    stream = payloads(session)
    first = [await anext(stream) for _ in range(3)]
    assert first[1:] == [
        Notice(message=NO_STEPS_NOTE),
        Notice(message="2 commits on orbit/coder not yet merged into main."),
    ]
    # A second listener isn't told again.
    waiting = asyncio.ensure_future(anext(payloads(session)))
    await quiet_within(0.01)
    assert not waiting.done()
    waiting.cancel()


class SlowTree(FakeTree):
    """A tree whose leftovers are only found once ``found`` is set."""

    def __init__(self, *leftovers: str) -> None:
        super().__init__(leftovers=leftovers)
        self.asked = asyncio.Event()
        self.found = asyncio.Event()

    async def leftovers(self) -> list[str]:
        self.asked.set()
        await self.found.wait()
        return await super().leftovers()


def recorded(start: Callable[[Any], None], name: str, started: list[str]) -> Callable[[Any], None]:
    """``start``, noting ``name`` in ``started`` on each call."""

    def wrapper(self: Any) -> None:
        started.append(name)
        start(self)

    return wrapper


async def listen(stream: AsyncIterator[Event], seen: list[Event]) -> None:
    async for event in stream:
        seen.append(event)


async def test_a_listener_cancelled_while_leftovers_are_found_still_starts_the_background(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []
    for part, name in ((StartupCheck, "startup"), (UsageMonitor, "usage")):
        monkeypatch.setattr(part, "start", recorded(part.start, name, started))
    tree = SlowTree("2 commits on orbit/coder not yet merged into main.")
    steps = Steps(True)
    session, _, _ = session_for(
        verification=verified(steps),
        tree=tree,
        check_at_startup=True,
        habitats=HOST_PATH,
        usage=no_usage,
    )
    first = asyncio.ensure_future(anext(payloads(session)))
    await tree.asked.wait()
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    tree.found.set()
    seen: list[Event] = []
    listening = asyncio.ensure_future(listen(payloads(session), seen))
    await quiet_within(0.01)
    listening.cancel()
    await asyncio.gather(listening, return_exceptions=True)
    # The startup check starts as session_started's triggers fire, after the usage monitor.
    assert started == ["usage", "startup"]
    assert not any(isinstance(e, Notice) and "orbit/coder" in e.message for e in seen)
    await session.close()


async def test_a_listener_cancelled_after_close_doesnt_start_the_background(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []
    for part, name in ((StartupCheck, "startup"), (UsageMonitor, "usage")):
        monkeypatch.setattr(part, "start", recorded(part.start, name, started))
    tree = SlowTree("2 commits on orbit/coder not yet merged into main.")
    session, _, _ = session_for(
        verification=verified(Steps(True)),
        tree=tree,
        check_at_startup=True,
        habitats=HOST_PATH,
        usage=no_usage,
    )
    first = asyncio.ensure_future(anext(payloads(session)))
    await tree.asked.wait()
    await session.close()
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    assert started == []


async def test_listening_first_after_close_doesnt_start_the_background(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []
    for part, name in ((StartupCheck, "startup"), (UsageMonitor, "usage")):
        monkeypatch.setattr(part, "start", recorded(part.start, name, started))
    session, _, _ = session_for(
        verification=verified(Steps(True)),
        check_at_startup=True,
        habitats=HOST_PATH,
        usage=no_usage,
    )
    await session.close()
    listening = asyncio.ensure_future(listen(payloads(session), []))
    await quiet_within(0.01)
    listening.cancel()
    await asyncio.gather(listening, return_exceptions=True)
    assert started == []


async def test_without_a_tree_tasks_work_in_the_workspaces_directory() -> None:
    steps = Steps(True)
    session, _, launcher = session_for(
        adds_the_flag, verification=verified(steps), root="/src/project"
    )
    await asyncio.wait_for(run(session), 5)
    assert launcher.launches[0].cwd == "/src/project"
    assert steps.roots == ["/src/project"]


async def test_a_base_that_keeps_moving_leaves_the_work_unmerged() -> None:
    tree = FakeTree(*[Merge("rebased")] * 4)
    steps = Steps(True, True, True, True)
    session, _, _ = session_for(adds_the_flag, verification=verified(steps), tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    [merged] = [e for e in events if isinstance(e, TaskMerged)]
    assert merged.result == "rebased" and "kept moving" in merged.detail
    assert len(steps.runs) == 4  # The claim, then once after each rebase.
    assert statuses(events) == ["completed"]


async def test_work_merged_on_the_last_allowed_rebase_is_reported_merged() -> None:
    tree = FakeTree(*[Merge("rebased")] * 3, Merge("merged"))
    steps = Steps(True, True, True, True)
    session, _, _ = session_for(adds_the_flag, verification=verified(steps), tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    [merged] = [e for e in events if isinstance(e, TaskMerged)]
    assert merged.result == "merged" and merged.detail == ""
    assert len(steps.runs) == 4  # The claim, then once after each rebase.


async def test_without_verification_rebased_work_is_merged_straight_away() -> None:
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    session, _, _ = session_for(adds_the_flag, tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    assert TaskMerged(task_id="1", result="merged", commit="c1") in events


async def test_the_commit_lists_the_fixes_made_after_verification() -> None:
    async def fixes_once(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("complete_task", summary="Add the --fast flag")
        await call("complete_task", summary="Fix the failing test")
        return "completed"

    tree = FakeTree()
    session, _, _ = session_for(fixes_once, verification=verified(Steps(False, True)), tree=tree)
    await asyncio.wait_for(run(session), 5)
    [message] = tree.commits
    assert message.startswith("Add the --fast flag\n")
    assert message.endswith("Fixed after verification:\n- Fix the failing test")


async def test_commits_an_agent_made_itself_count_as_its_work() -> None:
    tree = FakeTree(empty=True)

    async def commits_itself(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.agent_commits += 1
        await call("complete_task", summary="Did it and committed")
        return "completed"

    session, _, _ = session_for(commits_itself, tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    assert TaskMerged(task_id="1", result="merged", commit="c1") in events


async def test_no_new_commit_means_nothing_landed() -> None:
    tree = FakeTree(empty=True)
    session, _, _ = session_for(adds_the_flag, tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    assert TaskMerged(task_id="1", result="merged", commit="") in events


async def test_files_the_checks_create_are_ignored_with_a_notice() -> None:
    tree = FakeTree()
    tree.untracked_sets = [frozenset({"notes.md"}), frozenset({"notes.md", "__pycache__/"})]
    session, _, _ = session_for(adds_the_flag, verification=verified(Steps(True)), tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    assert tree.ignored == [{"__pycache__/"}]
    notices = [e.message for e in events if isinstance(e, Notice)]
    assert len(notices) == 1 and "__pycache__/" in notices[0] and ".gitignore" in notices[0]


async def test_checks_that_create_nothing_need_no_notice() -> None:
    tree = FakeTree()
    session, _, _ = session_for(adds_the_flag, verification=verified(Steps(True)), tree=tree)
    events = await asyncio.wait_for(run(session), 5)
    assert tree.ignored == []
    assert not any(isinstance(e, Notice) for e in events)
