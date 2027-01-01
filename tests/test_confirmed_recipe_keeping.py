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
from orbit.agent.application.ports import ProposalTaken, ReadFailed, StoreFailed
from orbit.agent.application.recipe_images import RecipeImages
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_proposals import (
    HabitatProposal,
    ProposalBroke,
    ProposalFailed,
    ProposalVerdict,
)
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitat_waits import CoderAsking, HabitatWait
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.recipes import RecipeImage, take_recipe_image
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
    """What a coder's wait for the habitat saw of the proposals: the images ``kept`` and how
    often its held call was ``paused``, ``asking`` saying whether one is held."""

    wait_for: HabitatWait | None = None
    kept: list[RecipeImage] = field(default_factory=list)
    asking: CoderAsking = "not_asking"
    paused: int = 0

    def ask(self) -> CoderAsking:
        return self.asking

    def pause(self) -> None:
        self.paused += 1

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


def set_up(images: FakeStore | None = None) -> Setup:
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
        keeping.wait,
        RecipeImages(FakeStore() if images is None else images),
        keeping.keep,
        keeping.ask,
        keeping.pause,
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


async def test_a_confirmed_proposal_kept_for_a_paused_coder_lands_with_its_verify_steps() -> None:
    setup = set_up()
    before = await held(setup, HabitatWait(task_id="7", needs=("the-recipes-tool",), asks=1))

    await setup.proposals.confirm(CONFIRMED_STEPS, ["pypi.org"])
    await eventually(lambda: len(setup.keeping.kept) == 1)
    await setup.proposals.close()

    [image] = setup.keeping.kept
    record = setup.detection.record
    assert record is not None and record.verify == before.verify != (TOOL,)
    assert image.verify == (TOOL,)
    assert take_recipe_image(record, image, ("c9", {}), clock()).verify == (TOOL,)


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


WAIT = HabitatWait(task_id="7", needs=("the-recipes-tool",), asks=1, state="paused")
NEW_HABITAT, NEW_SLICE = "sha256:habitat-unkept", "sha256:slice-unkept"
UNKEPT = "The proven habitat couldn't be kept for the task that asked for it: {}"


async def proven_for_a_wait(images: FakeStore) -> Setup:
    setup = set_up(images)
    await setup.detection.detect()
    await setup.proposals.take(ProposalTaken("1", COPY, PLAIN, False))
    setup.keeping.wait_for = WAIT
    setup.runtime.habitat_id, setup.runtime.slice_id = NEW_HABITAT, NEW_SLICE
    return setup


async def take_last(setup: Setup, last: bool) -> ProposalVerdict | Exception:
    try:
        return await setup.proposals.take(ProposalTaken("2", COPY, PLAIN, last))
    except (ReadFailed, StoreFailed) as escaped:
        return escaped


def unstorable() -> FakeStore:
    store = FakeStore()
    store.recipe_image_failure = "disk full"
    return store


def unreadable() -> FakeStore:
    store = FakeStore()
    store.recipe_image_read_failure = "locked"
    return store


async def test_a_recipe_that_cant_be_stored_fails_the_proposal_and_pauses_the_coder() -> None:
    setup = await proven_for_a_wait(unstorable())

    verdict = await take_last(setup, False)

    assert verdict == ProposalFailed(UNKEPT.format("disk full"))
    assert (setup.keeping.kept, setup.keeping.paused) == ([], 1)
    assert {NEW_HABITAT, NEW_SLICE}.isdisjoint(setup.runtime.images)
    assert not is_broken(setup)


async def test_a_recipe_whose_images_cant_be_read_fails_the_proposal() -> None:
    setup = await proven_for_a_wait(unreadable())

    verdict = await take_last(setup, False)

    assert verdict == ProposalFailed(UNKEPT.format("locked"))
    assert (setup.keeping.kept, setup.keeping.paused) == ([], 1)


async def test_a_held_coders_recipe_unkept_on_the_last_attempt_leaves_the_habitat() -> None:
    setup = await proven_for_a_wait(unstorable())
    setup.keeping.asking = "asking"

    verdict = await take_last(setup, True)

    assert verdict == ProposalBroke(UNKEPT.format("disk full"))
    assert not is_broken(setup)


async def test_a_paused_coders_recipe_unkept_on_the_last_attempt_breaks_the_habitat() -> None:
    setup = await proven_for_a_wait(unstorable())

    verdict = await take_last(setup, True)

    assert verdict == ProposalBroke(UNKEPT.format("disk full"))
    assert is_broken(setup)
