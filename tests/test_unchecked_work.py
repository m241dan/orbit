import asyncio
from dataclasses import dataclass, field
from typing import Any

from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.set_runs import SetResult
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.unchecked_work import UNCHECKED_WAIT, word_unchecked_rerun_prompt
from orbit.agent.domain.verification import StepFailure, StepOutcome, VerificationStep
from orbit.protocol import (
    CODER,
    AddTask,
    CancelTurn,
    RemoveTask,
    RunTasks,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    STEP,
    TRIGGERS,
    Call,
    FakeStore,
    FakeTree,
    Script,
    board_of,
    checking,
    send,
    session_for,
    step_outcome,
    work_lane_of,
)
from tests.habitat_fakes import FakeCheckouts
from tests.merge_hold_helpers import NO_REVIEW, STRESS, LandingTree, SetSteps, parts_of
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

NO_COMMIT = "The mirror /state/mirrors/ws.git has no commit c12efa96."
FIX = TaskSpec(prompt="Fix parsing.")
FLAG = TaskSpec(prompt="Add a flag.")


class CheckoutSteps:
    """A step runner whose every run first makes a checkout of its own at ``c1`` in
    :attr:`checkouts`, failing as its make fails, then passes or comes out as the next of
    :attr:`results` says."""

    def __init__(self, checkouts: FakeCheckouts) -> None:
        self.checkouts = checkouts
        self.results: list[bool] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        await self.checkouts.make("ws", "c1", "fails-before-1")
        passed = self.results.pop(0) if self.results else True
        return step_outcome(passed, "all good" if passed else "1 test failed")


@dataclass
class Claims:
    """Scripts that note the prompt each agent was given and the reply to each of its claims; the
    agents whose turn, counted from 1, is in :attr:`held` set :attr:`holding` and work until
    stopped instead of claiming."""

    prompts: list[str] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    held: set[int] = field(default_factory=set)
    holding: asyncio.Event = field(default_factory=asyncio.Event)

    def claims(self) -> Script:
        async def script(call: Call) -> TurnEndReason:
            self.prompts.append((await call("get_task")).text)
            if len(self.prompts) in self.held:
                self.holding.set()
                await asyncio.Event().wait()
            self.replies.append((await call("complete_task", summary="Fix parsing")).text)
            return "completed"

        return script


@dataclass
class Rig:
    session: WorkspaceHost
    tree: FakeTree
    checkouts: FakeCheckouts
    steps: CheckoutSteps
    store: FakeStore
    claims: Claims

    def status(self, task_id: str) -> str:
        return board_of(self.session).get(task_id).status


def rigged(claims: Claims, store: FakeStore | None = None, **parts: Any) -> Rig:
    checkouts = FakeCheckouts(make_failure=NO_COMMIT)
    steps = CheckoutSteps(checkouts)
    tree = FakeTree()
    kept_in = store if store is not None else FakeStore()
    first: tuple[Script, ...] = parts.pop("first", ())
    session, _, _ = session_for(
        *first,
        *(claims.claims() for _ in range(4)),
        verification=checking((STEP,), steps),
        tree=tree,
        store=kept_in,
        **parts,
    )
    return Rig(session, tree, checkouts, steps, kept_in, claims)


async def unchecked_rig(**parts: Any) -> Rig:
    """A host whose first claim of :data:`FIX` Orbit can't make its checkout to check, with
    :data:`FLAG` queued after it; returned once the run has ended there."""
    rig = rigged(Claims(), **parts)
    await send(rig.session, AddTask(task=FIX))
    await send(rig.session, AddTask(task=FLAG))
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.status("1") == "pending" and len(rig.claims.replies) == 1)
    await eventually(lambda: not rig.session._turns.running)
    return rig


async def test_orbits_own_checkout_failing_a_claim_leaves_the_task_waiting_not_failed() -> None:
    rig = await unchecked_rig()
    state = board_of(rig.session).get("1")

    assert state.status == "pending"
    assert state.reason == UNCHECKED_WAIT
    assert NO_COMMIT in state.reason_detail
    assert rig.claims.replies[0].startswith(
        f"Orbit couldn't make a checkout of its own to check your work: {NO_COMMIT}"
    )
    assert "not your work's" in rig.claims.replies[0]
    assert rig.status("2") == "pending"
    assert rig.tree.prepared == [False]
    assert rig.tree.commits == []
    await rig.session.close()


async def test_work_kept_unchecked_hasnt_finished_its_task_for_the_triggers() -> None:
    tidy = Trigger(on="task_finished", role=CODER, prompt="Tidy up")
    rig = await unchecked_rig(triggers={**TRIGGERS, "tidy": tidy})

    assert [state.task.prompt for state in board_of(rig.session).tasks] == [
        FIX.prompt,
        FLAG.prompt,
    ]
    await rig.session.close()


async def test_the_tasks_span_notes_orbits_failure_to_check_the_work() -> None:
    traced = Traced()
    rig = await unchecked_rig(telemetry=traced.telemetry)
    await rig.session.close()

    events = [event for event in traced.task().events if event.name != "orbit.verify.step"]
    assert [(event.name, dict(event.attributes or {})) for event in events] == [
        ("orbit.task.work_unchecked", {"error": NO_COMMIT})
    ]


async def test_the_next_run_checks_the_kept_work_again_before_the_next_task_stashes_it() -> None:
    rig = await unchecked_rig()
    rig.checkouts.make_failure = None

    await send(rig.session, RunTasks())
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.status("1") == "completed"
    assert rig.tree.prepared == [False, True, False]
    assert rig.claims.prompts[1].startswith(word_unchecked_rerun_prompt(FIX.prompt))
    assert rig.claims.replies[1].startswith("All verification steps passed.")
    assert rig.tree.commits[0].startswith("Fix parsing")
    lane = work_lane_of(rig.session)
    assert lane is not None and lane.unchecked == ()
    await rig.session.close()


async def exits_unfetched(call: Call) -> TurnEndReason:
    return "completed"


async def test_the_kept_work_runs_first_though_a_task_before_it_waits_to_run_again() -> None:
    rig = rigged(Claims(), first=(exits_unfetched,))
    await send(rig.session, AddTask(task=FLAG))
    await send(rig.session, AddTask(task=FIX))
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.status("2") == "pending" and len(rig.claims.replies) == 1)
    await eventually(lambda: not rig.session._turns.running)
    assert rig.status("1") == "error"
    rig.checkouts.make_failure = None

    await send(rig.session, RunTasks())
    await eventually(lambda: rig.status("1") == "completed")

    assert rig.tree.prepared == [False, False, True, False]
    assert rig.claims.prompts[1].startswith(word_unchecked_rerun_prompt(FIX.prompt))
    await rig.session.close()


async def test_a_rerun_stopped_by_the_owner_keeps_the_work_to_check_again() -> None:
    rig = await unchecked_rig()
    rig.checkouts.make_failure = None
    rig.claims.held.add(2)

    await send(rig.session, RunTasks())
    await asyncio.wait_for(rig.claims.holding.wait(), 5)
    await send(rig.session, CancelTurn())
    await eventually(lambda: not rig.session._turns.running)

    lane = work_lane_of(rig.session)
    assert lane is not None and lane.unchecked == ("1",)
    assert rig.status("1") != "error"
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.status("1") == "completed")

    assert rig.tree.prepared[2] is True
    assert rig.claims.prompts[2].startswith(word_unchecked_rerun_prompt(FIX.prompt))
    await rig.session.close()


async def test_a_restart_between_keeps_the_work_to_check_again() -> None:
    rig = await unchecked_rig()
    await eventually(lambda: rig.store.saved[-1].unchecked == ("1",))
    await rig.session.close()
    claims = Claims(prompts=rig.claims.prompts)

    again = rigged(claims, store=rig.store, new_id=lambda: "session-2")
    await again.session.open_latest()
    lane = work_lane_of(again.session)
    assert lane is not None and lane.unchecked == ("1",)
    assert again.status("1") == "pending"
    again.checkouts.make_failure = None
    await send(again.session, RunTasks())
    await eventually(lambda: again.status("2") == "completed")

    assert again.status("1") == "completed"
    assert again.tree.prepared == [True, False]
    assert claims.prompts[1].startswith(word_unchecked_rerun_prompt(FIX.prompt))
    await again.session.close()


async def test_a_plain_check_failure_on_the_work_still_fails_the_claim_keeping_nothing() -> None:
    rig = rigged(Claims())
    rig.checkouts.make_failure = None
    rig.steps.results = [False]
    await send(rig.session, AddTask(task=FIX))
    await send(rig.session, RunTasks())
    await eventually(lambda: len(rig.claims.replies) == 1)

    assert "1 test failed" in rig.claims.replies[0]
    assert "kept" not in rig.claims.replies[0]
    lane = work_lane_of(rig.session)
    assert lane is not None and lane.unchecked == ()
    await rig.session.close()


async def test_removing_the_task_lets_go_of_its_kept_work() -> None:
    rig = await unchecked_rig()

    await send(rig.session, RemoveTask(task_id="1"))
    lane = work_lane_of(rig.session)
    await eventually(lambda: lane is not None and lane.unchecked == ())
    rig.checkouts.make_failure = None
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.tree.prepared == [False, False]
    assert rig.claims.prompts[1].startswith(FLAG.prompt)
    await rig.session.close()


class HeldSteps(SetSteps):
    """:class:`SetSteps` whose task checks first make a checkout of their own in
    :attr:`checkouts`, failing as its make fails; the stress set passes once."""

    def __init__(self, checkouts: FakeCheckouts) -> None:
        super().__init__(stress=[True])
        self.checkouts = checkouts

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.set is None:
            await self.checkouts.make("ws", "c1", "fails-before-1")
        return await super().__call__(step, root, place)


async def test_a_held_sets_fix_orbit_couldnt_check_queues_no_other_and_lands_to_lift_the_hold() -> (
    None
):
    checkouts = FakeCheckouts(make_failure=NO_COMMIT)
    claims = Claims()
    session, _, _ = session_for(
        claims.claims(),
        claims.claims(),
        verification=checking((STEP,), HeldSteps(checkouts)),
        sets=(STRESS,),
        tree=LandingTree(),
        triggers=NO_REVIEW,
    )
    _, holds = parts_of(session)
    failure = StepFailure(STRESS.steps[0], "2 stress tests failed")
    await holds.heard(SetResult(STRESS, "base", "nightly", failures=(failure,)))
    await send(session, RunTasks())
    await eventually(lambda: len(claims.replies) == 1 and not session._turns.running)

    assert [state.status for state in board_of(session).tasks] == ["pending"]
    assert holds.held
    checkouts.make_failure = None
    await send(session, RunTasks())
    await eventually(lambda: not holds.held)

    assert [state.status for state in board_of(session).tasks] == ["completed"]
    assert claims.prompts[1].startswith(word_unchecked_rerun_prompt(""))
    await session.close()
