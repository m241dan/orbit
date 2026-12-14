"""Cleanups: work done after other work, such as stopping a container or dropping a checkout,
waited out however often it's cancelled, its failure recorded rather than raised, so the outcome
of the work it cleans up after stands."""

from collections.abc import Coroutine
from typing import Any

from orbit.agent.application.ports import RuntimeFailed, TreeFailed
from orbit.execution.cancelling import waited_out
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
