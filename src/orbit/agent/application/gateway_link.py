from collections.abc import Collection, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from orbit.agent.application.ports import HabitatRuntime
from orbit.agent.domain.egress import Egress, EgressOpen, choose_egress
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.run_proxy import build_run_env
from orbit.agent.domain.runner_networks import GatewayTarget

_NO_SETTINGS = HabitatSettings()


@dataclass(frozen=True)
class GatewayPolicy:
    settings: HabitatSettings
    remote_host: str | None
    report_token: str


@dataclass(frozen=True)
class GatewayRoute:
    url: str
    env: Mapping[str, str]


class GatewayLink:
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

    async def find_route(
        self, host_url: str, record: HabitatRecord | None = None, runtimes: Collection[str] = ()
    ) -> GatewayRoute:
        """The route the workspace's runs take to orbit's MCP host at ``host_url``, asked of the
        runtime every call, as the gateway may have gone and what runs may reach may have changed.
        Raises :class:`~orbit.agent.application.ports.RuntimeFailed` when the runtime refuses or
        fails it."""
        port = urlsplit(host_url).port
        assert port is not None
        policy = self._policy
        target = GatewayTarget(
            self._upstream_host,
            port,
            self._workspace_id,
            self._choose_egress(record, runtimes),
            "" if policy is None else policy.report_token,
        )
        url = await self._runtime.ensure_gateway(target)
        settings = _NO_SETTINGS if policy is None else policy.settings
        return GatewayRoute(url, build_run_env(url, settings))

    def _choose_egress(self, record: HabitatRecord | None, runtimes: Collection[str]) -> Egress:
        policy = self._policy
        if policy is None:
            return EgressOpen()
        hosts = () if record is None else record.allowed_hosts
        return choose_egress(
            policy.settings, self._workspace_id, hosts, policy.remote_host, runtimes
        )
