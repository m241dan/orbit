import asyncio
import contextlib
import os
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest
import uvicorn
from starlette.applications import Starlette

from orbit.agent.application.ports import HostFailed
from orbit.agent.external.embedded_server import EmbeddedServer
from tests.waiting import eventually, pause_for


def bound() -> socket.socket:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


def embedded() -> EmbeddedServer:
    return EmbeddedServer(uvicorn.Config(Starlette(), log_config=None, lifespan="off"))


async def forever() -> None:
    await asyncio.Event().wait()


async def test_a_started_server_serves_until_told_to_exit() -> None:
    server, sock = embedded(), bound()
    serving = await server.start_serving(sock, "It failed.")
    assert server.started and not serving.done()
    server.should_exit = True
    await serving


async def test_serving_that_ends_before_starting_raises_and_closes_the_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(self: object, sockets: object = None) -> None:
        raise OSError("no sockets for you")

    monkeypatch.setattr("uvicorn.Server.serve", broken)
    sock = bound()
    with pytest.raises(HostFailed, match=r"^It failed\.$") as raised:
        await embedded().start_serving(sock, "It failed.")
    assert isinstance(raised.value.__cause__, OSError)
    assert sock.fileno() == -1


async def test_starting_cancelled_stops_serving_and_closes_the_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    serving = asyncio.Event()

    async def hang_noted(self: object, sockets: object = None) -> None:
        serving.set()
        await forever()

    monkeypatch.setattr("uvicorn.Server.startup", hang_noted)
    server, sock = embedded(), bound()
    starting = asyncio.create_task(server.start_serving(sock, "It failed."))
    await eventually(serving.is_set)
    starting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await starting
    assert server.should_exit
    assert asyncio.all_tasks() == {asyncio.current_task()}
    assert sock.fileno() == -1


MAX_HELD_FDS = 64
"""How many lower descriptors, freed meanwhile by objects other tests left for the collector, a
pipe may step over to reach the one a closed socket left."""


def open_pipe_reading_at(fd: int, held: tuple[int, ...] = ()) -> tuple[int, int, tuple[int, ...]]:
    """A pipe whose read end is ``fd``, and the descriptors ``held`` open on the way to it, which
    the caller closes."""
    read, write = os.pipe()
    if read == fd:
        return read, write, held
    assert read < fd and len(held) < MAX_HELD_FDS, f"descriptor {fd} was taken elsewhere"
    if write == fd:
        os.close(write)
        return open_pipe_reading_at(fd, (*held, read))
    return open_pipe_reading_at(fd, (*held, read, write))


async def is_read_in_place_of(fd: int) -> bool:
    read, write, held = open_pipe_reading_at(fd)
    readable = asyncio.Event()
    loop = asyncio.get_running_loop()
    try:
        loop.add_reader(read, readable.set)
        os.write(write, b"x")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(readable.wait(), 1)
        return readable.is_set()
    finally:
        loop.remove_reader(read)
        for each in (read, write, *held):
            os.close(each)


def test_a_pipe_steps_over_a_descriptor_freed_below_the_one_wanted() -> None:
    freed, kept = os.pipe()
    wanted = os.dup(freed)
    os.close(freed)
    os.close(wanted)

    read, write, held = open_pipe_reading_at(wanted)
    for each in (read, write, *held, kept):
        os.close(each)

    assert (read, held) == (wanted, (freed,))


async def test_starting_cancelled_once_the_loop_listens_leaves_the_loop_no_reader_on_the_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listening = asyncio.Event()

    async def listen_and_hang(self: object, sockets: list[socket.socket]) -> None:
        await asyncio.get_running_loop().create_server(asyncio.Protocol, sock=sockets[0])
        listening.set()
        await forever()

    monkeypatch.setattr("uvicorn.Server.startup", listen_and_hang)
    sock = bound()
    fd = sock.fileno()
    starting = asyncio.create_task(embedded().start_serving(sock, "It failed."))
    await eventually(listening.is_set)
    starting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await starting
    assert sock.fileno() == -1
    assert await is_read_in_place_of(fd)


async def test_serving_cancelled_leaves_the_loop_no_reader_on_its_sockets() -> None:
    server, sock = embedded(), bound()
    fd = sock.fileno()
    serving = await server.start_serving(sock, "It failed.")
    serving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await serving
    assert sock.fileno() == -1
    assert await is_read_in_place_of(fd)


class Lingering:
    """A connection to ``server`` that closes ``after`` seconds once asked to shut down, or
    never."""

    def __init__(self, server: EmbeddedServer, after: float | None) -> None:
        self._server, self._after = server, after
        self.asked = False
        connections: set[Any] = server.server_state.connections
        connections.add(self)

    def shutdown(self) -> None:
        self.asked = True
        if self._after is not None:
            connections: set[Any] = self._server.server_state.connections
            asyncio.get_running_loop().call_later(self._after, connections.discard, self)


def with_lifespan(shutdowns: list[str], grace: int | None = None) -> EmbeddedServer:

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        yield
        shutdowns.append("shut down")

    app = Starlette(lifespan=lifespan)
    config = uvicorn.Config(app, log_config=None, timeout_graceful_shutdown=grace)
    return EmbeddedServer(config)


async def test_a_server_told_to_exit_stops_at_once_rather_than_on_its_next_tick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("orbit.agent.external.embedded_server.TICK_INTERVAL", timedelta(hours=1))
    shutdowns: list[str] = []
    server = with_lifespan(shutdowns)
    serving = await server.start_serving(bound(), "It failed.")
    await asyncio.sleep(0)
    server.should_exit = True
    await asyncio.wait_for(serving, 5)
    assert shutdowns == ["shut down"]


async def test_a_stopping_server_waits_only_until_its_connections_have_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("orbit.agent.external.embedded_server.SETTLE_WAIT", timedelta(hours=1))
    server = embedded()
    serving = await server.start_serving(bound(), "It failed.")
    connection = Lingering(server, after=0.01)
    server.should_exit = True
    await asyncio.wait_for(serving, 5)
    assert connection.asked
    assert not server.server_state.connections


async def test_a_connection_open_past_the_settling_is_waited_for_until_it_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("orbit.agent.external.embedded_server.SETTLE_WAIT", timedelta(0))
    server = embedded()
    serving = await server.start_serving(bound(), "It failed.")
    Lingering(server, after=0.05)
    server.should_exit = True
    await asyncio.wait_for(serving, 5)
    assert not server.server_state.connections


async def test_past_the_grace_a_connection_still_open_is_left_and_the_tasks_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("orbit.agent.external.embedded_server.SETTLE_WAIT", timedelta(0))
    shutdowns: list[str] = []
    server = with_lifespan(shutdowns, grace=0)
    serving = await server.start_serving(bound(), "It failed.")
    Lingering(server, after=None)
    task = asyncio.create_task(forever())
    server.server_state.tasks.add(task)
    server.should_exit = True
    await asyncio.wait_for(serving, 5)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert shutdowns == ["shut down"]


async def test_tasks_left_running_are_waited_for_until_they_finish() -> None:
    server = embedded()
    serving = await server.start_serving(bound(), "It failed.")
    task = asyncio.create_task(pause_for(0.05, why="work still running at exit"))
    server.server_state.tasks.add(task)
    task.add_done_callback(server.server_state.tasks.discard)
    server.should_exit = True
    await asyncio.wait_for(serving, 5)
    assert task.done() and not task.cancelled()


async def test_starting_cancelled_while_the_lifespan_starts_waits_for_it_to_shut_down() -> None:
    starting_up, ready = asyncio.Event(), asyncio.Event()
    ended: list[str] = []

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        starting_up.set()
        await ready.wait()
        yield
        ended.append("shut down")

    server = EmbeddedServer(uvicorn.Config(Starlette(lifespan=lifespan), log_config=None))
    starting = asyncio.create_task(server.start_serving(bound(), "It failed."))
    await starting_up.wait()
    starting.cancel()
    asyncio.get_running_loop().call_later(0.01, ready.set)
    with pytest.raises(asyncio.CancelledError):
        await starting
    assert ended == ["shut down"]
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_serving_cancelled_shuts_the_lifespan_down() -> None:
    shutdowns: list[str] = []
    serving = await with_lifespan(shutdowns).start_serving(bound(), "It failed.")
    serving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await serving
    assert shutdowns == ["shut down"]
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_a_server_forced_to_exit_waits_for_nothing_and_skips_the_lifespans_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("orbit.agent.external.embedded_server.SETTLE_WAIT", timedelta(0))
    shutdowns: list[str] = []
    server = with_lifespan(shutdowns)
    serving = await server.start_serving(bound(), "It failed.")
    Lingering(server, after=None)
    server.force_exit = True
    server.should_exit = True
    await asyncio.wait_for(serving, 5)
    assert shutdowns == []


def test_a_server_told_to_exit_can_be_told_to_carry_on() -> None:
    server = embedded()
    assert not server.should_exit
    server.should_exit = True
    assert server.should_exit
    server.should_exit = False
    assert not server.should_exit


async def test_a_server_forced_to_exit_while_waiting_on_a_connection_stops_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("orbit.agent.external.embedded_server.SETTLE_WAIT", timedelta(0))
    server = embedded()
    serving = await server.start_serving(bound(), "It failed.")
    connection = Lingering(server, after=None)
    server.should_exit = True
    await eventually(lambda: connection.asked, poll=0)
    await pause_for(0.02, why="it must still be waiting on the connection later")
    assert not serving.done()
    server.force_exit = True
    await asyncio.wait_for(serving, 5)
