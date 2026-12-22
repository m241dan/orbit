"""Work refused, or left waiting, before a repository's habitat is proven: the commands that
would start a role's work but the planner's and the habitat builder's are refused with
``habitat-not-ready`` until the habitat has a proven slice, and the tasks orbit queues itself
wait; in a plain directory, which has no habitat checkouts, every role's work and every step is
refused with ``not-a-repository``."""

from dataclasses import replace
from typing import Any

from orbit.agent.api import WorkspaceHost
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import StepFailed, VerificationStep
from orbit.protocol import (
    EXPERIMENTER,
    HABITAT_BUILDER,
    NOT_CONFIGURED,
    PLANNER,
    SUPER_REVIEW,
    AcceptTask,
    AddTask,
    CommandAccepted,
    CommandRefused,
    EditTask,
    Event,
    FireTrigger,
    RunTasks,
    SendMessage,
    TaskSpec,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, NOT_A_REPOSITORY, word_work_refusal
from tests.agent_fakes import (
    ACCEPTED,
    COMMAND_ID,
    TRIGGERS,
    FakeStore,
    Script,
    Steps,
    Stop,
    chats,
    claims_done,
    events_until,
    gives_up,
    lane_of,
    refused,
    send,
    session_for,
    suggests,
    work_lane_of,
)
from tests.habitat_fakes import SLICE_ID, FakeBuildRuntime, FakeCheckouts
from tests.habitat_hosts import MIRROR, ON, builder_tasks, built, detection_of, tree_tracking
from tests.lane_fakes import WITH_SECURITY, audit
from tests.waiting import eventually

NOT_READY = refused(NOT_CONFIGURED, word_work_refusal(HABITAT_NOT_READY))
IN_A_DIRECTORY = refused(NOT_CONFIGURED, word_work_refusal(NOT_A_REPOSITORY))
"""The refusal of work in a plain directory."""
CODER_TASK = TaskSpec(prompt="Add a flag.")
NONE = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
"""``w1``'s habitat, found at its root Dockerfile, before a build."""
PROVEN = replace(NONE, state="proven", slice_digest=SLICE_ID)


def _answers(event: Event) -> bool:
    """Whether ``event`` is the outcome of the command :func:`send` sent."""
    return isinstance(event, CommandAccepted | CommandRefused) and event.command_id == COMMAND_ID


async def answer_to(session: WorkspaceHost, command: Any) -> Event:
    """The outcome of ``command`` sent to ``session``."""
    await send(session, command)
    events = await events_until(session, Stop("answered", _answers))
    return events[-1]


UNPULLED = "The base image couldn't be pulled."
"""Why every build of the runtime :func:`hosting` gives fails."""


async def hosting(*scripts: Script, **parts: Any) -> WorkspaceHost:
    """The workspace ``w1`` with habitats on, its tree tracking a root Dockerfile, its agents
    playing ``scripts``, housed in the containers of a runtime whose builds fail, and ``parts``
    as :func:`session_for` takes them; returned once its habitat is detected and nothing
    builds, its store's habitat kept as it is unless it keeps none; its habitat checkouts only
    names unless ``parts`` give them, none for a plain directory, where nothing builds."""
    session, _, launcher = session_for(
        *scripts,
        tree=tree_tracking("Dockerfile", "src/main.py"),
        workspace_id="w1",
        habitats=ON,
        habitat_runtime=FakeBuildRuntime(UNPULLED),
        **{"habitat_checkouts": HabitatCheckouts(FakeCheckouts(), MIRROR), **parts},
    )
    launcher.planner_turns = [chats]
    await built(session)
    return session


async def hosting_unbuilt(*scripts: Script, **parts: Any) -> WorkspaceHost:
    """The workspace :func:`hosting` gives, its store keeping no habitat, so its build fails
    and its habitat stays unproven; returned once the builder's task to fix the habitat, whose
    agent gives up, has ended, its other agents playing ``scripts``."""
    session = await hosting(gives_up, *scripts, **parts)
    await eventually(lambda: [task.status for task in builder_tasks(session)] == ["gave_up"])
    return session


def keeping(record: Any) -> FakeStore:
    """A store keeping ``record`` as ``w1``'s habitat."""
    store = FakeStore()
    store.habitat_kept = record
    return store


async def test_adding_a_coders_task_before_the_habitat_is_proven_is_refused() -> None:
    session = await hosting_unbuilt()
    assert detection_of(session).record == replace(
        NONE, state="broken", last_failure=f"Build failed:\n{UNPULLED}"
    )

    assert await answer_to(session, AddTask(task=CODER_TASK)) == NOT_READY
    assert session._board.tasks == tuple(builder_tasks(session))
    await session.close()


async def test_accepting_a_coders_draft_before_the_habitat_is_proven_is_refused() -> None:
    session = await hosting_unbuilt()
    draft = session._board.add_draft(CODER_TASK, PLANNER)

    assert await answer_to(session, AcceptTask(task_id=draft)) == NOT_READY
    assert session._board.get(draft).status == "draft"
    await session.close()


async def test_editing_a_coders_draft_before_the_habitat_is_proven_is_refused() -> None:
    session = await hosting_unbuilt()
    draft = session._board.add_draft(CODER_TASK, PLANNER)

    assert await answer_to(session, EditTask(task_id=draft, task=CODER_TASK)) == NOT_READY
    assert session._board.get(draft).status == "draft"
    await session.close()


async def test_editing_a_planners_task_into_a_coders_before_the_habitat_is_proven_is_refused() -> (
    None
):
    session = await hosting_unbuilt()
    planners = TaskSpec(prompt="Plan it.", role=PLANNER)
    task_id = session._board.add_draft(planners, PLANNER)

    assert await answer_to(session, EditTask(task_id=task_id, task=CODER_TASK)) == NOT_READY
    assert session._board.get(task_id).task == planners
    assert session._board.get(task_id).status == "draft"
    await session.close()


async def test_editing_a_draft_into_a_planners_task_before_the_habitat_is_proven_is_accepted() -> (
    None
):
    session = await hosting_unbuilt()
    draft = session._board.add_draft(CODER_TASK, PLANNER)
    planners = TaskSpec(prompt="Plan it.", role=PLANNER)

    assert await answer_to(session, EditTask(task_id=draft, task=planners)) == ACCEPTED
    assert session._board.get(draft).task == planners
    await session.close()


async def test_editing_a_coders_draft_once_the_habitat_is_proven_is_accepted() -> None:
    session = await hosting(store=keeping(PROVEN))
    draft = session._board.add_draft(CODER_TASK, PLANNER)

    assert await answer_to(session, EditTask(task_id=draft, task=CODER_TASK)) == ACCEPTED
    assert session._board.get(draft).status != "draft"
    await session.close()


async def test_running_the_tasks_before_the_habitat_is_proven_is_refused() -> None:
    session = await hosting_unbuilt()
    assert await answer_to(session, RunTasks()) == NOT_READY
    await session.close()


async def test_firing_a_trigger_for_a_role_needing_the_habitat_is_refused() -> None:
    session = await hosting_unbuilt()
    assert await answer_to(session, FireTrigger(trigger="overview")) == NOT_READY
    await session.close()


async def test_firing_a_trigger_queuing_only_the_habitat_builders_task_is_accepted() -> None:
    builder = Trigger(
        on="manual", role=HABITAT_BUILDER, prompt="Write the Dockerfile", manual=True, label="Hab"
    )
    session = await hosting_unbuilt(triggers={**TRIGGERS, "habitat": builder})
    assert await answer_to(session, FireTrigger(trigger="habitat")) == ACCEPTED
    await session.close()


async def test_firing_a_planners_trigger_that_runs_checks_is_refused() -> None:
    checking = Trigger(
        on="manual", role=PLANNER, checks="slow", prompt="Plan", manual=True, label="Plan"
    )
    session = await hosting_unbuilt(triggers={**TRIGGERS, "checking": checking})
    assert await answer_to(session, FireTrigger(trigger="checking")) == NOT_READY
    await session.close()


async def test_firing_the_super_review_before_the_habitat_is_proven_is_refused() -> None:
    # A planner's super review, so it's refused for being a review's alone.
    planners = TRIGGERS[SUPER_REVIEW].model_copy(update={"role": PLANNER})
    session = await hosting_unbuilt(
        reviewers=(suggests(),), review=True, triggers={**TRIGGERS, SUPER_REVIEW: planners}
    )
    assert await answer_to(session, FireTrigger(trigger=SUPER_REVIEW)) == NOT_READY
    await session.close()


async def test_a_prompt_to_the_planner_is_accepted_before_the_habitat_is_proven() -> None:
    session = await hosting_unbuilt()
    assert await answer_to(session, SendMessage(agent=PLANNER, text="hello")) == ACCEPTED
    await session.close()


async def test_a_message_to_the_experimenter_before_the_habitat_is_proven_is_refused() -> None:
    session = await hosting_unbuilt()
    assert await answer_to(session, SendMessage(agent=EXPERIMENTER, text="try")) == NOT_READY
    await session.close()


async def test_a_coders_task_is_accepted_on_a_stale_habitat_proven_before() -> None:
    session = await hosting(store=keeping(replace(PROVEN, state="stale")))
    assert await answer_to(session, AddTask(task=CODER_TASK)) == ACCEPTED
    await session.close()


async def test_on_the_habitat_path_a_coders_task_is_accepted() -> None:
    session, _, _ = session_for(workspace_id="w1")
    assert await answer_to(session, AddTask(task=CODER_TASK)) == ACCEPTED
    await session.close()


async def test_in_a_plain_directory_adding_a_coders_task_is_refused_saying_to_run_git_init() -> (
    None
):
    session = await hosting(habitat_checkouts=None, store=keeping(PROVEN))

    assert await answer_to(session, AddTask(task=CODER_TASK)) == IN_A_DIRECTORY
    assert session._board.tasks == ()
    await session.close()


async def test_in_a_plain_directory_accepting_a_coders_draft_is_refused() -> None:
    session = await hosting(habitat_checkouts=None, store=keeping(PROVEN))
    draft = session._board.add_draft(CODER_TASK, PLANNER)

    assert await answer_to(session, AcceptTask(task_id=draft)) == IN_A_DIRECTORY
    assert session._board.get(draft).status == "draft"
    await session.close()


async def test_in_a_plain_directory_a_message_to_the_planner_is_refused() -> None:
    session = await hosting(habitat_checkouts=None)

    assert await answer_to(session, SendMessage(agent=PLANNER, text="Plan.")) == IN_A_DIRECTORY
    await session.close()


async def test_in_a_plain_directory_steps_are_refused_saying_to_run_git_init() -> None:
    session = await hosting(habitat_checkouts=None)

    image = session._images.choose_image()
    run = session._images.make_runner(Steps(True), image)
    outcome = await run(VerificationStep(name="Lint", command=("ruff", "check")), ".")

    assert outcome == StepFailed(word_work_refusal(NOT_A_REPOSITORY))
    await session.close()


async def test_a_task_orbit_queued_waits_for_the_habitat_then_is_next_once_its_proven() -> None:
    session = await hosting_unbuilt()
    task_id = session._board.add(CODER_TASK)  # As orbit queues a fix.
    lane = work_lane_of(session)
    assert lane is not None
    assert lane.next_work() is None

    await detection_of(session).change(PROVEN)

    assert lane.next_work() == task_id
    await session.close()


async def test_a_task_orbit_queued_in_a_lane_of_its_own_runs_once_the_habitat_is_proven() -> None:
    session = await hosting_unbuilt(claims_done, roles=WITH_SECURITY)
    task_id = session._board.add(audit())  # As a trigger queues one.
    runner = session._lanes.runner("security")
    assert runner is not None
    runner.kick()
    await eventually(lambda: not runner.running, poll=0)
    assert session._board.get(task_id).status == "pending"

    await detection_of(session).change(PROVEN)

    await eventually(lambda: session._board.get(task_id).status == "completed")
    await session.close()


async def test_a_review_orbit_queued_in_the_review_lane_runs_once_the_habitat_is_proven() -> None:
    session = await hosting_unbuilt(reviewers=(suggests(),), review=True)
    task_id = session._board.add(TaskSpec(prompt="Review it.", role="reviewer"))  # As on landing.
    runner = lane_of(session).runner
    runner.kick()
    await eventually(lambda: not runner.running, poll=0)
    assert session._board.get(task_id).status == "pending"

    await detection_of(session).change(PROVEN)

    await eventually(lambda: session._board.get(task_id).status == "completed")
    await session.close()
