import pytest

from orbit.agent.application.habitat_parts import LockHold, build_habitat_parts
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.registries_conf import RegistryPlan
from tests.habitat_fakes import FakeBuildRuntime

PLAN = RegistryPlan(blocked=("docker.io",))


@pytest.mark.parametrize(
    ("hold", "prunes", "configures"),
    [(LockHold.HELD, True, True), (LockHold.READ, False, False)],
)
def test_habitat_parts_prune_and_set_registries_only_holding_the_lock(
    hold: LockHold, prunes: bool, configures: bool
) -> None:
    parts = build_habitat_parts(FakeBuildRuntime(), HabitatSettings(), PLAN, hold)

    assert (parts.prune_containers is not None) == prunes
    assert (parts.configure_registries is not None) == configures


async def test_the_registries_part_gives_the_runtime_the_plan() -> None:
    runtime = FakeBuildRuntime()

    configure = build_habitat_parts(
        runtime, HabitatSettings(), PLAN, LockHold.HELD
    ).configure_registries
    assert configure is not None
    await configure()

    assert runtime.registries == [PLAN]
