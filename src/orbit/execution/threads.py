import asyncio
import threading
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine
from contextlib import AbstractContextManager, nullcontext, suppress
from dataclasses import dataclass
from typing import Any, Protocol


class Connection[C, E](Protocol):
    async def send(self, command: C, /) -> None: ...

    def events(self) -> AsyncIterator[E]: ...


class Shared[C, E](Protocol):
    def connect(self) -> Connection[C, E]:
        """A new connection to the session, with its own event stream."""
        ...

    async def close(self) -> None:
        """End the session and every connection to it."""
        ...


type _Item[E] = E | Exception | None

type _Deliver[E] = Callable[[_Item[E]], None]


@dataclass(frozen=True)
class _Backend[C, E]:
    loop: asyncio.AbstractEventLoop
    shared: Shared[C, E]
    session: Connection[C, E]


class ThreadedSession[C, E]:
    """A session that builds the one ``make_session`` returns, and drives one connection to it, on a
    thread of its own with its own event loop, run inside ``thread_context`` if given. The thread
    starts on ``start`` or the first use; ``close`` ends it."""

    def __init__(
        self,
        make_session: Callable[[], Shared[C, E]],
        thread_context: Callable[[], AbstractContextManager[object]] | None = None,
    ) -> None:
        self._make_session = make_session
        self._thread_context = thread_context or nullcontext
        self._thread: threading.Thread | None = None
        self._backend: _Backend[C, E] | None = None
        self._error: Exception | None = None
        self._ready = threading.Event()
        self._stopping = asyncio.Event()
        self._pumps: set[asyncio.Task[None]] = set()
        self._closed = False

    def start(self) -> None:
        self._running()

    async def send(self, envelope: C) -> None:
        backend = await self._started()
        await self._on_backend(backend, backend.session.send(envelope))

    async def events(self) -> AsyncGenerator[E]:
        """The inner session's events; if its stream fails, that failure is raised after the events
        before it."""
        backend = await self._started()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[_Item[E]] = asyncio.Queue()

        pump: list[asyncio.Task[None]] = []

        def deliver(item: _Item[E]) -> None:
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(queue.put_nowait, item)

        backend.loop.call_soon_threadsafe(self._start_pump, backend.session, deliver, pump)
        try:
            while (item := await queue.get()) is not None:
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            _cancel_on(backend.loop, pump)

    async def close(self) -> None:
        """Close the inner session, then stop the backend thread and wait for it, waiting on another
        thread so the caller's loop keeps running."""
        if self._closed:
            return
        self._closed = True
        if self._thread is None:
            return
        try:
            await asyncio.to_thread(self._ready.wait)
            if self._backend is not None:
                await self._on_backend(self._backend, self._backend.shared.close())
        finally:
            await asyncio.to_thread(self._stop, self._thread)

    def _running(self) -> _Backend[C, E]:
        self._launch()
        self._ready.wait()
        return self._built()

    async def _started(self) -> _Backend[C, E]:
        self._launch()
        if not self._ready.is_set():
            await asyncio.to_thread(self._ready.wait)
        return self._built()

    def _launch(self) -> None:
        if self._closed:
            raise RuntimeError("The session is closed.")
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="orbit-backend", daemon=True)
            self._thread.start()

    def _built(self) -> _Backend[C, E]:
        if self._backend is None:
            raise RuntimeError("The backend session couldn't be built.") from self._error
        return self._backend

    @staticmethod
    async def _on_backend(backend: _Backend[Any, Any], work: Coroutine[Any, Any, None]) -> None:
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(work, backend.loop))

    def _stop(self, thread: threading.Thread) -> None:
        self._ready.wait()
        if self._backend is not None:
            self._backend.loop.call_soon_threadsafe(self._stopping.set)
        thread.join()

    def _run(self) -> None:
        try:
            asyncio.run(self._serve())
        except Exception as exc:
            self._error = exc
        finally:
            self._ready.set()

    async def _serve(self) -> None:
        with self._thread_context():
            shared = self._make_session()
            self._backend = _Backend(asyncio.get_running_loop(), shared, shared.connect())
            self._ready.set()
            await self._stopping.wait()
            for pump in self._pumps:
                pump.cancel()
            await asyncio.gather(*self._pumps, return_exceptions=True)

    def _start_pump(
        self, session: Connection[C, E], deliver: _Deliver[E], pump: list[asyncio.Task[None]]
    ) -> None:
        task = asyncio.create_task(_pump(session, deliver))
        task.add_done_callback(self._pumps.discard)
        self._pumps.add(task)
        pump.append(task)


def _cancel_on(loop: asyncio.AbstractEventLoop, tasks: list[asyncio.Task[None]]) -> None:
    with suppress(RuntimeError):
        loop.call_soon_threadsafe(_cancel_all, tasks)


def _cancel_all(tasks: list[asyncio.Task[None]]) -> None:
    for task in tasks:
        task.cancel()


async def _pump[E](session: Connection[Any, E], deliver: _Deliver[E]) -> None:
    try:
        async for event in session.events():
            deliver(event)
    except Exception as exc:
        deliver(exc)
    finally:
        deliver(None)
