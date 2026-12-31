from typing import Any

from orbit.agent.application.ports import Reply
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, Script, send, work_lane_of
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import TRACKED, builder_tasks, built, opening, tree_tracking
from tests.test_recipe_keeping import BASE_DOCKERFILE, CODEC, LISTED, Rig, asks, commands, proposes
from tests.waiting import eventually


def proposes_unkeepable(made: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        async def arming(tool: str, **arguments: Any) -> Reply:
            if tool == "propose_habitat":
                made[0].store.recipe_image_failure = "locked"
            return await call(tool, **arguments)

        return await proposes(made)(arming)

    return script


async def test_recipe_images_that_cant_be_stored_answer_the_builders_proposal() -> None:
    made: list[Rig] = []
    tree = tree_tracking(*TRACKED)
    tree.files[tree.base, "Dockerfile"] = BASE_DOCKERFILE
    checkouts, runtime, steps = WrittenCheckouts(), FakeBuildRuntime(), PlacedSteps()
    session, store, _ = opening(
        runtime,
        steps,
        tree=tree,
        scripts=(asks(), proposes_unkeepable(made), commands(made)),
        checkouts=checkouts,
        habitats=LISTED,
    )
    made.append(Rig(session, store, tree, checkouts, runtime, steps))
    await built(session)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(
        lambda: (
            bool(builder_tasks(session))
            and all(task.status not in UNSETTLED_STATUSES for task in builder_tasks(session))
        )
    )

    [builder] = builder_tasks(session)
    lane = work_lane_of(session)
    assert lane is not None and lane.habitat_wait is not None
    assert lane.habitat_wait.state == "paused"
    assert (builder.status, builder.reason) != ("error", "Error: orbit hit a bug running this task")
    assert len(made[0].builder_replies) == 1
    await session.close()
