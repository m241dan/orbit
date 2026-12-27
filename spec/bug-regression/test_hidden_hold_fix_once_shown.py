from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, cast

from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import StoreFailed
from orbit.agent.application.set_runs import SetResult
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.roles import built_in_roles
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.verification import CheckSet, StepFailure, VerificationStep
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.protocol import BUILT_IN_ROLE_NAMES, Event

STEP = VerificationStep("Mutation", ("mutate",), "mutate")
SHOWN = CheckSet("mutation", (STEP,), "holds_merges")
HIDDEN = CheckSet("mutation", (STEP,), "holds_merges", visibility="hidden")
HIDDEN_REPORT = "The hidden step Mutation failed. Its command's output isn't shown to you"
NOW = datetime(2026, 12, 27, tzinfo=UTC)
ROLES = built_in_roles(
    read_built_in_roles(), {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
)


class StillTree:
    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        return []


class EmptyStore:
    async def load_merge_holds(self) -> tuple[AnyHold, ...]:
        return ()

    async def save_merge_holds(self, holds: Sequence[AnyHold]) -> None:
        return None


class RunningHalt:
    halted = False

    def fail(self, write: FailedWrite, error: StoreFailed) -> None:
        return None

    def check(self) -> None:
        return None


async def ignore_event(event: Event) -> None:
    return None


async def test_a_hold_recorded_hidden_asks_for_the_behaviour_once_its_set_is_shown() -> None:
    tasks = Tasks(TaskBoard(), ignore_event)
    parts = HoldParts(
        tasks,
        lambda: ROLES,
        cast(Any, StillTree()),
        ignore_event,
        cast(Any, EmptyStore()),
        RunningHalt(),
        lambda role: None,
        lambda name, trigger: None,
    )
    holds = MergeHolds((HIDDEN,), 3, parts)
    board = tasks.board
    failure = StepFailure(STEP, "3 mutants survived")
    await holds.heard(SetResult(HIDDEN, "c4", "nightly", failures=(failure,)))
    fix = board.tasks[0].id
    board.set_status(fix, "gave_up", NOW)

    await holds.use_sets((SHOWN,))
    await holds.hear_unlanded_fix(board.get(fix))

    nxt = board.tasks[0]
    assert nxt.id != fix
    assert HIDDEN_REPORT in nxt.task.prompt
