import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_proposals import (
    NO_RECORD,
    BuilderQueue,
    HabitatProposals,
    ProposalParts,
)
from orbit.agent.application.ports import Merge, ProposalTaken, TreeFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_proposals import (
    CREATE_PROMPT,
    HabitatProposal,
    ProposalBroke,
    ProposalEnded,
    ProposalFailed,
    ProposalLanded,
    ProposalLandedUnsaved,
    word_blocked,
    word_fix_prompt,
    word_held,
)
from orbit.agent.domain.roles import Role
from orbit.agent.domain.verification import StepFailed, VerificationStep
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    HABITAT_BUILDER,
    HABITAT_ORIGIN,
    Event,
    HabitatChanged,
    HabitatStep,
    RunTasks,
    TaskSpec,
    TurnEndReason,
)
from orbit.tracing import SpanEventName, use_span
from tests.agent_fakes import ROLES, Call, FakeStore, FakeTree, send
from tests.habitat_fakes import CHECKOUTS, EventSpan, FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_hosts import MIRROR, SETUP, builder_tasks, built, opening, tree_tracking
from tests.waiting import eventually

TESTS = VerificationStep("Tests", ("pytest",))
PROPOSAL = HabitatProposal("Containerfile", None, (), (), "Adds pytest.")
COPY = "/state/checkouts/w1/copy-1"
HOSTED = HabitatProposal("Containerfile", None, (), ("pypi.org",), "Adds pytest.")
PROPOSAL_COMMIT = "proposal-commit"


class FailingWrites(FakeCheckouts):
    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        raise TreeFailed("disk full")


class Committing(FakeCheckouts):
    async def collect(self, path: str, message: str) -> str | None:
        return PROPOSAL_COMMIT


@dataclass
class Setup:
    tree: FakeTree
    runtime: FakeBuildRuntime
    checkouts: FakeCheckouts
    steps: PlacedSteps
    detection: HabitatDetection
    builder: HabitatBuilder
    proposals: HabitatProposals
    tasks: Tasks
    store: FakeStore
    kicked: list[str] = field(default_factory=list)
    published: list[Event] = field(default_factory=list)


def set_up(
    *tracked: str,
    roles: Mapping[str, Role] = ROLES,
    checkouts: FakeCheckouts | None = None,
    task_checks: tuple[VerificationStep, ...] = (TESTS,),
) -> Setup:
    tree = FakeTree()
    tree.tracked[tree.base] = list(tracked)
    tree.files.update({(tree.base, path): f"{path} at the base\n" for path in tracked})
    made_in = checkouts or FakeCheckouts()
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    store = FakeStore()
    detection = HabitatDetection(DetectionParts("w1", None, tree, store, publish))
    numbered = NumberedCheckouts(made_in, "w1")
    site = BuilderSite(
        RunSite(runtime, addresses=RunAddresses()), "tools", numbered, MIRROR, tree, steps, UNCAPPED
    )

    def clock() -> datetime:
        return datetime(2026, 12, 13, tzinfo=UTC)

    builder = HabitatBuilder(
        BuilderParts(
            "w1", site, detection, None, lambda: task_checks, FakeStore(), ignore_change, clock
        )
    )
    tasks = Tasks(TaskBoard(), ignore_awaited)
    parts = ProposalParts(
        "w1",
        detection,
        builder,
        tree,
        numbered,
        None,
        lambda: task_checks,
        clock,
        ignore_awaited,
        spec_folder=None,
        keeping=None,
    )
    kicked: list[str] = []
    proposals = HabitatProposals(parts, BuilderQueue(tasks, lambda: roles, kicked.append))
    detection.awaiting = proposals.show_awaiting
    return Setup(
        tree,
        runtime,
        made_in,
        steps,
        detection,
        builder,
        proposals,
        tasks,
        store,
        kicked,
        published,
    )


def taken(last: bool = False) -> ProposalTaken:
    return ProposalTaken("1", COPY, PROPOSAL, last)


async def test_opening_with_no_dockerfile_queues_one_builder_task() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), tree=tree_tracking("README.md"))
    await built(session)

    [task] = builder_tasks(session)
    assert (task.origin, task.task.prompt) == (HABITAT_ORIGIN, CREATE_PROMPT)
    await session.close()


async def test_a_hosts_builder_task_proposing_has_its_habitat_built_and_landed() -> None:
    tree, made_in = tree_tracking("README.md"), FakeCheckouts()
    replies: list[str] = []

    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        made_in.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\n"}
        reply = await call("propose_habitat", dockerfile_path="Containerfile", notes="Wolfi.")
        replies.append(reply.text)
        return "completed"

    runtime = FakeBuildRuntime()
    session, _, _ = opening(
        runtime,
        PlacedSteps(),
        tree=tree,
        scripts=(proposes,),
        checkouts=made_in,
    )
    await built(session)
    await send(session, RunTasks())
    await eventually(lambda: builder_tasks(session)[0].status == "completed")

    assert replies == ["Orbit proved your habitat and landed it. End your turn now."]
    assert [build.dockerfile for build in runtime.builds] == ["Containerfile"]
    await session.close()


async def test_a_host_takes_no_proposals_without_checkouts() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), habitat_checkouts=None)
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


NO_BUILDER = {name: role for name, role in ROLES.items() if name != HABITAT_BUILDER}
DISABLED_BUILDER = {
    **ROLES,
    HABITAT_BUILDER: ROLES[HABITAT_BUILDER].model_copy(update={"enabled": False}),
}


@pytest.mark.parametrize("roles", [NO_BUILDER, DISABLED_BUILDER], ids=["missing", "disabled"])
async def test_without_an_enabled_builder_no_task_is_queued(roles: Mapping[str, Role]) -> None:
    setup = set_up("README.md", roles=roles)
    await setup.proposals.open()

    assert (setup.tasks.board.tasks, setup.kicked) == ((), [])


@pytest.mark.parametrize("roles", [NO_BUILDER, DISABLED_BUILDER], ids=["missing", "disabled"])
async def test_without_an_enabled_builder_a_fix_or_need_queues_nothing(
    roles: Mapping[str, Role],
) -> None:
    setup = set_up("Containerfile", roles=roles)
    await setup.proposals.queue(word_fix_prompt("no such image"))
    await setup.proposals.add_need("ffmpeg")

    assert (setup.tasks.board.tasks, setup.kicked, setup.published) == ((), [], [])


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


async def test_a_held_need_joins_a_builder_task_still_to_start() -> None:
    setup = set_up()
    await setup.proposals.queue("Create the habitat.")

    asked = await setup.proposals.ask_anew("ffmpeg")

    [task] = setup.tasks.board.tasks
    assert (asked, task.task.prompt) == (task.id, "Create the habitat.\n\nAlso needed: ffmpeg")


async def test_a_held_need_queues_a_task_of_its_own_first_while_one_runs() -> None:
    setup = set_up()
    await setup.proposals.queue("Create the habitat.")
    setup.tasks.board.set_status("1", "running", datetime(2026, 12, 13, tzinfo=UTC))

    asked = await setup.proposals.ask_anew("ffmpeg")

    assert asked == "2"
    assert [(state.id, state.task.prompt) for state in setup.tasks.board.tasks] == [
        ("2", "ffmpeg"),
        ("1", "Create the habitat."),
    ]
    assert setup.kicked == [HABITAT_BUILDER, HABITAT_BUILDER]


@pytest.mark.parametrize("roles", [NO_BUILDER, DISABLED_BUILDER], ids=["missing", "disabled"])
async def test_without_an_enabled_builder_a_held_need_asks_none(roles: Mapping[str, Role]) -> None:
    setup = set_up("Containerfile", roles=roles)

    assert await setup.proposals.ask_anew("ffmpeg") is None
    assert (setup.tasks.board.tasks, setup.kicked) == ((), [])


async def test_a_proposal_whose_files_cant_be_read_is_tried_again() -> None:
    setup = set_up("Containerfile")
    await setup.detection.detect()
    setup.checkouts.read_failure = "git broke"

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
    setup.checkouts.read_failure = "git broke"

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
    setup.checkouts.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\n"}

    verdict = await setup.proposals.take(taken())

    assert verdict == ProposalFailed("Git failed with your proposal: disk full")
    assert setup.checkouts.dropped == [f"{CHECKOUTS}/w1/proposal-1"]


async def test_a_proposal_whose_checkout_wont_drop_lands_and_the_failure_is_recorded() -> None:
    setup = set_up("Containerfile", checkouts=FakeCheckouts(drop_failure="rm: busy"))
    await setup.detection.detect()

    with use_span(EventSpan("habitat proposal")) as span:
        verdict = await setup.proposals.take(taken())

    assert verdict == ProposalLanded(setup.tree.base)
    assert setup.checkouts.dropped[-1] == f"{CHECKOUTS}/w1/proposal-1"
    assert (SpanEventName.HABITAT_CLEANUP_FAILED, {"error": "rm: busy"}) in span.events


async def test_builder_and_proposal_checkouts_made_in_one_orbit_never_share_a_name() -> None:
    setup = set_up("Containerfile")
    await setup.detection.detect()
    setup.builder.start("asked by the owner")
    await eventually(lambda: setup.builder.activity == "idle")

    await setup.proposals.take(taken())

    names = [path.rsplit("/", 1)[1] for path, _ in setup.checkouts.made]
    assert len(names) == len(set(names)) > 2
    assert any(name.startswith("proposal-") for name in names)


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
    await setup.proposals.take(ProposalTaken("1", COPY, HOSTED, False))

    await setup.proposals.confirm(None, ["pypi.org"])

    await eventually(lambda: broken(setup))
    record = setup.detection.record
    assert record is not None
    assert record.last_failure == "Git failed with your proposal: disk full"
    assert record.allowed_hosts == ("pypi.org",)
    await setup.proposals.close()


def broken(setup: Setup) -> bool:
    record = setup.detection.record
    return record is not None and record.state == "broken"


async def holding(setup: Setup, dockerfile: str = "FROM wolfi-base\n") -> None:
    await setup.detection.detect()
    setup.checkouts.copy_changes[COPY] = {"Containerfile": dockerfile}
    await setup.proposals.take(ProposalTaken("1", COPY, HOSTED, False))


def move_base(setup: Setup, containerfile: str = "Containerfile at the base\n") -> None:
    tree = setup.tree
    tree.base = "moved"
    tree.tracked["moved"] = ["Containerfile", "README.md"]
    tree.files.update({("moved", "Containerfile"): containerfile, ("moved", "README.md"): "Hi\n"})


async def test_a_confirmed_proposal_lands_on_the_base_that_moved_while_it_was_held() -> None:
    setup = set_up("Containerfile", checkouts=Committing())
    await holding(setup)
    move_base(setup)

    await setup.proposals.confirm(None, ["pypi.org"])
    await eventually(lambda: proven(setup))

    checkout = f"{CHECKOUTS}/w1/proposal-1"
    assert setup.checkouts.made[0] == (checkout, "moved")
    assert setup.checkouts.written == [(checkout, {"Containerfile": "FROM wolfi-base\n"})]
    assert setup.tree.landed == [(checkout, PROPOSAL_COMMIT)]
    assert [build.dockerfile for build in setup.runtime.builds] == ["Containerfile"]
    record = setup.detection.record
    assert record is not None
    assert (record.dockerfile_path, record.built_at_commit) == ("Containerfile", PROPOSAL_COMMIT)
    await setup.proposals.close()


async def test_a_confirmed_proposal_whose_file_the_base_changed_too_breaks_the_habitat() -> None:
    setup = set_up("Containerfile", checkouts=Committing())
    await holding(setup)
    move_base(setup, "FROM alpine\n")

    await setup.proposals.confirm(None, ["pypi.org"])
    await eventually(lambda: broken(setup))

    record = setup.detection.record
    assert record is not None and record.last_failure is not None
    assert record.last_failure.startswith("Orbit refused your proposal: The base changed")
    assert "Containerfile" in record.last_failure
    assert (setup.runtime.builds, setup.tree.landed) == ([], [])
    await setup.proposals.close()


@pytest.mark.parametrize(
    ("config", "found"),
    [
        ('[habitat]\ntarget = "ci"\n', "[habitat] target in .orbit/config.toml must be unset"),
        (
            '[habitat]\ndockerfile = "Other.Dockerfile"\n',
            "[habitat] dockerfile in .orbit/config.toml must name Containerfile",
        ),
    ],
)
async def test_a_confirmed_proposal_the_bases_config_no_longer_finds_breaks_the_habitat(
    config: str, found: str
) -> None:
    setup = set_up("Containerfile", checkouts=Committing())
    await holding(setup)
    move_base(setup, "FROM wolfi-base\n")
    setup.tree.tracked["moved"] += [".orbit/config.toml", "Other.Dockerfile"]
    setup.tree.files.update(
        {("moved", ".orbit/config.toml"): config, ("moved", "Other.Dockerfile"): "FROM alpine\n"}
    )

    await setup.proposals.confirm(None, ["pypi.org"])
    await eventually(lambda: broken(setup))

    record = setup.detection.record
    assert record is not None and record.last_failure is not None
    assert record.last_failure.startswith(f"Orbit refused your proposal: {found}")
    assert (setup.runtime.builds, setup.tree.landed) == ([], [])
    await setup.proposals.close()


async def test_a_confirmed_proposal_whose_tracked_dockerfile_the_base_removed_breaks_it() -> None:
    setup = set_up("Containerfile", checkouts=Committing())
    await setup.detection.detect()
    setup.checkouts.copy_changes[COPY] = {".dockerignore": ".git\n"}
    await setup.proposals.take(ProposalTaken("1", COPY, HOSTED, False))
    setup.tree.base = "moved"
    setup.tree.tracked["moved"] = ["README.md"]
    setup.tree.files[("moved", "README.md")] = "Hi\n"

    await setup.proposals.confirm(None, ["pypi.org"])
    await eventually(lambda: broken(setup))

    record = setup.detection.record
    assert record is not None
    assert record.last_failure == (
        "Orbit refused your proposal: Containerfile isn't in the repository, nor among the"
        " files you changed."
    )
    assert (setup.runtime.builds, setup.tree.landed) == ([], [])
    await setup.proposals.close()


async def test_a_confirmed_proposal_whose_landing_is_blocked_breaks_the_habitat() -> None:
    setup = set_up("Containerfile", checkouts=Committing())
    await holding(setup)
    setup.tree.merges.append(Merge("blocked", "main has moved on since the proposal"))

    await setup.proposals.confirm(None, ["pypi.org"])
    await eventually(lambda: broken(setup))

    record = setup.detection.record
    assert record is not None
    assert record.last_failure == word_blocked("main has moved on since the proposal")
    await setup.proposals.close()


@pytest.mark.parametrize("failing", ["build", "verify"])
async def test_a_confirmed_proposal_whose_build_or_proof_fails_breaks_the_habitat(
    failing: str,
) -> None:
    setup = set_up("Containerfile", checkouts=Committing())
    await holding(setup)
    if failing == "build":
        setup.runtime.build_failure = "no such image"
    else:
        setup.steps.outcomes["Tests"] = StepFailed("2 tests failed")

    await setup.proposals.confirm(None, ["pypi.org"])
    await eventually(lambda: broken(setup))

    record = setup.detection.record
    assert record is not None and record.last_failure is not None
    assert ("no such image" if failing == "build" else "2 tests failed") in record.last_failure
    assert setup.tree.landed == []
    await setup.proposals.close()


async def test_a_later_proposal_landing_drops_the_one_held_and_publishes_none_awaiting() -> None:
    setup = set_up("Containerfile")
    await holding(setup)
    held = setup.detection.current

    verdict = await setup.proposals.take(taken())

    assert isinstance(verdict, ProposalLanded)
    assert held is not None and held.awaiting is not None
    assert setup.proposals.awaiting is None
    changes = [event for event in setup.published if isinstance(event, HabitatChanged)]
    assert changes[-1].awaiting is None
    assert changes[-1].state == "proven"


async def test_a_later_proposal_failing_its_build_keeps_the_one_held_awaiting() -> None:
    setup = set_up("Containerfile")
    await holding(setup)
    held = setup.proposals.awaiting
    setup.runtime.build_failure = "no such image"

    verdict = await setup.proposals.take(taken())

    assert isinstance(verdict, ProposalFailed)
    assert held is not None and setup.proposals.awaiting == held
    changes = [event for event in setup.published if isinstance(event, HabitatChanged)]
    assert changes[-1].awaiting is not None


async def test_a_later_proposal_landing_unsaved_drops_the_one_held() -> None:
    setup = set_up("Containerfile")
    await holding(setup)
    setup.store.habitat_failure = "disk full"

    verdict = await setup.proposals.take(taken())

    assert isinstance(verdict, ProposalLandedUnsaved)
    assert verdict.failure.endswith("disk full")
    assert setup.proposals.awaiting is None


async def test_a_later_proposal_whose_landing_is_blocked_keeps_the_one_held() -> None:
    setup = set_up("Containerfile", checkouts=Committing())
    await holding(setup)
    held = setup.proposals.awaiting
    setup.checkouts.copy_changes[COPY] = {"Containerfile": "FROM alpine\n"}
    setup.tree.merges.append(Merge("blocked", "main has moved on since the proposal"))

    verdict = await setup.proposals.take(taken())

    assert verdict == ProposalEnded(word_blocked("main has moved on since the proposal"))
    assert held is not None and setup.proposals.awaiting == held


async def test_a_later_proposal_git_fails_to_write_keeps_the_one_held() -> None:
    setup = set_up("Containerfile", checkouts=FailingWrites())
    await holding(setup)
    held = setup.proposals.awaiting

    verdict = await setup.proposals.take(taken())

    assert verdict == ProposalFailed("Git failed with your proposal: disk full")
    assert held is not None and setup.proposals.awaiting == held
