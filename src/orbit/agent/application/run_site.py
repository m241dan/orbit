from dataclasses import dataclass, field

from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.held_images import HeldImages
from orbit.agent.application.ports import HabitatRuntime
from orbit.agent.domain.containers import UNNAMED_ORBIT
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY
from orbit.agent.domain.memory import Memory


@dataclass(frozen=True)
class RunSite:
    runtime: HabitatRuntime
    held: HeldImages = field(default_factory=HeldImages)
    memory: Memory | None = DEFAULT_MEMORY
    orbit_id: str = UNNAMED_ORBIT
    addresses: RunAddresses = field(default_factory=RunAddresses)
