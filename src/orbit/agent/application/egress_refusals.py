"""Which run each of the gateway's refusals came from: the address on its run network of every
container orbit starts, noted from the runtime's answer as it starts and forgotten as it's
removed, and each refused host the gateway reports recorded as an ``orbit.egress.refused`` event
naming that run's workspace, task and role, or none of them for an address orbit didn't start."""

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
    """The labels of each container orbit started that's still there, by its address on its run
    network."""

    def __init__(self) -> None:
        self._labels: dict[str, Mapping[str, str]] = {}
        self._address_by_container: dict[str, str] = {}

    def note(self, started: StartedContainer, labels: Mapping[str, str]) -> None:
        """Note the container ``started``, labelled ``labels``, at its address, if it has one,
        in place of any container noted there before."""
        if started.address is None:
            return
        self._labels[started.address] = dict(labels)
        self._address_by_container[started.container_id] = started.address

    def forget(self, container_id: str) -> None:
        """Forget the container ``container_id``, if it was noted."""
        address = self._address_by_container.pop(container_id, None)
        if address is not None:
            self._labels.pop(address, None)

    def forget_labelled(self, labels: Mapping[str, str]) -> None:
        """Forget every container noted carrying every one of ``labels``."""
        gone = [
            container_id
            for container_id, address in self._address_by_container.items()
            if labels.items() <= self._labels[address].items()
        ]
        for container_id in gone:
            self.forget(container_id)

    def find(self, address: str) -> Mapping[str, str]:
        """The labels of the container noted at ``address``; none when none is."""
        return self._labels.get(address, {})


class AddressingRuntime:
    """``runtime``, noting in ``addresses`` the address of each container it starts, and
    forgetting those it removes."""

    def __init__(self, runtime: HabitatRuntime, addresses: RunAddresses) -> None:
        self._runtime = runtime
        self._address_by_container = addresses

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        """Start a container from ``spec``, as the runtime does, noting its address."""
        started = await self._runtime.start(spec)
        self._address_by_container.note(started, spec.labels)
        return started

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """Start a pod of ``specs``, as the runtime does; on no network, it has no address to
        note."""
        return await self._runtime.start_pod(specs, labels)

    async def stop_pod(self, pod_id: str) -> None:
        """Remove the pod ``pod_id``, as the runtime does."""
        await self._runtime.stop_pod(pod_id)

    def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> AbstractAsyncContextManager[RunningProcess]:
        """``command`` running in ``container_id``, as the runtime runs it."""
        return self._runtime.spawn(container_id, command, cwd, env, limit)

    async def stop(self, container_id: str) -> None:
        """Remove ``container_id``, as the runtime does, forgetting its address."""
        self._address_by_container.forget(container_id)
        await self._runtime.stop(container_id)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """The runtime's containers carrying every one of ``labels``."""
        return await self._runtime.list_containers(labels)

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Remove the containers carrying every one of ``labels``, as the runtime does,
        forgetting their addresses."""
        self._address_by_container.forget_labelled(labels)
        await self._runtime.prune(labels)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """Every process in ``container_id``, as the runtime lists them."""
        return await self._runtime.list_processes(container_id)

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        """The image the runtime builds from ``spec``."""
        return await self._runtime.build(spec, on_line)

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        """The image the runtime builds adding the agent slice to ``habitat_image``."""
        return await self._runtime.add_slice(habitat_image, tools_image, labels, on_line)

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        """The images of ``workspace_id`` the runtime removes, but ``keep``."""
        return await self._runtime.remove_images(workspace_id, keep)

    async def remove_network(self, workspace_id: str) -> None:
        """Remove ``workspace_id``'s run network, as the runtime does."""
        await self._runtime.remove_network(workspace_id)

    async def find_capacity(self) -> Memory:
        """The memory the runtime can give containers."""
        return await self._runtime.find_capacity()

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        """The URL runs reach orbit at through the gateway the runtime readies for
        ``target``."""
        return await self._runtime.ensure_gateway(target)

    async def configure_registries(self, plan: RegistryPlan) -> None:
        """Make the registries ``plan`` says the runtime's, as the runtime does."""
        await self._runtime.configure_registries(plan)


def record_refused_host(
    telemetry: Telemetry, addresses: RunAddresses, client_address: str, host: str
) -> None:
    """Record that the gateway's proxy refused ``host`` to the run at ``client_address`` on a
    span of its own, as an ``orbit.egress.refused`` event naming the workspace, task and role of
    the container ``addresses`` hold there, each left out that its labels don't name."""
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
    """Where the gateway reports refusals with ``token``: each recorded with ``telemetry``, by
    the run ``addresses`` hold at its address."""

    def record(client_address: str, host: str) -> None:
        record_refused_host(telemetry, addresses, client_address, host)

    return RefusalReports(token, record)
