from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.set_runs import SetResult
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.verification import (
    CheckSet,
    StepFailure,
    VerificationStep,
    word_hidden_fix_report,
)
from orbit.execution import ignore_awaited, ignore_change
from tests.agent_fakes import ROLES, FakeHalt, FakeStore, FakeTree
from tests.task_clocks import NOW

STEP = VerificationStep("Stress tests", ("stress",), "stress")
STRESS = CheckSet("stress", (STEP,), "holds_merges")
HIDDEN_STRESS = CheckSet("stress", (STEP,), "holds_merges", visibility="hidden")
SECRET = "SECRET-MARKER"


def build_holds(tasks: Tasks, holding: tuple[CheckSet, ...]) -> MergeHolds:
    parts = HoldParts(
        tasks,
        lambda: ROLES,
        FakeTree(),
        ignore_awaited,
        FakeStore(),
        FakeHalt(),
        ignore_change,
        ignore_change,
    )
    return MergeHolds(holding, 3, parts)


async def test_a_hold_recorded_hidden_asks_for_the_behaviour_once_its_set_is_shown() -> None:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    holds = build_holds(tasks, (HIDDEN_STRESS,))
    board = tasks.board
    await holds.heard(
        SetResult(HIDDEN_STRESS, "c4", "nightly", failures=(StepFailure(STEP, SECRET),))
    )
    fix = board.tasks[0].id
    board.set_status(fix, "gave_up", NOW)

    await holds.use_sets((STRESS,))
    await holds.hear_unlanded_fix(board.get(fix))

    nxt = board.tasks[0]
    assert nxt.id != fix
    assert word_hidden_fix_report(STEP) in nxt.task.prompt
    assert "Its output:" not in nxt.task.prompt and SECRET not in nxt.task.prompt
