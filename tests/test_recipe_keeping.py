from dataclasses import replace

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_waits import NEED_WAIT_LIMIT, HabitatWait
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import CODER, AddTask, RemoveTask, RunTasks, TurnEndReason
from tests.agent_fakes import ROLES, Call, FakeTree, gives_up, send, work_lane_of
from tests.habitat_fakes import (
    HABITAT_ID,
    SLICE_ID,
    FakeBuildRuntime,
    FakeCheckouts,
    PlacedSteps,
    WrittenCheckouts,
)
from tests.habitat_hosts import ON, SETUP, TRACKED, builder_tasks, built, opening, tree_tracking
from tests.held_calls import LengthSleep
from tests.recipe_hosts import (
    BASE_DOCKERFILE,
    BASE_FILES,
    CODEC,
    COPY,
    LISTED,
    NEW_HABITAT,
    NEW_SLICE,
    PROTOC,
    Rig,
    SetupBrokenOnSlice,
    asked_and_proven,
    asks,
    commands,
    make_rig,
    proposes,
)
from tests.recipe_trees import SettingUpTree, StampedTree
from tests.waiting import eventually

KEPT_REPLY = (
    "Orbit proved your habitat and gave it to task 1, which asked for it; it lands with that"
    " task's change. End your turn now."
)
LANDED_REPLY = "Orbit proved your habitat and landed it. End your turn now."


async def test_a_listed_coders_need_is_proven_kept_and_not_landed() -> None:
    rig = await asked_and_proven()

    assert rig.builder_replies == [KEPT_REPLY]
    at_rerun = rig.record_at_rerun
    assert at_rerun is not None
    assert (at_rerun.habitat_digest, at_rerun.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert rig.tree.landed == []
    [image] = rig.kept
    files = {"Dockerfile": PROTOC}
    assert image.name == name_recipe(read_recipe(files))
    assert (image.habitat_digest, image.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert (image.session_id, image.task_id, dict(image.files)) == (
        rig.session._keeper.id,
        "1",
        files,
    )
    assert image.proof_id == rig.store.last_proof_id
    assert image.base_recipe == name_recipe(read_recipe({"Dockerfile": BASE_DOCKERFILE}))
    assert (image.dockerfile_path, image.target) == ("Dockerfile", None)
    assert [image for _, image in rig.images_of("Tests")][:2] == [SLICE_ID, NEW_SLICE]
    await rig.session.close()


async def test_the_coders_rerun_has_the_recipe_in_its_checkout_and_runs_on_its_image() -> None:
    rig = await asked_and_proven()

    assert (FakeTree.path, {"Dockerfile": PROTOC}) in rig.checkouts.written
    assert rig.session._board.get("1").status == "completed"
    assert rig.command_replies[0].startswith("Exit status 0.")
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    assert [image for root, image in rig.images_of("Tests") if root == FakeTree.path] == [NEW_SLICE]
    await rig.session.close()


async def test_a_coders_rerun_for_a_kept_recipe_sets_up_its_tree_on_the_recipes_image() -> None:
    rig = await asked_and_proven(setup=SETUP, tree_type=StampedTree)

    setups = [image for root, image in rig.images_of("setup") if root == FakeTree.path]
    assert setups == [SLICE_ID, NEW_SLICE]
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    await rig.session.close()


async def test_a_rerun_whose_setup_fails_on_the_repositorys_slice_starts_on_the_recipes() -> None:
    runtime = FakeBuildRuntime()
    steps = SetupBrokenOnSlice(runtime, SLICE_ID)
    rig = await asked_and_proven(setup=SETUP, runtime=runtime, steps=steps)

    assert rig.session._board.get("1").status == "completed"
    assert rig.command_replies[0].startswith("Exit status 0.")
    await rig.session.close()


async def test_a_rerun_in_a_copy_sets_up_no_coders_tree() -> None:
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"workspace": "copy"})}
    rig = await asked_and_proven(setup=SETUP, roles=roles)

    assert rig.session._board.get("1").status == "completed"
    assert [root for root, _ in rig.images_of("setup") if root == FakeTree.path] == []
    await rig.session.close()


async def test_a_rerun_whose_setup_fails_on_the_recipes_image_ends_in_error_keeping_its_wait() -> (
    None
):
    made: list[Rig] = []
    runtime = FakeBuildRuntime()
    steps = SetupBrokenOnSlice(runtime, NEW_SLICE, passing=0)
    rig = make_rig((asks(), proposes(made)), made, setup=SETUP, runtime=runtime, steps=steps)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.session._board.get("1").status == "error")

    assert "protoc: not found" in (rig.session._board.get("1").reason or "")
    wait = rig.session._waits.wait
    assert wait is not None and (wait.task_id, wait.state) == ("1", "rerunning")
    await rig.session.close()


async def test_a_rerun_tree_whose_recipes_cant_be_read_fails_before_its_setup() -> None:
    rig = make_rig((), [], setup=SETUP)
    rig.store.recipe_image_read_failure = "database is locked"
    await built(rig.session)
    rig.session._waits.restore(HabitatWait("1", ("protoc",), 1, state="rerunning"))
    assert rig.tree.setup_runners is not None

    with rig.session._waits.arm_tree("1"), pytest.raises(TreeFailed, match="database is locked"):
        await rig.tree.setup_runners.tree(SETUP, FakeTree.path)
    await rig.session.close()

    assert [root for root, _ in rig.images_of("setup") if root == FakeTree.path] == []


async def test_a_rerun_sets_up_on_the_image_kept_for_its_task_whatever_its_files_read() -> None:
    checkouts, runtime, steps = FakeCheckouts(), FakeBuildRuntime(), PlacedSteps()
    tree = SettingUpTree(checkouts, BASE_FILES)
    tree.setup = SETUP

    async def proposes_unread(call: Call) -> TurnEndReason:
        await call("get_task")
        runtime.habitat_id, runtime.slice_id = NEW_HABITAT, NEW_SLICE
        checkouts.copy_changes[COPY] = {"Dockerfile": PROTOC}
        await call("propose_habitat", dockerfile_path="Dockerfile", notes="Adds protoc.")
        return "completed"

    session, _, _ = opening(
        runtime,
        steps,
        tree=tree,
        scripts=(asks(), proposes_unread, completes),
        checkouts=checkouts,
        habitats=LISTED,
        sleep=LengthSleep(NEED_WAIT_LIMIT),
    )
    await built(session)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: session._board.get("1").status == "completed")
    await session.close()

    started = dict(runtime.started)
    setups = [
        started[run.place.container_id].image
        for run in steps.runs
        if (run.name, run.root) == ("setup", FakeTree.path)
    ]
    assert setups == [SLICE_ID, NEW_SLICE]


async def completes(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="Add the codec")
    return "completed"


async def ends_in_error(call: Call) -> TurnEndReason:
    await call("get_task")
    return "error"


async def rerun_ended_in_error() -> Rig:
    made: list[Rig] = []
    rig = make_rig((asks(), proposes(made), ends_in_error, commands(made)), made, setup=SETUP)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.session._board.get("1").status == "error")
    return rig


async def test_a_rerun_ended_in_error_keeps_its_recipe_image_and_runs_again_on_it() -> None:
    rig = await rerun_ended_in_error()
    await eventually(lambda: not rig.session._recipe_cleanup.running)
    assert [image.task_id for image in rig.store.recipe_images] == ["1"]

    await send(rig.session, RunTasks())
    await eventually(lambda: rig.session._board.get("1").status == "completed")

    setups = [image for root, image in rig.images_of("setup") if root == FakeTree.path]
    assert setups[-1:] == [NEW_SLICE]
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    await rig.session.close()


async def test_a_rerun_ended_in_error_lets_go_of_its_recipe_image_once_removed() -> None:
    rig = await rerun_ended_in_error()

    await send(rig.session, RemoveTask(task_id="1"))
    await eventually(lambda: rig.store.recipe_images == ())

    assert rig.session._waits.wait is None
    await rig.session.close()


async def test_an_unlisted_workspaces_need_lands_the_proposal_as_before() -> None:
    rig = await asked_and_proven(ON)

    assert rig.builder_replies == [LANDED_REPLY]
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert rig.store.recipe_images == ()
    assert all(path != FakeTree.path for path, _ in rig.checkouts.written)
    await rig.session.close()


async def paused() -> WorkspaceHost:
    tree = tree_tracking(*TRACKED)
    tree.files[tree.base, "Dockerfile"] = BASE_DOCKERFILE
    session, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree,
        scripts=(asks(), gives_up),
        checkouts=WrittenCheckouts(),
        habitats=LISTED,
        sleep=LengthSleep(NEED_WAIT_LIMIT),
    )
    await built(session)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: [t.status for t in builder_tasks(session)] == ["gave_up"])
    return session


async def test_a_recipe_kept_for_another_task_or_session_leaves_the_run_paused() -> None:
    session = await paused()
    image = RecipeImage(
        "recipe:x",
        NEW_HABITAT,
        NEW_SLICE,
        (),
        1,
        session._keeper.id,
        "1",
        {},
        "recipe:y",
        None,
        None,
    )

    await session._see_recipe(replace(image, session_id="another"))
    await session._see_recipe(replace(image, task_id="9"))

    lane = work_lane_of(session)
    assert lane is not None and lane.habitat_wait is not None
    assert lane.habitat_wait.state == "paused"
    assert session._board.get("1").status == "pending"
    await session.close()
