from dataclasses import dataclass, field
from datetime import UTC, datetime

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_proposals import (
    BuilderQueue,
    HabitatProposals,
    ProposalParts,
    RecipeKeeping,
)
from orbit.agent.application.ports import ProposalTaken
from orbit.agent.application.recipe_images import RecipeImages
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_proposals import HabitatProposal
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.recipes import RecipeImage
from orbit.agent.domain.verification import VerificationStep
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import HabitatStep
from tests.agent_fakes import ROLES, FakeStore, FakeTree
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_hosts import MIRROR
from tests.waiting import eventually

COPY = "/state/checkouts/w1/copy-1"
TESTS = VerificationStep("Tests", ("pytest",))
TOOL = VerificationStep("Tool", ("the-recipes-tool", "--version"))
PLAIN = HabitatProposal("Containerfile", None, (), (), "Builds the base.")
NEEDING = HabitatProposal("Containerfile", None, (TOOL,), ("pypi.org",), "Adds the tool.")
CONFIRMED_STEPS = (HabitatStep(name="Tool", command=TOOL.command),)


@dataclass
class Keeping:
    wait_for: HabitatWait | None = None
    kept: list[RecipeImage] = field(default_factory=list)

    def wait(self) -> tuple[str, HabitatWait | None]:
        return ("s1", self.wait_for)

    async def keep(self, image: RecipeImage) -> None:
        self.kept.append(image)


@dataclass(frozen=True)
class Setup:
    detection: HabitatDetection
    proposals: HabitatProposals
    keeping: Keeping
    runtime: FakeBuildRuntime


def clock() -> datetime:
    return datetime(2026, 12, 13, tzinfo=UTC)


def set_up() -> Setup:
    tree = FakeTree()
    tree.tracked[tree.base] = ["Containerfile"]
    tree.files[(tree.base, "Containerfile")] = "Containerfile at the base\n"
    checkouts = FakeCheckouts()
    checkouts.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\nRUN add the-recipes-tool\n"}
    runtime = FakeBuildRuntime()
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), ignore_awaited))
    numbered = NumberedCheckouts(checkouts, "w1")
    site = BuilderSite(
        RunSite(runtime, addresses=RunAddresses()),
        "tools",
        numbered,
        MIRROR,
        tree,
        PlacedSteps(),
        UNCAPPED,
    )
    builder = HabitatBuilder(
        BuilderParts(
            "w1", site, detection, None, lambda: (TESTS,), FakeStore(), ignore_change, clock
        )
    )
    keeping = Keeping()
    recipe_keeping = RecipeKeeping(
        keeping.wait, RecipeImages(FakeStore()), keeping.keep, lambda: "not_asking", ignore_change
    )
    parts = ProposalParts(
        "w1",
        detection,
        builder,
        tree,
        numbered,
        None,
        lambda: (TESTS,),
        clock,
        ignore_awaited,
        HabitatSettings(pod_commands=("w1",)),
        spec_folder=None,
        keeping=recipe_keeping,
    )
    proposals = HabitatProposals(
        parts, BuilderQueue(Tasks(TaskBoard(), ignore_awaited), lambda: ROLES, ignore_change)
    )
    detection.awaiting = proposals.show_awaiting
    return Setup(detection, proposals, keeping, runtime)


async def held(setup: Setup, wait: HabitatWait | None) -> HabitatRecord:
    await setup.detection.detect()
    await setup.proposals.take(ProposalTaken("1", COPY, PLAIN, False))
    setup.keeping.wait_for = wait
    await setup.proposals.take(ProposalTaken("2", COPY, NEEDING, False))
    assert setup.proposals.awaiting is not None
    record = setup.detection.record
    assert record is not None
    return record


def is_built_from(setup: Setup, habitat_digest: str) -> bool:
    record = setup.detection.record
    return record is not None and record.habitat_digest == habitat_digest


def is_broken(setup: Setup) -> bool:
    record = setup.detection.record
    return record is not None and record.state == "broken"


async def test_a_confirmed_proposal_kept_for_a_paused_coder_restores_the_records_hosts() -> None:
    setup = set_up()
    before = await held(setup, HabitatWait(task_id="7", needs=("the-recipes-tool",), asks=1))
    assert before.state == "proven"

    await setup.proposals.confirm(CONFIRMED_STEPS, ["pypi.org"])
    await eventually(lambda: len(setup.keeping.kept) == 1)
    await setup.proposals.close()

    after = setup.detection.record
    assert after is not None
    assert (after.allowed_hosts, after.verify) == (before.allowed_hosts, before.verify)
    [image] = setup.keeping.kept
    assert (image.task_id, image.allowed_hosts) == ("7", ("pypi.org",))


async def test_a_confirmed_proposal_no_coder_waits_for_lands_with_its_hosts_and_verify() -> None:
    setup = set_up()
    await held(setup, None)
    setup.runtime.habitat_id = "sha256:confirmed"

    await setup.proposals.confirm(CONFIRMED_STEPS, ["pypi.org"])
    await eventually(lambda: is_built_from(setup, "sha256:confirmed"))
    await setup.proposals.close()

    record = setup.detection.record
    assert record is not None and record.state == "proven"
    assert (record.allowed_hosts, record.verify) == (("pypi.org",), (TOOL,))
    assert setup.keeping.kept == []


async def test_a_confirmed_proposals_failed_build_breaks_the_habitat_with_its_hosts() -> None:
    setup = set_up()
    await held(setup, None)
    setup.runtime.build_failure = "no space left"

    await setup.proposals.confirm(CONFIRMED_STEPS, ["pypi.org"])
    await eventually(lambda: is_broken(setup))
    await setup.proposals.close()

    record = setup.detection.record
    assert record is not None and record.state == "broken"
    assert (record.allowed_hosts, record.verify) == (("pypi.org",), (TOOL,))
