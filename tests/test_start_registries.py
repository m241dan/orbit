import asyncio
from collections.abc import Mapping
from pathlib import Path

from opentelemetry.trace import StatusCode

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.habitat_parts import LockHold, build_habitat_parts
from orbit.agent.domain.containers import name_orbit
from orbit.agent.domain.habitat_settings import HabitatSettings, ImageSettings, find_memory_sizes
from orbit.agent.domain.memory import MemoryGate
from orbit.agent.domain.registries_conf import RegistryPlan, build_registry_plan
from orbit.agent.domain.storage import StorageSettings
from orbit.cli.backend import UserConfig, choose_habitat_parts
from orbit.tracing import SpanName
from tests.agent_fakes import ROOMY_HABITAT
from tests.habitat_fakes import FakeBuildRuntime
from tests.telemetry_helpers import Traced

SERVE = name_orbit("serve", "/home/me/.local/state/orbit")

DROP_IN = RegistryPlan(blocked=("docker.io",))

REFUSAL = "The runner refused: This runner reaches a remote Podman and can't change its registries."


class OrderedRuntime(FakeBuildRuntime):
    def __init__(self) -> None:
        super().__init__()
        self.asked: list[str] = []

    async def prune(self, labels: Mapping[str, str]) -> None:
        self.asked.append("prune")
        await super().prune(labels)

    async def configure_registries(self, plan: RegistryPlan) -> None:
        self.asked.append("registries")
        await super().configure_registries(plan)


async def test_starting_makes_the_drop_in_the_runtimes_registries_after_the_prune() -> None:
    runtime, traced = OrderedRuntime(), Traced()
    parts = PlaneParts(
        habitat=build_habitat_parts(runtime, HabitatSettings(), DROP_IN, LockHold.HELD),
        orbit_id=SERVE,
        telemetry=traced.telemetry,
    )

    await ControlPlane([], parts=parts).start()

    assert runtime.asked == ["prune", "registries"]
    assert runtime.registries == [DROP_IN]
    [span] = traced.spans(SpanName.HABITAT_REGISTRIES)
    assert span.status.status_code == StatusCode.UNSET
    assert span.parent is None


async def test_registries_the_runtime_refuses_are_on_their_span_and_start_up_completes() -> None:
    runtime, traced = OrderedRuntime(), Traced()
    runtime.registries_failure = REFUSAL
    parts = PlaneParts(
        habitat=build_habitat_parts(runtime, HabitatSettings(), DROP_IN, LockHold.HELD),
        telemetry=traced.telemetry,
    )

    await asyncio.wait_for(ControlPlane([], parts=parts).start(), 5)

    [span] = traced.spans(SpanName.HABITAT_REGISTRIES)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, REFUSAL)
    assert runtime.registries == []


async def test_a_plane_reading_the_lock_sets_no_registries() -> None:
    traced = Traced()

    await ControlPlane(
        [], parts=PlaneParts(telemetry=traced.telemetry, habitat=ROOMY_HABITAT)
    ).start()

    assert traced.spans(SpanName.HABITAT_REGISTRIES) == []


async def test_the_cli_gives_the_runtime_the_users_images_in_its_network_mode(
    tmp_path: Path,
) -> None:
    images = ImageSettings(mirrors={"docker.io": ("m.example.com",)})
    user = UserConfig(tmp_path, StorageSettings(), HabitatSettings(network="mirrors-only"), images)
    runtime = FakeBuildRuntime()

    configure = choose_habitat_parts(runtime, user, LockHold.HELD).configure_registries
    assert configure is not None
    await configure()

    assert runtime.registries == [build_registry_plan(images, "mirrors-only")]


def test_the_cli_gives_the_memory_line_the_users_pod_commands(tmp_path: Path) -> None:
    habitats = HabitatSettings(memory_mb=2048, pod_commands=("w1",))
    user = UserConfig(tmp_path, StorageSettings(), habitats, ImageSettings())

    gate = choose_habitat_parts(FakeBuildRuntime(), user, LockHold.READ).memory_gate

    assert gate == MemoryGate("pod_room", find_memory_sizes(habitats), None)


def test_the_cli_gives_the_memory_gate_the_users_local_pods(tmp_path: Path) -> None:
    habitats = HabitatSettings(local_pods=2)
    user = UserConfig(tmp_path, StorageSettings(), habitats, ImageSettings())

    gate = choose_habitat_parts(FakeBuildRuntime(), user, LockHold.READ).memory_gate

    assert gate.local_pods == 2
