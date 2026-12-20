"""The habitat parts of a control plane, from its runtime and whether this orbit holds its
workspace's lock: an orbit reading a workspace another holds neither prunes runs nor changes the
runner's registries."""

import functools
from dataclasses import dataclass
from enum import Enum

from orbit.agent.application.ports import (
    ConfigureRegistries,
    FindCapacity,
    HabitatRuntime,
    PruneContainers,
)
from orbit.agent.domain.registries_conf import RegistryPlan


class LockHold(Enum):
    """Whether this orbit holds its workspace's lock, ``HELD``, or reads the workspace while
    another orbit holds it, ``READ``; ``orbit serve`` always holds the locks it serves."""

    HELD = "held"
    READ = "read"


@dataclass(frozen=True)
class HabitatParts:
    """What finds the habitat runtime's ``container_capacity``, does the ``prune_containers``
    removing the orbit's leftover runs and the ``configure_registries`` setting its registries,
    each none where it isn't to be done."""

    container_capacity: FindCapacity | None = None
    prune_containers: PruneContainers | None = None
    configure_registries: ConfigureRegistries | None = None


def build_habitat_parts(
    runtime: HabitatRuntime | None, plan: RegistryPlan, hold: LockHold
) -> HabitatParts:
    """The habitat parts over ``runtime``, none without one, its registries made ``plan``'s,
    pruning and setting registries only if ``hold`` is :attr:`LockHold.HELD`."""
    if runtime is None:
        return HabitatParts()
    held = hold is LockHold.HELD
    return HabitatParts(
        container_capacity=runtime.find_capacity,
        prune_containers=runtime.prune if held else None,
        configure_registries=functools.partial(runtime.configure_registries, plan)
        if held
        else None,
    )
