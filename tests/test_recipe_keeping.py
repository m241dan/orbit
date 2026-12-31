from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_waits import NEED_WAIT_LIMIT
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import AddTask, RunTasks
from tests.agent_fakes import FakeTree, gives_up, send, work_lane_of
from tests.habitat_fakes import (
    HABITAT_ID,
    SLICE_ID,
    FakeBuildRuntime,
    PlacedSteps,
    WrittenCheckouts,
)
from tests.habitat_hosts import ON, TRACKED, builder_tasks, built, opening, tree_tracking
from tests.held_calls import LengthSleep
from tests.recipe_hosts import (
    BASE_DOCKERFILE,
    CODEC,
    LISTED,
    NEW_HABITAT,
    NEW_SLICE,
    PROTOC,
    asked_and_proven,
    asks,
)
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


async def test_an_unlisted_workspaces_need_lands_the_proposal_as_today() -> None:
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
