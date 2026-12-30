import asyncio
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Any

from orbit.agent.application.ports import (
    HabitatRuntime,
    IdentityStateFailed,
    RuntimeFailed,
    StartedContainer,
    TreeFailed,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import ContainerSpec
from orbit.execution.cancelling import shielded, waited_out
from orbit.tracing import AttributeKey, SpanEventName, current_span


async def clean_up(work: Coroutine[Any, Any, None]) -> None:
    """Await ``work`` to its end however often this is cancelled, recording a runtime, git or
    identity state failure of it on the span current rather than raising it."""
    await waited_out(_note_failure(work))


async def _note_failure(work: Coroutine[Any, Any, None]) -> None:
    try:
        await work
    except (RuntimeFailed, TreeFailed, IdentityStateFailed) as error:
        current_span().event(
            SpanEventName.HABITAT_CLEANUP_FAILED, {AttributeKey.ERROR_MESSAGE: str(error)}
        )


@asynccontextmanager
async def enter_container(site: RunSite, spec: ContainerSpec) -> AsyncIterator[str]:
    """The id of the container ``site``'s runtime starts from ``spec``, its address noted in
    ``site``'s addresses while it runs and forgotten before it's stopped, however the body ends,
    and none left behind if this is cancelled while it starts. Raises :class:`RuntimeFailed` as
    the start does."""
    started = await _start(site.runtime, spec)
    site.addresses.note(started, spec.labels)
    try:
        yield started.container_id
    finally:
        site.addresses.forget(started.container_id)
        await clean_up(site.runtime.stop(started.container_id))


async def _start(runtime: HabitatRuntime, spec: ContainerSpec) -> StartedContainer:
    starting = asyncio.ensure_future(runtime.start(spec))
    try:
        return await shielded(starting)
    except asyncio.CancelledError:
        if not starting.cancelled() and starting.exception() is None:
            await clean_up(runtime.stop(starting.result().container_id))
        raise
