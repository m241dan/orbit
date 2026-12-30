import functools
from dataclasses import dataclass
from enum import Enum

from orbit.agent.application.ports import (
    ConfigureRegistries,
    FindCapacity,
    HabitatRuntime,
    PruneContainers,
)
from orbit.agent.domain.habitat_settings import HabitatSettings, find_memory_gate
from orbit.agent.domain.memory import MemoryGate
from orbit.agent.domain.registries_conf import RegistryPlan


class LockHold(Enum):
    HELD = "held"
    READ = "read"


@dataclass(frozen=True)
class HabitatParts:
    container_capacity: FindCapacity
    memory_gate: MemoryGate
    prune_containers: PruneContainers | None
    configure_registries: ConfigureRegistries | None


def build_habitat_parts(
    runtime: HabitatRuntime, settings: HabitatSettings, plan: RegistryPlan, hold: LockHold
) -> HabitatParts:
    held = hold is LockHold.HELD
    return HabitatParts(
        container_capacity=runtime.find_capacity,
        memory_gate=find_memory_gate(settings),
        prune_containers=runtime.prune if held else None,
        configure_registries=functools.partial(runtime.configure_registries, plan)
        if held
        else None,
    )
