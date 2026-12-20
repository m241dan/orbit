"""The habitat parts of a control plane: what finds the runtime's capacity, prunes its orbit's
leftovers and sets its registries, the last two only while this orbit holds the lock."""

import pytest

from orbit.agent.application.habitat_parts import LockHold, build_habitat_parts
from orbit.agent.domain.registries_conf import RegistryPlan
from tests.habitat_fakes import FakeBuildRuntime

PLAN = RegistryPlan(blocked=("docker.io",))


@pytest.mark.parametrize(
    ("hold", "habitats", "capacity", "prunes", "configures"),
    [
        (LockHold.HELD, True, True, True, True),
        (LockHold.READ, True, True, False, False),
        (LockHold.HELD, False, False, False, False),
        (LockHold.READ, False, False, False, False),
    ],
)
def test_habitat_parts_follow_the_lock_and_whether_habitats_are_on(
    hold: LockHold, habitats: bool, capacity: bool, prunes: bool, configures: bool
) -> None:
    runtime = FakeBuildRuntime() if habitats else None

    parts = build_habitat_parts(runtime, PLAN, hold)

    assert (parts.container_capacity is not None) == capacity
    assert (parts.prune_containers is not None) == prunes
    assert (parts.configure_registries is not None) == configures


async def test_the_registries_part_gives_the_runtime_the_plan() -> None:
    runtime = FakeBuildRuntime()

    configure = build_habitat_parts(runtime, PLAN, LockHold.HELD).configure_registries
    assert configure is not None
    await configure()

    assert runtime.registries == [PLAN]
