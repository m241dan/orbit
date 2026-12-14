"""The MCP URL a workspace's contained runs reach orbit at: through the runner's gateway, asked
for before every contained run, so a gateway that went away is started or reconnected."""

from urllib.parse import urlsplit

from orbit.agent.application.ports import HabitatRuntime


class GatewayLink:
    """The way the contained runs of the workspace ``workspace_id`` reach orbit: the gateway
    ``runtime`` readies, relaying to ``orbit serve`` by ``upstream_host``, the name or address
    the gateway reaches it by."""

    def __init__(self, runtime: HabitatRuntime, upstream_host: str, workspace_id: str) -> None:
        self._runtime = runtime
        self._upstream_host = upstream_host
        self._workspace_id = workspace_id

    async def find_url(self, host_url: str) -> str:
        """The MCP URL the workspace's contained runs reach orbit at, through a gateway relaying
        to the port of ``host_url``, where orbit's MCP host serves: asked of the runtime every
        time, since the gateway may have gone since, and a ready one is cheap to ask for.

        Raises :class:`~orbit.agent.application.ports.RuntimeFailed` when the runtime refuses
        or fails it.
        """
        port = urlsplit(host_url).port
        assert port is not None  # The MCP host's URL always names its port.
        return await self._runtime.ensure_gateway(self._upstream_host, port, self._workspace_id)
