"""The gateway's relay, ``orbit egress``, in-process over loopback, before a test upstream."""

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from orbit.agent.domain.egress import CONNECT_TIMEOUT, IDLE_TIMEOUT, Listen, Upstream
from orbit.agent.external.egress_proxy import (
    UNREACHABLE,
    build_timeout,
    open_listener,
    serve_egress,
)
from tests.waiting import eventually

TOKEN = "Bearer tok-1"
SESSION = "session-7"


class StandInUpstream:
    """Stands in for Orbit's MCP host: echoes what it's sent, streams events the test releases,
    holds a call, and notes when a stream it sends is closed."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.closed = asyncio.Event()

    def build_app(self) -> Starlette:
        return Starlette(
            routes=[
                Route("/mcp", self.answer, methods=["GET", "POST", "DELETE"]),
                Route("/other", self.answer_other),
            ]
        )

    async def answer(self, request: Request) -> Response:
        match request.query_params.get("mode"):
            case "stream":
                return StreamingResponse(self.stream(), media_type="text/event-stream")
            case "hold":
                await asyncio.sleep(3)  # fixed wait: the call is held past a few seconds.
                return JSONResponse({"held": True})
            case "forever":
                return StreamingResponse(self.stream_forever(), media_type="text/event-stream")
            case _:
                return JSONResponse(
                    {
                        "headers": dict(request.headers.items()),
                        "body": (await request.body()).decode(),
                        "method": request.method,
                    },
                    headers={"Mcp-Session-Id": SESSION, "Connection": "keep-alive"},
                )

    async def answer_other(self, request: Request) -> Response:
        return JSONResponse({"other": True})

    async def stream(self) -> AsyncIterator[bytes]:
        yield b"data: one\n\n"
        await self.release.wait()
        yield b"data: two\n\n"

    async def stream_forever(self) -> AsyncIterator[bytes]:
        try:
            yield b"data: one\n\n"
            await asyncio.Event().wait()
        finally:
            self.closed.set()


def bind_loopback() -> socket.socket:
    return open_listener(Listen("127.0.0.1", 0))


@asynccontextmanager
async def serving_upstream(upstream: StandInUpstream) -> AsyncIterator[int]:
    sock = bind_loopback()
    port = sock.getsockname()[1]
    config = uvicorn.Config(upstream.build_app(), log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        await eventually(lambda: server.started)
        yield port
    finally:
        server.should_exit = True
        await task


@asynccontextmanager
async def relaying(upstream: Upstream) -> AsyncIterator[str]:
    """The URL of a relay to ``upstream``, serving until the block ends."""
    sock = bind_loopback()
    port = sock.getsockname()[1]
    task = asyncio.create_task(serve_egress(sock, upstream))
    try:
        await eventually(lambda: _accepts(port))
        yield f"http://127.0.0.1:{port}"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def _accepts(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True


@asynccontextmanager
async def through_relay(upstream: StandInUpstream) -> AsyncIterator[str]:
    async with (
        serving_upstream(upstream) as port,
        relaying(Upstream("127.0.0.1", port, "/mcp")) as url,
    ):
        yield url


async def test_a_request_reaches_the_upstream_with_its_host_set_and_its_headers_kept() -> None:
    upstream = StandInUpstream()
    async with through_relay(upstream) as url, httpx.AsyncClient() as client:
        answer = await client.post(
            f"{url}/mcp",
            content=b'{"jsonrpc":"2.0"}',
            headers={
                "Authorization": TOKEN,
                "Mcp-Session-Id": SESSION,
                "Mcp-Protocol-Version": "2025-06-18",
            },
        )
    seen = answer.json()
    assert answer.status_code == 200
    assert seen["headers"]["authorization"] == TOKEN
    assert seen["headers"]["mcp-session-id"] == SESSION
    assert seen["headers"]["mcp-protocol-version"] == "2025-06-18"
    assert seen["body"] == '{"jsonrpc":"2.0"}'
    assert answer.headers["mcp-session-id"] == SESSION


async def test_the_upstream_is_named_by_its_port_in_the_host_it_sees() -> None:
    upstream = StandInUpstream()
    async with (
        serving_upstream(upstream) as port,
        relaying(Upstream("localhost", port, "/mcp")) as url,
        httpx.AsyncClient() as client,
    ):
        seen = (await client.delete(f"{url}/mcp")).json()
    assert seen["headers"]["host"] == f"127.0.0.1:{port}"
    assert seen["method"] == "DELETE"


async def test_an_event_stream_arrives_chunk_by_chunk_as_the_upstream_writes_it() -> None:
    upstream = StandInUpstream()
    async with (
        through_relay(upstream) as url,
        httpx.AsyncClient() as client,
        client.stream("GET", f"{url}/mcp", params={"mode": "stream"}) as answer,
    ):
        chunks = answer.aiter_raw()
        first = await asyncio.wait_for(anext(chunks), 5)
        assert not upstream.release.is_set()
        upstream.release.set()
        second = await asyncio.wait_for(anext(chunks), 5)
    assert (first, second) == (b"data: one\n\n", b"data: two\n\n")


async def test_a_call_held_past_a_few_seconds_is_answered() -> None:
    upstream = StandInUpstream()
    async with through_relay(upstream) as url, httpx.AsyncClient(timeout=30) as client:
        answer = await client.post(f"{url}/mcp", params={"mode": "hold"})
    assert answer.json() == {"held": True}


async def test_a_client_that_goes_closes_the_upstream_request() -> None:
    upstream = StandInUpstream()
    async with through_relay(upstream) as url:
        async with (
            httpx.AsyncClient() as client,
            client.stream("GET", f"{url}/mcp", params={"mode": "forever"}) as answer,
        ):
            assert await asyncio.wait_for(anext(answer.aiter_raw()), 5) == b"data: one\n\n"
        await asyncio.wait_for(upstream.closed.wait(), 10)


async def test_any_other_path_is_not_found() -> None:
    upstream = StandInUpstream()
    async with through_relay(upstream) as url, httpx.AsyncClient() as client:
        answer = await client.get(f"{url}/other")
    assert answer.status_code == 404


async def test_an_upstream_that_cant_be_reached_is_a_bad_gateway() -> None:
    # Bound but never listening, so a connection is refused, and held until the answer, so no
    # other socket, the relay's or another test's, is given the port meanwhile.
    with bind_loopback() as unheard:
        upstream = Upstream("127.0.0.1", unheard.getsockname()[1], "/mcp")
        async with relaying(upstream) as url, httpx.AsyncClient() as client:
            answer = await client.post(f"{url}/mcp")
    assert (answer.status_code, answer.text) == (502, UNREACHABLE)


def test_the_timeouts_are_idle_ones_with_a_short_connect() -> None:
    timeout = build_timeout()
    assert timeout.read == timeout.write == IDLE_TIMEOUT.total_seconds() == 31 * 60
    assert timeout.connect == CONNECT_TIMEOUT.total_seconds() == 5


def test_a_listener_that_cant_bind_closes_its_socket() -> None:
    taken = bind_loopback()
    taken.listen()
    try:
        with pytest.raises(OSError):
            open_listener(Listen("127.0.0.1", taken.getsockname()[1]))
    finally:
        taken.close()


def test_an_ipv6_listen_binds_an_ipv6_socket() -> None:
    bound = open_listener(Listen("::1", 0))
    try:
        assert bound.family == socket.AF_INET6
    finally:
        bound.close()
