"""The registries a control plane makes the runtime's as it starts: after the leftovers are
pruned, a refusal or failure on an ``orbit.habitat.registries`` span, start-up going on."""

import asyncio
import functools
from collections.abc import Mapping
from pathlib import Path

from opentelemetry.trace import StatusCode

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.domain.containers import name_orbit
from orbit.agent.domain.habitat_settings import HabitatSettings, ImageSettings
from orbit.agent.domain.registries_conf import RegistryPlan, build_registry_plan
from orbit.agent.domain.storage import StorageSettings
from orbit.cli.backend import UserConfig, choose_registries
from orbit.tracing import SpanName
from tests.habitat_fakes import FakeBuildRuntime
from tests.telemetry_helpers import Traced

SERVE = name_orbit("serve", "/home/me/.local/state/orbit")

DROP_IN = RegistryPlan(blocked=("docker.io",))

REFUSAL = "The runner refused: This runner reaches a remote Podman and can't change its registries."


class OrderedRuntime(FakeBuildRuntime):
    """A build runtime noting in :attr:`asked` each prune and registries asked of it, in
    order."""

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
        prune_containers=runtime.prune,
        configure_registries=functools.partial(runtime.configure_registries, DROP_IN),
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
        configure_registries=functools.partial(runtime.configure_registries, DROP_IN),
        telemetry=traced.telemetry,
    )

    await asyncio.wait_for(ControlPlane([], parts=parts).start(), 5)

    [span] = traced.spans(SpanName.HABITAT_REGISTRIES)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, REFUSAL)
    assert runtime.registries == []


async def test_without_a_runtime_no_registries_are_set() -> None:
    traced = Traced()

    await ControlPlane([], parts=PlaneParts(telemetry=traced.telemetry)).start()

    assert traced.spans(SpanName.HABITAT_REGISTRIES) == []


async def test_the_cli_gives_the_runtime_the_users_images_in_its_network_mode(
    tmp_path: Path,
) -> None:
    images = ImageSettings(mirrors={"docker.io": ("m.example.com",)})
    user = UserConfig(tmp_path, StorageSettings(), HabitatSettings(network="mirrors-only"), images)
    runtime = FakeBuildRuntime()

    configure = choose_registries(runtime, user)
    assert configure is not None
    await configure()

    assert runtime.registries == [build_registry_plan(images, "mirrors-only")]


def test_without_a_runtime_the_cli_sets_no_registries(tmp_path: Path) -> None:
    assert choose_registries(None, UserConfig(tmp_path, StorageSettings())) is None
