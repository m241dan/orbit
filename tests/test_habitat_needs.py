"""A coder's habitat needs end to end in a host with habitats on: ``needs_habitat`` queues one
builder task and pauses the work lane for the habitat, running nothing else, as a coder's check
lacking a program does, while a role not granted it, or a recheck after a rebase, is asked for a
fix instead; a habitat proven anew reruns the task by itself on the work it left, its prompt
saying what changed, a rerun cut short keeping its wait; a second ask stays paused for the owner
without asking the builder again; a broken habitat keeps the pause with the failure shown;
removing the waiting task lifts it; a restart is paused again, rerunning the task if the habitat
stored was proven anew; and the review lane isn't told the waiting task ended, so its batch is
reviewed only once its rerun lands."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import count
from typing import Any

from orbit.agent.api import WorkspaceHost
from orbit.agent.application.ports import Merge, Reply
from orbit.agent.domain.habitat_waits import HabitatPaused, HabitatWait, word_broken_wait
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.tools import NEEDS_HABITAT
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import (
    CODER,
    HABITAT_ORIGIN,
    PAUSED_FOR_HABITAT,
    REVIEWER,
    WORK_LANE,
    ActivateSession,
    AddTask,
    CancelTurn,
    NewSession,
    Notice,
    RemoveTask,
    ResumeStorage,
    RunTasks,
    SessionSummary,
    TaskSpec,
    TurnEndReason,
    with_state,
)
from orbit.protocol.habitats import word_habitat_pause
from tests.agent_fakes import (
    ROLES,
    Call,
    FakeCopies,
    FakeStore,
    FakeTree,
    Script,
    gives_up,
    publish,
    send,
    suggests,
    turns_of,
    until_marked,
    with_orbit_tools,
    work_lane_of,
)
from tests.habitat_fakes import SLICE_ID, FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import (
    TRACKED,
    builder_tasks,
    built,
    detection_of,
    opening,
    proven_store,
    state_of,
    tree_tracking,
)
from tests.waiting import eventually

NEEDS = ("protoc", "postgres")
CODEC = TaskSpec(prompt="Add the protobuf codec.")
FLAG = TaskSpec(prompt="Add a flag.")
PAUSED = "Run paused: waiting for the habitat to gain protoc and postgres"
RERUN = "Your earlier attempt left these changes; the habitat now has protoc and postgres."
MISSING = StepFailed("sh: 1: protoc: not found\n", 127)
ASKED_AGAIN = (
    "Task 1 asked for the habitat again: protoc and postgres. Cancel it, or rebuild the habitat"
    " to let it try again."
)


def asks(prompts: list[str]) -> Script:
    """A coder that fetches its task, noting its prompt in ``prompts``, and asks the habitat for
    :data:`NEEDS`."""

    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("needs_habitat", needs=list(NEEDS), reason="It compiles .proto files.")
        return "completed"

    return script


def completes(prompts: list[str]) -> Script:
    """A coder that fetches its task, noting its prompt in ``prompts``, and claims it done."""

    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("complete_task", summary="done")
        return "completed"

    return script


@dataclass
class Rig:
    """A host with habitats on, its agents working in ``tree`` and saving to ``store``, each
    coder's prompt noted in ``prompts``, in order."""

    session: WorkspaceHost
    store: FakeStore
    tree: FakeTree
    prompts: list[str]

    @property
    def record(self) -> HabitatRecord:
        record = detection_of(self.session).record
        assert record is not None
        return record

    def status(self, task_id: str) -> str:
        return self.session._board.get(task_id).status

    async def prove_anew(self) -> None:
        """Prove the habitat with a slice other than the one it had."""
        record = replace(self.record, state="proven", slice_digest="sha256:slice-2")
        await detection_of(self.session).change(record)

    async def rebuild(self) -> None:
        """Prove the habitat again with the slice it had, as the owner's rebuild of an unchanged
        Dockerfile does."""
        proven_at = self.record.proven_at
        assert proven_at is not None
        record = replace(self.record, state="proven", proven_at=proven_at + timedelta(hours=1))
        await detection_of(self.session).change(record)

    async def halt(self) -> None:
        """Halt the session with an append to its store failing."""
        self.store.append_failure = "disk full"
        await publish(self.session, Notice(message="n"))
        await eventually(lambda: self.session.storage_halted)

    async def lift(self) -> None:
        """Lift the session's halt, appends to its store working again."""
        self.store.append_failure = None
        await send(self.session, ResumeStorage())

    async def notices(self) -> list[str]:
        """The notices published since this was last asked."""
        events = await until_marked(self.session)
        return [event.message for event in events if isinstance(event, Notice)]


def hosting(*scripts: Script, **parts: Any) -> Rig:
    """A host with habitats on whose agents play ``scripts``, with ``parts`` as
    :func:`opening` takes them."""
    tree = tree_tracking(*TRACKED)
    session, kept_in, _ = opening(
        FakeBuildRuntime(), PlacedSteps(), tree=tree, scripts=scripts, copies=FakeCopies(), **parts
    )
    return Rig(session, kept_in, tree, [])


async def paused_rig(*later: Callable[[list[str]], Script], **parts: Any) -> Rig:
    """A host whose first coder asks for :data:`NEEDS` on :data:`CODEC`, with :data:`FLAG`
    queued after it, whose builder gives up, then whose agents play ``later``, each coder's
    prompt noted, with ``parts`` as :func:`opening` takes them; returned once the run is paused
    for the habitat and the builder's task has ended."""
    prompts: list[str] = []
    rig = hosting(asks(prompts), gives_up, *(script(prompts) for script in later), **parts)
    rig.prompts = prompts
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, AddTask(task=FLAG))
    await send(rig.session, RunTasks())
    await eventually(lambda: turns_of(rig.session).paused is not None)
    await eventually(lambda: [t.status for t in builder_tasks(rig.session)] == ["gave_up"])
    return rig


def reviews_of(session: WorkspaceHost) -> list[str]:
    """The ids of the review tasks on ``session``'s board, in board order."""
    return [state.id for state in session._board.tasks if state.task.role == REVIEWER]


def shown_pause(session: WorkspaceHost) -> str | None:
    """What a frontend says of ``session``'s wait for the habitat, from its state as sent; none
    while it doesn't wait for it."""
    summary = with_state(SessionSummary(id=session._keeper.id, name="main"), state_of(session))
    if summary.paused_for != PAUSED_FOR_HABITAT:
        return None
    return word_habitat_pause(summary.paused_needs)


async def test_a_coder_needing_the_habitat_queues_one_builder_task_and_pauses_the_run() -> None:
    rig = await paused_rig()

    [builder] = builder_tasks(rig.session)
    assert builder.origin == HABITAT_ORIGIN
    assert builder.task.prompt.startswith("Task 1 needs the habitat to gain protoc and postgres.")
    assert "It compiles .proto files." in builder.task.prompt
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    assert shown_pause(rig.session) == PAUSED
    assert (rig.status("1"), rig.status("2")) == ("pending", "pending")
    assert rig.session._board.get("1").reason == PAUSED
    assert len(rig.prompts) == 1
    await rig.session.close()


async def test_a_coders_check_lacking_a_program_asks_the_builder_in_place_of_a_fix() -> None:
    prompts: list[str] = []
    replies: list[str] = []

    async def claims(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        replies.append((await call("complete_task", summary="done")).text)
        return "completed"

    steps = PlacedSteps()
    tree = tree_tracking(*TRACKED)
    session, _, _ = opening(
        FakeBuildRuntime(), steps, tree=tree, scripts=(claims, gives_up), copies=FakeCopies()
    )
    await built(session)
    steps.outcomes["Tests"] = StepFailed("collecting\nsh: 1: protoc: not found\n", 127)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: turns_of(session).paused is not None)

    need = "the program protoc, used by Tests"
    [builder] = builder_tasks(session)
    assert builder.task.prompt.startswith(f"Task 1 needs the habitat to gain {need}.")
    assert "sh: 1: protoc: not found" in builder.task.prompt
    assert turns_of(session).paused == HabitatPaused((need,))
    assert [state.fixes for state in session._board.tasks] == [None, None]
    assert session._board.get("1").status == "pending"
    assert len(prompts) == 1
    assert replies[0].startswith("Verification failed at 'Tests': the habitat lacks the program")
    await session.close()


async def test_a_role_not_granted_needs_habitat_is_asked_to_fix_a_check_lacking_a_program() -> None:
    replies: list[str] = []
    steps = PlacedSteps()

    async def fixes_once(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append((await call("complete_task", summary="added it")).text)
        steps.outcomes.pop("Tests")
        replies.append((await call("complete_task", summary="installed it")).text)
        return "completed"

    tools = tuple(tool for tool in ROLES[CODER].tools.orbit if tool != NEEDS_HABITAT)
    roles = {**ROLES, CODER: with_orbit_tools(ROLES[CODER], tools)}
    session, _, _ = opening(
        FakeBuildRuntime(), steps, scripts=(fixes_once,), copies=FakeCopies(), roles=roles
    )
    await built(session)
    steps.outcomes["Tests"] = MISSING
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: session._board.get("1").status == "completed")

    assert "protoc: not found" in replies[0] and "1 of 5" in replies[0]
    assert "passed" in replies[1]
    assert builder_tasks(session) == []
    assert turns_of(session).paused is None
    await session.close()


async def test_a_recheck_after_a_rebase_lacking_a_program_queues_a_fix_not_a_wait() -> None:
    steps = PlacedSteps()

    async def lands_onto_a_moved_base(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("complete_task", summary="done")
        steps.outcomes["Tests"] = MISSING
        return "completed"

    async def fixes(call: Call) -> TurnEndReason:
        steps.outcomes.pop("Tests")
        await call("get_task")
        await call("complete_task", summary="fixed")
        return "completed"

    tree = tree_tracking(*TRACKED)
    tree.merges = [Merge("rebased")]
    session, _, _ = opening(
        FakeBuildRuntime(),
        steps,
        tree=tree,
        scripts=(lands_onto_a_moved_base, fixes),
        copies=FakeCopies(),
    )
    await built(session)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: [t.status for t in session._board.tasks] == ["completed"] * 2)

    first, fix = session._board.tasks
    assert fix.fixes == first.id
    assert fix.task.prompt.startswith("Fix the failed verification step: Tests")
    assert "protoc: not found" in fix.task.prompt
    assert builder_tasks(session) == []
    assert turns_of(session).paused is None
    lane = work_lane_of(session)
    assert lane is not None and lane.habitat_wait is None
    await session.close()


async def test_a_run_waiting_for_the_habitat_refuses_the_users_run() -> None:
    rig = await paused_rig()

    await send(rig.session, RunTasks())

    assert len(rig.prompts) == 1
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.session.close()


async def test_the_habitat_proven_anew_reruns_the_task_on_its_work_saying_what_changed() -> None:
    rig = await paused_rig(completes, completes)

    await rig.prove_anew()
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.status("1") == "completed"
    assert rig.prompts[1].startswith(f"{RERUN}\n\n{CODEC.prompt}")
    assert rig.prompts[2].startswith(FLAG.prompt)
    assert rig.tree.prepared[:2] == [False, True]
    assert turns_of(rig.session).paused is None
    lane = work_lane_of(rig.session)
    assert lane is not None and lane.habitat_wait is None
    assert "Starting the run again: the habitat changed." in await rig.notices()
    await rig.session.close()


def leaves(prompts: list[str]) -> Script:
    """A coder that exits without fetching its task, which ends it in error."""

    async def script(call: Call) -> TurnEndReason:
        return "completed"

    return script


async def test_a_rerun_ended_in_error_keeps_its_wait_to_run_on_its_work_again() -> None:
    rig = await paused_rig(leaves, completes)

    await rig.prove_anew()
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.status("1") == "error"
    lane = work_lane_of(rig.session)
    assert lane is not None
    proven_at = rig.record.proven_at
    assert lane.habitat_wait == HabitatWait("1", NEEDS, 1, SLICE_ID, "rerunning", proven_at)
    assert turns_of(rig.session).paused is None
    await rig.session.close()


async def test_the_habitat_proven_with_the_same_slice_keeps_the_run_paused() -> None:
    rig = await paused_rig()

    await detection_of(rig.session).change(replace(rig.record, slice_digest=SLICE_ID))

    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.session.close()


async def test_a_rebuild_proving_the_same_slice_after_a_first_ask_keeps_the_run_paused() -> None:
    rig = await paused_rig()

    await rig.rebuild()

    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.session.close()


async def test_the_owners_rebuild_after_a_second_ask_reruns_the_task_on_the_same_slice() -> None:
    rig = await paused_rig(asks, completes, completes)
    await rig.prove_anew()
    await eventually(lambda: len(rig.prompts) == 2 and turns_of(rig.session).paused is not None)

    await rig.rebuild()
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.record.slice_digest == "sha256:slice-2"
    assert rig.status("1") == "completed"
    assert rig.prompts[2].startswith(f"{RERUN}\n\n{CODEC.prompt}")
    assert turns_of(rig.session).paused is None
    await rig.session.close()


async def test_a_second_ask_stays_paused_for_the_owner_without_another_builder_task() -> None:
    rig = await paused_rig(asks)
    await rig.prove_anew()
    await eventually(lambda: len(rig.prompts) == 2 and turns_of(rig.session).paused is not None)

    assert ASKED_AGAIN in await rig.notices()
    assert len(builder_tasks(rig.session)) == 1
    lane = work_lane_of(rig.session)
    assert lane is not None
    proven_at = rig.record.proven_at
    assert lane.habitat_wait == HabitatWait("1", NEEDS, 2, "sha256:slice-2", proven_at=proven_at)
    assert rig.status("2") == "pending"
    await rig.session.close()


async def test_the_unchanged_habitat_published_again_after_a_second_ask_keeps_it_paused() -> None:
    rig = await paused_rig(asks)
    await rig.prove_anew()
    await eventually(lambda: len(rig.prompts) == 2 and turns_of(rig.session).paused is not None)

    await detection_of(rig.session).change(rig.record)

    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.session.close()


async def test_a_broken_habitat_keeps_the_run_paused_showing_the_failure_once() -> None:
    rig = await paused_rig()
    broken = replace(rig.record, state="broken", last_failure="Build failed:\nno protoc package")

    await detection_of(rig.session).change(broken)
    await detection_of(rig.session).show(broken)

    notices = await rig.notices()
    failure = "The habitat the run waits for broke, so the run stays paused:\nBuild failed:\n"
    assert [notice for notice in notices if notice.startswith(failure)] == [
        f"{failure}no protoc package"
    ]
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.session.close()


async def test_removing_the_waiting_task_lifts_the_pause_and_runs_the_next() -> None:
    rig = await paused_rig(completes)

    await send(rig.session, RemoveTask(task_id="1"))
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.prompts[1].startswith(FLAG.prompt)
    assert turns_of(rig.session).paused is None
    assert "Starting the run again: the task waiting for the habitat was removed." in (
        await rig.notices()
    )
    await rig.session.close()


async def test_removing_another_task_keeps_the_run_paused_until_the_waiting_one_goes() -> None:
    rig = await paused_rig()

    await send(rig.session, RemoveTask(task_id="2"))
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await send(rig.session, RemoveTask(task_id="1"))

    assert turns_of(rig.session).paused is None
    assert len(rig.prompts) == 1
    await rig.session.close()


async def test_a_need_that_breaks_the_rules_is_refused_and_one_after_it_too() -> None:
    replies: list[Reply] = []

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("needs_habitat", needs=[], reason="Nothing."))
        replies.append(await call("needs_habitat", needs=["protoc"], reason="It compiles."))
        replies.append(await call("needs_habitat", needs=["protoc"], reason="Again."))
        return "completed"

    rig = hosting(script, gives_up)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: turns_of(rig.session).paused is not None)

    assert [reply.is_error for reply in replies] == [True, False, True]
    assert replies[0].text.startswith("needs_habitat refused: needs:")
    assert replies[1].text.startswith("Orbit pauses the run until the habitat has what you need")
    assert replies[2].text == "This task waits for the habitat. End your turn now."
    await rig.session.close()


async def test_without_a_builder_the_run_still_pauses_for_the_habitat() -> None:
    prompts: list[str] = []
    rig = hosting(asks(prompts), habitat_runtime=None, store=proven_store())
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: turns_of(rig.session).paused is not None)

    assert builder_tasks(rig.session) == []
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.session.close()


async def test_a_restart_with_a_task_waiting_for_the_habitat_is_paused_again() -> None:
    rig = await paused_rig()
    await rig.session.close()

    again = hosting(store=rig.store, new_id=lambda: "session-2")
    await again.session.open_latest()
    await built(again.session)

    assert turns_of(again.session).paused == HabitatPaused(NEEDS)
    assert shown_pause(again.session) == PAUSED
    await again.session.close()


async def restarted(rig: Rig, slice_digest: str, *later: Script) -> Rig:
    """A fresh host on ``rig``'s store, its agents playing ``later``, the habitat stored proven
    with ``slice_digest`` as ``rig``'s session closed, opening the session saved; returned once
    its habitat is detected."""
    await rig.session.close()
    rig.store.habitat_kept = replace(rig.record, state="proven", slice_digest=slice_digest)
    again = hosting(*later, store=rig.store, new_id=lambda: "session-2")
    again.prompts = rig.prompts
    await again.session.open_latest()
    await built(again.session)
    return again


async def test_a_restart_on_a_habitat_proven_anew_meanwhile_reruns_the_task() -> None:
    rig = await paused_rig()
    prompts = rig.prompts

    again = await restarted(rig, "sha256:slice-2", completes(prompts), completes(prompts))
    await eventually(lambda: again.status("2") == "completed")

    assert again.status("1") == "completed"
    assert prompts[1].startswith(f"{RERUN}\n\n{CODEC.prompt}")
    assert turns_of(again.session).paused is None
    await again.session.close()


async def test_a_restart_on_a_habitat_proven_at_the_waits_slice_stays_paused() -> None:
    rig = await paused_rig()
    prompts = rig.prompts

    again = await restarted(rig, SLICE_ID, completes(prompts), completes(prompts))
    await send(again.session, RunTasks())

    assert len(prompts) == 1
    assert turns_of(again.session).paused == HabitatPaused(NEEDS)
    assert again.status("1") == "pending"
    await again.session.close()


async def test_the_habitat_proven_anew_while_halted_reruns_the_task_once_the_halt_lifts() -> None:
    rig = await paused_rig(completes, completes)
    await rig.halt()

    await rig.prove_anew()
    await rig.notices()
    assert len(rig.prompts) == 1
    await rig.lift()
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.prompts[1].startswith(f"{RERUN}\n\n{CODEC.prompt}")
    assert rig.status("1") == "completed"
    await rig.session.close()


async def test_the_habitat_proven_anew_while_halted_starts_nothing_while_halted() -> None:
    rig = await paused_rig(completes, completes)
    await rig.halt()

    await rig.prove_anew()
    await rig.notices()

    assert len(rig.prompts) == 1
    assert not turns_of(rig.session).running
    assert rig.status("1") == "pending"
    await rig.session.close()


async def test_the_habitat_proven_anew_as_the_asking_turn_runs_reruns_once_it_ends() -> None:
    prompts: list[str] = []
    rig = hosting(
        asks(prompts),
        completes(prompts),
        completes(prompts),
        habitat_runtime=None,  # No builder, so no steps either: none verify the work.
        checks=(),
        store=proven_store(),
    )
    rig.prompts = prompts
    waits = rig.session._waits
    assert waits is not None
    ask_builder = waits._parts.ask_builder

    async def proving(need: str) -> None:
        await rig.prove_anew()
        assert turns_of(rig.session).running
        await ask_builder(need)

    waits._parts = replace(waits._parts, ask_builder=proving)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, AddTask(task=FLAG))
    await send(rig.session, RunTasks())
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.prompts[1].startswith(f"{RERUN}\n\n{CODEC.prompt}")
    assert rig.status("1") == "completed"
    await rig.session.close()


async def test_a_held_run_stays_held_when_the_habitat_is_proven_anew() -> None:
    rig = await paused_rig(completes, completes)

    await send(rig.session, CancelTurn(lane=WORK_LANE))
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.prove_anew()
    await rig.notices()

    assert len(rig.prompts) == 1
    assert rig.status("1") == "pending"
    await rig.session.close()


def switching() -> Callable[[], str]:
    """New session ids, each once."""
    ids = count(1)
    return lambda: f"session-{next(ids)}"


async def switch_away_and_back(rig: Rig, record: HabitatRecord) -> None:
    """Switch ``rig``'s session to a new one, have the habitat stand as ``record`` there, then
    switch back."""
    asked_in = rig.session._keeper.id
    await send(rig.session, NewSession())
    await detection_of(rig.session).change(record)
    await send(rig.session, ActivateSession(session=asked_in))


async def test_the_habitat_proven_anew_in_another_session_reruns_the_task_on_switching_back() -> (
    None
):
    rig = await paused_rig(completes, completes, new_id=switching())

    await switch_away_and_back(rig, replace(rig.record, slice_digest="sha256:slice-2"))
    await eventually(lambda: rig.status("2") == "completed")

    assert rig.status("1") == "completed"
    assert rig.prompts[1].startswith(f"{RERUN}\n\n{CODEC.prompt}")
    assert turns_of(rig.session).paused is None
    await rig.session.close()


async def test_a_habitat_broken_in_another_session_shows_its_failure_on_each_switch_back() -> None:
    rig = await paused_rig(new_id=switching())
    broken = replace(rig.record, state="broken", last_failure="no protoc")
    await rig.notices()

    await switch_away_and_back(rig, broken)

    assert (await rig.notices()).count(word_broken_wait("no protoc")) == 1
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)

    await switch_away_and_back(rig, broken)

    assert (await rig.notices()).count(word_broken_wait("no protoc")) == 1
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    await rig.session.close()


async def test_a_restored_wait_on_an_unchanged_habitat_stays_paused_refusing_the_run() -> None:
    rig = await paused_rig(completes, completes, new_id=switching())

    await switch_away_and_back(rig, replace(rig.record, slice_digest=SLICE_ID))
    await send(rig.session, RunTasks())

    assert len(rig.prompts) == 1
    assert turns_of(rig.session).paused == HabitatPaused(NEEDS)
    assert rig.status("1") == "pending"
    await rig.session.close()


async def test_a_batch_task_waiting_for_the_habitat_goes_to_no_reviewer_until_its_rerun_lands() -> (
    None
):
    prompts: list[str] = []
    briefs: list[str] = []
    rig = hosting(
        completes(prompts),
        completes(prompts),
        asks(prompts),
        gives_up,
        completes(prompts),
        review=True,
        reviewers=(suggests("Add tests", "Rename x", briefs=briefs), suggests(briefs=briefs)),
    )
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: turns_of(rig.session).paused is not None)
    await eventually(lambda: [t.status for t in builder_tasks(rig.session)] == ["gave_up"])

    # Task 4, the last of the review's batch, waits for the habitat: its batch isn't reviewed.
    assert (rig.status("3"), rig.status("4")) == ("completed", "pending")
    assert reviews_of(rig.session) == ["2"]
    [commit_review] = briefs
    assert commit_review.startswith("Review commit c1")
    await rig.prove_anew()
    await eventually(lambda: len(briefs) == 2)

    assert rig.status("4") == "completed"
    assert briefs[1].startswith("Review the 2 commits made for review batch-1")
    await rig.session.close()
