"""The MCP URL a workspace's contained runs reach orbit at: through the runner's gateway, asked
for before every contained run, so a gateway that went away is started or reconnected, and
told each time what the workspace's runs may reach, as its habitat and settings say then."""

from collections.abc import Collection
from dataclasses import dataclass
from urllib.parse import urlsplit

from orbit.agent.application.ports import HabitatRuntime
from orbit.agent.domain.egress import Egress, EgressOpen, choose_egress
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.runner_networks import GatewayTarget


@dataclass(frozen=True)
class GatewayPolicy:
    """What the gateway is told of a workspace: its runs may reach what the machine's habitat
    ``settings`` allow, with ``remote_host``, its ``origin``'s host, if it's an ``https`` one,
    and its proxy reports refusals with ``report_token``."""

    settings: HabitatSettings
    remote_host: str | None
    report_token: str


class GatewayLink:
    """The way the contained runs of the workspace ``workspace_id`` reach orbit: the gateway
    ``runtime`` readies, relaying to ``orbit serve`` by ``upstream_host``, the name or address
    the gateway reaches it by, told what its runs may reach as ``policy`` says; without one,
    any host, and no refusal is reported."""

    def __init__(
        self,
        runtime: HabitatRuntime,
        upstream_host: str,
        workspace_id: str,
        policy: GatewayPolicy | None = None,
    ) -> None:
        self._runtime = runtime
        self._upstream_host = upstream_host
        self._workspace_id = workspace_id
        self._policy = policy

    async def find_url(
        self, host_url: str, record: HabitatRecord | None = None, runtimes: Collection[str] = ()
    ) -> str:
        """The MCP URL the workspace's contained runs reach orbit at, through a gateway relaying
        to the port of ``host_url``, where orbit's MCP host serves, its proxy letting them reach
        what the policy allows with the habitat ``record`` holds now, if any, and the
        ``runtimes`` the workspace's roles run on: asked of the runtime every time, since the
        gateway may have gone and what runs may reach may have changed since, and a ready one is
        cheap to ask for.

        Raises :class:`~orbit.agent.application.ports.RuntimeFailed` when the runtime refuses
        or fails it.
        """
        port = urlsplit(host_url).port
        assert port is not None  # The MCP host's URL always names its port.
        policy = self._policy
        target = GatewayTarget(
            self._upstream_host,
            port,
            self._workspace_id,
            self._choose_egress(record, runtimes),
            "" if policy is None else policy.report_token,
        )
        return await self._runtime.ensure_gateway(target)

    def _choose_egress(self, record: HabitatRecord | None, runtimes: Collection[str]) -> Egress:
        """What the workspace's runs may reach, with the habitat ``record`` and the
        ``runtimes``: any host without a policy."""
        policy = self._policy
        if policy is None:
            return EgressOpen()
        hosts = () if record is None else record.allowed_hosts
        return choose_egress(
            policy.settings, self._workspace_id, hosts, policy.remote_host, runtimes
        )
