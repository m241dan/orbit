import asyncio
import logging
import socket
from collections.abc import Iterator, Sequence, Sized
from contextlib import contextmanager, suppress
from datetime import timedelta

import uvicorn

from orbit.agent.application.ports import HostFailed
from orbit.execution.cancelling import stop_all, waited_out

logger = logging.getLogger("uvicorn.error")

TICK_INTERVAL = timedelta(seconds=0.1)
SETTLE_WAIT = timedelta(seconds=0.1)
POLL_INTERVAL = timedelta(seconds=0.005)
WAITING_FOR_CONNECTIONS = "Waiting for connections to close. (CTRL+C to force quit)"
WAITING_FOR_TASKS = "Waiting for background tasks to complete. (CTRL+C to force quit)"


class EmbeddedServer(uvicorn.Server):
    """A uvicorn server, run with ``config``, that leaves signals to the program it runs in and
    stops as soon as it's told to, where uvicorn's own takes ctrl+c and stops on its next tick."""

    def __init__(self, config: uvicorn.Config) -> None:
        self._exiting = asyncio.Event()
        super().__init__(config)

    @property
    def should_exit(self) -> bool:
        return self._exiting.is_set()

    @should_exit.setter
    def should_exit(self, value: bool) -> None:
        if value:
            self._exiting.set()
        else:
            self._exiting.clear()

    @contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield

    async def start_serving(
        self, sock: socket.socket, failure: str, also: Sequence[socket.socket] = ()
    ) -> asyncio.Task[None]:
        """The task serving on ``sock`` and ``also`` once started, which closes every socket
        however it ends; serving stops if starting fails or is cancelled. Raises
        :class:`HostFailed` saying ``failure`` if serving ends before it starts."""
        sockets = [sock, *also]
        serving = asyncio.create_task(self._serve_on(sockets))
        try:
            await self._started(serving, failure)
        except BaseException:
            self.should_exit = True
            await stop_all([serving])
            _release(sockets)
            raise
        return serving

    async def _serve_on(self, sockets: list[socket.socket]) -> None:
        """Cancelled, end only once the app's lifespan has shut down, as uvicorn runs it as a
        task of its own that cancelling serving leaves running."""
        try:
            await self.serve(sockets=sockets)
        except asyncio.CancelledError:
            await waited_out(self.lifespan.shutdown())
            raise
        finally:
            _release(sockets)

    async def _started(self, serving: asyncio.Task[None], failure: str) -> None:
        while not self.started:
            if serving.done():
                raise HostFailed(failure) from serving.exception()
            await asyncio.sleep(0.01)

    async def main_loop(self) -> None:
        counter = 0
        should_exit = await self.on_tick(counter)
        while not should_exit:
            counter = (counter + 1) % 864000
            with suppress(TimeoutError):
                async with asyncio.timeout(TICK_INTERVAL.total_seconds()):
                    await self._exiting.wait()
            should_exit = await self.on_tick(counter)

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        logger.info("Shutting down")
        self._close(sockets)
        with suppress(TimeoutError):
            async with asyncio.timeout(SETTLE_WAIT.total_seconds()):
                await self._drained(self.server_state.connections)
        try:
            limit = self.config.timeout_graceful_shutdown
            await asyncio.wait_for(self._wait_tasks_to_complete(), timeout=limit)
        except TimeoutError:
            self._cancel_tasks()
        if not self.force_exit:
            await self.lifespan.shutdown()

    def _close(self, sockets: list[socket.socket] | None) -> None:
        for server in self.servers:
            server.close()
        for sock in sockets or []:
            sock.close()
        for connection in list(self.server_state.connections):
            connection.shutdown()

    def _cancel_tasks(self) -> None:
        tasks = self.server_state.tasks
        logger.error("Cancel %s running task(s), timeout graceful shutdown exceeded", len(tasks))
        for task in tasks:
            task.cancel(msg="Task cancelled, timeout graceful shutdown exceeded")

    async def _wait_tasks_to_complete(self) -> None:
        await self._waiting(self.server_state.connections, WAITING_FOR_CONNECTIONS)
        await self._waiting(self.server_state.tasks, WAITING_FOR_TASKS)
        for server in self.servers:
            await server.wait_closed()

    async def _waiting(self, pending: Sized, message: str) -> None:
        if pending and not self.force_exit:
            logger.info(message)
            await self._drained(pending)

    async def _drained(self, pending: Sized) -> None:
        while pending and not self.force_exit:
            await asyncio.sleep(POLL_INTERVAL.total_seconds())


def _release(sockets: Sequence[socket.socket]) -> None:
    """Close each of ``sockets`` still open, the loop's reader removed first: serving cancelled
    leaves it reading them, and a socket closed under it starves the next file given its number."""
    loop = asyncio.get_running_loop()
    for sock in sockets:
        if sock.fileno() != -1:
            loop.remove_reader(sock)
            sock.close()
