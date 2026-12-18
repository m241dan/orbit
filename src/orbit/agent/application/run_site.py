"""What every container a workspace's runs start shares, whatever the run: its turns', its
checks' and named sets' steps, and its habitat's builds and proofs alike."""

from dataclasses import dataclass, field

from orbit.agent.application.held_images import HeldImages
from orbit.agent.application.ports import HabitatRuntime
from orbit.agent.domain.containers import UNNAMED_ORBIT
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY
from orbit.agent.domain.memory import Memory


@dataclass(frozen=True)
class RunSite:
    """Where a workspace's runs start their containers: through ``runtime``, each run's image
    ``held`` from its choice until its run ends, so one set of holds keeps every run's image
    from removal, each container with at most ``memory`` of memory when set, labelled as
    a run of the orbit ``orbit_id``."""

    runtime: HabitatRuntime
    held: HeldImages = field(default_factory=HeldImages)
    memory: Memory | None = DEFAULT_MEMORY
    orbit_id: str = UNNAMED_ORBIT
