"""The MCP URL a workspace's contained runs reach orbit at: through the runner's gateway, asked
for before the workspace's first contained run and kept."""

import asyncio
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
        self._url: str | None = None
        self._asking = asyncio.Lock()  # Callers at once ask the runtime once between them.

    async def find_url(self, host_url: str) -> str:
        """The MCP URL the workspace's contained runs reach orbit at, through a gateway relaying
        to the port of ``host_url``, where orbit's MCP host serves: asked of the runtime the
        first time, and kept.

        Raises :class:`~orbit.agent.application.ports.RuntimeFailed` when the runtime refuses
        or fails it, asking again next time.
        """
        async with self._asking:
            if self._url is None:
                port = urlsplit(host_url).port
                assert port is not None  # The MCP host's URL always names its port.
                self._url = await self._runtime.ensure_gateway(
                    self._upstream_host, port, self._workspace_id
                )
            return self._url
