"""The habitat builder's tasks and the edges of taking its proposals: one task queued as a
workspace opens with no habitat Dockerfile, or as a build orbit started breaks, never a second;
needs joining the queued task's prompt; a host taking its proposals only while habitats are on
with checkouts to build in; proposals whose files can't be read, whose habitat
isn't detected, that change nothing, or that git fails to land; and confirmed proposals, proven
by the verify steps confirmed while there are no task checks, or broken when git fails."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_proposals import (
    NO_RECORD,
    BuilderQueue,
    HabitatProposals,
    ProposalParts,
)
from orbit.agent.application.ports import ProposalTaken, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_proposals import (
    CREATE_PROMPT,
    HabitatProposal,
    ProposalBroke,
    ProposalEnded,
    ProposalFailed,
    ProposalLanded,
    word_held,
)
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.roles import Role
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    HABITAT_BUILDER,
    HABITAT_ORIGIN,
    Event,
    HabitatStep,
    RunTasks,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import ROLES, Call, FakeCopies, FakeStore, FakeTree, send
from tests.habitat_fakes import CHECKOUTS, FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_hosts import MIRROR, SETUP, builder_tasks, built, opening, tree_tracking
from tests.waiting import eventually

TESTS = VerificationStep("Tests", ("pytest",))
PROPOSAL = HabitatProposal("Containerfile", None, (), (), "Adds pytest.")
COPY = "/copies/copy-1"


async def publish_nothing(event: Event) -> None:
    """Publish ``event`` to no one."""


def post_nothing(event: Event) -> None:
    """Post ``event`` to no one."""


class FailingWrites(FakeCheckouts):
    """Checkouts into which no file can be written."""

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        raise TreeFailed("disk full")


@dataclass
class Setup:
    """Proposals taken over ``tree``, built through ``runtime`` in ``checkouts`` and proven by
    ``steps``, their habitat detected by ``detection`` and built by ``builder``, queuing the
    builder's tasks on ``tasks``' board, kicking the lanes ``kicked`` lists."""

    tree: FakeTree
    runtime: FakeBuildRuntime
    checkouts: FakeCheckouts
    steps: PlacedSteps
    detection: HabitatDetection
    builder: HabitatBuilder
    proposals: HabitatProposals
    tasks: Tasks
    kicked: list[str] = field(default_factory=list)


def set_up(
    *tracked: str,
    roles: Mapping[str, Role] = ROLES,
    checkouts: FakeCheckouts | None = None,
    task_checks: tuple[VerificationStep, ...] = (TESTS,),
) -> Setup:
    """Proposals over a tree whose base tracks ``tracked``, with ``roles``, built in
    ``checkouts``, fresh ones unless given, and proven by the ``task_checks``."""
    tree = FakeTree()
    tree.tracked[tree.base] = list(tracked)
    tree.files.update({(tree.base, path): f"{path} at the base\n" for path in tracked})
    made_in = checkouts or FakeCheckouts()
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), publish_nothing))
    site = BuilderSite(runtime, "tools", made_in, MIRROR, tree, steps, UNCAPPED)

    def clock() -> datetime:
        return datetime(2026, 12, 13, tzinfo=UTC)

    builder = HabitatBuilder(
        BuilderParts("w1", site, detection, None, lambda: task_checks, None, post_nothing, clock)
    )
    tasks = Tasks(TaskBoard(), publish_nothing)
    parts = ProposalParts(
        "w1", detection, builder, tree, made_in, None, lambda: task_checks, clock, publish_nothing
    )
    kicked: list[str] = []
    proposals = HabitatProposals(parts, BuilderQueue(tasks, lambda: roles, kicked.append))
    detection.awaiting = proposals.show_awaiting
    return Setup(tree, runtime, made_in, steps, detection, builder, proposals, tasks, kicked)


def taken(last: bool = False) -> ProposalTaken:
    """:data:`PROPOSAL`, made in :data:`COPY`, the ``last`` the builder may make or not."""
    return ProposalTaken("1", COPY, PROPOSAL, last)


async def test_opening_with_no_dockerfile_queues_one_builder_task() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), tree=tree_tracking("README.md"))
    await built(session)

    [task] = builder_tasks(session)
    assert (task.origin, task.task.prompt) == (HABITAT_ORIGIN, CREATE_PROMPT)
    await session.close()


async def test_a_hosts_builder_task_proposing_has_its_habitat_built_and_landed() -> None:
    tree = tree_tracking("README.md")
    replies: list[str] = []

    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.copy_changes["/copies/copy-1"] = {"Containerfile": "FROM wolfi-base\n"}
        reply = await call("propose_habitat", dockerfile_path="Containerfile", notes="Wolfi.")
        replies.append(reply.text)
        return "completed"

    runtime = FakeBuildRuntime()
    session, _, _ = opening(
        runtime, PlacedSteps(), tree=tree, scripts=(proposes,), copies=FakeCopies()
    )
    await built(session)
    await send(session, RunTasks())
    await eventually(lambda: builder_tasks(session)[0].status == "completed")

    assert replies == ["Orbit proved your habitat and landed it. End your turn now."]
    assert [build.dockerfile for build in runtime.builds] == ["Containerfile"]
    await session.close()


@pytest.mark.parametrize(
    "parts",
    [{"habitats": HabitatSettings()}, {"habitat_checkouts": None}],
    ids=["habitats-off", "no-checkouts"],
)
async def test_a_host_takes_no_proposals_with_habitats_off_or_no_checkouts(
    parts: dict[str, Any],
) -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), **parts)
    await built(session)

    assert session._desk is not None and session._desk.take_proposal is None
    await session.close()


async def test_a_broken_build_orbit_started_queues_a_builder_task_with_its_failure() -> None:
    session, _, _ = opening(FakeBuildRuntime("no such image"), PlacedSteps())
    await built(session)

    await eventually(lambda: bool(builder_tasks(session)))
    [task] = builder_tasks(session)
    assert task.origin == HABITAT_ORIGIN
    assert "Build failed:\nno such image" in task.task.prompt
    await session.close()


async def test_opening_again_while_a_builder_task_is_queued_queues_none() -> None:
    setup = set_up("README.md")
    await setup.proposals.open()
    await setup.proposals.open()

    [task] = setup.tasks.board.tasks
    assert (task.task.role, task.status, task.task.prompt) == (
        HABITAT_BUILDER,
        "pending",
        CREATE_PROMPT,
    )
    assert setup.kicked == [HABITAT_BUILDER]


async def test_opening_with_a_dockerfile_queues_no_builder_task() -> None:
    setup = set_up("Containerfile")
    await setup.proposals.open()
    await eventually(lambda: setup.builder.activity == "idle")

    assert setup.tasks.board.tasks == ()


async def test_without_an_enabled_builder_no_task_is_queued() -> None:
    setup = set_up("README.md", roles={})
    await setup.proposals.open()

    assert (setup.tasks.board.tasks, setup.kicked) == ((), [])


async def test_a_need_joins_the_queued_builder_tasks_prompt() -> None:
    setup = set_up()
    await setup.proposals.queue("Create the habitat.")
    await setup.proposals.add_need("ffmpeg")

    [task] = setup.tasks.board.tasks
    assert task.task.prompt == "Create the habitat.\n\nAlso needed: ffmpeg"


async def test_a_need_with_no_builder_task_queues_one_asking_for_it() -> None:
    setup = set_up()
    setup.tasks.board.add(TaskSpec(prompt="Earlier.", role=HABITAT_BUILDER))
    setup.tasks.board.set_status("1", "completed", datetime(2026, 12, 13, tzinfo=UTC))
    await setup.proposals.add_need("ffmpeg")

    assert [state.task.prompt for state in setup.tasks.board.tasks] == ["ffmpeg", "Earlier."]


async def test_a_proposal_whose_files_cant_be_read_is_tried_again() -> None:
    setup = set_up("Containerfile")
    await setup.detection.detect()
    setup.tree.failures["read_changes"] = TreeFailed("git broke")

    verdict = await setup.proposals.take(taken())

    assert verdict == ProposalFailed("Orbit couldn't read your proposal's files: git broke")


async def test_a_last_proposal_whose_habitat_isnt_detected_is_broken_with_nothing_saved() -> None:
    setup = set_up("Containerfile")

    verdict = await setup.proposals.take(taken(last=True))

    assert verdict == ProposalBroke(NO_RECORD)
    assert setup.detection.record is None


async def test_a_last_failing_proposal_breaks_the_habitats_record() -> None:
    setup = set_up("Containerfile")
    await setup.detection.detect()
    setup.tree.failures["read_changes"] = TreeFailed("git broke")

    await setup.proposals.take(taken(last=True))

    record = setup.detection.record
    assert record is not None
    assert (record.state, record.last_failure) == (
        "broken",
        "Orbit couldn't read your proposal's files: git broke",
    )


async def test_a_proposal_changing_nothing_is_proven_at_the_base_without_landing() -> None:
    setup = set_up("Containerfile")
    await setup.detection.detect()
    left = f"{CHECKOUTS}/w1/proposal-1"
    setup.checkouts.left["proposal-1"] = left

    verdict = await setup.proposals.take(taken())

    assert verdict == ProposalLanded(setup.tree.base)
    assert setup.tree.landed == []
    assert setup.checkouts.dropped[0] == left
    assert setup.checkouts.made[0] == (left, setup.tree.base)
    record = setup.detection.record
    assert record is not None
    assert (record.state, record.source, record.built_at_commit) == (
        "proven",
        "builder",
        setup.tree.base,
    )


async def test_a_proposal_git_fails_to_write_is_tried_again_its_checkout_dropped() -> None:
    setup = set_up("Containerfile", checkouts=FailingWrites())
    await setup.detection.detect()
    setup.tree.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\n"}

    verdict = await setup.proposals.take(taken())

    assert verdict == ProposalFailed("Git failed with your proposal: disk full")
    assert setup.checkouts.dropped == [f"{CHECKOUTS}/w1/proposal-1"]


async def test_a_build_asked_for_during_a_proposals_build_runs_once_it_ends() -> None:
    setup = set_up("Containerfile")
    await setup.detection.detect()
    setup.steps.gate = asyncio.Event()
    taking = asyncio.create_task(setup.proposals.take(taken()))
    await eventually(lambda: len(setup.steps.runs) == 1)

    setup.builder.start("asked by the owner")
    assert setup.builder.activity == "building"
    setup.steps.gate.set()

    assert isinstance(await taking, ProposalLanded)
    await eventually(lambda: setup.builder.activity == "idle" and len(setup.runtime.builds) == 2)


def proven(setup: Setup) -> bool:
    """Whether ``setup``'s habitat is proven."""
    record = setup.detection.record
    return record is not None and record.state == "proven"


async def test_confirmed_verify_steps_prove_the_proposal_without_task_checks() -> None:
    setup = set_up("Containerfile", task_checks=())
    setup.tree.setup = SETUP
    await setup.detection.detect()
    proposal = HabitatProposal("Containerfile", None, (TESTS,), (), "Adds pytest.")

    verdict = await setup.proposals.take(ProposalTaken("1", COPY, proposal, False))
    awaiting = setup.detection.current
    await setup.proposals.confirm((HabitatStep(name="Tests", command=("pytest",)),), None)
    await eventually(lambda: proven(setup))

    assert verdict == ProposalEnded(word_held())
    assert awaiting is not None and awaiting.awaiting is not None
    assert awaiting.awaiting.verify == (HabitatStep(name="Tests", command=("pytest",)),)
    assert [run.name for run in setup.steps.runs] == ["setup", "Tests"]
    record = setup.detection.record
    assert record is not None and record.verify == (TESTS,)
    assert setup.proposals.awaiting is None


async def test_a_confirmed_proposal_git_fails_to_write_breaks_the_habitat() -> None:
    setup = set_up("Containerfile", checkouts=FailingWrites())
    await setup.detection.detect()
    proposal = HabitatProposal("Containerfile", None, (), ("pypi.org",), "Adds pytest.")
    await setup.proposals.take(ProposalTaken("1", COPY, proposal, False))

    await setup.proposals.confirm(None, ["pypi.org"])

    def broken() -> bool:
        record = setup.detection.record
        return record is not None and record.state == "broken"

    await eventually(broken)
    record = setup.detection.record
    assert record is not None
    assert record.last_failure == "Git failed with your proposal: disk full"
    assert record.allowed_hosts == ("pypi.org",)
    await setup.proposals.close()
