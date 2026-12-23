import asyncio
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Any

from orbit.agent.application.ports import HabitatRuntime, RuntimeFailed, TreeFailed
from orbit.agent.domain.containers import ContainerSpec
from orbit.execution.cancelling import shielded, waited_out
from orbit.tracing import SpanEventName, current_span


async def clean_up(work: Coroutine[Any, Any, None]) -> None:
    """Await ``work`` to its end however often this is cancelled, recording a runtime or git
    failure of it on the span current rather than raising it."""
    await waited_out(_note_failure(work))


async def _note_failure(work: Coroutine[Any, Any, None]) -> None:
    try:
        await work
    except (RuntimeFailed, TreeFailed) as error:
        current_span().event(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": str(error)})


@asynccontextmanager
async def enter_container(runtime: HabitatRuntime, spec: ContainerSpec) -> AsyncIterator[str]:
    """The id of the container ``runtime`` starts from ``spec``, stopped however the body ends,
    and none left behind if this is cancelled while it starts. Raises :class:`RuntimeFailed` as
    the start does."""
    container_id = await _start(runtime, spec)
    try:
        yield container_id
    finally:
        await clean_up(runtime.stop(container_id))


async def _start(runtime: HabitatRuntime, spec: ContainerSpec) -> str:
    starting = asyncio.ensure_future(runtime.start(spec))
    try:
        return (await shielded(starting)).container_id
    except asyncio.CancelledError:
        if not starting.cancelled() and starting.exception() is None:
            await clean_up(runtime.stop(starting.result().container_id))
        raise
