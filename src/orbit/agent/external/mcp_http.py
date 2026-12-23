import asyncio
from collections.abc import Mapping
from datetime import timedelta

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from orbit.agent.application.ports import CredentialsRefused, UpstreamFailed, UpstreamSession
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.refusals import reason
from orbit.agent.external.mcp_client import ClientConnection, await_no_exit

REFUSING = frozenset({401, 403})

ERROR_STATUS = 400

BACKSTOP = timedelta(seconds=1)


class ErrorStatus(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"it answered with HTTP {status}")
        self.status = status


class HttpConnector:
    async def open(
        self, server: McpServer, cwd: str, env: Mapping[str, str], headers: Mapping[str, str]
    ) -> UpstreamSession:
        """A connection to ``server`` at its URL, sending ``headers`` with every request. Raises
        :class:`UpstreamFailed` if it has no URL, or can't be reached or initialised."""
        if server.url is None:
            raise UpstreamFailed("it's started by a command, not reached by a url")
        session = HttpSession(server.url, headers, server.timeout)
        await session.start()
        return session


class HttpSession(ClientConnection):
    def __init__(self, url: str, headers: Mapping[str, str], timeout: timedelta) -> None:
        super().__init__(timeout)
        self._url = url
        self._headers = dict(headers)

    async def _serve(self) -> str:
        forever: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        hooks = {"response": [_check_status]}
        async with (
            httpx2.AsyncClient(
                headers=self._headers, timeout=self._timeout.total_seconds(), event_hooks=hooks
            ) as client,
            streamable_http_client(self._url, http_client=client) as (received, sent),
            ClientSession(
                received, sent, read_timeout_seconds=(self._timeout + BACKSTOP).total_seconds()
            ) as session,
        ):
            await self._initialise(session, await_no_exit)
            return await forever

    def _explain_failure(self, error: BaseException) -> UpstreamFailed:
        if isinstance(error, ErrorStatus) and error.status in REFUSING:
            return CredentialsRefused(error.status)
        if isinstance(error, httpx2.TimeoutException):
            return UpstreamFailed(self._word_timed_out())
        if isinstance(error, httpx2.ConnectError):
            return UpstreamFailed(f"orbit couldn't connect to it: {reason(error)}")
        return super()._explain_failure(error)


async def _check_status(response: httpx2.Response) -> None:
    if response.status_code >= ERROR_STATUS:
        raise ErrorStatus(response.status_code)
