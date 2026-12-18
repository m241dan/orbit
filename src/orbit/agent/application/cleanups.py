"""Cleanups: work done after other work, such as stopping a container or dropping a checkout,
waited out however often it's cancelled, its failure recorded rather than raised, so the outcome
of the work it cleans up after stands; and a container kept for a body, started so a
cancellation meanwhile leaves none behind and stopped as a cleanup however the body ends."""

import asyncio
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Any

from orbit.agent.application.ports import HabitatRuntime, RuntimeFailed, TreeFailed
from orbit.agent.domain.containers import ContainerSpec
from orbit.execution.cancelling import shielded, waited_out
from orbit.tracing import SpanEventName, current_span


async def clean_up(work: Coroutine[Any, Any, None]) -> None:
    """Await ``work``, a cleanup, to its end, however often this is cancelled meanwhile, a
    runtime or git failure of it recorded on the span current rather than raised, so the
    outcome of the work it cleans up after stands."""
    await waited_out(_note_failure(work))


async def _note_failure(work: Coroutine[Any, Any, None]) -> None:
    """Await ``work``, recording a runtime or git failure of it on the span current."""
    try:
        await work
    except (RuntimeFailed, TreeFailed) as error:
        current_span().event(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": str(error)})


@asynccontextmanager
async def enter_container(runtime: HabitatRuntime, spec: ContainerSpec) -> AsyncIterator[str]:
    """The id of the container ``runtime`` starts from ``spec``, stopped as a cleanup on the
    way out, however the body ends. Cancelled while it starts, it waits for the start to end,
    stops the container started, if one did, and is still cancelled. Raises
    :class:`RuntimeFailed` as the start does."""
    container_id = await _start(runtime, spec)
    try:
        yield container_id
    finally:
        await clean_up(runtime.stop(container_id))


async def _start(runtime: HabitatRuntime, spec: ContainerSpec) -> str:
    """The id of the container ``runtime`` starts from ``spec``; cancelled meanwhile, it waits
    for the start to end and stops the container started, so none is left behind."""
    starting = asyncio.ensure_future(runtime.start(spec))
    try:
        return (await shielded(starting)).container_id
    except asyncio.CancelledError:
        if not starting.cancelled() and starting.exception() is None:
            await clean_up(runtime.stop(starting.result().container_id))
        raise
