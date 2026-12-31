from dataclasses import replace

from orbit.agent.domain.habitat_waits import NEED_WAIT_LIMIT, HabitatWait
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, FakeTree, Script, send, work_lane_of
from tests.habitat_hosts import builder_tasks, built
from tests.held_calls import LengthSleep
from tests.recipe_hosts import (
    CODEC,
    COPY,
    NEW_HABITAT,
    NEW_SLICE,
    PROTOC,
    Rig,
    asks,
    commands,
    make_rig,
)
from tests.waiting import eventually

ORBIT_BUG = "Error: orbit hit a bug running this task"


def proposes_unkept(made: list[Rig], failure: str) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        rig = made[0]
        rig.store.recipe_image_failure = failure
        rig.runtime.habitat_id, rig.runtime.slice_id = NEW_HABITAT, NEW_SLICE
        rig.checkouts.copy_changes[COPY] = {"Dockerfile": PROTOC}
        reply = await call("propose_habitat", dockerfile_path="Dockerfile", notes="Adds protoc.")
        rig.builder_replies.append(reply.text)
        return "completed"

    return script


async def unkept(builder: Script, made: list[Rig], sleep: LengthSleep) -> Rig:
    rig = make_rig((asks(), builder, commands(made)), made, sleep=sleep)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(
        lambda: (
            bool(builder_tasks(rig.session))
            and all(state.status not in UNSETTLED_STATUSES for state in builder_tasks(rig.session))
        )
    )
    return rig


def is_settled_unkept(rig: Rig, failure: str) -> bool:
    [builder] = builder_tasks(rig.session)
    written = [path for path, _ in rig.checkouts.written if path == FakeTree.path]
    return (
        rig.builder_replies[0].startswith(UNKEPT.format(failure))
        and builder.reason != ORBIT_BUG
        and is_paused(rig)
        and not written
    )


def is_paused(rig: Rig) -> bool:
    lane = work_lane_of(rig.session)
    wait = None if lane is None else lane.habitat_wait
    return wait is not None and (wait.task_id, wait.state) == ("1", "paused")


UNKEPT = "The proven habitat couldn't be kept for the task that asked for it: {}"


async def test_a_held_coders_recipe_that_cant_be_stored_answers_the_builder_and_pauses() -> None:
    made: list[Rig] = []
    rig = await unkept(proposes_unkept(made, "disk full"), made, LengthSleep())

    assert is_settled_unkept(rig, "disk full")
    assert rig.store.recipe_images == ()
    assert {NEW_HABITAT, NEW_SLICE}.isdisjoint(rig.runtime.images)
    await rig.session.close()


async def test_a_paused_coders_recipe_that_cant_be_stored_keeps_its_wait() -> None:
    made: list[Rig] = []
    rig = await unkept(proposes_unkept(made, "disk full"), made, LengthSleep(NEED_WAIT_LIMIT))

    assert is_settled_unkept(rig, "disk full")
    assert {NEW_HABITAT, NEW_SLICE}.isdisjoint(rig.runtime.images)
    await rig.session.close()


def starts(started: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        started.append("coder")
        await call("get_task")
        return "completed"

    return script


async def rerun_unprepared(rig: Rig) -> None:
    rig.session._waits.restore(WAIT)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.session._board.get("1").status == "error")


WAIT = HabitatWait("1", ("protoc",), 1, state="rerunning")


async def test_a_rerun_whose_recipe_cant_be_written_ends_in_error_before_its_agent() -> None:
    started: list[str] = []
    rig = make_rig((starts(started),), [])
    await built(rig.session)
    await rig.session._recipe_images.keep(replace(IMAGE, session_id=rig.session._keeper.id))
    rig.checkouts.read_failure = "checkout gone"

    await rerun_unprepared(rig)

    assert rig.session._board.get("1").reason == "Error: checkout gone"
    assert started == []
    assert rig.session._waits.wait == WAIT
    await rig.session.close()


async def test_a_rerun_whose_recipes_cant_be_read_ends_in_error_before_its_agent() -> None:
    started: list[str] = []
    rig = make_rig((starts(started),), [])
    rig.store.recipe_image_read_failure = "locked"
    await built(rig.session)

    await rerun_unprepared(rig)

    assert rig.session._board.get("1").reason == "Error: locked"
    assert started == []
    assert rig.session._waits.wait == WAIT
    await rig.session.close()


async def test_a_rerun_unprepared_once_runs_again_with_its_recipe() -> None:
    started: list[str] = []
    rig = make_rig((starts(started),), [])
    rig.store.recipe_image_read_failure = "locked"
    await built(rig.session)
    await rerun_unprepared(rig)
    rig.store.recipe_image_read_failure = None
    rig.store.recipe_images = (replace(IMAGE, session_id=rig.session._keeper.id),)

    await send(rig.session, RunTasks())
    await eventually(lambda: started == ["coder"])

    assert (FakeTree.path, {"Dockerfile": PROTOC}) in rig.checkouts.written
    await rig.session.close()


IMAGE = RecipeImage(
    name_recipe(read_recipe({"Dockerfile": PROTOC})),
    NEW_HABITAT,
    NEW_SLICE,
    (),
    1,
    "s1",
    "1",
    {"Dockerfile": PROTOC},
    name_recipe(read_recipe({})),
    "Dockerfile",
    None,
)
