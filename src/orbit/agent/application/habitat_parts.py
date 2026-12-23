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
    HELD = "held"
    READ = "read"


@dataclass(frozen=True)
class HabitatParts:
    container_capacity: FindCapacity | None = None
    prune_containers: PruneContainers | None = None
    configure_registries: ConfigureRegistries | None = None


def build_habitat_parts(
    runtime: HabitatRuntime | None, plan: RegistryPlan, hold: LockHold
) -> HabitatParts:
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
