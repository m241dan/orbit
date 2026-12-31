import asyncio
from collections.abc import Callable

from orbit.agent.application.ports import Reply
from orbit.agent.domain.habitat_waits import NEED_INTERRUPTED
from orbit.agent.domain.recipes import REBASE_NEEDS
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import CancelTurn, RunTasks, TurnEndReason
from tests.agent_fakes import Call, Script, gives_up, send, work_lane_of
from tests.habitat_hosts import builder_tasks
from tests.held_needs import Coder, proposes_once, start_asking, until_builders_ended
from tests.recipe_hosts import Rig
from tests.waiting import eventually

MISSING_PROTOC = StepFailed("sh: 1: protoc: not found\n", 127)
MOVED_DOCKERFILE = "FROM wolfi-base:2\n"


def lacks_protoc(made: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        made[0].steps.outcomes["Tests"] = MISSING_PROTOC
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


def moves_the_base(made: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        made[0].tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


async def stopped_and_proven(rerun: Callable[[list[Rig]], Script]) -> Rig:
    """A host whose coder's run is stopped while its need is held, kept as the run's pause, then
    run again once the forge smith's recipe is proven for it, its rerun playing ``rerun``."""
    made: list[Rig] = []
    gate = asyncio.Event()
    coder = Coder()
    rig = await start_asking(coder, proposes_once(made, gate), rerun(made), gives_up, made=made)
    await eventually(lambda: builder_tasks(rig.session) != [])
    await send(rig.session, CancelTurn())
    assert coder.asking is not None
    assert await asyncio.wait_for(coder.asking, 10) == Reply(NEED_INTERRUPTED, is_error=True)
    gate.set()
    await eventually(lambda: [t.status for t in builder_tasks(rig.session)] == ["completed"])
    await send(rig.session, RunTasks())
    return rig


async def test_a_stopped_runs_kept_need_lets_its_rerun_lacking_a_program_pause_again() -> None:
    rig = await stopped_and_proven(lacks_protoc)
    lane = work_lane_of(rig.session)
    assert lane is not None
    await eventually(lambda: lane.habitat_wait is not None and lane.habitat_wait.asks == 2)

    assert lane.habitat_wait is not None
    assert lane.habitat_wait.needs == ("the program protoc, used by Tests",)
    assert (lane.habitat_wait.asks, lane.habitat_wait.state) == (2, "paused")
    await rig.session.close()


async def test_a_stopped_runs_kept_need_lets_its_reruns_rebase_ask_the_forge_smith() -> None:
    rig = await stopped_and_proven(moves_the_base)
    await until_builders_ended(rig, 2)

    lane = work_lane_of(rig.session)
    assert lane is not None
    assert lane.habitat_wait is not None
    assert (lane.habitat_wait.needs, lane.habitat_wait.state) == (REBASE_NEEDS, "paused")
    again = rig.session._board.get("3")
    assert again.task.prompt.startswith(
        "Task 1's habitat recipe was proven over an earlier base, whose recipe has changed since"
    )
    await rig.session.close()


async def test_a_claim_lacking_a_program_while_its_need_is_held_waits_with_that_need() -> None:
    made: list[Rig] = []

    async def claims(call: Call, coder: Coder) -> None:
        await eventually(lambda: made[0].session._waits.asking == "asking")
        made[0].steps.outcomes["Tests"] = MISSING_PROTOC
        await call("complete_task", summary="Add the codec")

    coder = Coder(meanwhile=claims)
    rig = await start_asking(coder, proposes_once(made, asyncio.Event()), made=made)
    lane = work_lane_of(rig.session)
    assert lane is not None
    await eventually(lambda: lane.habitat_wait is not None and lane.habitat_wait.asks == 2)

    assert lane.habitat_wait is not None
    assert lane.habitat_wait.needs == ("the program protoc, used by Tests",)
    assert lane.habitat_wait.state == "paused"
    assert rig.session._board.get("1").status == "pending"
    await rig.session.close()
