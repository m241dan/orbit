from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager

from orbit.agent.application.ports import (
    ASYNCIO_STREAM_LIMIT,
    ContainerInfo,
    HabitatRuntime,
    RefusalReports,
    RunningProcess,
    StartedContainer,
    StartedPod,
)
from orbit.agent.domain.containers import WORKSPACE_LABEL, BuildSpec, ContainerSpec
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.tracing import AttributeKey, SpanEventName, SpanName, Telemetry, drop_unknown


class RunAddresses:
    def __init__(self) -> None:
        self._labels: dict[str, Mapping[str, str]] = {}
        self._address_by_container: dict[str, str] = {}

    def note(self, started: StartedContainer, labels: Mapping[str, str]) -> None:
        if started.address is None:
            return
        self._labels[started.address] = dict(labels)
        self._address_by_container[started.container_id] = started.address

    def forget(self, container_id: str) -> None:
        address = self._address_by_container.pop(container_id, None)
        if address is not None:
            self._labels.pop(address, None)

    def forget_labelled(self, labels: Mapping[str, str]) -> None:
        gone = [
            container_id
            for container_id, address in self._address_by_container.items()
            if labels.items() <= self._labels[address].items()
        ]
        for container_id in gone:
            self.forget(container_id)

    def find(self, address: str) -> Mapping[str, str]:
        return self._labels.get(address, {})


class AddressingRuntime:
    def __init__(self, runtime: HabitatRuntime, addresses: RunAddresses) -> None:
        self._runtime = runtime
        self._address_by_container = addresses

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        started = await self._runtime.start(spec)
        self._address_by_container.note(started, spec.labels)
        return started

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        return await self._runtime.start_pod(specs, labels)

    async def stop_pod(self, pod_id: str) -> None:
        await self._runtime.stop_pod(pod_id)

    def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> AbstractAsyncContextManager[RunningProcess]:
        return self._runtime.spawn(container_id, command, cwd, env, limit)

    async def stop(self, container_id: str) -> None:
        self._address_by_container.forget(container_id)
        await self._runtime.stop(container_id)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        return await self._runtime.list_containers(labels)

    async def prune(self, labels: Mapping[str, str]) -> None:
        self._address_by_container.forget_labelled(labels)
        await self._runtime.prune(labels)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        return await self._runtime.list_processes(container_id)

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        return await self._runtime.build(spec, on_line)

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        return await self._runtime.add_slice(habitat_image, tools_image, labels, on_line)

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        return await self._runtime.remove_images(workspace_id, keep)

    async def remove_network(self, workspace_id: str) -> None:
        await self._runtime.remove_network(workspace_id)

    async def find_capacity(self) -> Memory:
        return await self._runtime.find_capacity()

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        return await self._runtime.ensure_gateway(target)

    async def configure_registries(self, plan: RegistryPlan) -> None:
        await self._runtime.configure_registries(plan)


def record_refused_host(
    telemetry: Telemetry, addresses: RunAddresses, client_address: str, host: str
) -> None:
    labels = addresses.find(client_address)
    attributes = drop_unknown(
        {
            AttributeKey.WORKSPACE_ID: labels.get(WORKSPACE_LABEL),
            AttributeKey.TASK_ID: labels.get(TASK_LABEL),
            AttributeKey.ROLE: labels.get(ROLE_LABEL),
            AttributeKey.EGRESS_HOST: host,
            AttributeKey.EGRESS_CLIENT: client_address,
        }
    )
    with telemetry.span(SpanName.EGRESS_REFUSAL, attributes) as span:
        span.event(SpanEventName.EGRESS_REFUSED, attributes)


def build_refusal_reports(
    token: str, telemetry: Telemetry, addresses: RunAddresses
) -> RefusalReports:

    def record(client_address: str, host: str) -> None:
        record_refused_host(telemetry, addresses, client_address, host)

    return RefusalReports(token, record)
