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
from orbit.agent.domain.habitat_proposals import HabitatProposal, ProposalLanded
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitat_waits import HabitatWait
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


class Keeping:
    def __init__(self) -> None:
        self.kept: list[RecipeImage] = []

    def wait(self) -> tuple[str, HabitatWait | None]:
        return ("s1", HabitatWait(task_id="7", needs=("the-recipes-tool",), asks=1))

    async def keep(self, image: RecipeImage) -> None:
        self.kept.append(image)


def clock() -> datetime:
    return datetime(2026, 12, 13, tzinfo=UTC)


async def test_confirming_a_proposal_kept_as_a_recipe_leaves_the_records_hosts_and_verify() -> None:
    tree = FakeTree()
    tree.tracked[tree.base] = ["Containerfile"]
    tree.files[(tree.base, "Containerfile")] = "Containerfile at the base\n"
    checkouts = FakeCheckouts()
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), ignore_awaited))
    numbered = NumberedCheckouts(checkouts, "w1")
    site = BuilderSite(
        RunSite(runtime, addresses=RunAddresses()), "tools", numbered, MIRROR, tree, steps, UNCAPPED
    )
    builder = HabitatBuilder(
        BuilderParts(
            "w1", site, detection, None, lambda: (TESTS,), FakeStore(), ignore_change, clock
        )
    )
    keeping = Keeping()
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
        keeping=None,
    )
    landing = HabitatProposals(
        parts, BuilderQueue(Tasks(TaskBoard(), ignore_awaited), lambda: ROLES, ignore_change)
    )
    await detection.detect()
    landed = await landing.take(ProposalTaken("1", COPY, PLAIN, False))
    assert landed == ProposalLanded(tree.base)
    before = detection.record
    assert before is not None and before.state == "proven"

    kept_parts = ProposalParts(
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
        keeping=RecipeKeeping(
            keeping.wait,
            RecipeImages(FakeStore()),
            keeping.keep,
            lambda: "not_asking",
            ignore_change,
        ),
    )
    proposals = HabitatProposals(
        kept_parts, BuilderQueue(Tasks(TaskBoard(), ignore_awaited), lambda: ROLES, ignore_change)
    )
    detection.awaiting = proposals.show_awaiting
    checkouts.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\nRUN add the-recipes-tool\n"}
    await proposals.take(ProposalTaken("2", COPY, NEEDING, False))
    assert proposals.awaiting is not None

    await proposals.confirm((HabitatStep(name="Tool", command=TOOL.command),), ["pypi.org"])
    await eventually(lambda: len(keeping.kept) == 1)
    await proposals.close()

    after = detection.record
    assert after is not None
    assert keeping.kept[0].task_id == "7"
    assert (after.allowed_hosts, after.verify) == (before.allowed_hosts, before.verify)
