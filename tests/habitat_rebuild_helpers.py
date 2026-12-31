from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.verification import VerificationStep
from orbit.execution import ignore_change
from orbit.tracing import NoTelemetry
from tests.agent_fakes import FakeStore
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.history_tree import HistoryTree
from tests.keeper_fakes import Published
from tests.local_runtime import LOCAL_SLICE_ID

LINT = VerificationStep(name="Lint", command=("ruff", "check"))
NOW = datetime(2026, 12, 1, tzinfo=UTC)


async def habitat_rebuilds(
    tree: HistoryTree, seen: Published, origin: HabitatOrigin, config: HabitatConfig | None
) -> HabitatRebuilds:
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), seen))
    await detection.change(start_habitat("w1", origin, ()))
    site = BuilderSite(
        RunSite(FakeBuildRuntime(), addresses=RunAddresses()),
        "tools",
        NumberedCheckouts(FakeCheckouts(), "w1"),
        "/mirror",
        tree,
        PlacedSteps(),
        UNCAPPED,
    )
    parts = BuilderParts(
        "w1",
        site,
        detection,
        None,
        lambda: (LINT,),
        FakeStore(),
        ignore_change,
        lambda: NOW,
        NoTelemetry(),
    )
    return HabitatRebuilds(
        RebuildParts(detection, HabitatBuilder(parts), tree, config, recipes=None)
    )


def prove_origin(origin: HabitatOrigin) -> HabitatRecord:
    return replace(start_habitat("w1", origin, ()), state="proven", slice_digest=LOCAL_SLICE_ID)
