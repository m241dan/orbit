import asyncio

import pytest

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.ports import KilledForMemory, Reply, TreeFailed
from orbit.agent.domain.agent_task import REFUSALS
from orbit.agent.domain.habitat_settings import find_memory_gate
from orbit.agent.domain.habitat_waits import (
    NEED_INTERRUPTED,
    NEED_PENDING,
    NEED_RESTARTED,
    NEED_WAIT_LIMIT,
    BuilderDone,
    BuilderFailed,
    HabitatNeed,
    HabitatWait,
    word_need_proven,
    word_need_refused,
    word_need_reply,
    word_recipe_unset,
    word_recipe_unwritten,
)
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import CODER, HABITAT_BUILDER, AddTask, CancelTurn, RunTasks, TurnEndReason
from tests.agent_fakes import (
    ROLES,
    Call,
    FakeTree,
    desk_of,
    gives_up,
    send,
    work_lane_of,
)
from tests.habitat_fakes import HABITAT_ID, SLICE_ID, FakeBuildRuntime
from tests.habitat_hosts import ON, SETUP, builder_tasks, built, opening
from tests.held_calls import LengthSleep
from tests.held_needs import (
    PROTOC_NEED,
    Coder,
    HeldCommands,
    UnwritableWork,
    proposes_once,
    runs_protoc,
    start_asking,
    until_builders_ended,
    until_ended,
)
from tests.loop_quiet import quiet_within
from tests.recipe_hosts import (
    BASE_FILES,
    CODEC,
    LISTED,
    NEW_HABITAT,
    NEW_SLICE,
    PROTOC,
    Rig,
    SetupBrokenOnSlice,
    commands,
    make_rig,
)
from tests.waiting import eventually

QUIET = 0.15
ALLOW_LIST = LISTED.model_copy(update={"network": "allow-list", "public_registries": ()})


async def test_a_proven_need_answers_with_what_was_added_and_the_next_command_uses_it() -> None:
    made: list[Rig] = []
    coder = Coder(runs_protoc)
    rig = await start_asking(coder, proposes_once(made), made=made)
    await until_ended(rig)

    need, command = coder.replies
    assert need == Reply(word_need_proven(("protoc",), ("Dockerfile",)))
    assert (FakeTree.path, {"Dockerfile": PROTOC}) in rig.checkouts.written
    assert command.text.startswith("Exit status 0.")
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    assert [image for root, image in rig.images_of("Tests") if root == FakeTree.path] == [NEW_SLICE]
    assert rig.session._board.get("1").status == "completed"
    assert len(coder.prompts) == 1
    await rig.session.close()


async def test_a_proven_needs_image_is_held_by_the_run_until_it_ends() -> None:
    made: list[Rig] = []
    held: list[bool] = []

    async def sees_held(call: Call, coder: Coder) -> None:
        held.append(NEW_SLICE in made[0].session._images.held)

    coder = Coder(sees_held)
    rig = await start_asking(coder, proposes_once(made), made=made)
    await until_ended(rig)

    assert held == [True]
    await eventually(lambda: NEW_SLICE not in rig.session._images.held)
    await rig.session.close()


async def test_a_command_in_flight_as_a_need_is_proven_ends_on_the_old_image_before_the_write() -> (
    None
):
    made: list[Rig] = []
    gate = asyncio.Event()
    steps = HeldCommands()
    written_while_held: list[bool] = []
    commanded: list[Reply] = []

    async def runs_meanwhile(call: Call, coder: Coder) -> None:
        command = asyncio.ensure_future(call("run_command", command="protoc --version"))
        await asyncio.wait_for(steps.holding.wait(), 10)
        gate.set()
        await eventually(lambda: made[0].builder_replies != [])
        await quiet_within(QUIET)
        written_while_held.append(is_written(made[0]))
        steps.opened.set()
        commanded.append(await command)

    coder = Coder(meanwhile=runs_meanwhile)
    rig = await start_asking(coder, proposes_once(made, gate), made=made, steps=steps)
    await until_ended(rig)

    assert written_while_held == [False]
    assert [reply.text[:14] for reply in commanded] == ["Exit status 0."]
    assert coder.replies == [Reply(word_need_proven(("protoc",), ("Dockerfile",)))]
    assert is_written(rig)
    assert rig.images_of("command") == [(FakeTree.path, SLICE_ID)]
    await rig.session.close()


def is_written(rig: Rig) -> bool:
    return (FakeTree.path, {"Dockerfile": PROTOC}) in rig.checkouts.written


async def test_a_forge_smith_giving_up_answers_with_its_reason_and_keeps_the_image() -> None:
    coder = Coder(runs_protoc)
    rig = await start_asking(coder, gives_up)
    await until_ended(rig)

    need, _ = coder.replies
    assert need == Reply(word_need_refused("blocked"), is_error=True)
    assert (rig.record.state, rig.record.slice_digest) == ("proven", SLICE_ID)
    assert rig.images_of("command") == [(FakeTree.path, SLICE_ID)]
    assert rig.store.recipe_images == ()
    await rig.session.close()


async def test_the_host_tells_a_forge_smith_done_apart_from_one_giving_up() -> None:
    made: list[Rig] = []
    proven = await start_asking(Coder(runs_protoc), proposes_once(made), made=made)
    refused = await start_asking(Coder(runs_protoc), gives_up)
    await until_builders_ended(proven)
    await until_builders_ended(refused)

    done = await proven.session._wait_for_builder(builder_tasks(proven.session)[0].id)
    failed = await refused.session._wait_for_builder(builder_tasks(refused.session)[0].id)

    assert (done, failed) == (BuilderDone(), BuilderFailed("blocked"))
    await proven.session.close()
    await refused.session.close()


async def test_a_last_failed_proposal_answers_with_its_failure_and_keeps_the_habitat() -> None:
    made: list[Rig] = []

    async def fails(call: Call) -> TurnEndReason:
        await call("get_task")
        made[0].runtime.build_failure = "no such image"
        for _ in range(3):
            await call("propose_habitat", dockerfile_path="Dockerfile", notes="Adds protoc.")
        return "completed"

    coder = Coder()
    rig = await start_asking(coder, fails, made=made)
    await until_ended(rig)

    assert coder.replies == [
        Reply(word_need_refused("Build failed:\nno such image"), is_error=True)
    ]
    assert (rig.record.state, rig.record.habitat_digest) == ("proven", HABITAT_ID)
    assert [state.status for state in builder_tasks(rig.session)] == ["gave_up"]
    await rig.session.close()


async def test_a_need_unanswered_in_25_minutes_pauses_the_run_and_the_rerun_keeps_the_files() -> (
    None
):
    made: list[Rig] = []
    sleep, gate = LengthSleep(), asyncio.Event()
    coder = Coder()
    rig = await start_asking(
        coder, proposes_once(made, gate), commands(made), made=made, sleep=sleep
    )
    await eventually(lambda: NEED_WAIT_LIMIT in sleep.asked)
    sleep.gates[NEED_WAIT_LIMIT].set()
    await eventually(lambda: coder.replies != [])
    lane = work_lane_of(rig.session)
    assert lane is not None
    await eventually(lambda: rig.session._board.get("1").status == "pending")
    wait = lane.habitat_wait
    assert wait is not None and (wait.state, wait.asks) == ("paused", 1)

    gate.set()
    await until_ended(rig)

    assert coder.replies == [Reply(word_need_reply())]
    assert rig.builder_replies[0].startswith("Orbit proved your habitat and gave it to task 1")
    assert (FakeTree.path, {"Dockerfile": PROTOC}) in rig.checkouts.written
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    assert builder_tasks(rig.session)[0].task.prompt.count("protoc") == 1
    await rig.session.close()


async def test_a_proposal_waiting_for_the_owner_pauses_the_run() -> None:
    made: list[Rig] = []
    coder = Coder()
    rig = await start_asking(
        coder, proposes_once(made, allowed_hosts=["pypi.org"]), made=made, habitats=ALLOW_LIST
    )
    await eventually(lambda: coder.replies != [])
    await eventually(lambda: rig.session._board.get("1").status == "pending")

    assert coder.replies == [Reply(word_need_reply())]
    lane = work_lane_of(rig.session)
    assert lane is not None and lane.habitat_wait is not None
    assert lane.habitat_wait.state == "paused"
    assert rig.session._proposals is not None and rig.session._proposals.awaiting is not None
    await rig.session.close()


async def test_a_second_need_while_one_is_held_is_refused() -> None:
    made: list[Rig] = []
    gate = asyncio.Event()

    async def asks_again(call: Call, coder: Coder) -> None:
        await eventually(lambda: builder_tasks(made[0].session) != [])
        coder.replies.append(await call("needs_habitat", **PROTOC_NEED))
        gate.set()

    coder = Coder(meanwhile=asks_again)
    rig = await start_asking(coder, proposes_once(made, gate), made=made)
    await until_ended(rig)

    assert coder.replies == [
        Reply(NEED_PENDING, is_error=True),
        Reply(word_need_proven(("protoc",), ("Dockerfile",))),
    ]
    assert len(builder_tasks(rig.session)) == 1
    await rig.session.close()


async def test_a_need_after_an_ending_starts_a_new_wait_whose_copy_carries_the_recipe() -> None:
    made: list[Rig] = []

    async def asks_again(call: Call, coder: Coder) -> None:
        coder.replies.append(await call("needs_habitat", needs=["buf"], reason="It lints."))

    coder = Coder(asks_again)
    rig = await start_asking(coder, proposes_once(made), gives_up, made=made)
    await until_ended(rig)
    await until_builders_ended(rig, 2)

    proven, refused = coder.replies
    assert proven == Reply(word_need_proven(("protoc",), ("Dockerfile",)))
    assert refused == Reply(word_need_refused("blocked"), is_error=True)
    second, first = builder_tasks(rig.session)
    assert "buf" in second.task.prompt and "buf" not in first.task.prompt
    copies = [path for path, files in rig.checkouts.written if files == {"Dockerfile": PROTOC}]
    assert "/state/checkouts/w1/copy-2" in copies
    await rig.session.close()


async def test_a_held_need_is_answered_when_the_turn_is_cancelled() -> None:
    made: list[Rig] = []
    gate = asyncio.Event()
    coder = Coder()
    rig = await start_asking(coder, proposes_once(made, gate), made=made)
    await eventually(lambda: builder_tasks(rig.session) != [])

    await send(rig.session, CancelTurn())

    assert coder.asking is not None
    assert await asyncio.wait_for(coder.asking, 10) == Reply(NEED_INTERRUPTED, is_error=True)
    gate.set()
    await rig.session.close()


async def test_a_held_need_is_answered_when_orbit_shuts_down() -> None:
    made: list[Rig] = []
    coder = Coder()
    rig = await start_asking(coder, proposes_once(made, asyncio.Event()), made=made)
    await eventually(lambda: builder_tasks(rig.session) != [])

    await asyncio.wait_for(rig.session.close(), 10)

    assert coder.asking is not None
    assert await asyncio.wait_for(coder.asking, 10) == Reply(NEED_INTERRUPTED, is_error=True)


async def test_an_unlisted_workspaces_need_ends_the_run_as_before() -> None:
    made: list[Rig] = []
    coder = Coder()
    rig = await start_asking(coder, proposes_once(made), made=made, habitats=ON)
    await eventually(lambda: coder.replies != [])

    assert coder.replies == [Reply(word_need_reply())]
    await rig.session.close()


async def test_a_restart_during_the_wait_pauses_the_run_and_reruns_the_task_with_its_files() -> (
    None
):
    first_rigs: list[Rig] = []
    coder = Coder()
    first = await start_asking(coder, proposes_once(first_rigs, asyncio.Event()), made=first_rigs)
    await eventually(lambda: builder_tasks(first.session) != [])
    await first.session.close()

    prompts: list[str] = []

    async def reruns(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("run_command", command="protoc --version")
        await call("complete_task", summary="Add the codec")
        return "completed"

    session, _, _ = opening(
        first.runtime,
        first.steps,
        tree=first.tree,
        store=first.store,
        checkouts=first.checkouts,
        scripts=(reruns, reruns),
        habitats=LISTED,
        sleep=LengthSleep(),
        new_id=lambda: "session-2",
    )
    rig = Rig(session, first.store, first.tree, first.checkouts, first.runtime, first.steps)
    await session.open_latest()
    await built(session)
    lane = work_lane_of(session)
    assert lane is not None and lane.habitat_wait is not None
    assert (lane.habitat_wait.task_id, lane.habitat_wait.state) == ("1", "paused")
    image = proven_for(first.session._keeper.id)
    await session._recipe_images.keep(image)
    await session._see_recipe(image)
    await eventually(lambda: session._board.get("1").status == "completed")

    assert (FakeTree.path, {"Dockerfile": PROTOC}) in rig.checkouts.written
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    assert any(prompt.startswith("Your earlier attempt left these changes") for prompt in prompts)
    await session.close()


def proven_for(session_id: str) -> RecipeImage:
    files: dict[str, str | None] = {"Dockerfile": PROTOC}
    return RecipeImage(
        name_recipe(read_recipe(files)),
        NEW_HABITAT,
        NEW_SLICE,
        (),
        None,
        session_id,
        "1",
        files,
        name_recipe(read_recipe(dict(BASE_FILES))),
        "Dockerfile",
        None,
    )


async def test_the_forge_smith_a_coder_waits_for_starts_at_once_past_the_capacity() -> None:
    habitats = LISTED.model_copy(update={"memory_mb": 1000, "agent_memory_mb": 1000})
    memory = ContainerMemory(find_memory_gate(habitats), fill_with_one_agent)
    made: list[Rig] = []
    coder = Coder()
    rig = make_rig((coder.play, proposes_once(made)), made, habitats=habitats, sleep=LengthSleep())
    desk = desk_of(rig.session)
    assert desk is not None
    desk.container_memory = lambda: memory
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await until_ended(rig)

    assert coder.replies == [Reply(word_need_proven(("protoc",), ("Dockerfile",)))]
    await rig.session.close()


async def fill_with_one_agent() -> Memory:
    return convert_megabytes(1500)


async def test_a_recipe_that_cant_be_written_leaves_the_run_on_its_image() -> None:
    made: list[Rig] = []
    coder = Coder(runs_protoc)
    rig = await start_asking(coder, proposes_once(made), made=made, checkouts=UnwritableWork())
    await until_ended(rig)

    need, _ = coder.replies
    assert need == Reply(word_recipe_unwritten("disk full"), is_error=True)
    assert rig.images_of("command") == [(FakeTree.path, SLICE_ID)]
    await rig.session.close()


async def test_a_proven_need_sets_the_coders_tree_up_again_on_the_recipes_image() -> None:
    made: list[Rig] = []
    coder = Coder(runs_protoc)
    rig = await start_asking(coder, proposes_once(made), made=made, setup=SETUP)
    await until_ended(rig)

    need, _ = coder.replies
    assert need == Reply(word_need_proven(("protoc",), ("Dockerfile",)))
    setups = [image for root, image in rig.images_of("setup") if root == FakeTree.path]
    assert setups == [SLICE_ID, NEW_SLICE]
    await rig.session.close()


async def test_a_proven_need_of_a_run_in_a_copy_sets_up_no_coders_tree() -> None:
    made: list[Rig] = []
    coder = Coder(runs_protoc)
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"workspace": "copy"})}
    rig = await start_asking(coder, proposes_once(made), made=made, setup=SETUP, roles=roles)
    await until_ended(rig)

    need, _ = coder.replies
    assert need == Reply(word_need_proven(("protoc",), ()))
    assert [root for root, _ in rig.images_of("setup") if root == FakeTree.path] == []
    await rig.session.close()


async def test_a_setup_failing_on_the_recipes_image_answers_why_and_the_run_goes_on() -> None:
    made: list[Rig] = []
    coder = Coder(runs_protoc)
    runtime = FakeBuildRuntime()
    steps = SetupBrokenOnSlice(runtime, NEW_SLICE, passing=0)
    rig = await start_asking(
        coder, proposes_once(made), made=made, setup=SETUP, runtime=runtime, steps=steps
    )
    await until_ended(rig)

    need, command = coder.replies
    why = "Setting up the coder's tree failed: protoc: not found"
    assert need == Reply(word_recipe_unset(("protoc",), ("Dockerfile",), why), is_error=True)
    assert command.text.startswith("Exit status 0.")
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    await rig.session.close()


async def test_a_call_cancelled_lets_go_of_its_need_and_the_run_goes_on() -> None:
    made: list[Rig] = []
    gate = asyncio.Event()
    waits: list[HabitatWait | None] = []

    async def cancels(call: Call) -> TurnEndReason:
        await call("get_task")
        asking = asyncio.ensure_future(call("needs_habitat", **PROTOC_NEED))
        await eventually(lambda: made[0].session._waits.asking == "asking")
        asking.cancel()
        await eventually(lambda: made[0].session._waits.asking == "not_asking")
        waits.append(made[0].session._waits.wait)
        gate.set()
        await call("complete_task", summary="Add the codec")
        return "completed"

    rig = make_rig((cancels, proposes_once(made, gate)), made, sleep=LengthSleep())
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await until_ended(rig)

    assert waits == [None]
    assert rig.session._board.get("1").status == "completed"
    await rig.session.close()


async def test_a_held_need_as_its_agent_is_killed_for_memory_is_let_go_saying_so() -> None:
    made: list[Rig] = []
    asking: list[asyncio.Future[Reply]] = []

    async def killed(call: Call) -> TurnEndReason:
        await call("get_task")
        asking.append(asyncio.ensure_future(call("needs_habitat", **PROTOC_NEED)))
        await eventually(lambda: made[0].session._waits.asking == "asking")
        raise KilledForMemory("claude was killed for memory")

    async def works_or_waits(call: Call) -> TurnEndReason:
        if "needs the habitat" in (await call("get_task")).text:
            await asyncio.Event().wait()
        await call("complete_task", summary="Add the codec")
        return "completed"

    rig = make_rig((killed, works_or_waits, works_or_waits), made, sleep=LengthSleep())
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await until_ended(rig)

    assert await asyncio.wait_for(asking[0], 10) == Reply(NEED_RESTARTED, is_error=True)
    assert rig.session._board.get("1").status == "completed"
    lane = work_lane_of(rig.session)
    assert lane is not None and lane.habitat_wait is None
    await rig.session.close()


async def test_a_need_ending_paused_while_its_claim_is_verified_is_refused_and_let_go() -> None:
    made: list[Rig] = []
    sleep = LengthSleep()

    async def claims(call: Call, coder: Coder) -> None:
        await eventually(lambda: made[0].session._waits.asking == "asking")
        steps = made[0].steps
        ran, steps.gate = len(steps.runs), asyncio.Event()
        claim = asyncio.ensure_future(call("complete_task", summary="Add the codec"))
        await eventually(lambda: len(steps.runs) > ran)
        sleep.gates[NEED_WAIT_LIMIT].set()
        assert coder.asking is not None
        await asyncio.wait_for(asyncio.shield(coder.asking), 10)
        steps.gate.set()
        await claim

    coder = Coder(meanwhile=claims)
    rig = await start_asking(coder, proposes_once(made, asyncio.Event()), made=made, sleep=sleep)
    await until_ended(rig)

    assert coder.replies == [Reply(REFUSALS["verifying"], is_error=True)]
    assert rig.session._board.get("1").status == "completed"
    lane = work_lane_of(rig.session)
    assert lane is not None and lane.habitat_wait is None
    await rig.session.close()


async def test_a_run_completing_while_its_need_is_held_drops_the_wait() -> None:
    made: list[Rig] = []

    async def claims(call: Call, coder: Coder) -> None:
        await eventually(lambda: made[0].session._waits.asking == "asking")
        await call("complete_task", summary="Add the codec")

    coder = Coder(meanwhile=claims)
    rig = await start_asking(coder, proposes_once(made, asyncio.Event()), made=made)
    await until_ended(rig)

    assert coder.asking is not None
    assert await asyncio.wait_for(coder.asking, 10) == Reply(NEED_INTERRUPTED, is_error=True)
    lane = work_lane_of(rig.session)
    assert lane is not None and lane.habitat_wait is None
    await rig.session.close()


async def test_a_forge_smiths_copy_whose_recipes_cant_be_read_fails_its_tree() -> None:
    rig = make_rig((), [], sleep=LengthSleep())
    rig.store.recipe_image_read_failure = "database is locked"
    await built(rig.session)

    async with rig.session._waits.hold("1", HabitatNeed(("protoc",), "")):
        with pytest.raises(TreeFailed, match="database is locked"):
            await rig.session._prepare_copy(HABITAT_BUILDER, "/state/checkouts/w1/copy-9")
    await rig.session.close()
