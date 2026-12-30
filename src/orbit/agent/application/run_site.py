from dataclasses import dataclass, field

from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.held_images import HeldImages
from orbit.agent.application.ports import HabitatRuntime
from orbit.agent.domain.containers import UNNAMED_ORBIT
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_SIZES
from orbit.agent.domain.memory import MemorySizes


@dataclass(frozen=True)
class RunSite:
    runtime: HabitatRuntime
    held: HeldImages = field(default_factory=HeldImages)
    memory: MemorySizes = DEFAULT_MEMORY_SIZES
    orbit_id: str = UNNAMED_ORBIT
    addresses: RunAddresses = field(kw_only=True)
